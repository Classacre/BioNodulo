"""The state of one run while its nodes execute, and what is written when it ends."""

from __future__ import annotations

import asyncio
import functools
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from bionodulo.core.paths import own_run_file
from bionodulo.execution.engine.artifacts import (
    collect_artifacts,
    folder_name,
    output_summary,
    record_run_event,
    started_by_record,
    tag_subgraph_path,
    write_metadata,
)
from bionodulo.execution.engine.attempts import FinishedSteps
from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.inputs import NO_VALUE, edge_value
from bionodulo.execution.engine.made_from import FilesRead, FilledIn, HandedOn, key_behind, saves_checkpoint, together
from bionodulo.execution.engine.mute_bypass import EmptyOutputs
from bionodulo.execution.engine.node_policy import continues_on_fail, node_class_for
from bionodulo.execution.engine.plan import ExecutionPlan, leaves_its_body
from bionodulo.execution.engine.resume_check import CALLED, MADE_FROM, what_was_read
from bionodulo.execution.events import (
    LOG,
    NODE_BYPASS,
    NODE_EVENTS,
    NODE_SKIP,
    NODE_SKIPPED_CANCELLED,
    RUN_COMPLETE,
    RUN_START,
    SCOPE_OUTER,
    SCOPE_SUBGRAPH,
)
from bionodulo.execution.known_credentials import TypedCredentials, application_credentials
from bionodulo.nodes.stored_answers import asked_in_this_run
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target, edge_target_port

if TYPE_CHECKING:
    from bionodulo.execution.executor import WorkflowExecutor

logger = logging.getLogger(__name__)

Emit = Callable[[str, dict[str, Any]], None]


