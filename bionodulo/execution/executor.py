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
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from bionodulo.core.credentials import (
    redact_error_text,
    redact_tree,
)
from bionodulo.execution.cache import CacheStore
from bionodulo.execution.capabilities import explicit_dorado_cpu_mode
from bionodulo.execution.engine import artifacts as artifacts_mod
from bionodulo.execution.engine import context as context_mod
from bionodulo.execution.engine import control_flow as control_flow_mod
from bionodulo.execution.engine import dry_run as dry_run_mod
from bionodulo.execution.engine import env_prefix as env_prefix_mod
from bionodulo.execution.engine import inputs as inputs_mod
from bionodulo.execution.engine import mute_bypass as mute_bypass_mod
from bionodulo.execution.engine import node_policy as node_policy_mod
from bionodulo.execution.engine import node_runner as node_runner_mod
from bionodulo.execution.engine import plan as plan_mod
from bionodulo.execution.engine import scheduler as scheduler_mod
from bionodulo.execution.engine import subgraph as subgraph_mod
from bionodulo.execution.engine.artifacts import PREVIEWABLE_EXTENSIONS
from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.env_prefix import WorkflowEnv
from bionodulo.execution.engine.mute_bypass import EmptyOutputs
from bionodulo.execution.engine.node_policy import input_types_once_per_run
from bionodulo.execution.errors import (
    NodeCancelledError,
)
from bionodulo.workflow.control_flow import executes_loop_body, executes_try_catch_branches
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target, edge_target_port
from bionodulo.workflow.ui_nodes import (
    is_ui_only,
    node_flag,
)
from bionodulo.workflow.validation import node_id_errors

logger = logging.getLogger(__name__)

__all__ = ["ExecutionContext", "WorkflowEnv", "WorkflowExecutor"]


# ---------------------------------------------------------------------------
# WorkflowExecutor
# ---------------------------------------------------------------------------

