"""
WorkflowExecutor - the engine that runs a workflow graph.

It runs independent nodes in parallel in dependency order and handles:
- input resolution from upstream outputs, workflow parameters and subgraph ports
- mute and bypass, read from ``node.ui`` (editor) and ``node.meta`` (templates)
- content-addressed result caching, including a node class's own ``IS_CHANGED``
- loop, parallel-for, while, try/catch and subgraph regions
- the workflow's pixi environment, decided once per run
- live events, durable run events and per-node run metadata
- previews, artifacts and provenance (embedded workflow, RO-Crate)

The work is done by the modules of :mod:`bionodulo.execution.engine`: this
module holds the public entry points and puts their stages in order.
"""

from __future__ import annotations

import asyncio
import functools
from pathlib import Path
from typing import Any, Callable

from bionodulo.execution.cache import CacheStore
from bionodulo.execution.engine.artifacts import folder_name
from bionodulo.execution.engine.attempts import FinishedSteps
from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.dry_run import preview_run
from bionodulo.execution.engine.env_prefix import WorkflowEnv, resolve_workflow_env
from bionodulo.execution.engine.inputs import bind_workflow_parameters, resolve_workflow_parameters, with_defaults
from bionodulo.execution.engine.made_from import FilesRead, FilledIn, digest
from bionodulo.execution.engine.node_policy import cache_version, input_types_once_per_run, node_class_for
from bionodulo.execution.engine.node_runner import process_node
from bionodulo.execution.engine.plan import PlanError, nodes_for_semantic_check
from bionodulo.execution.engine.resume_check import plan_run
from bionodulo.execution.engine.run_state import finish_run, start_run
from bionodulo.execution.engine.scheduler import drive_node_scheduler, max_parallel_nodes
from bionodulo.execution.errors import NodeCancelledError
from bionodulo.execution.events import LOG, RUN_ERROR
from bionodulo.execution.known_credentials import TypedCredentials
from bionodulo.nodes.packed_files import Reading
from bionodulo.workflow.graph import edge_source, edge_target, listed_edges
from bionodulo.workflow.validation import node_id_errors

__all__ = ["ExecutionContext", "WorkflowEnv", "WorkflowExecutor"]