@dataclass
class RunState:
    """Everything the stages of a run share.

    *emit* is the run's event callback with the bookkeeping of muted and
    bypassed nodes in front of it (see :func:`start_run`). *node_outputs*
    holds what each node handed on, *node_inactive_outputs* the ports a node
    left without a value and *node_withheld_outputs* those of them that go
    back to a mute or bypass inside a subgraph or a body.

    One pass through the body of a loop or try/catch node is a state of its
    own, made from the state around it (see
    :class:`~bionodulo.execution.engine.control_flow.BodyRunner`), so the
    nodes of a body go through the same stages as the nodes of the outer
    graph. *scope*, *scoped_prefix* and *event_tags* say where the nodes of
    this state run and are put on their events; *hidden_inputs* holds what a
    loop hands the body nodes that declare it; *node_records* is where the
    nodes' outcomes are kept, ``run_metadata["nodes"]`` for the run itself.
    *finished_steps* is set inside a subgraph, which may be tried again;
    *stored_before* is what a record begun in this state starts from.
    *folder_numbers* names the steps that do not work in the folder with their
    own id, because a stored result leads to the files there. *folder_names*
    gives a step's folder another name than the step's id, which an exported
    pipeline does for ids its own language cannot hold. *typed* hides
    what a person typed as a credential in its errors and in the files the run writes about itself.

    *force* says that a person asked for new results. A body node runs in
    every pass without it, and the steps of a subgraph in the body do not.
    *node_cache_keys* holds the key each node hands on to the nodes that read
    it, *input_keys* those that come in through the ports of the subgraph
    around this state, and *hidden_keys* what a loop's *hidden_inputs* were
    made from (see :mod:`~bionodulo.execution.engine.made_from`).
    *settled_keys* is shared by the passes of a loop, and *stores_results*
    says of a pass whether the body holds, at any depth, a step that stores
    results. *filled_in* is what the Sub-Workflow step around this run wrote
    into its workflow. *files_read* has, for
    each step of the run's own graph, the files it read; *files_read_here* is
    the entry the nodes of an inner level add to. *asked* is what this run and
    those inside it have asked a server for although an older answer was there
    (:mod:`~bionodulo.nodes.stored_answers`). *cleared* names the last
    emptying of the store before the run began. A run that goes on from a
    checkpoint has the name in that checkpoint, because its values are older.
    """

    executor: WorkflowExecutor
    run_id: str
    workflow: dict[str, Any]
    plan: ExecutionPlan
    options: dict[str, Any]
    emit: Emit
    cancel_event: asyncio.Event
    run_root: Path
    force: bool
    force_nodes: set[str]
    input_overrides: dict[str, dict[str, Any]]
    stop_on_error: bool
    run_metadata: dict[str, Any]
    empty_outputs: EmptyOutputs
    typed: TypedCredentials
    node_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    node_cache_keys: dict[str, HandedOn] = field(default_factory=dict)
    input_keys: dict[str, dict[str, str | None]] = field(default_factory=dict)
    node_outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    node_inactive_outputs: dict[str, set[str]] = field(default_factory=dict)
    node_withheld_outputs: dict[str, list[str]] = field(default_factory=dict)
    failed_nodes: set[str] = field(default_factory=set)
    skipped_nodes: set[str] = field(default_factory=set)
    previews: list[dict[str, Any]] = field(default_factory=list)
    cancelled_at: str | None = None
    scope: str = SCOPE_OUTER
    scoped_prefix: str = ""
    event_tags: dict[str, Any] = field(default_factory=dict)
    hidden_inputs: dict[str, Any] = field(default_factory=dict)
    node_records: dict[str, Any] = field(default_factory=dict)
    finished_steps: FinishedSteps | None = None
    stored_before: frozenset[Path] = frozenset()
    folder_numbers: dict[str, int] = field(default_factory=dict)
    folder_names: dict[str, str] = field(default_factory=dict)
    hidden_keys: dict[str, str] = field(default_factory=dict)
    settled_keys: dict[str, str] | None = None
    stores_results: bool = True
    filled_in: FilledIn = FilledIn()
    files_read: dict[str, FilesRead] | None = None
    files_read_here: FilesRead | None = None
    asked: set[str] = field(default_factory=set)
    cleared: str | None = None

    @property
    def in_body(self) -> bool:
        """Whether this is a pass through the body of a loop or try/catch node."""
        return self.scope not in (SCOPE_OUTER, SCOPE_SUBGRAPH)

    def folder_of(self, node_id: str) -> Path:
        """The folder *node_id* works in."""
        return self.run_root / folder_name(self.folder_names.get(node_id, node_id), self.folder_numbers.get(node_id, 1))

    def key_behind(self, edge: dict[str, Any]) -> str | None:
        """The key of what *edge* carries."""
        return key_behind(self.node_cache_keys, edge_source(edge), edge_source_port(edge))

    def keys_into(self, node_id: str, port: str, *, gathers: bool = True) -> list[str | None]:
        """The key of each value that comes into *port* of *node_id* through a link or a port of the subgraph around it.

        Both come in where the input *gathers*; otherwise the port of the
        subgraph wins, as it does for the value.
        """
        handed_in = [self.input_keys.get(node_id, {}).get(port)] if port in self.input_overrides.get(node_id, {}) else []
        if handed_in and not gathers:
            return handed_in
        return handed_in + [
            self.key_behind(edge)
            for edge in self.plan.edge_map.get(node_id, ())
            if edge_target_port(edge) == port and edge_value(edge, self.node_outputs) is not NO_VALUE
        ]

    def key_into(self, node_id: str, port: str, *, gathers: bool = True) -> str | None:
        """One key for everything that comes into *port* of *node_id*, None when nothing there has one.

        A value that is typed there has none, unless a Sub-Workflow step wrote it.
        """
        found = self.keys_into(node_id, port, gathers=gathers)
        return together(found) if found else self.filled_in.key_for(node_id)

    def files_read_by(self, node_id: str) -> FilesRead | None:
        """Where the files *node_id* reads are noted, or None when nobody will ask for them."""
        if self.files_read is None:
            return self.files_read_here
        return self.files_read.setdefault(node_id, FilesRead(self.executor.workspace_dir, self.files_read_here))

    def scope_tags(self, node_id: str) -> dict[str, Any]:
        """Where *node_id* runs, as each of its events says it."""
        return scope_tags(node_id, self.scope, self.scoped_prefix, self.event_tags)

    def record_event(self, event_type: str, payload: dict[str, Any]) -> None:
        """Write a node event to the durable run-event log, with where the node runs."""
        tagged = {**payload, **self.scope_tags(str(payload["node_id"]))}
        record_run_event(self.executor.run_store, self.run_id, event_type, tag_subgraph_path(self.run_metadata, tagged))

    def note_cancelled_at(self, node_id: str) -> None:
        """Keep the first node that saw the cancellation."""
        if self.cancelled_at is None:
            self.cancelled_at = node_id

    def record_node(
        self,
        node_id: str,
        result: dict[str, Any],
        *,
        cache_key: str | None,
        started_at: float | None = None,
        stored: bool = True,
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
        are worth a warning. An error text in *result* or *details* is
        stored as it is given: the caller masks it. *stored* is off for a
        result that goes into the cache only later (see
        :meth:`~bionodulo.execution.engine.attempts.FinishedSteps.store_later`).
        """
        inactive = self.node_inactive_outputs.get(node_id)
        if inactive:
            result["inactive_outputs"] = sorted(inactive)
        if node_id in self.node_withheld_outputs:
            result["withheld_outputs"] = self.node_withheld_outputs[node_id]
        self.node_results[node_id] = result
        if self.finished_steps is not None and result["status"] == "completed":
            self.finished_steps.add(self.folder_of(node_id), stored=stored and cache_key is not None)
        entry: dict[str, Any] = {
            "type": self.plan.nodes.get(node_id, {}).get("type", "unknown"),
            "status": result["status"],
            "cache_key": cache_key,
            **details,
        }
        if node_id in self.folder_numbers:
            entry["folder"] = self.folder_of(node_id).name
        if started_at is not None:
            entry["started_at"] = started_at
            entry["finished_at"] = time.time()
        summary = output_summary(result.get("outputs"))
        if summary:
            entry["output_summary"] = summary
        self.node_records[node_id] = entry

    def note_empty_outputs(self) -> None:
        """Put in the run's log and metadata what muted and bypassed nodes kept from running.

        The metadata also keeps what each bypassed node passed on, for the
        stored run log.
        """
        bypassed = self.empty_outputs.bypassed()
        if bypassed:
            self.run_metadata["bypassed"] = bypassed
        warnings = self.empty_outputs.warnings()
        if warnings:
            self.run_metadata["warnings"] = warnings
        for warning in warnings:
            self.emit(
                LOG,
                {
                    "run_id": self.run_id,
                    "node_id": warning["node_id"],
                    "level": "warn",
                    "message": warning["message"],
                },
            )


def scope_tags(node_id: str, scope: str, scoped_prefix: str, event_tags: dict[str, Any]) -> dict[str, Any]:
    """What an event about *node_id* says of where the node runs."""
    tags = {"scope": scope, **event_tags}
    if scoped_prefix:
        tags["scoped_id"] = f"{scoped_prefix}{node_id}"
    return tags


def with_scope(
    event: str, data: dict[str, Any], scope: str, scoped_prefix: str, event_tags: dict[str, Any]
) -> dict[str, Any]:
    """*data* of a node event with where its node runs, unless a level further in has said so already."""
    if event not in NODE_EVENTS or "scope" in data or "node_id" not in data:
        return data
    return {**data, **scope_tags(str(data["node_id"]), scope, scoped_prefix, event_tags)}


def start_run(
    executor: WorkflowExecutor,
    run_id: str,
    workflow: dict[str, Any],
    plan: ExecutionPlan,
    *,
    semantics: dict[str, Any],
    force: bool,
    force_nodes: set[str],
    options: dict[str, Any],
    cancel_event: asyncio.Event,
    emit: Emit,
    input_overrides: dict[str, dict[str, Any]],
    run_root: Path,
    subgraph_path: str,
    scoped_prefix: str = "",
    finished_steps: FinishedSteps | None = None,
    stored_before: frozenset[Path] = frozenset(),
    started_by: ExecutionContext | None = None,
    start_notes: Sequence[dict[str, str]] = (),
    input_keys: dict[str, dict[str, str | None]] | None = None,
    files_read_here: FilesRead | None = None,
    filled_in: FilledIn = FilledIn(),
    typed_around: TypedCredentials | None = None,
) -> RunState:
    """Build the state of a planned run and announce its start.

    *scoped_prefix* and *finished_steps* are set for the inner run of a
    subgraph: the place of the subgraph's own step, which the events of the
    inner nodes are named behind, and where the steps that finish are noted.
    So are *input_keys*, the keys of *input_overrides*, and *files_read_here*,
    which the run of a Sub-Workflow step gets as well, with *filled_in*.
    *start_notes* are lines
    for the run's log: from which checkpoint it goes on, or why from none.

    *started_by* is the step that began this run, when one did. Its record
    says so from the start: the cloud worker saves the files of such a run
    while it is at work. What its events say to the run around it is up to
    the step's own callback (``emit_from_own_run``).
    """
    empty_outputs = EmptyOutputs(plan.edges, plan.all_nodes)
    for source, ports in plan.inner_outputs.items():
        outside = {
            edge_target(edge)
            for edge in plan.edges
            if edge_source(edge) == source and leaves_its_body(edge, plan.owner_of)
        }
        empty_outputs.add(source, "inner", ports, plan.owner_of[source], readers=outside)
    scope = SCOPE_SUBGRAPH if subgraph_path else SCOPE_OUTER

    def emit_and_note(event: str, data: dict[str, Any]) -> None:
        data = with_scope(event, data, scope, scoped_prefix, {})
        empty_outputs.observe(event, data)
        emit(event, data)
        # A bypass looks like a completed step on the canvas, so the log
        # says which data went through it and which outputs stayed empty.
        note = empty_outputs.bypass_note(data) if event == NODE_BYPASS else None
        if note is not None:
            emit(LOG, {"run_id": run_id, "node_id": note["node_id"], "level": "info", "message": note["message"]})

    stop_on_error = options.get("stop_on_error", True)
    run_metadata: dict[str, Any] = {
        "run_id": run_id,
        "forced": force,
        "target_nodes": sorted(plan.target_nodes),
        "workflow_parameters": plan.workflow_parameters,
        "nodes": {},
        "semantics": semantics,
        # Flags a nested subgraph execution must inherit (its inner
        # execute() call reads these through ctx.run_metadata).
        "execution_options": {
            "stop_on_error": bool(stop_on_error),
            "embed_provenance": bool(options.get("embed_provenance", True)),
        },
    }
    if subgraph_path:
        run_metadata["subgraph_path"] = subgraph_path
    if started_by is not None:
        origin = started_by_record(started_by)
        run_metadata["started_by"] = origin
        try:
            write_metadata(
                executor.workspace_dir,
                run_id,
                {"run_id": run_id, "status": "running", "started_by": origin},
                meta_dir=run_root,
            )
        except OSError:  # The first step says why its folder cannot be made.
            logger.warning("Could not record which step started run %s", run_id, exc_info=True)
    if input_overrides:
        run_metadata["input_overrides"] = input_overrides
    if plan.resume is not None:
        run_metadata["resume_checkpoint"] = plan.resume.checkpoint

    before = plan.resume.record if plan.resume is not None else {"read": {}, "cleared": executor.cache.last_cleared()}
    state = RunState(
        executor=executor,
        run_id=run_id,
        workflow=workflow,
        plan=plan,
        options=options,
        emit=emit_and_note,
        cancel_event=cancel_event,
        run_root=run_root,
        force=force,
        force_nodes=force_nodes,
        input_overrides=input_overrides,
        stop_on_error=stop_on_error,
        run_metadata=run_metadata,
        empty_outputs=empty_outputs,
        typed=TypedCredentials(
            workflow, options, executor.registry, executor.workspace_dir / "runs", run_id, folder=run_root,
            handed_in=input_overrides, around=typed_around,
            kept=functools.partial(application_credentials, executor.settings),
        ),
        # What a body node hands on exists only inside its body: outside it
        # the connection carries nothing, like any other empty output.
        node_inactive_outputs={source: set(ports) for source, ports in plan.inner_outputs.items()},
        scope=scope,
        scoped_prefix=scoped_prefix,
        node_records=run_metadata["nodes"],
        finished_steps=finished_steps,
        stored_before=stored_before,
        input_keys=input_keys or {},
        files_read_here=files_read_here,
        filled_in=filled_in,
        # Only of the step this run stands in: a run that a step hands to the queue is no part of it.
        asked=asked_in_this_run() if subgraph_path or started_by is not None else set(),
        cleared=before.get("cleared"),
    )
    state.typed.tell_the_run_around(of_its_own=started_by is not None)
    # A checkpoint of this run says what it was made from. Behind one that did not say so, it cannot either.
    if before and not subgraph_path and any(
        saves_checkpoint(node_class_for(executor.registry, node)) for node in plan.nodes.values()
    ):
        state.files_read = {}
        for step, read in before["read"].items():
            state.files_read[step] = FilesRead(executor.workspace_dir)
            state.files_read[step].found.update(read)
            state.files_read[step].called.update(before.get(CALLED, {}).get(step, {}))
    state.emit(RUN_START, {"run_id": run_id, "total_nodes": len(plan.order)})
    if start_notes:
        run_metadata["start_notes"] = list(start_notes)
        for note in start_notes:
            state.emit(LOG, {"run_id": run_id, "node_id": "engine", **note})
    return state


def embed_workflow(state: RunState, artifacts: list[dict[str, Any]]) -> None:
    """Write the run's workflow into those of *artifacts* that are its own files, unless its options say not to."""
    if not state.options.get("embed_provenance", True):
        return
    try:
        from bionodulo.provenance.workflow_embed import embed_workflow_in_outputs

        embed_workflow_in_outputs(
            state.typed.workflow, artifacts, run_dir=state.run_root, registry=state.executor.registry
        )
    except Exception:
        logger.exception("Failed to embed workflow provenance for run %s", state.run_id)


def _files_nobody_read(state: RunState, artifacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Those of *artifacts* a cancelled run may still write its workflow into.

    The run after the cancel, which may be the recovery of a cloud machine
    that was taken away, must find every finished step in the cache. The cache
    reads a picture past the workflow written into it, but a picture a
    finished step has read stays as it is all the same. A subgraph, or a
    control node with its body, may hold finished steps without being finished
    itself: as a reader it counts once it has begun.
    A step a control node runs is judged by that control node, unless it has
    finished itself: a provider a loop pulled into its body may also have run
    in the outer graph, before a loop that never began.

    What a control node returns was made by its body, and a subgraph's inner
    run did its own files, so neither is taken for the maker of a file; nor
    is a step that hands on a file from outside its own folder.
    """
    plan = state.plan
    control_nodes = set(plan.owner_of.values())

    def runs_others(node_id: str) -> bool:
        return node_id in control_nodes or plan.nodes.get(node_id, {}).get("type") == "subgraph"

    def status_of(node_id: str) -> str | None:
        return state.node_results.get(node_id, {}).get("status")

    def has_read(node_id: str) -> bool:
        finished = ("completed", "cached", "bypassed")
        if status_of(node_id) in finished:
            return True
        while node_id in plan.owner_of:
            node_id = plan.owner_of[node_id]
        status = status_of(node_id)
        return status in finished or (status in ("cancelled", "failed") and runs_others(node_id))

    read = {edge_source(edge) for edge in plan.edges if has_read(edge_target(edge))}
    return [
        artifact
        for artifact in artifacts
        if artifact["node_id"] not in read
        and not runs_others(artifact["node_id"])
        and own_run_file(artifact["path"], state.folder_of(artifact["node_id"])) is not None
    ]


def _embed_after_a_cancel(state: RunState, artifacts: list[dict[str, Any]]) -> None:
    """:func:`embed_workflow` for a cancelled run. It never raises: the run still has to be announced as ended."""
    try:
        unread = _files_nobody_read(state, artifacts)
    except Exception:
        logger.exception("Could not tell which files of cancelled run %s may be written to", state.run_id)
        return
    embed_workflow(state, unread)


async def finish_run(state: RunState, semantic_result: Any) -> dict[str, Any]:
    """Give every planned node a final status, write the run's record and return its result."""
    executor, run_id, plan = state.executor, state.run_id, state.plan
    run_metadata = state.run_metadata

    async def write_record() -> None:
        shown = await asyncio.to_thread(state.typed.without_them, run_metadata)
        write_metadata(executor.workspace_dir, run_id, shown, meta_dir=state.run_root)

    # No node may be left statusless after a terminal run state: planned
    # nodes the scheduler never dispatched (or dispatched but cancelled
    # before their body started) get an explicit terminal status distinct
    # from the in-flight "cancelled" of nodes that actually ran.
    for unstarted_id in plan.order:
        if unstarted_id in state.node_results or unstarted_id in run_metadata["nodes"]:
            continue
        node_type = plan.nodes.get(unstarted_id, {}).get("type", "unknown")
        state.record_node(unstarted_id, {"status": "skipped_cancelled"}, cache_key=None)
        state.emit(NODE_SKIP, {"run_id": run_id, "node_id": unstarted_id, "reason": "skipped_cancelled"})
        state.record_event(NODE_SKIPPED_CANCELLED, {"node_id": unstarted_id, "node_type": node_type})

    def result(status: str, artifacts: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            # For the subgraph around this run, which hands them on by port.
            **({"keys": state.node_cache_keys} if state.finished_steps is not None else {}),
            "status": status,
            "run_id": run_id,
            "outputs": state.node_outputs,
            "previews": state.previews,
            "artifacts": artifacts,
            "metadata": run_metadata,
            "node_results": state.node_results,
        }

    async def note_what_was_read() -> None:
        # A retry may go on from a checkpoint of this run, and it leaves out the steps beside it too.
        if state.files_read is not None:
            run_metadata[MADE_FROM] = await asyncio.to_thread(what_was_read, state)

    if state.cancel_event.is_set():
        # Persist what ran so logs/report endpoints and crash recovery can
        # see the partial run instead of an empty directory.
        run_metadata["status"] = "cancelled"
        run_metadata["failed_nodes"] = list(state.failed_nodes)
        run_metadata["skipped_nodes"] = list(state.skipped_nodes)
        run_metadata["cancelled_at"] = state.cancelled_at
        artifacts = collect_artifacts(run_id, plan.nodes, state.node_results)
        run_metadata["artifacts"] = artifacts
        state.note_empty_outputs()
        await note_what_was_read()
        try:
            await write_record()
        except Exception:
            logger.exception("Failed to write metadata for cancelled run %s", run_id)
        await asyncio.to_thread(_embed_after_a_cancel, state, artifacts)
        state.emit(RUN_COMPLETE, {"run_id": run_id, "status": "cancelled"})
        return {**result("cancelled", artifacts), "cancelled_at": state.cancelled_at}

    blocking = {node_id for node_id in state.failed_nodes if not continues_on_fail(plan.nodes.get(node_id, {}))}
    final_status = "completed" if not blocking else "failed"
    run_metadata["status"] = final_status
    run_metadata["failed_nodes"] = list(state.failed_nodes)
    run_metadata["skipped_nodes"] = list(state.skipped_nodes)
    artifacts = collect_artifacts(run_id, plan.nodes, state.node_results)
    run_metadata["artifacts"] = artifacts
    state.note_empty_outputs()
    if final_status == "failed":
        await note_what_was_read()
    await write_record()

    def write_provenance() -> bool:
        """Whether all of it was written; what was not is noted in the record of the run."""
        # Embedding rewrites image outputs and the crate hashes every
        # output file, so both run off the event loop. The crate is still
        # written before "complete" is emitted: clients fetch it right after.
        embed_workflow(state, artifacts)

        # Record the actual execution result, including failed or cached
        # nodes, after artifact publication. This is an inspectable draft
        # extension; it does not claim formal Workflow Run profile
        # conformance.
        try:
            from bionodulo.provenance.rocrate_export import write_run_crate

            write_run_crate(
                state.run_root / "ro-crate",
                state.typed.workflow,
                registry=executor.registry,
                run_summary={
                    "status": final_status,
                    "metadata": state.typed.without_them(run_metadata),
                    "node_results": state.node_results,
                    "artifacts": artifacts,
                },
                semantic_result=semantic_result,
                runs=executor.workspace_dir / "runs",
                stopped=state.cancel_event.is_set,
                log=lambda message: state.emit(
                    LOG, {"run_id": run_id, "node_id": "engine", "level": "info", "message": message}
                ),
            )
        except Exception as exc:
            run_metadata["provenance_error"] = state.typed.hide(str(exc))
            logger.exception("Failed to write run crate for %s", run_id)
            return False
        return True

    if not await asyncio.to_thread(write_provenance):
        await write_record()
    state.emit(RUN_COMPLETE, {"run_id": run_id, "status": final_status})
    return result(final_status, artifacts)