class WorkflowExecutor:
    """Main workflow execution engine.

    Executes a workflow graph node by node in topological order,
    handling caching, muting, bypassing, and error recovery.
    """

    def __init__(
        self,
        cache_dir: str | Path | None = None,
        workspace_dir: str | Path = "./workspace",
        registry: Any | None = None,
        settings: Any | None = None,
        hpc_backend: Any | None = None,
        run_store: Any | None = None,
    ) -> None:
        self.workspace_dir = Path(workspace_dir)
        self.cache = CacheStore(cache_dir or self.workspace_dir / "cache")
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.registry = registry
        self.settings = settings
        self.hpc_backend = hpc_backend
        self.run_store = run_store

    def _record_run_event(self, *args: Any, **kwargs: Any) -> Any:
        return artifacts_mod.record_run_event(self.run_store, *args, **kwargs)

    _tag_subgraph_path = staticmethod(artifacts_mod.tag_subgraph_path)

    def _api_secrets_for_options(self, *args: Any, **kwargs: Any) -> Any:
        return context_mod.api_secrets_for_options(self.settings, *args, **kwargs)

    _detected_vcpus = staticmethod(scheduler_mod.detected_vcpus)

    def _max_parallel_nodes(self, *args: Any, **kwargs: Any) -> Any:
        return scheduler_mod.max_parallel_nodes(self.settings, *args, **kwargs)

    def _cache_hash_mode(self, *args: Any, **kwargs: Any) -> Any:
        return node_policy_mod.cache_hash_mode(self.settings, *args, **kwargs)

    _drive_node_scheduler = staticmethod(scheduler_mod.drive_node_scheduler)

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
        parameters = self._resolve_workflow_parameters(workflow.get("parameters", []), options.get("parameters", {}))
        raw = workflow.get("nodes", [])
        nodes = ({str(key): {**value, "id": str(key)} for key, value in raw.items() if isinstance(value, dict)}
                 if isinstance(raw, dict) else {str(node["id"]): node for node in raw if isinstance(node, dict) and "id" in node})
        targets = self._coerce_node_id_set(options.get("target_nodes"))
        if targets and targets <= set(nodes):
            selected = self._upstream_closure(targets, nodes, workflow.get("edges", []))
            nodes = {key: value for key, value in nodes.items() if key in selected}
        # The checker follows a bypassed node's connections by the same rule as
        # the run, for which it needs the declared ports of the node's class.
        checked_nodes = [
            {
                **node,
                "widgets": {},
                "params": self._with_defaults(node, {}, self._node_class_for(node), parameters),
                **({"_node_class": self._node_class_for(node)} if node_flag(node, "bypassed") else {}),
            }
            for node in nodes.values()
        ]
        return check_workflow_semantics({
            **workflow, "nodes": checked_nodes,
            "edges": [edge for edge in workflow.get("edges", []) if edge_source(edge) in nodes and edge_target(edge) in nodes],
        })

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
    ) -> dict[str, Any]:
        """Execute a workflow.

        Args:
            run_id: Unique run identifier.
            workflow: Workflow dict with ``nodes`` and ``edges``.
            force: Ignore cache for all nodes.
            force_nodes: Set of node IDs to force re-execution.
            options: Execution options (stop_on_error, etc.).
            cancel_event: Asyncio event for cancellation signaling.
            emit: Callback for WebSocket events.
            input_overrides: Per-node input values applied after edge
                resolution (override wins); used to feed a subgraph's mapped
                parent inputs to its inner nodes.
            _run_dir: Internal — artifact root for this (possibly nested)
                execution; defaults to ``workspace/runs/<run_id>``.
            _subgraph_path: Internal — dot-joined chain of subgraph node IDs
                this execution is nested under ("" at the top level).

        Returns:
            Execution result dict with ``status``, ``outputs``, ``previews``,
            ``metadata``, and ``node_results``.
        """
        options = options or {}
        force_nodes = force_nodes or set()
        cancel_event = cancel_event or asyncio.Event()
        input_overrides = input_overrides or {}
        run_root = Path(_run_dir) if _run_dir is not None else self.workspace_dir / "runs" / run_id

        try:
            semantic_result = self.check_semantics(workflow, options)
        except ValueError as exc:
            if emit is not None:
                emit("error", {"run_id": run_id, "message": str(exc)})
            return {"status": "failed", "run_id": run_id, "error": str(exc)}
        if not semantic_result.ok:
            if emit is not None:
                emit("error", {"run_id": run_id, "message": "; ".join(v.explanation() for v in semantic_result.violations)})
            return {
                "status": "failed", "run_id": run_id,
                "error": "; ".join(violation.explanation() for violation in semantic_result.violations),
                "semantics": semantic_result.to_dict(), "node_results": {},
            }

        if emit is None:
            def _noop_emit(event: str, data: dict[str, Any]) -> None:
                pass
            emit = _noop_emit

        try:
            workflow_parameters = self._resolve_workflow_parameters(
                workflow.get("parameters", []),
                options.get("parameters", {}),
            )
        except ValueError as exc:
            msg = str(exc)
            emit("error", {"run_id": run_id, "message": msg})
            return {"status": "failed", "run_id": run_id, "error": msg}

        try:
            workflow_env = self._workflow_env(workflow)
        except ValueError as exc:
            msg = f"Invalid environment declaration: {exc}"
            emit("error", {"run_id": run_id, "message": msg})
            return {"status": "failed", "run_id": run_id, "error": msg}

        raw_nodes_data = workflow.get("nodes", [])
        if isinstance(raw_nodes_data, dict):
            raw_nodes = []
            for node_id, node in raw_nodes_data.items():
                if isinstance(node, dict):
                    node_data = dict(node)
                elif hasattr(node, "model_dump"):
                    node_data = node.model_dump()
                else:
                    node_data = dict(getattr(node, "__dict__", {}))
                node_data.setdefault("id", str(node_id))
                raw_nodes.append(node_data)
        else:
            raw_nodes = list(raw_nodes_data or [])
        nodes: dict[str, dict[str, Any]] = {
            str(n["id"]): n
            for n in raw_nodes
            if isinstance(n, dict) and n.get("id") is not None and not is_ui_only(n.get("type"))
        }
        edges: list[dict[str, Any]] = workflow.get("edges", [])
        target_nodes = self._coerce_node_id_set(options.get("target_nodes"))

        if target_nodes:
            raw_node_ids = {
                str(n["id"])
                for n in raw_nodes
                if isinstance(n, dict) and n.get("id") is not None
            }
            unknown_targets = sorted(target_nodes - raw_node_ids)
            if unknown_targets:
                msg = f"Unknown target node(s): {', '.join(unknown_targets)}"
                emit("error", {"run_id": run_id, "message": msg})
                return {"status": "failed", "error": msg}

            executable_targets = target_nodes & set(nodes)
            if executable_targets:
                required_nodes = self._upstream_closure(executable_targets, nodes, edges)
                nodes = {nid: node for nid, node in nodes.items() if nid in required_nodes}
                edges = [
                    edge
                    for edge in edges
                    if edge_source(edge) in nodes and edge_target(edge) in nodes
                ]
            else:
                nodes = {}
                edges = []

        all_nodes = nodes
        loop_bodies = self._loop_bodies(all_nodes, edges)
        try_catch_regions = self._try_catch_regions(all_nodes, edges)
        loop_body_node_ids = {body_node for body in loop_bodies.values() for body_node in body}
        try_catch_body_node_ids = {
            body_node
            for branches in try_catch_regions.values()
            for body in branches.values()
            for body_node in body
        }
        internal_node_ids = loop_body_node_ids | try_catch_body_node_ids
        nodes = {
            node_id: node
            for node_id, node in all_nodes.items()
            if node_id not in internal_node_ids
        }
        outer_edges = [
            edge
            for edge in edges
            if edge_source(edge) in nodes and edge_target(edge) in nodes
        ]

        # Build adjacency lists
        upstream_of: dict[str, list[str]] = {nid: [] for nid in nodes}
        downstream_of: dict[str, list[str]] = {nid: [] for nid in nodes}
        edge_map: dict[str, list[dict[str, Any]]] = {nid: [] for nid in nodes}

        for edge in outer_edges:
            src = edge_source(edge)
            tgt = edge_target(edge)

            if src in nodes and tgt in nodes:
                upstream_of[tgt].append(src)
                downstream_of[src].append(tgt)
                edge_map[tgt].append(edge)

        # A control node's branch machinery resolves body-node inputs from the
        # LIVE outer outputs (e.g. a reference genome node feeding a combiner
        # inside the try region — an outer→internal edge the outer graph
        # above dropped). Nothing ordered the control node after those
        # providers: the race was invisible while never-awaiting "async" node
        # bodies completed inline at dispatch, but thread-offloaded bodies
        # (misdeclared-async and sync nodes alike) make completion genuinely
        # asynchronous, so the region could read an output that hasn't landed
        # yet. Order each control node after every outer provider of its
        # internal body nodes. (Loop bodies that PULL their providers into
        # the body are unaffected — pulled providers are internal, so their
        # source is no longer in `nodes` and the edge is skipped here.)
        self._order_control_nodes_after_body_providers(
            nodes, edges, loop_bodies, try_catch_regions, upstream_of, downstream_of
        )

        # Topological sort
        try:
            execution_order = self._topological_sort(nodes, upstream_of, downstream_of)
        except ValueError as exc:
            emit("error", {"run_id": run_id, "message": f"Cycle detected: {exc}"})
            return {"status": "failed", "error": str(exc)}

        resume_checkpoint = options.get("resume_checkpoint")
        resume_node_id = ""
        resume_outputs: dict[str, Any] = {}
        if resume_checkpoint:
            try:
                if not isinstance(resume_checkpoint, dict):
                    raise ValueError("resume_checkpoint must be an object")
                resume_node_id = str(resume_checkpoint.get("node_id", "") or "")
                resume_outputs = self._resume_checkpoint_outputs(resume_checkpoint)
                resume_graph = self._restrict_graph_for_resume(
                    resume_node_id=resume_node_id,
                    nodes=nodes,
                    outer_edges=outer_edges,
                )
            except ValueError as exc:
                msg = str(exc)
                emit("error", {"run_id": run_id, "message": msg})
                return {"status": "failed", "error": msg}
            nodes = resume_graph["nodes"]
            outer_edges = resume_graph["outer_edges"]
            edge_map = resume_graph["edge_map"]
            upstream_of = resume_graph["upstream_of"]
            downstream_of = resume_graph["downstream_of"]
            execution_order = resume_graph["execution_order"]

        empty_outputs = EmptyOutputs(edges, all_nodes)
        announce = emit

        def _emit_and_note(event: str, data: dict[str, Any]) -> None:
            empty_outputs.observe(event, data)
            announce(event, data)
            # A bypass looks like a completed step on the canvas, so the log
            # says which data went through it and which outputs stayed empty.
            note = empty_outputs.bypass_note(data) if event == "node_bypass" else None
            if note is not None:
                announce(
                    "log",
                    {"run_id": run_id, "node_id": note["node_id"], "level": "info", "message": note["message"]},
                )

        emit = _emit_and_note

        emit("start", {"run_id": run_id, "total_nodes": len(execution_order)})

        # State tracking
        node_results: dict[str, dict[str, Any]] = {}
        node_cache_keys: dict[str, str | None] = {}
        node_outputs: dict[str, dict[str, str]] = {}
        node_inactive_outputs: dict[str, set[str]] = {}
        node_withheld_outputs: dict[str, list[str]] = {}
        failed_nodes: set[str] = set()
        skipped_nodes: set[str] = set()
        previews: list[dict[str, Any]] = []
        stop_on_error = options.get("stop_on_error", True)
        run_metadata: dict[str, Any] = {
            "run_id": run_id,
            "forced": force,
            "target_nodes": sorted(target_nodes),
            "workflow_parameters": workflow_parameters,
            "nodes": {},
            "semantics": semantic_result.to_dict(),
            # Flags a nested subgraph execution must inherit (its inner
            # execute() call reads these through ctx.run_metadata).
            "execution_options": {
                "force": bool(force),
                "stop_on_error": bool(stop_on_error),
                "embed_provenance": bool(options.get("embed_provenance", True)),
            },
        }
        if _subgraph_path:
            run_metadata["subgraph_path"] = _subgraph_path
        if input_overrides:
            run_metadata["input_overrides"] = input_overrides
        if resume_checkpoint:
            run_metadata["resume_checkpoint"] = resume_checkpoint

        cancelled_holder: dict[str, str | None] = {}

        def record_node(
            node_id: str,
            result: dict[str, Any],
            *,
            cache_key: str | None,
            started_at: float | None = None,
            **details: Any,
        ) -> None:
            """Store a node's outcome in the run result and in run_metadata.json together.

            The metadata entry also keeps the node's times and a bounded summary
            of its scalar outputs, so both survive pruning of the run history.
            The result of a node that ran and left outputs without a value (a
            branch not taken, a subgraph's empty port) lists them under
            ``inactive_outputs``: a subgraph around this run reads them there.
            Those of a subgraph that go back to a muted or bypassed node inside
            it are also listed under ``withheld_outputs``, because only they
            are worth a warning.
            """
            inactive = node_inactive_outputs.get(node_id)
            if inactive:
                result["inactive_outputs"] = sorted(inactive)
            if node_id in node_withheld_outputs:
                result["withheld_outputs"] = node_withheld_outputs[node_id]
            node_results[node_id] = result
            entry: dict[str, Any] = {
                "type": nodes.get(node_id, {}).get("type", "unknown"),
                "status": result["status"],
                "cache_key": cache_key,
                **details,
            }
            if started_at is not None:
                entry["started_at"] = started_at
                entry["finished_at"] = time.time()
            summary = self._output_summary(result.get("outputs"))
            if summary:
                entry["output_summary"] = summary
            run_metadata["nodes"][node_id] = entry

        def note_empty_outputs() -> None:
            """Put in the run's log and metadata what muted and bypassed nodes kept from running.

            The metadata also keeps what each bypassed node passed on, for the
            stored run log.
            """
            bypassed = empty_outputs.bypassed()
            if bypassed:
                run_metadata["bypassed"] = bypassed
            warnings = empty_outputs.warnings()
            if warnings:
                run_metadata["warnings"] = warnings
            for warning in warnings:
                emit(
                    "log",
                    {
                        "run_id": run_id,
                        "node_id": warning["node_id"],
                        "level": "warn",
                        "message": warning["message"],
                    },
                )

        async def _run_node(idx: int, node_id: str) -> str:
            """Process one node; return 'done' to keep scheduling or
            'stop' to halt (blocking failure or cancellation). The single-pass
            ``for`` loop lets the original body keep its ``continue``/``break``
            control flow unchanged."""
            should_stop = False
            for _scheduler_pass in (0,):
                if cancel_event.is_set():
                    emit("cancelled", {"run_id": run_id, "node_id": node_id})
                    cancelled_holder.setdefault("at", node_id)
                    should_stop = True
                    break

                if node_id in skipped_nodes and node_id in node_results:
                    continue

                node = nodes[node_id]
                node_type = node.get("type", "unknown")

                if resume_checkpoint and node_id == resume_node_id:
                    emit(
                        "node_resume",
                        {
                            "run_id": run_id,
                            "node_id": node_id,
                            "checkpoint": resume_checkpoint,
                            "outputs": resume_outputs,
                        },
                    )
                    record_node(
                        node_id,
                        {
                            "status": "resumed",
                            "outputs": resume_outputs,
                            "checkpoint": resume_checkpoint,
                        },
                        cache_key=None,
                    )
                    node_outputs[node_id] = resume_outputs
                    node_cache_keys[node_id] = None
                    continue

                started_at = time.time()
                emit(
                    "node_start",
                    {
                        "run_id": run_id,
                        "node_id": node_id,
                        "node_type": node_type,
                        "progress": f"{idx + 1}/{len(execution_order)}",
                    },
                )
                # Durable start time: the run log reports when each step
                # actually ran, after a reload as much as live.
                self._record_run_event(
                    run_id,
                    "node_start",
                    self._tag_subgraph_path(
                        run_metadata,
                        {"node_id": node_id, "node_type": node_type},
                    ),
                )

                # ---- Muted, or a connection that carries nothing: do not run ----
                skip = self._skip_decision(
                    node_id,
                    node,
                    self._node_class_for(node),
                    edge_map,
                    skipped_nodes,
                    node_inactive_outputs,
                    all_nodes,
                    edges,
                )
                if skip is not None:
                    node_results[node_id] = self._announce_skip(emit, run_id, node_id, skip)
                    skipped_nodes.add(node_id)
                    continue

                # ---- Resolve inputs from upstream nodes ----
                try:
                    resolved_inputs = self._resolve_inputs(
                        node_id,
                        node,
                        edge_map,
                        node_outputs,
                        workflow_parameters,
                        input_overrides=input_overrides,
                    )
                except Exception as exc:
                    msg = redact_error_text(f"Input resolution failed for {node_id}: {exc}")
                    # Emit `node_error` (not the generic `error`) so the frontend
                    # WS handler can flip the node's status to 'error' and the
                    # canvas border switches from green to red. The earlier
                    # `error` event was a queue-level signal and never updated
                    # per-node status.
                    emit("node_error", {"run_id": run_id, "node_id": node_id, "error": msg})
                    # Stored like any other failure so the run log and run
                    # history can still say why after the live stream is gone.
                    record_node(
                        node_id,
                        {"status": "failed", "error": msg},
                        cache_key=None,
                        started_at=started_at,
                        error=msg,
                    )
                    failed_nodes.add(node_id)
                    if stop_on_error:
                        should_stop = True
                        break
                    continue

                # ---- Bypassed node: pass its main input on ----
                if node_flag(node, "bypassed"):
                    node_results[node_id] = self._bypass_node(
                        emit,
                        run_id,
                        node_id,
                        node,
                        edge_map,
                        node_outputs,
                        resolved_inputs,
                        input_overrides,
                        edges,
                        node_inactive_outputs,
                    )
                    node_outputs[node_id] = node_results[node_id]["outputs"]
                    continue

                # ---- Fill parameter defaults ----
                _node_class = self._node_class_for(node)
                resolved_params = self._with_defaults(node, resolved_inputs, _node_class, workflow_parameters)
                # Universal optimization: scale thread params to available cores
                resolved_params = self._auto_scale_threads(resolved_params)
                is_subgraph = self._is_subgraph_node(node)
                executes_loop_body = self._executes_loop_body(_node_class)
                executes_try_catch_branches = self._executes_try_catch_branches(_node_class)

                # ---- Build upstream cache key map ----
                upstream_keys: dict[str, str | None] = {}
                for edge in edge_map.get(node_id, []):
                    src = edge_source(edge)
                    src_port = edge_source_port(edge)
                    tgt_port = edge_target_port(edge)
                    upstream_keys[f"{src}:{src_port}->{tgt_port}"] = node_cache_keys.get(src)

                # ---- Compute cache key ----
                # Subgraph nodes have no registry class and always re-run their
                # embedded workflow (unless excluded by a resume restriction);
                # inner nodes keep their own normal caching.
                cache_key = None
                forced_node = (
                    force
                    or node_id in force_nodes
                    or is_subgraph
                    or executes_loop_body
                    or executes_try_catch_branches
                    or self._executor_cache_policy(_node_class) == "always_run"
                )
                if not forced_node:
                    # Key on content fingerprints instead of absolute paths so a
                    # rerun in a fresh run directory still hits entries from an
                    # earlier run whose inputs are byte-identical. Hashing reads
                    # the input files, so it runs off the event loop.
                    cache_key = await asyncio.to_thread(
                        self._node_cache_key,
                        node_type=node_type,
                        node_class=_node_class,
                        params=resolved_params,
                        inputs=resolved_inputs,
                        upstream_keys=upstream_keys,
                    )
                node_cache_keys[node_id] = cache_key

                # ---- Prepare node working directory and environment prefix ----
                try:
                    node_dir = self._step_folder(run_root, node_id)
                except ValueError as exc:
                    msg = redact_error_text(str(exc))
                    emit("node_error", {"run_id": run_id, "node_id": node_id, "error": msg})
                    record_node(
                        node_id,
                        {"status": "failed", "error": msg},
                        cache_key=None,
                        started_at=started_at,
                        error=msg,
                    )
                    failed_nodes.add(node_id)
                    if stop_on_error:
                        should_stop = True
                        break
                    continue
                node_dir.mkdir(parents=True, exist_ok=True)

                env_prefix = self._env_prefix_for_node(node, workflow_env)

                # ---- Cache hit check ----
                # Path-independent keys (content fingerprints) let a rerun hit
                # entries written by an earlier run, whose outputs point at THAT
                # run's directory. The lookup treats an entry whose files were
                # cleaned up as a miss, so the node re-executes under this run.
                marker = self.cache.lookup(cache_key) if cache_key is not None else None
                if cache_key is not None and marker is not None:
                    cached_outputs = marker.get("outputs", {})
                    ctx = ExecutionContext(
                        run_id=run_id,
                        node_id=node_id,
                        node_type=node_type,
                        node_dir=node_dir,
                        workspace_dir=self.workspace_dir,
                        params=resolved_params,
                        api_secrets=self._api_secrets_for_options(options),
                        emit=emit,
                        cancel_event=cancel_event,
                        env_prefix=env_prefix,
                        run_metadata=run_metadata,
                        executor=self,
                        registry=self.registry,
                        hpc_backend=self.hpc_backend,
                        workflow_env=workflow_env,
                    )
                    cached_outputs = await self._apply_inline_output_validations(
                        ctx=ctx,
                        node=node,
                        outputs=cached_outputs,
                    )
                    inactive_outputs = self._inactive_output_ports(
                        marker or {},
                        cached_outputs,
                        _node_class,
                    )
                    if inactive_outputs:
                        node_inactive_outputs[node_id] = inactive_outputs
                    self._apply_skip_downstream(
                        run_id,
                        node_id,
                        marker or {},
                        _node_class,
                        nodes,
                        node_results,
                        skipped_nodes,
                        emit,
                    )
                    emit(
                        "node_cache_hit",
                        {
                            "run_id": run_id,
                            "node_id": node_id,
                            "cache_key": cache_key,
                            "outputs": cached_outputs,
                        },
                    )
                    record_node(
                        node_id,
                        {
                            "status": "cached",
                            "cache_key": cache_key,
                            "outputs": cached_outputs,
                        },
                        cache_key=cache_key,
                        started_at=started_at,
                    )
                    # Replay pointer: cached nodes materialise no files under
                    # this run, so tree-scanning consumers (campaign results,
                    # audits) see empty iteration dirs for fully-replayed
                    # branches. A small pointer file restores the linkage: it
                    # records where the real outputs live without copying them.
                    try:
                        node_dir.mkdir(parents=True, exist_ok=True)
                        (node_dir / "replay.json").write_text(
                            json.dumps(
                                {
                                    "cache_key": cache_key,
                                    "outputs": cached_outputs,
                                },
                                sort_keys=True,
                            ),
                            encoding="utf-8",
                        )
                    except OSError:
                        logger.debug(
                            "replay pointer not written for %s", node_id, exc_info=True
                        )
                    # Durable progress record: a healthy run must leave evidence
                    # in run_events, not just workspace files — live-only events
                    # made a 15h field run indistinguishable from a hang.
                    self._record_run_event(
                        run_id,
                        "node_cache_hit",
                        self._tag_subgraph_path(
                            run_metadata,
                            {"node_id": node_id, "node_type": node_type},
                        ),
                    )
                    node_outputs[node_id] = cached_outputs
                    # Some HTML reports are directory bundles whose relative
                    # assets cannot be served by the single-file preview route.
                    if self._automatic_previews_enabled(_node_class):
                        for port, path in cached_outputs.items():
                            paths = path if isinstance(path, (list, tuple)) else [path]
                            for p_str in paths:
                                if not isinstance(p_str, (str, Path)):
                                    continue
                                p = Path(p_str)
                                if p.exists() and p.suffix.lower() in PREVIEWABLE_EXTENSIONS:
                                    previews.append(
                                        {
                                            "path": str(p),
                                            "label": f"{node_id}/{port}",
                                            "node_id": node_id,
                                        }
                                    )
                    continue

                # ---- Build execution context ----
                ctx = ExecutionContext(
                    run_id=run_id,
                    node_id=node_id,
                    node_type=node_type,
                    node_dir=node_dir,
                    workspace_dir=self.workspace_dir,
                    params=resolved_params,
                    api_secrets=self._api_secrets_for_options(options),
                    emit=emit,
                    cancel_event=cancel_event,
                    env_prefix=env_prefix,
                    run_metadata=run_metadata,
                    executor=self,
                    registry=self.registry,
                    hpc_backend=self.hpc_backend,
                    workflow_env=workflow_env,
                )

                # ---- Execute the node ----
                try:
                    if executes_loop_body:
                        result = await self._execute_loop_node(
                            ctx=ctx,
                            node=node,
                            inputs=resolved_inputs,
                            all_nodes=all_nodes,
                            edges=edges,
                            body_node_ids=loop_bodies.get(node_id, set()),
                            node_outputs=node_outputs,
                            outer_skipped=skipped_nodes,
                            outer_inactive=node_inactive_outputs,
                            options=options,
                            emit=emit,
                        )
                    elif executes_try_catch_branches:
                        result = await self._execute_try_catch_node(
                            ctx=ctx,
                            node=node,
                            inputs=resolved_inputs,
                            all_nodes=all_nodes,
                            edges=edges,
                            branch_node_ids=try_catch_regions.get(node_id, {"try": set(), "catch": set()}),
                            node_outputs=node_outputs,
                            outer_skipped=skipped_nodes,
                            outer_inactive=node_inactive_outputs,
                            options=options,
                            emit=emit,
                        )
                    else:
                        result = await self._execute_node_with_retry(
                            ctx=ctx,
                            node=node,
                            inputs=resolved_inputs,
                            upstream_nodes=self._upstream_node_ids(node_id, upstream_of),
                            emit=emit,
                        )
                    outputs = await self._apply_inline_output_validations(
                        ctx=ctx,
                        node=node,
                        outputs=result.get("outputs", {}),
                    )
                    result["outputs"] = outputs
                    inactive_outputs = self._inactive_output_ports(
                        result,
                        outputs,
                        _node_class,
                    )
                    if inactive_outputs:
                        node_inactive_outputs[node_id] = inactive_outputs
                        # A port left empty by a branch not taken skips its
                        # consumers like any other, without a warning.
                        withheld = list(result.get("withheld_outputs") or ()) if is_subgraph else []
                        if withheld:
                            node_withheld_outputs[node_id] = withheld
                            empty_outputs.add(
                                node_id,
                                "subgraph",
                                withheld,
                                "; ".join(result["subgraph"]["empty_outputs"][port] for port in withheld),
                            )
                    skip_downstream = self._apply_skip_downstream(
                        run_id,
                        node_id,
                        result,
                        _node_class,
                        nodes,
                        node_results,
                        skipped_nodes,
                        emit,
                    )
                    record_node(
                        node_id,
                        {
                            "status": "completed",
                            "outputs": outputs,
                            "cache_key": cache_key,
                            "attempts": result.get("attempts", 1),
                        },
                        cache_key=cache_key,
                        started_at=started_at,
                    )
                    # Durable progress record (see node_cache_hit note above).
                    self._record_run_event(
                        run_id,
                        "node_finished",
                        self._tag_subgraph_path(
                            run_metadata,
                            {
                                "node_id": node_id,
                                "node_type": node_type,
                                "attempts": result.get("attempts", 1),
                            },
                        ),
                    )
                    node_outputs[node_id] = outputs

                    # Cache the result
                    if cache_key is not None:
                        self.cache.write_marker(
                            cache_key=cache_key,
                            outputs=outputs,
                            params=resolved_params,
                            inputs=resolved_inputs,
                            upstream_keys=upstream_keys,
                            inactive_outputs=sorted(inactive_outputs) if inactive_outputs else None,
                            skip_downstream=sorted(skip_downstream) if skip_downstream else None,
                        )

                    # Collect previews
                    node_previews = self._collect_previews(ctx, result, _node_class)
                    previews.extend(node_previews)

                    emit(
                        "node_complete",
                        {
                            "run_id": run_id,
                            "node_id": node_id,
                            "outputs": outputs,
                        },
                    )

                except NodeCancelledError:
                    # A subprocess was killed, or a loop or try/catch body
                    # stopped, because the run was cancelled. Mark the cancel
                    # event (idempotent), record the node as cancelled rather
                    # than failed, and stop the scheduler.
                    cancel_event.set()
                    cancelled_holder.setdefault("at", node_id)
                    record_node(
                        node_id,
                        {"status": "cancelled"},
                        cache_key=cache_key,
                        started_at=started_at,
                    )
                    should_stop = True
                    break

                except Exception as exc:
                    # The reason often quotes the command line that failed. It
                    # leaves the engine in the node_error event, the durable
                    # run event, the node's result, run_metadata.json and the
                    # error outputs of a continue-on-fail node, all masked.
                    tb = redact_error_text(traceback.format_exc())
                    msg = redact_error_text(f"Execution failed for {node_id}: {exc}")
                    attempts = getattr(exc, "attempts", 1)
                    emit(
                        "node_error",
                        {
                            "run_id": run_id,
                            "node_id": node_id,
                            "error": msg,
                            "traceback": tb,
                        },
                    )
                    self._record_run_event(
                        run_id,
                        "node_error",
                        self._tag_subgraph_path(
                            run_metadata,
                            {
                                "node_id": node_id,
                                "error": msg,
                                "error_code": self._error_code(exc),
                                "attempts": attempts,
                            },
                        ),
                    )
                    error_outputs = self._error_outputs(
                        node=node,
                        error=exc,
                        message=msg,
                        traceback_text=tb,
                        attempts=attempts,
                    )
                    failure: dict[str, Any] = {
                        "status": "failed",
                        "error": msg,
                        "traceback": tb,
                        "attempts": attempts,
                    }
                    continue_on_fail = self._continue_on_fail(node)
                    if continue_on_fail:
                        failure["continue_on_fail"] = True
                        failure["outputs"] = error_outputs
                    record_node(
                        node_id,
                        failure,
                        cache_key=cache_key,
                        started_at=started_at,
                        error=msg,
                        attempts=attempts,
                    )
                    failed_nodes.add(node_id)
                    if continue_on_fail:
                        node_outputs[node_id] = error_outputs
                        continue
                    if stop_on_error:
                        should_stop = True
                        break

            return "stop" if should_stop else "done"

        await self._drive_node_scheduler(
            execution_order=execution_order,
            upstream_of=upstream_of,
            downstream_of=downstream_of,
            run_node=_run_node,
            cancel_event=cancel_event,
            max_parallel=self._max_parallel_nodes(),
        )

        # No node may be left statusless after a terminal run state: planned
        # nodes the scheduler never dispatched (or dispatched but cancelled
        # before their body started) get an explicit terminal status distinct
        # from the in-flight "cancelled" of nodes that actually ran.
        for unstarted_id in execution_order:
            if unstarted_id in node_results or unstarted_id in run_metadata["nodes"]:
                continue
            node_type = nodes.get(unstarted_id, {}).get("type", "unknown")
            record_node(unstarted_id, {"status": "skipped_cancelled"}, cache_key=None)
            emit(
                "node_skip",
                {
                    "run_id": run_id,
                    "node_id": unstarted_id,
                    "reason": "skipped_cancelled",
                },
            )
            self._record_run_event(
                run_id,
                "node_skipped_cancelled",
                self._tag_subgraph_path(
                    run_metadata,
                    {"node_id": unstarted_id, "node_type": node_type},
                ),
            )

        if cancel_event.is_set():
            # Persist what ran so logs/report endpoints and crash recovery can
            # see the partial run instead of an empty directory.
            run_metadata["status"] = "cancelled"
            run_metadata["failed_nodes"] = list(failed_nodes)
            run_metadata["skipped_nodes"] = list(skipped_nodes)
            run_metadata["cancelled_at"] = cancelled_holder.get("at")
            cancel_artifacts = self._collect_artifacts(run_id, nodes, node_results)
            run_metadata["artifacts"] = cancel_artifacts
            note_empty_outputs()
            try:
                self._write_metadata(run_id, run_metadata, meta_dir=run_root)
            except Exception:
                logger.exception("Failed to write metadata for cancelled run %s", run_id)
            emit("complete", {"run_id": run_id, "status": "cancelled"})
            return {
                "status": "cancelled",
                "run_id": run_id,
                "outputs": node_outputs,
                "previews": previews,
                "artifacts": cancel_artifacts,
                "metadata": run_metadata,
                "node_results": node_results,
                "cancelled_at": cancelled_holder.get("at"),
            }

        # ---- Finalize ----
        blocking_failed_nodes = {
            node_id
            for node_id in failed_nodes
            if not self._continue_on_fail(nodes.get(node_id, {}))
        }
        final_status = "completed" if not blocking_failed_nodes else "failed"

        run_metadata["status"] = final_status
        run_metadata["failed_nodes"] = list(failed_nodes)
        run_metadata["skipped_nodes"] = list(skipped_nodes)

        # Collect all artifacts
        artifacts = self._collect_artifacts(run_id, nodes, node_results)
        run_metadata["artifacts"] = artifacts
        note_empty_outputs()

        # Write run metadata
        self._write_metadata(run_id, run_metadata, meta_dir=run_root)

        def _write_provenance() -> None:
            # Embedding rewrites image outputs and the crate hashes every
            # output file, so both run off the event loop. The crate is still
            # written before "complete" is emitted: clients fetch it right after.
            if options.get("embed_provenance", True):
                try:
                    from bionodulo.provenance.workflow_embed import embed_workflow_in_outputs
                    embed_workflow_in_outputs(workflow, artifacts)
                except Exception:
                    logger.exception("Failed to embed workflow provenance for run %s", run_id)

            # Record the actual execution result, including failed or cached
            # nodes, after artifact publication. This is an inspectable draft
            # extension; it does not claim formal Workflow Run profile
            # conformance.
            try:
                from bionodulo.provenance.rocrate_export import write_run_crate
                write_run_crate(
                    run_root / "ro-crate", workflow,
                    run_summary={"status": final_status, "metadata": run_metadata, "node_results": node_results, "artifacts": artifacts},
                    semantic_result=semantic_result,
                )
            except Exception as exc:
                run_metadata["provenance_error"] = str(exc)
                self._write_metadata(run_id, run_metadata, meta_dir=run_root)
                logger.exception("Failed to write run crate for %s", run_id)

        await asyncio.to_thread(_write_provenance)

        emit("complete", {"run_id": run_id, "status": final_status})

        return {
            "status": final_status,
            "run_id": run_id,
            "outputs": node_outputs,
            "previews": previews,
            "artifacts": artifacts,
            "metadata": run_metadata,
            "node_results": node_results,
        }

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
    ) -> dict[str, Any]:
        """Return a no-execute preview of node commands, outputs, cache, and environments.

        It plans what the run would do: a node the run would not execute
        (muted, bypassed, or fed by a connection that carries nothing) is
        listed with that status, without a command, and adds nothing to the
        requirements. Both take that decision from :meth:`_skip_decision` and
        :meth:`_bypass_outputs`. What a flow-control node routes at run time is
        not known here, so branches it would leave inactive are still planned.

        The plan of a subgraph's inner workflow is told which connections
        cross the subgraph's border, because the inner graph has no edge for
        them: *_fed_slots* holds, per inner node, the inputs the subgraph's
        input ports feed, and *_read_slots* the outputs its output ports read.
        A bypassed inner node passes a fed input on and leaves a read output
        empty exactly as it does for an edge.
        """
        options = options or {}
        force_nodes = force_nodes or set()
        fed_slots = _fed_slots or {}
        read_slots = _read_slots or {}
        try:
            semantics = self.check_semantics(workflow, options)
        except ValueError as exc:
            return {"status": "failed", "run_id": run_id, "error": str(exc)}
        if not semantics.ok:
            return {"status": "failed", "run_id": run_id, "error": "; ".join(v.explanation() for v in semantics.violations), "semantics": semantics.to_dict()}
        graph = self._prepare_execution_plan_graph(workflow, options)
        if graph.get("status") == "failed":
            return {"status": "failed", "run_id": run_id, "error": graph["error"]}
        try:
            workflow_env = self._workflow_env(workflow)
        except ValueError as exc:
            return {"status": "failed", "run_id": run_id, "error": f"Invalid environment declaration: {exc}"}

        execution_order: list[str] = graph["execution_order"]
        nodes: dict[str, dict[str, Any]] = graph["nodes"]
        edge_map: dict[str, list[dict[str, Any]]] = graph["edge_map"]
        workflow_parameters: dict[str, Any] = graph["workflow_parameters"]

        resume_checkpoint = options.get("resume_checkpoint")
        resume_node_id = ""
        resume_outputs: dict[str, Any] = {}
        if resume_checkpoint:
            try:
                if not isinstance(resume_checkpoint, dict):
                    raise ValueError("resume_checkpoint must be an object")
                resume_node_id = str(resume_checkpoint.get("node_id", "") or "")
                resume_outputs = self._resume_checkpoint_outputs(resume_checkpoint)
                resume_graph = self._restrict_graph_for_resume(
                    resume_node_id=resume_node_id,
                    nodes=nodes,
                    outer_edges=graph["outer_edges"],
                )
            except ValueError as exc:
                return {"status": "failed", "run_id": run_id, "error": str(exc)}
            execution_order = resume_graph["execution_order"]
            nodes = resume_graph["nodes"]
            edge_map = resume_graph["edge_map"]

        node_outputs: dict[str, dict[str, Any]] = {}
        node_cache_keys: dict[str, str | None] = {}
        skipped_nodes: set[str] = set()
        node_inactive_outputs: dict[str, set[str]] = {}
        plan_nodes: list[dict[str, Any]] = []
        gpu_nodes: list[str] = []
        executables: set[str] = set()

        def not_run(node_id: str, node_type: str, node_class: Any, record: dict[str, Any]) -> dict[str, Any]:
            return {
                "node_id": node_id,
                "node_type": node_type,
                "display_name": getattr(node_class, "DISPLAY_NAME", "") if node_class else "",
                "category": getattr(node_class, "CATEGORY", "") if node_class else "",
                "inputs": {},
                "params": {},
                "command": None,
                "shell": False,
                "env_prefix": [],
                "requires_gpu": False,
                "required_executables": [],
                "required_conda_packages": [],
                "planned_outputs": {},
                "cache": {"key": None, "hit": False, "forced": False},
                **record,
            }

        for node_id in execution_order:
            node = nodes[node_id]
            node_type = str(node.get("type", "unknown"))
            node_class = self._node_class_for(node)
            is_subgraph = self._is_subgraph_node(node)
            resumed = bool(resume_checkpoint) and node_id == resume_node_id
            if not resumed:
                skip = self._skip_decision(
                    node_id,
                    node,
                    node_class,
                    edge_map,
                    skipped_nodes,
                    node_inactive_outputs,
                    graph["all_nodes"],
                    graph["edges"],
                )
                if skip is not None:
                    skipped_nodes.add(node_id)
                    node_cache_keys[node_id] = None
                    skip.pop("body", None)
                    plan_nodes.append(not_run(node_id, node_type, node_class, skip))
                    continue
                if node_flag(node, "bypassed"):
                    # What a subgraph port will feed is not known before the
                    # run: the input counts as connected, without a value.
                    port_fed: dict[str, dict[str, Any]] = {node_id: dict.fromkeys(fed_slots.get(node_id, ()))}
                    bypass_outputs, bypass_inactive, bypass_passed, _why = self._bypass_outputs(
                        node_id,
                        node,
                        edge_map,
                        node_outputs,
                        self._resolve_inputs(node_id, node, edge_map, node_outputs, workflow_parameters, port_fed),
                        port_fed,
                        graph["edges"],
                        planned=True,
                    )
                    bypass_inactive.update(read_slots.get(node_id, set()).difference(bypass_outputs))
                    # A value is only planned when the node upstream plans its outputs.
                    bypass_outputs = {port: value for port, value in bypass_outputs.items() if value is not None}
                    node_outputs[node_id] = bypass_outputs
                    node_cache_keys[node_id] = None
                    if bypass_inactive:
                        node_inactive_outputs[node_id] = bypass_inactive
                    plan_nodes.append(
                        not_run(
                            node_id,
                            node_type,
                            node_class,
                            {
                                "planned_outputs": self._public_plan_values(redact_tree(bypass_outputs)),
                                "status": "bypassed",
                                "passed": bypass_passed,
                                "inactive_outputs": sorted(bypass_inactive),
                            },
                        )
                    )
                    continue
            node_executables = list(getattr(node_class, "REQUIRED_EXECUTABLES", []) or []) if node_class else []
            node_requires_gpu = bool(getattr(node_class, "REQUIRES_GPU", False)) if node_class else False
            if node_requires_gpu and explicit_dorado_cpu_mode(node, workflow.get("edges", []), nested=_nested):
                node_requires_gpu = False
            executables.update(str(item) for item in node_executables)
            if node_requires_gpu:
                gpu_nodes.append(node_id)
            if resumed:
                node_outputs[node_id] = resume_outputs
                node_cache_keys[node_id] = None
                plan_nodes.append(
                    {
                        "node_id": node_id,
                        "node_type": node_type,
                        "display_name": getattr(node_class, "DISPLAY_NAME", "") if node_class else "",
                        "category": getattr(node_class, "CATEGORY", "") if node_class else "",
                        "inputs": {},
                        "params": {},
                        "command": None,
                        "shell": False,
                        "env_prefix": self._env_prefix_for_node(node, workflow_env),
                        "requires_gpu": node_requires_gpu,
                        "required_executables": node_executables,
                        "required_conda_packages": list(getattr(node_class, "REQUIRED_CONDA_PACKAGES", []) or []),
                        "planned_outputs": resume_outputs,
                        "cache": {
                            "key": None,
                            "hit": False,
                            "forced": True,
                        },
                        "status": "resumed",
                    }
                )
                continue
            resolved_inputs = self._resolve_inputs(
                node_id,
                node,
                edge_map,
                node_outputs,
                workflow_parameters,
            )
            resolved_params = self._with_defaults(node, resolved_inputs, node_class, workflow_parameters)
            resolved_params = self._auto_scale_threads(resolved_params)
            upstream_keys: dict[str, str | None] = {}
            for edge in edge_map.get(node_id, []):
                src = edge_source(edge)
                src_port = edge_source_port(edge)
                tgt_port = edge_target_port(edge)
                upstream_keys[f"{src}:{src_port}->{tgt_port}"] = node_cache_keys.get(src)

            forced_node = (
                force
                or node_id in force_nodes
                or is_subgraph
                or self._executes_loop_body(node_class)
                or self._executes_try_catch_branches(node_class)
                or self._executor_cache_policy(node_class) == "always_run"
            )
            cache_key = None
            cache_hit = False
            if not forced_node:
                cache_key = await asyncio.to_thread(
                    self._node_cache_key,
                    node_type=node_type,
                    node_class=node_class,
                    params=resolved_params,
                    inputs=resolved_inputs,
                    upstream_keys=upstream_keys,
                )
                cache_hit = cache_key is not None and self.cache.is_hit(cache_key)
            node_cache_keys[node_id] = cache_key

            node_dir = self.workspace_dir / "runs" / run_id / node_id
            planned_paths = self._dry_run_planned_outputs(node_class, resolved_params, node_dir)
            planned_outputs = self._planned_output_map(node_class, planned_paths)
            command = self._dry_run_command(node_class, resolved_params, node_dir)
            node_outputs[node_id] = planned_outputs

            plan_entry = {
                "node_id": node_id,
                "node_type": node_type,
                "display_name": getattr(node_class, "DISPLAY_NAME", "") if node_class else "",
                "category": getattr(node_class, "CATEGORY", "") if node_class else "",
                "inputs": self._public_plan_values(redact_tree(resolved_inputs)),
                "params": self._public_plan_values(redact_tree(resolved_params)),
                "command": self._redact_command(command, resolved_params),
                "shell": bool(getattr(node_class, "SHELL", False)) if node_class else False,
                "env_prefix": self._env_prefix_for_node(node, workflow_env),
                "requires_gpu": node_requires_gpu,
                "required_executables": node_executables,
                "required_conda_packages": list(getattr(node_class, "REQUIRED_CONDA_PACKAGES", []) or []),
                "planned_outputs": planned_outputs,
                "cache": {
                    "key": cache_key,
                    "hit": cache_hit,
                    "forced": forced_node,
                },
            }
            plan_nodes.append(plan_entry)

            if is_subgraph:
                # The ports the run would hand a value: one with a connection
                # (an edge that carried nothing has skipped the node above),
                # one this node's own subgraph port feeds, or one with a value
                # set on the node.
                fed_ports = {edge_target_port(edge) for edge in edge_map.get(node_id, [])}
                fed_ports.update(fed_slots.get(node_id, ()))
                fed_ports.update(name for name, value in resolved_inputs.items() if value is not None)
                inner_preview = await self._dry_run_subgraph(
                    node=node,
                    run_id=run_id,
                    force=force,
                    force_nodes=force_nodes,
                    options=options,
                    workflow_parameters=workflow_parameters,
                    fed_ports=fed_ports,
                )
                plan_entry["inner_node_count"] = inner_preview["node_count"]
                if inner_preview["error"]:
                    plan_entry["inner_error"] = inner_preview["error"]
                if inner_preview["inactive_outputs"]:
                    node_inactive_outputs[node_id] = inner_preview["inactive_outputs"]
                    plan_entry["inactive_outputs"] = sorted(inner_preview["inactive_outputs"])
                plan_nodes.extend(inner_preview["nodes"])
                executables.update(inner_preview["executables"])
                gpu_nodes.extend(inner_preview["gpu_nodes"])

        return {
            "status": "dry_run",
            "run_id": run_id,
            "workflow_name": workflow.get("name", ""),
            "target_nodes": sorted(graph["target_nodes"]),
            "workflow_parameters": workflow_parameters,
            "execution_order": execution_order,
            "nodes": plan_nodes,
            "requirements": {
                "gpu": bool(gpu_nodes),
                "gpu_nodes": sorted(gpu_nodes),
                "executables": sorted(executables),
            },
            "will_execute": False,
            **({"resume_checkpoint": resume_checkpoint} if resume_checkpoint else {}),
        }

    def _dry_run_subgraph(self, *args: Any, **kwargs: Any) -> Any:
        return subgraph_mod.dry_run_subgraph(self, *args, **kwargs)

    _replan_output_paths = staticmethod(subgraph_mod.replan_output_paths)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    _node_cache_version = staticmethod(node_policy_mod.cache_version)

    _executor_cache_policy = staticmethod(node_policy_mod.cache_policy)

    def _node_cache_key(self, *args: Any, **kwargs: Any) -> Any:
        return node_policy_mod.node_cache_key(self, *args, **kwargs)

    _overrides_is_changed = staticmethod(node_policy_mod.overrides_is_changed)

    _output_summary = staticmethod(artifacts_mod.output_summary)

    def _skip_decision(self, *args: Any, **kwargs: Any) -> Any:
        return mute_bypass_mod.skip_decision(self.registry, *args, **kwargs)

    def _unfed_body_result(self, *args: Any, **kwargs: Any) -> Any:
        return mute_bypass_mod.unfed_body_result(self.registry, *args, **kwargs)

    def _judge_body(self, *args: Any, **kwargs: Any) -> Any:
        return mute_bypass_mod.judge_body(self.registry, *args, **kwargs)

    def _body_result_source(self, *args: Any, **kwargs: Any) -> Any:
        return mute_bypass_mod.body_result_source(self.registry, *args, **kwargs)

    def _emptied_by_mute_or_bypass(self, *args: Any, **kwargs: Any) -> Any:
        return mute_bypass_mod.emptied_by_mute_or_bypass(self.registry, *args, **kwargs)

    _announce_skip = staticmethod(mute_bypass_mod.announce_skip)

    _inactive_upstream = staticmethod(mute_bypass_mod.inactive_upstream)

    _inactive_output_ports = staticmethod(mute_bypass_mod.inactive_output_ports)

    _apply_skip_downstream = staticmethod(mute_bypass_mod.apply_skip_downstream)

    _skip_downstream_node_ids = staticmethod(mute_bypass_mod.skip_downstream_node_ids)

    _routes_flow = staticmethod(node_policy_mod.routes_flow)

    _allows_inactive_inputs = staticmethod(node_policy_mod.allows_inactive_inputs)

    _upstream_node_ids = staticmethod(node_policy_mod.upstream_node_ids)

    _continue_on_fail = staticmethod(node_policy_mod.continues_on_fail)

    _error_outputs = staticmethod(node_policy_mod.error_outputs_for)

    _executes_loop_body = staticmethod(executes_loop_body)

    _executes_try_catch_branches = staticmethod(executes_try_catch_branches)

    def _node_class_for(self, *args: Any, **kwargs: Any) -> Any:
        return node_policy_mod.node_class_for(self.registry, *args, **kwargs)

    def _prepare_execution_plan_graph(
        self,
        workflow: dict[str, Any],
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Resolve workflow parameters and build the outer execution graph."""
        options = options or {}
        try:
            workflow_parameters = self._resolve_workflow_parameters(
                workflow.get("parameters", []),
                options.get("parameters", {}),
            )
        except ValueError as exc:
            return {"status": "failed", "error": str(exc)}

        raw_nodes_data = workflow.get("nodes", [])
        if isinstance(raw_nodes_data, dict):
            raw_nodes = []
            for node_id, node in raw_nodes_data.items():
                if isinstance(node, dict):
                    node_data = dict(node)
                elif hasattr(node, "model_dump"):
                    node_data = node.model_dump()
                else:
                    node_data = dict(getattr(node, "__dict__", {}))
                node_data.setdefault("id", str(node_id))
                raw_nodes.append(node_data)
        else:
            raw_nodes = list(raw_nodes_data or [])

        nodes: dict[str, dict[str, Any]] = {
            str(n["id"]): n
            for n in raw_nodes
            if isinstance(n, dict) and n.get("id") is not None and not is_ui_only(n.get("type"))
        }
        edges: list[dict[str, Any]] = list(workflow.get("edges", []) or [])
        target_nodes = self._coerce_node_id_set(options.get("target_nodes"))

        if target_nodes:
            raw_node_ids = {
                str(n["id"])
                for n in raw_nodes
                if isinstance(n, dict) and n.get("id") is not None
            }
            unknown_targets = sorted(target_nodes - raw_node_ids)
            if unknown_targets:
                return {
                    "status": "failed",
                    "error": f"Unknown target node(s): {', '.join(unknown_targets)}",
                }

            executable_targets = target_nodes & set(nodes)
            if executable_targets:
                required_nodes = self._upstream_closure(executable_targets, nodes, edges)
                nodes = {nid: node for nid, node in nodes.items() if nid in required_nodes}
                edges = [
                    edge
                    for edge in edges
                    if edge_source(edge) in nodes and edge_target(edge) in nodes
                ]
            else:
                nodes = {}
                edges = []

        all_nodes = nodes
        loop_bodies = self._loop_bodies(all_nodes, edges)
        try_catch_regions = self._try_catch_regions(all_nodes, edges)
        loop_body_node_ids = {body_node for body in loop_bodies.values() for body_node in body}
        try_catch_body_node_ids = {
            body_node
            for branches in try_catch_regions.values()
            for body in branches.values()
            for body_node in body
        }
        internal_node_ids = loop_body_node_ids | try_catch_body_node_ids
        nodes = {
            node_id: node
            for node_id, node in all_nodes.items()
            if node_id not in internal_node_ids
        }
        outer_edges = [
            edge
            for edge in edges
            if edge_source(edge) in nodes and edge_target(edge) in nodes
        ]

        upstream_of: dict[str, list[str]] = {nid: [] for nid in nodes}
        downstream_of: dict[str, list[str]] = {nid: [] for nid in nodes}
        edge_map: dict[str, list[dict[str, Any]]] = {nid: [] for nid in nodes}

        for edge in outer_edges:
            src = edge_source(edge)
            tgt = edge_target(edge)
            if src in nodes and tgt in nodes:
                upstream_of[tgt].append(src)
                downstream_of[src].append(tgt)
                edge_map[tgt].append(edge)

        # Same order as the run: whether a control node runs depends on the
        # outer providers of its body, so they are planned before it.
        self._order_control_nodes_after_body_providers(
            nodes, edges, loop_bodies, try_catch_regions, upstream_of, downstream_of
        )

        try:
            execution_order = self._topological_sort(nodes, upstream_of, downstream_of)
        except ValueError as exc:
            return {"status": "failed", "error": str(exc)}

        return {
            "status": "ok",
            "workflow_parameters": workflow_parameters,
            "target_nodes": target_nodes,
            "all_nodes": all_nodes,
            "nodes": nodes,
            "edges": edges,
            "outer_edges": outer_edges,
            "edge_map": edge_map,
            "upstream_of": upstream_of,
            "downstream_of": downstream_of,
            "execution_order": execution_order,
            "loop_bodies": loop_bodies,
            "try_catch_regions": try_catch_regions,
        }

    _order_control_nodes_after_body_providers = staticmethod(plan_mod.order_control_nodes_after_body_providers)

    _dry_run_planned_outputs = staticmethod(dry_run_mod.planned_output_paths)

    _remap_planned_paths = staticmethod(dry_run_mod.remap_planned_paths)

    _planned_output_map = staticmethod(dry_run_mod.planned_output_map)

    _dry_run_command = staticmethod(dry_run_mod.dry_run_command)

    _redact_command = staticmethod(dry_run_mod.redact_command)

    _public_plan_values = staticmethod(dry_run_mod.public_plan_values)

    def _loop_bodies(self, *args: Any, **kwargs: Any) -> Any:
        return plan_mod.find_loop_bodies(self.registry, *args, **kwargs)

    def _find_loop_body(self, *args: Any, **kwargs: Any) -> Any:
        return plan_mod.find_loop_body(self.registry, *args, **kwargs)

    _coerce_node_id_set = staticmethod(node_policy_mod.coerce_node_id_set)

    _upstream_closure = staticmethod(plan_mod.upstream_closure)

    _downstream_closure = staticmethod(plan_mod.downstream_closure)

    _restrict_graph_for_resume = staticmethod(plan_mod.restrict_graph_for_resume)

    _load_checkpoint_payload = staticmethod(plan_mod.load_checkpoint_payload)

    _resume_checkpoint_outputs = staticmethod(plan_mod.resume_checkpoint_outputs)

    def _try_catch_regions(self, *args: Any, **kwargs: Any) -> Any:
        return plan_mod.find_try_catch_regions(self.registry, *args, **kwargs)

    _find_try_catch_branch = staticmethod(plan_mod.find_try_catch_branch)


    def _resolve_file_paths(self, *args: Any, **kwargs: Any) -> Any:
        return inputs_mod.resolve_file_paths(self.workspace_dir, *args, **kwargs)

    def _resolve_single_path(self, *args: Any, **kwargs: Any) -> Any:
        return inputs_mod.resolve_single_path(self.workspace_dir, *args, **kwargs)

    def _execute_body_node(self, *args: Any, **kwargs: Any) -> Any:
        return control_flow_mod.execute_body_node(self, *args, **kwargs)

    def _execute_loop_node(self, *args: Any, **kwargs: Any) -> Any:
        return control_flow_mod.execute_loop_node(self, *args, **kwargs)

    def _execute_while_loop_node(self, *args: Any, **kwargs: Any) -> Any:
        return control_flow_mod.execute_while_loop_node(self, *args, **kwargs)

    _is_while_loop_node = staticmethod(control_flow_mod.is_while_loop_node)

    _is_parallel_for_node = staticmethod(control_flow_mod.is_parallel_for_node)

    def _execute_parallel_for_node(self, *args: Any, **kwargs: Any) -> Any:
        return control_flow_mod.execute_parallel_for_node(self, *args, **kwargs)

    _loop_control_signal = staticmethod(control_flow_mod.loop_control_signal)

    _coerce_loop_items = staticmethod(control_flow_mod.coerce_loop_items)

    _loop_batches = staticmethod(control_flow_mod.loop_batches)

    _loop_body_edge_map = staticmethod(plan_mod.loop_body_edge_map)

    _body_nodes_in_workflow_order = staticmethod(plan_mod.body_nodes_in_workflow_order)

    _body_sinks = staticmethod(plan_mod.body_sinks)

    _last_sink_outputs = staticmethod(control_flow_mod.last_sink_outputs)

    _loop_body_order = staticmethod(plan_mod.loop_body_order)

    _loop_body_result = staticmethod(control_flow_mod.loop_body_result)

    _loop_feedback_value = staticmethod(control_flow_mod.loop_feedback_value)

    _append_loop_result = staticmethod(control_flow_mod.append_loop_result)

    def _execute_try_catch_node(self, *args: Any, **kwargs: Any) -> Any:
        return control_flow_mod.execute_try_catch_node(self, *args, **kwargs)

    def _execute_try_catch_phase(self, *args: Any, **kwargs: Any) -> Any:
        return control_flow_mod.execute_try_catch_phase(self, *args, **kwargs)

    def _execute_try_catch_branch(self, *args: Any, **kwargs: Any) -> Any:
        return control_flow_mod.execute_try_catch_branch(self, *args, **kwargs)

    _try_catch_branch_edge_map = staticmethod(plan_mod.try_catch_branch_edge_map)

    _try_catch_branch_order = staticmethod(plan_mod.try_catch_branch_order)

    _try_catch_branch_result = staticmethod(control_flow_mod.try_catch_branch_result)

    _is_subgraph_node = staticmethod(subgraph_mod.is_subgraph_node)

    _subgraph_ports = staticmethod(subgraph_mod.subgraph_ports)

    _subgraph_seed = staticmethod(subgraph_mod.subgraph_seed)

    def _execute_subgraph_node(self, *args: Any, **kwargs: Any) -> Any:
        return subgraph_mod.execute_subgraph_node(self, *args, **kwargs)

    def _execute_node(self, *args: Any, **kwargs: Any) -> Any:
        return node_runner_mod.execute_node(self, *args, **kwargs)

    _run_body_awaits = staticmethod(node_runner_mod.run_body_awaits)

    _declared_hidden_inputs = staticmethod(node_policy_mod.declared_hidden_inputs)

    _without_run_plumbing = staticmethod(inputs_mod.without_run_plumbing)

    _note_ignored_run_plumbing = staticmethod(inputs_mod.note_ignored_run_plumbing)

    _step_folder = staticmethod(artifacts_mod.step_folder)

    def _execute_node_with_retry(self, *args: Any, **kwargs: Any) -> Any:
        return node_runner_mod.execute_node_with_retry(self, *args, **kwargs)

    def _apply_memory_escalation(self, *args: Any, **kwargs: Any) -> Any:
        return node_runner_mod.apply_memory_escalation(self.run_store, *args, **kwargs)

    _bump_memory_directive = staticmethod(node_policy_mod.bump_memory_directive)

    _error_code = staticmethod(node_policy_mod.error_code)

    _retry_policy_for_node = staticmethod(node_policy_mod.retry_policy_for_node)

    _retry_matches_exception = staticmethod(node_policy_mod.retry_matches_exception)

    _retry_delay = staticmethod(node_policy_mod.retry_delay)

    _normalize_result = staticmethod(node_runner_mod.normalize_result)

    _inline_output_validation_rules = staticmethod(node_runner_mod.inline_output_validation_rules)

    _apply_inline_output_validations = staticmethod(node_runner_mod.apply_inline_output_validations)

    _topological_sort = staticmethod(plan_mod.topological_sort)

    def _resolve_inputs(self, *args: Any, **kwargs: Any) -> Any:
        return inputs_mod.resolve_inputs(self.registry, *args, **kwargs)

    def _list_input_ports(self, *args: Any, **kwargs: Any) -> Any:
        return inputs_mod.list_input_ports(self.registry, *args, **kwargs)

    _auto_scale_threads = staticmethod(node_policy_mod.auto_scale_threads)

    _with_defaults = staticmethod(inputs_mod.with_defaults)

    _resolve_workflow_parameters = staticmethod(inputs_mod.resolve_workflow_parameters)

    _bind_workflow_parameters = staticmethod(inputs_mod.bind_workflow_parameters)

    def _bypass_outputs(self, *args: Any, **kwargs: Any) -> Any:
        return mute_bypass_mod.bypass_outputs(self.registry, *args, **kwargs)

    def _bypass_node(self, *args: Any, **kwargs: Any) -> Any:
        return mute_bypass_mod.bypass_node(self.registry, *args, **kwargs)

    _collect_previews = staticmethod(artifacts_mod.collect_previews)

    _automatic_previews_enabled = staticmethod(artifacts_mod.automatic_previews_enabled)

    _maybe_head_preview = staticmethod(artifacts_mod.maybe_head_preview)

    _collect_artifacts = staticmethod(artifacts_mod.collect_artifacts)

    _path_exists = staticmethod(artifacts_mod.path_exists)

    def _write_metadata(self, *args: Any, **kwargs: Any) -> Any:
        return artifacts_mod.write_metadata(self.workspace_dir, *args, **kwargs)

    def _workflow_env(self, *args: Any, **kwargs: Any) -> Any:
        return env_prefix_mod.resolve_workflow_env(self, *args, **kwargs)

    def _env_prefix_for_node(self, *args: Any, **kwargs: Any) -> Any:
        return env_prefix_mod.env_prefix_for_node(self.registry, *args, **kwargs)