class WorkflowExecutor:
    """Main workflow execution engine.

    Executes a workflow graph node by node in topological order,
    handling caching, muting, bypassing, and error recovery.

    With *takes_over* the workspace may be what a machine saved before it was
    taken away, as on the cloud worker: whatever is in the folder of a step
    that is about to start was left half done and goes, and the files of a
    stored result are read before they count.
    """

    # Node tests build the cache key a run would use from this.
    _node_cache_version = staticmethod(cache_version)

    def __init__(
        self,
        cache_dir: str | Path | None = None,
        workspace_dir: str | Path = "./workspace",
        registry: Any | None = None,
        settings: Any | None = None,
        hpc_backend: Any | None = None,
        run_store: Any | None = None,
        takes_over: bool = False,
    ) -> None:
        self.workspace_dir = Path(workspace_dir)
        self.takes_over = takes_over
        self.cache = CacheStore(cache_dir or self.workspace_dir / "cache")
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.registry = registry
        self.settings = settings
        self.hpc_backend = hpc_backend
        self.run_store = run_store
        # The ids of the runs this executor has started, with the last number each was given.
        self._run_numbers: dict[str, int] = {}
        # Runs that do not work in the workspace's own folder for them: a step of an exported pipeline.
        self.run_folders: dict[str, Path] = {}
        # Where the results lead that were stored before a run began again here (_folders_of_stored_results).
        self._stored_before: frozenset[Path] | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def check_semantics(self, workflow: dict[str, Any], options: dict[str, Any] | None = None) -> Any:
        """Check the effective parameters and selected graph before any tool executes."""
        from bionodulo.nodes.registry_catalog import registry_execution_blockers
        from bionodulo.workflow.semantic_checks import check_workflow_semantics

        # A node's id names the folder it works in: refuse the whole workflow,
        # before anything runs, when one is not a plain name at any level.
        unnamable = node_id_errors(workflow)
        if unnamable:
            raise ValueError("; ".join(unnamable))
        blockers = registry_execution_blockers(workflow, self.registry)
        if blockers:
            raise ValueError("; ".join(blockers))

        options = options or {}
        parameters = resolve_workflow_parameters(workflow.get("parameters", []), options.get("parameters", {}))
        nodes = nodes_for_semantic_check(workflow, options)
        checked_nodes = [
            {
                **node,
                "widgets": {},
                "params": with_defaults(node, {}, node_class_for(self.registry, node), parameters),
                **({"inputs": bind_workflow_parameters(node["inputs"], parameters)} if node.get("inputs") else {}),
            }
            for node in nodes.values()
        ]
        # With the registry the checker finds the node classes itself: it
        # follows a bypassed node's connections by the same rule as the run,
        # and it knows the bodies of loop and try/catch nodes, as the
        # editor's validation does.
        return check_workflow_semantics(
            {
                **workflow, "nodes": checked_nodes,
                "edges": [edge for edge in listed_edges(workflow) if edge_source(edge) in nodes and edge_target(edge) in nodes],
            },
            registry=self.registry,
        )

    def folder_of_run(self, run_id: str) -> Path:
        """The folder that holds one folder for each step of the run."""
        return self.run_folders.get(run_id, self.workspace_dir / "runs" / run_id)

    def _own_run_id(self, run_id: str, *, of_a_step: bool = False) -> str:
        """*run_id*, or a new id made from it (``<run_id>-run2``) when a run of this id has started here before.

        A Sub-Workflow step starts one for each item of the loop it stands
        in, also side by side: what one of them made, for a stored result or
        for the loop to collect, is not the next one's to write over. The id
        is new and not the folder alone, because steps and records find the
        folder of a run by its id.

        A run *of_a_step* never begins in a folder that is there already. On
        the machine that took the place of a reclaimed one that can be the
        folder of another item, because the items of a Parallel For come in
        any order, and the files left in it would mix with the new ones.
        """
        runs = self.workspace_dir / "runs"
        number = self._run_numbers.get(run_id.casefold(), 0) + 1
        own_id = folder_name(run_id, number)
        while (number > 1 and own_id.casefold() in self._run_numbers) or (of_a_step and (runs / own_id).exists()):
            number += 1
            own_id = folder_name(run_id, number)
        if number > 1:
            self._run_numbers[own_id.casefold()] = 1
        self._run_numbers[run_id.casefold()] = number
        return own_id

    async def _folders_of_stored_results(self, run_root: Path) -> frozenset[Path]:
        """The folders in ``runs`` that the results stored so far lead into, once a run here begins again.

        A run begins again among its own files on the machine that took the
        place of a reclaimed one. Every other run is new and shares no folder
        with an older result, so the cache is not read for it. All of ``runs``
        counts and not this run alone: the runs of its Sub-Workflow steps begin
        again too, and the cache may still name their files when the new
        machine did not get them. A file written there again would pass for
        the old result.
        """

        def read() -> frozenset[Path]:
            try:
                return self.cache.folders_in_use(self.workspace_dir / "runs")
            finally:
                # The connection of this thread, which nobody else could close:
                # Windows does not delete a workspace while one is open.
                self.cache.close()

        if self._stored_before is None and run_root.exists():
            self._stored_before = await asyncio.to_thread(read)
        return self._stored_before or frozenset()

    @input_types_once_per_run
    async def execute(
        self,
        run_id: str,
        workflow: dict[str, Any],
        force: bool = False,
        force_nodes: set[str] | None = None,
        options: dict[str, Any] | None = None,
        cancel_event: asyncio.Event | None = None,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
        input_overrides: dict[str, dict[str, Any]] | None = None,
        *,
        _run_dir: Path | None = None,
        _subgraph_path: str = "",
        _scoped_prefix: str = "",
        _workflow_env: WorkflowEnv | None = None,
        _finished_steps: FinishedSteps | None = None,
        _input_keys: dict[str, dict[str, str | None]] | None = None,
        _files_read: FilesRead | None = None,
        _filled_in: FilledIn = FilledIn(),
        _started_by: ExecutionContext | None = None,
        _typed_around: TypedCredentials | None = None,
    ) -> dict[str, Any]:
        """Execute a workflow.

        Args:
            run_id: Run identifier. A run started again under the id of an
                earlier one of this executor gets a new id made from it.
            workflow: Workflow dict with ``nodes`` and ``edges``.
            force: Run every node again, at every level, also when its result
                is stored. The new results take the place of the older ones.
            force_nodes: Set of node IDs to run again in the same way, each
                with everything it runs itself.
            options: Execution options (stop_on_error, etc.).
            cancel_event: Asyncio event for cancellation signaling.
            emit: Callback for WebSocket events.
            input_overrides: Per-node input values applied after edge
                resolution (override wins, but an input that gathers keeps its
                links' values behind it); used to feed a subgraph's mapped
                parent inputs to its inner nodes.
            _run_dir: Internal — artifact root for this (possibly nested)
                execution; defaults to ``workspace/runs/<run_id>``.
            _subgraph_path: Internal — dot-joined chain of subgraph node IDs
                this execution is nested under ("" at the top level).
            _scoped_prefix: Internal — the place of the subgraph node this
                execution is nested under, which the events of its nodes are
                named behind ("" at the top level).
            _workflow_env: Internal — the environment of the run this
                execution is nested in (None at the top level, where it is
                decided from *workflow*).
            _finished_steps: Internal — where the subgraph node this
                execution is nested under notes the steps that finished
                (None at the top level).
            _input_keys: Internal — the keys of *input_overrides* (see
                :mod:`~bionodulo.execution.engine.made_from`).
            _files_read: Internal — where the subgraph node this execution is
                nested under notes the files its steps read, if anywhere.
            _filled_in: Internal — what a Sub-Workflow step wrote into
                *workflow*, or into the one around it.
            _started_by: Internal — the context of the Sub-Workflow step
                whose work this run is. It is a run of its own, with an id
                and a folder beside the other run's; its record says which
                step began it. The step's *emit* tells its events apart from
                those of the run around it (``emit_from_own_run``). That step
                hands on what this run was made from, and counts the files it
                read as its own.
            _typed_around: Internal — the credentials that are known of the
                run around the subgraph node this execution is nested under.

        Returns:
            Execution result dict with ``status``, ``outputs``, ``previews``,
            ``metadata``, and ``node_results``.
        """
        options = options or {}

        def refuse(error: str, announced: str | None = None, **details: Any) -> dict[str, Any]:
            typed = TypedCredentials(workflow, options, self.registry, self.workspace_dir / "runs", run_id)
            error = typed.hide(error)
            if emit is not None:
                emit(RUN_ERROR, {"run_id": run_id, "message": typed.hide(announced) if announced else error})
            return {"status": "failed", "run_id": run_id, "error": error, **details}

        try:
            semantic_result = self.check_semantics(workflow, options)
        except ValueError as exc:
            return refuse(str(exc))
        if not semantic_result.ok:
            return refuse(
                "; ".join(violation.explanation() for violation in semantic_result.violations),
                semantics=semantic_result.to_dict(), node_results={},
            )

        def decide_env() -> WorkflowEnv:
            # The environment of the run is decided here, once, from the
            # workflow that was started, and travels in the plan. A
            # subgraph's inner run comes through this method again and is
            # handed that decision: its tools belong to the same environment.
            return _workflow_env if _workflow_env is not None else resolve_workflow_env(self, workflow)

        def log(level: str, message: str) -> None:
            if emit is not None:
                emit(LOG, {"run_id": run_id, "node_id": "engine", "level": level, "message": message})

        cancel_event = cancel_event or asyncio.Event()
        reading = Reading(cancel_event.is_set, log, notes=self.cache)
        try:
            plan, start_notes = await plan_run(self, workflow, options, decide_env, reading)
        except PlanError as exc:
            return refuse(str(exc), exc.announce)
        except NodeCancelledError:
            # Stopped before the first step. The run starts all the same, and ends there as cancelled.
            unresumed = {**options, "resume_checkpoint": None, "resume_earlier": None}
            plan, start_notes = await plan_run(self, workflow, unresumed, decide_env)
        finally:
            reading.over = True

        def discard(event: str, data: dict[str, Any]) -> None:
            pass

        stored_before: frozenset[Path] = frozenset()
        if _run_dir is not None:
            run_root = Path(_run_dir)
        else:
            run_id = self._own_run_id(run_id, of_a_step=_started_by is not None)
            run_root = self.workspace_dir / "runs" / run_id
            stored_before = await self._folders_of_stored_results(run_root)

        state = start_run(
            self,
            run_id,
            workflow,
            plan,
            semantics=semantic_result.to_dict(),
            force=force,
            force_nodes=force_nodes or set(),
            options=options,
            cancel_event=cancel_event,
            emit=emit or discard,
            input_overrides=input_overrides or {},
            run_root=run_root,
            subgraph_path=_subgraph_path,
            scoped_prefix=_scoped_prefix,
            finished_steps=_finished_steps,
            stored_before=stored_before,
            start_notes=start_notes,
            input_keys=_input_keys,
            files_read_here=_files_read if _started_by is None else _started_by.files_read,
            started_by=_started_by,
            filled_in=_filled_in,
            typed_around=_typed_around if _started_by is None else _started_by.typed,
        )
        await drive_node_scheduler(
            execution_order=plan.order,
            upstream_of=plan.upstream_of,
            downstream_of=plan.downstream_of,
            run_node=functools.partial(process_node, state),
            cancel_event=cancel_event,
            max_parallel=max_parallel_nodes(self.settings),
        )
        if _started_by is not None:
            _started_by.inside["run"] = digest("run", state.node_cache_keys)
        return await finish_run(state, semantic_result)

    @input_types_once_per_run
    async def dry_run(
        self,
        run_id: str,
        workflow: dict[str, Any],
        *,
        force: bool = False,
        force_nodes: set[str] | None = None,
        options: dict[str, Any] | None = None,
        _nested: bool = False,
        _fed_slots: dict[str, set[str]] | None = None,
        _read_slots: dict[str, set[str]] | None = None,
        _workflow_env: WorkflowEnv | None = None,
    ) -> dict[str, Any]:
        """Return a no-execute preview of node commands, outputs, cache, and environments.

        See :func:`bionodulo.execution.engine.dry_run.preview_run`. *_nested*,
        *_fed_slots*, *_read_slots* and *_workflow_env* (the environment of
        the run around it) are set for the inner workflow of a subgraph.
        """
        return await preview_run(
            self,
            run_id,
            workflow,
            force=force,
            force_nodes=force_nodes,
            options=options,
            nested=_nested,
            fed_slots=_fed_slots,
            read_slots=_read_slots,
            workflow_env=_workflow_env,
        )
