"""The state of one run while its nodes execute, and what is written when it ends."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from bionodulo.execution.engine.artifacts import (
    collect_artifacts,
    output_summary,
    record_run_event,
    tag_subgraph_path,
    write_metadata,
)
from bionodulo.execution.engine.mute_bypass import EmptyOutputs
from bionodulo.execution.engine.node_policy import continues_on_fail
from bionodulo.execution.engine.plan import ExecutionPlan
from bionodulo.execution.events import LOG, NODE_BYPASS, NODE_SKIP, NODE_SKIPPED_CANCELLED, RUN_COMPLETE, RUN_START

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
    back to a mute or bypass inside a subgraph.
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
    node_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    node_cache_keys: dict[str, str | None] = field(default_factory=dict)
    node_outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    node_inactive_outputs: dict[str, set[str]] = field(default_factory=dict)
    node_withheld_outputs: dict[str, list[str]] = field(default_factory=dict)
    failed_nodes: set[str] = field(default_factory=set)
    skipped_nodes: set[str] = field(default_factory=set)
    previews: list[dict[str, Any]] = field(default_factory=list)
    cancelled_at: str | None = None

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
        stored as it is given: the caller masks it.
        """
        inactive = self.node_inactive_outputs.get(node_id)
        if inactive:
            result["inactive_outputs"] = sorted(inactive)
        if node_id in self.node_withheld_outputs:
            result["withheld_outputs"] = self.node_withheld_outputs[node_id]
        self.node_results[node_id] = result
        entry: dict[str, Any] = {
            "type": self.plan.nodes.get(node_id, {}).get("type", "unknown"),
            "status": result["status"],
            "cache_key": cache_key,
            **details,
        }
        if started_at is not None:
            entry["started_at"] = started_at
            entry["finished_at"] = time.time()
        summary = output_summary(result.get("outputs"))
        if summary:
            entry["output_summary"] = summary
        self.run_metadata["nodes"][node_id] = entry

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
) -> RunState:
    """Build the state of a planned run and announce its start."""
    empty_outputs = EmptyOutputs(plan.edges, plan.all_nodes)

    def emit_and_note(event: str, data: dict[str, Any]) -> None:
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
            "force": bool(force),
            "stop_on_error": bool(stop_on_error),
            "embed_provenance": bool(options.get("embed_provenance", True)),
        },
    }
    if subgraph_path:
        run_metadata["subgraph_path"] = subgraph_path
    if input_overrides:
        run_metadata["input_overrides"] = input_overrides
    if plan.resume is not None:
        run_metadata["resume_checkpoint"] = plan.resume.checkpoint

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
    )
    state.emit(RUN_START, {"run_id": run_id, "total_nodes": len(plan.order)})
    return state


async def finish_run(state: RunState, semantic_result: Any) -> dict[str, Any]:
    """Give every planned node a final status, write the run's record and return its result."""
    executor, run_id, plan = state.executor, state.run_id, state.plan
    run_metadata = state.run_metadata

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
        record_run_event(
            executor.run_store,
            run_id,
            NODE_SKIPPED_CANCELLED,
            tag_subgraph_path(run_metadata, {"node_id": unstarted_id, "node_type": node_type}),
        )

    def result(status: str, artifacts: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "status": status,
            "run_id": run_id,
            "outputs": state.node_outputs,
            "previews": state.previews,
            "artifacts": artifacts,
            "metadata": run_metadata,
            "node_results": state.node_results,
        }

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
        try:
            write_metadata(executor.workspace_dir, run_id, run_metadata, meta_dir=state.run_root)
        except Exception:
            logger.exception("Failed to write metadata for cancelled run %s", run_id)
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
    write_metadata(executor.workspace_dir, run_id, run_metadata, meta_dir=state.run_root)

    def write_provenance() -> None:
        # Embedding rewrites image outputs and the crate hashes every
        # output file, so both run off the event loop. The crate is still
        # written before "complete" is emitted: clients fetch it right after.
        if state.options.get("embed_provenance", True):
            try:
                from bionodulo.provenance.workflow_embed import embed_workflow_in_outputs

                embed_workflow_in_outputs(state.workflow, artifacts)
            except Exception:
                logger.exception("Failed to embed workflow provenance for run %s", run_id)

        # Record the actual execution result, including failed or cached
        # nodes, after artifact publication. This is an inspectable draft
        # extension; it does not claim formal Workflow Run profile
        # conformance.
        try:
            from bionodulo.provenance.rocrate_export import write_run_crate

            write_run_crate(
                state.run_root / "ro-crate",
                state.workflow,
                run_summary={
                    "status": final_status,
                    "metadata": run_metadata,
                    "node_results": state.node_results,
                    "artifacts": artifacts,
                },
                semantic_result=semantic_result,
            )
        except Exception as exc:
            run_metadata["provenance_error"] = str(exc)
            write_metadata(executor.workspace_dir, run_id, run_metadata, meta_dir=state.run_root)
            logger.exception("Failed to write run crate for %s", run_id)

    await asyncio.to_thread(write_provenance)
    state.emit(RUN_COMPLETE, {"run_id": run_id, "status": final_status})
    return result(final_status, artifacts)
