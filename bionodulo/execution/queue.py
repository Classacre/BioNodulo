"""
RunQueue - the queue of workflow runs this server executes.

Runs wait in submission order (the order can be changed), up to
``max_concurrent`` of them execute at once, and finished runs are kept in
memory up to ``max_history``. Every transition is mirrored to the RunStore, so
runs that left memory stay readable, and queue and node events are published
through ``emit`` to the WebSocket clients.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Literal

from bionodulo.core.credentials import redact_error_text
from bionodulo.core.known_values import KnownValues
from bionodulo.execution.checkpoints import CheckpointManifest
from bionodulo.execution.engine.plan import ExecutionPlan, PlanError, build_execution_plan, executed_when_resumed
from bionodulo.execution.events import (
    NODE_BYPASS,
    NODE_CACHE_HIT,
    NODE_COMPLETE,
    NODE_ERROR,
    NODE_SKIP,
    NODE_START,
    QUEUE_CANCEL,
    QUEUE_CLEAR,
    QUEUE_ERROR,
    QUEUE_FINISH,
    QUEUE_REORDER,
    QUEUE_REQUEUED,
    QUEUE_START,
    QUEUE_STATE,
    QUEUE_SUBMIT,
    SCOPE_OUTER,
)
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.known_credentials import (
    application_credentials,
    inner_run_credentials,
    resumed_from,
    run_and_those_around,
    run_credentials,
    starts_runs,
)
from bionodulo.execution.run_store import TERMINAL_STATUSES, RunStore
from bionodulo.workflow.graph import edge_source, edge_target, reachable, topological_sort
from bionodulo.workflow.ui_nodes import is_ui_only, node_flag
from bionodulo.workflow.validation import RunRefusal, RunRefusedError, validate_for_run

logger = logging.getLogger(__name__)

# A failed tool can put a whole traceback in its error; history lists every
# run, so keep each node's reason to a size the run list can carry.
NODE_ERROR_MAX_CHARS = 4000

DEFAULT_MAX_HISTORY = 100

RunPhase = Literal["pending", "running", "terminal", "unknown"]

# Status a node has after each of its live events, while its run executes.
_LIVE_NODE_STATUS = {
    NODE_START: "running",
    NODE_COMPLETE: "completed",
    NODE_CACHE_HIT: "cached",
    NODE_ERROR: "failed",
    NODE_BYPASS: "bypassed",
}
# node_skip reasons that the run history reports as a status of their own.
_SKIP_STATUS = {"muted": "muted", "skipped_cancelled": "skipped_cancelled"}


def _node_status_entry(node_id: str, node_info: Any) -> dict[str, Any]:
    """One ``node_statuses`` item: id and status, plus type and reason when recorded."""
    info = node_info if isinstance(node_info, dict) else {}
    entry: dict[str, Any] = {"node_id": node_id, "status": info.get("status", "unknown")}
    if info.get("type"):
        entry["type"] = str(info["type"])
    if info.get("error"):
        entry["error"] = str(info["error"])[:NODE_ERROR_MAX_CHARS]
    return entry


def _workflow_id(workflow: Any) -> str | None:
    """The id the submitted workflow carries, or None for a workflow without one."""
    value = workflow.get("id") if isinstance(workflow, dict) else None
    return value if isinstance(value, str) and value else None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def node_failure_reason(node_id: str, error: Any) -> str:
    """A node's stored error without the engine's ``Execution failed for <id>:`` wrapper."""
    reason = str(error)
    prefix = f"Execution failed for {node_id}: "
    return reason[len(prefix):] if reason.startswith(prefix) else reason


def _first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


# What a step that did its own work, or was handed its result, is recorded with.
_RAN = frozenset({"completed", "cached", "resumed"})
# What a step that needs no further run is recorded with. A skipped step is not
# in it: it counts by what feeds it (see covering_checkpoint).
FINISHED_NODE_STATUSES = _RAN | {"muted", "bypassed"}


def recorded_node_statuses(result: Any) -> dict[str, str]:
    """The status a run's result keeps for each step; empty for a run that recorded none.

    ``node_results`` is read first: a muted, bypassed or skipped step is
    stored only there, not in the run's metadata.
    """
    if not isinstance(result, dict):
        return {}
    metadata = result.get("metadata")
    statuses: dict[str, str] = {}
    for nodes in (result.get("node_results"), metadata.get("nodes") if isinstance(metadata, dict) else None):
        for node_id, info in (nodes.items() if isinstance(nodes, dict) else ()):
            if isinstance(info, dict) and info.get("status"):
                statuses.setdefault(str(node_id), str(info["status"]))
    return statuses


def _plan_for_resume(registry: Any, workflow: Any, options: dict[str, Any]) -> ExecutionPlan | None:
    """The plan of a stored run, or None when it has none.

    A stored workflow may be too broken to read. That is for the check before
    the run (:func:`validate_for_run`) to say, so it is no error here.
    """
    try:
        return build_execution_plan(workflow, options, registry)
    except PlanError:
        return None
    except Exception:
        logger.warning("A stored run could not be planned", exc_info=True)
        return None


def covering_checkpoint(
    registry: Any,
    workflow: dict[str, Any],
    options: dict[str, Any],
    recorded: dict[str, str],
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """The first of *candidates* a repeat of a run can resume from without losing a step, or None.

    Only the file of a checkpoint that covers is read. It may import node
    modules too: call it off the event loop where that can be done.
    """
    for candidate in _covering_checkpoints(registry, workflow, options, recorded, candidates):
        if _plan_for_resume(registry, workflow, {**options, "resume_checkpoint": candidate}) is not None:
            return dict(candidate)
    return None


def _covering_checkpoints(
    registry: Any,
    workflow: dict[str, Any],
    options: dict[str, Any],
    recorded: dict[str, str],
    candidates: list[dict[str, Any]],
) -> Iterator[dict[str, Any]]:
    """Those of *candidates* that leave out finished steps only, in their order, with none of their files read.

    A resumed run restores the checkpoint's step and executes what depends on it
    and what those read. The steps it does not execute, the checkpoint's own
    included, must have finished, by the statuses *recorded* for the run that is
    repeated: a step can write its checkpoint and then fail its output check. A
    step without a recorded status counts as finished only when it is the
    checkpoint's own or one the checkpoint was written after. A run that was
    killed recorded nothing, so a step without a status that the stored workflow
    marks as muted or bypassed counts as recorded that way; what reads a muted
    step is not guessed at, and keeps such a run from being resumed.

    A skipped step is finished when every step it waits for is: what skipped it,
    a mute or a branch not taken, will skip it again. Behind a failure, a cancel
    or a step without a status it is not. The checkpoint's own step must have
    run itself: one that was muted, bypassed or skipped wrote no checkpoint, so
    an entry under its id is another step's.

    A checkpoint the plan refuses (inside a loop body or a subgraph, outside the
    targeted part, its file gone) is for the caller to pass over. Whether the
    steps it leaves out would still give the same is not asked here either: the
    engine does that when the run starts
    (:func:`~bionodulo.execution.engine.resume_check.plan_run`), because the
    run may wait in the queue meanwhile.
    """
    base = {key: value for key, value in options.items() if key != "resume_checkpoint"}
    full = _plan_for_resume(registry, workflow, base)
    if full is None:
        return
    marked = {
        node_id: flag
        for flag in ("bypassed", "muted")
        for node_id, node in full.nodes.items()
        if node_flag(node, flag)
    }
    recorded = {**marked, **recorded}
    finished: set[str] = set()
    for node_id in full.order:
        status = recorded.get(node_id)
        if status in FINISHED_NODE_STATUSES or (status == "skipped" and finished.issuperset(full.upstream_of[node_id])):
            finished.add(node_id)
    for candidate in candidates:
        restored = str(candidate.get("node_id", "") or "")
        if restored not in full.nodes or (restored in recorded and recorded[restored] not in _RAN):
            continue
        left_out = set(full.nodes) - executed_when_resumed(restored, full.upstream_of, full.downstream_of)
        written_after = reachable({restored}, full.upstream_of)
        if all(node_id in (finished if node_id in recorded else written_after) for node_id in left_out):
            yield candidate


class RunStatus(str, Enum):
    """Status of a workflow run."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


@dataclass
class RunRequest:
    """A request to execute a workflow."""

    run_id: str
    workflow: dict[str, Any]
    options: dict[str, Any] = field(default_factory=dict)
    force: bool = False
    force_nodes: set[str] = field(default_factory=set)
    metadata: dict[str, Any] = field(default_factory=dict)
    status: RunStatus = RunStatus.PENDING
    result: dict[str, Any] | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    # Visible node ids in execution order; depends on the workflow only.
    execution_plan: list[str] | None = None
    # Each node's status from its live events while the run executes.
    live_nodes: dict[str, dict[str, Any]] = field(default_factory=dict)


def _request_from_record(record: dict[str, Any], status: RunStatus) -> RunRequest:
    return RunRequest(
        run_id=str(record["run_id"]),
        workflow=record.get("workflow", {}) or {},
        options=record.get("options", {}) or {},
        force=bool(record.get("force", False)),
        force_nodes=set(record.get("force_nodes", []) or []),
        metadata=record.get("metadata", {}) or {},
        status=status,
        result=record.get("result"),
        created_at=record.get("created_at") or time.time(),
        started_at=record.get("started_at"),
        finished_at=record.get("finished_at"),
    )


def _stored_status(value: Any) -> RunStatus:
    try:
        return RunStatus(str(value))
    except ValueError:
        return RunStatus.INTERRUPTED


class RunQueue:
    """Async queue that executes workflow runs.

    A single scheduler task starts waiting runs in order, keeping at most
    ``max_concurrent`` executing (one by default; how many nodes of one run
    execute at once is the executor's own setting). ``max_concurrent``,
    ``max_history`` and ``retention`` may be changed while the queue runs.
    """

    def __init__(
        self,
        executor: WorkflowExecutor | None = None,
        max_concurrent: int = 1,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
        max_history: int = DEFAULT_MAX_HISTORY,
        store: RunStore | None = None,
        retention: int = 0,
    ) -> None:
        self.executor = executor or WorkflowExecutor()
        self.emit = emit or (lambda _evt, _data: None)
        self._store = store
        # Thread the durable store into the executor (same handle the queue
        # persists run records through) so per-node events reach run_events.
        if store is not None and isinstance(self.executor, WorkflowExecutor):
            if getattr(self.executor, "run_store", None) is None:
                self.executor.run_store = store

        self._wake = asyncio.Event()
        self._max_concurrent = max(1, int(max_concurrent))
        self._max_history = max(1, int(max_history))
        self._retention = max(0, int(retention))
        self._pending_items: list[RunRequest] = []
        self._running: dict[str, RunRequest] = {}
        self._history: list[RunRequest] = []
        # Every run held in memory (waiting, running or in history) by id.
        self._index: dict[str, RunRequest] = {}
        self._worker_task: asyncio.Task[None] | None = None
        self._active_tasks: set[asyncio.Task[None]] = set()
        self._shutdown_event = asyncio.Event()
        self._lock = asyncio.Lock()
        self._worker_start_lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Settings that apply while the queue runs
    # ------------------------------------------------------------------

    @property
    def max_concurrent(self) -> int:
        """How many runs may execute at the same time."""
        return self._max_concurrent

    @max_concurrent.setter
    def max_concurrent(self, value: int) -> None:
        self._max_concurrent = max(1, int(value))
        # A raised limit starts waiting runs now, not when a run ends.
        self._wake.set()

    @property
    def max_history(self) -> int:
        """How many finished runs are held in memory; the store keeps older ones too."""
        return self._max_history

    @max_history.setter
    def max_history(self, value: int) -> None:
        self._max_history = max(1, int(value))
        self._trim_history()

    @property
    def retention(self) -> int:
        """How many finished runs the store keeps; 0 keeps every run."""
        return self._retention

    @retention.setter
    def retention(self, value: int) -> None:
        self._retention = max(0, int(value))
        self._trim_history()

    def _history_cap(self) -> int:
        # Memory never shows a run that retention has deleted from disk.
        return min(self._max_history, self._retention) if self._retention else self._max_history

    def _record_history(self, req: RunRequest) -> None:
        """Append a finished run, then evict the oldest beyond the history cap."""
        self._history.append(req)
        self._index[req.run_id] = req
        self._trim_history()

    def _trim_history(self) -> None:
        overflow = len(self._history) - self._history_cap()
        if overflow <= 0:
            return
        evicted = self._history[:overflow]
        del self._history[:overflow]
        for old in evicted:
            self._unindex(old)

    def _unindex(self, req: RunRequest) -> None:
        # A run id given twice keeps pointing at the newer run.
        if self._index.get(req.run_id) is req:
            del self._index[req.run_id]

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _persist(self, req: RunRequest) -> None:
        """Mirror a run's current state to the durable store (best effort)."""
        if self._store is None:
            return
        try:
            self._store.upsert(
                {
                    "run_id": req.run_id,
                    "status": req.status.value,
                    "workflow": req.workflow,
                    "options": req.options,
                    "metadata": req.metadata,
                    "force": req.force,
                    "force_nodes": sorted(req.force_nodes),
                    "result": req.result,
                    "created_at": req.created_at,
                    "started_at": req.started_at,
                    "finished_at": req.finished_at,
                }
            )
        except Exception:
            logger.exception("Failed to persist run %s", req.run_id)

    def _forget(self, run_id: str) -> None:
        if self._store is None:
            return
        try:
            self._store.delete(run_id)
        except Exception:
            logger.exception("Failed to delete run %s from store", run_id)

    def _prune_store(self, executing: tuple[str, ...] | None = None) -> None:
        """Apply the retention setting to the store (nothing is deleted when it is 0).

        Called once a finished run is persisted as finished, so it counts. A
        run cancelled while it executes is stored as cancelled at once but is
        spared until it has ended, with its whole event log. *executing* is
        the runs that execute now, for a caller on another thread.
        """
        if self._store is None or not self._retention:
            return
        try:
            removed = self._store.prune(
                self._retention, executing=tuple(self._running) if executing is None else executing
            )
        except Exception:
            logger.exception("Failed to prune the run store")
            return
        if removed:
            logger.info("Run retention removed %d finished run(s) from the run store", removed)

    async def _prune_store_off_loop(self) -> None:
        """:meth:`_prune_store` for a running event loop.

        The first prune copies the whole database and deletes every run
        beyond the retention in one go; that work is done in a worker
        thread, so events and requests are served meanwhile.
        """
        if self._store is not None and self._retention:
            await asyncio.to_thread(self._prune_store, tuple(self._running))

    def _persist_event(self, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        """Mirror a queue-level event into the durable run-event log."""
        if self._store is None:
            return
        try:
            self._store.append_event(run_id, event_type, payload)
        except Exception:
            logger.exception("Failed to persist run event %s for run %s", event_type, run_id)

    def _stored_request(self, run_id: str) -> RunRequest | None:
        """A run that is no longer in memory, read back from the store."""
        if self._store is None:
            return None
        try:
            record = self._store.get(run_id)
        except Exception:
            logger.exception("Failed to read run %s from store", run_id)
            return None
        if record is None:
            return None
        return _request_from_record(record, _stored_status(record.get("status")))

    def _stored_status(self, run_id: str) -> str | None:
        if self._store is None:
            return None
        try:
            return self._store.status(run_id)
        except Exception:
            logger.exception("Failed to read the status of run %s from store", run_id)
            return None

    def get_run_events(self, run_id: str, limit: int = 1000) -> list[dict[str, Any]] | None:
        """Return a run's durable events, or None when no store is configured."""
        if self._store is None:
            return None
        try:
            return self._store.get_events(run_id, limit)
        except Exception:
            logger.exception("Failed to read run events for %s", run_id)
            return []

    def _refusal(self, workflow: dict[str, Any], options: dict[str, Any]) -> RunRefusal | None:
        """The check of ``POST /api/runs`` (:func:`validate_for_run`) with this queue's engine.

        The node classes and the data-contract check are the engine's; an
        engine without a registry gets the structural check only, as a run
        submitted where none is at hand does. It may import node modules.
        """
        return validate_for_run(
            workflow,
            getattr(self.executor, "registry", None),
            check_semantics=getattr(self.executor, "check_semantics", None),
            options=options,
        )

    def _recovery_refused(self, req: RunRequest, options: dict[str, Any]) -> bool:
        """Whether a stored run must not run again after a restart, because the check refuses it.

        Such a run is kept as interrupted, with the reasons under
        ``metadata["recovery_refused"]``. A workflow the check cannot even
        read is refused too: recovery goes on with the other runs.
        """
        try:
            refusal = self._refusal(req.workflow, options)
        except Exception as exc:
            logger.exception("Could not check run %s after restart", req.run_id)
            refusal = RunRefusal("refused", f"The stored workflow could not be checked: {exc}")
        if refusal is None:
            return False
        reasons = refusal.reasons()
        req.status = RunStatus.INTERRUPTED
        req.finished_at = req.finished_at or time.time()
        req.metadata = {**req.metadata, "recovery_refused": reasons}
        logger.warning("Run %s is not run again after restart: %s", req.run_id, "; ".join(reasons))
        self._persist(req)
        return True

    def _on_interrupt_policy(self) -> str:
        """Recovery mode from ``settings.execution.on_interrupt``."""
        settings = getattr(self.executor, "settings", None)
        execution = getattr(settings, "execution", None)
        policy = str(getattr(execution, "on_interrupt", "manual") or "manual").lower()
        return policy if policy in ("manual", "auto_resume") else "manual"

    def recover(self) -> dict[str, Any]:
        """Reconcile persisted runs at startup.

        Runs left non-terminal by a dead process are marked ``interrupted``;
        the ``max_history`` runs that finished last are loaded back into
        history, in the order they finished, so the UI keeps showing them (older ones stay in the store and are
        read on demand). It runs on the caller's thread, because it starts tasks on the running
        loop; of the checkpoint files it opens only those of checkpoints that cover, usually one
        per interrupted run. With ``execution.on_interrupt == "auto_resume"`` (see
        docs/decisions/0001) interrupted runs that have a checkpoint covering
        their unfinished steps (:func:`covering_checkpoint`) are resubmitted
        with ``resume_checkpoint`` set and metadata tagged
        ``resumed_after_interrupt``; runs that were still pending are re-enqueued
        instead of only becoming history. A run the check of ``POST /api/runs``
        refuses is neither: it stays in history as interrupted, with the reasons
        under ``metadata["recovery_refused"]``. Finally the retention setting, when
        set, is applied to the store. Returns a summary dict with the
        interrupted run_ids, the count restored into history, and the run_ids
        auto-resumed / re-enqueued.
        """
        if self._store is None:
            return {"interrupted": [], "restored": 0}

        auto_resume = self._on_interrupt_policy() == "auto_resume"
        try:
            # Snapshot BEFORE marking orphans so pending runs are still
            # distinguishable from runs that were actually executing.
            snapshot = self._store.load_for_recovery(self._max_history)
            orphan_ids = self._store.mark_orphans_interrupted()
            records = snapshot if auto_resume else self._store.load_for_recovery(self._max_history)
        except Exception:
            logger.exception("Run store recovery failed")
            return {"interrupted": [], "restored": 0}

        resumed_ids: list[str] = []
        requeued_ids: list[str] = []
        restored = 0
        for rec in records:
            status = _stored_status(rec.get("status", "interrupted"))
            if auto_resume and status is RunStatus.RUNNING:
                status = RunStatus.INTERRUPTED
            req = _request_from_record(rec, status)
            run_id = req.run_id

            if auto_resume and status is RunStatus.PENDING:
                # Never-started run: re-enqueue under its original id instead
                # of only restoring it as (interrupted) history.
                if not self._recovery_refused(req, req.options):
                    if self._enqueue_recovered(req, event_type=QUEUE_REQUEUED):
                        requeued_ids.append(run_id)
                    continue
                self._record_history(req)
                restored += 1
                continue

            self._record_history(req)
            restored += 1

            # Only runs orphaned by THIS restart auto-resume; older
            # ``interrupted`` rows stay manual so restarts cannot loop.
            if not auto_resume or run_id not in orphan_ids:
                continue
            candidates = CheckpointManifest(self.executor.workspace_dir).for_run(run_id)
            if not candidates:
                continue
            checkpoint = covering_checkpoint(
                getattr(self.executor, "registry", None),
                req.workflow,
                req.options,
                recorded_node_statuses(req.result),
                candidates,
            )
            options = dict(req.options)
            if checkpoint is not None:
                options |= self._go_on_from(
                    checkpoint, req.workflow, options, recorded_node_statuses(req.result), candidates
                )
            # Asked without a covering checkpoint too: the reasons a stored
            # workflow is refused are kept with the run either way.
            if self._recovery_refused(req, options) or checkpoint is None:
                continue
            resume_id = f"{run_id}_resume_{uuid.uuid4().hex[:6]}"
            metadata = dict(req.metadata)
            metadata["resumed_after_interrupt"] = True
            metadata["interrupted_run_id"] = run_id
            metadata.setdefault("name", f"{run_id} resume")
            resume_req = RunRequest(
                run_id=resume_id,
                workflow=req.workflow,
                options=options,
                force=req.force,
                force_nodes=set(req.force_nodes),
                metadata=metadata,
            )
            if self._enqueue_recovered(resume_req, event_type=QUEUE_SUBMIT, auto_resume=True):
                resumed_ids.append(resume_id)

        self._prune_store()
        if orphan_ids:
            logger.warning(
                "Marked %d orphaned run(s) as interrupted after restart: %s",
                len(orphan_ids),
                ", ".join(orphan_ids),
            )
        return {
            "interrupted": orphan_ids,
            "restored": restored,
            "resumed": resumed_ids,
            "requeued": requeued_ids,
        }

    def _enqueue_recovered(self, req: RunRequest, event_type: str, auto_resume: bool = False) -> bool:
        """Persist + enqueue a recovered request from a sync recovery context.

        Returns True when the request reached the pending queue. The worker is
        started on the running loop when one exists; otherwise it starts on the
        next submit.
        """
        req.status = RunStatus.PENDING
        req.execution_plan = self._workflow_execution_plan(req.workflow)
        self._pending_items.append(req)
        self._index[req.run_id] = req
        self._wake.set()
        self._persist(req)
        self._persist_event(
            req.run_id,
            event_type,
            {"status": "pending", **({"auto_resume": True} if auto_resume else {})},
        )
        self._ensure_worker_when_idle()
        return True

    def _ensure_worker_when_idle(self) -> None:
        """Start the worker task if an event loop is already running."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self._ensure_worker())

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def submit(
        self,
        workflow: dict[str, Any],
        run_id: str | None = None,
        options: dict[str, Any] | None = None,
        force: bool = False,
        force_nodes: set[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Submit a workflow to the execution queue.

        Returns:
            The assigned ``run_id``.
        """
        rid = run_id or f"run_{uuid.uuid4().hex[:12]}"
        request = RunRequest(
            run_id=rid,
            workflow=workflow,
            options=options or {},
            force=force,
            force_nodes=force_nodes or set(),
            metadata=metadata or {},
            execution_plan=self._workflow_execution_plan(workflow),
        )
        async with self._lock:
            self._pending_items.append(request)
            self._index[rid] = request
        self._persist(request)
        self._persist_event(rid, QUEUE_SUBMIT, {"status": "pending"})
        self.emit(QUEUE_SUBMIT, {"run_id": rid, "status": "pending", "timestamp": _now_iso()})
        self._emit_queue()
        self._wake.set()

        await self._ensure_worker()

        return rid

    async def cancel(self, run_id: str | None = None) -> bool:
        """Cancel a running or pending run.

        If *run_id* is *None*, cancels the first currently running run.
        Pending runs are removed from the visible queue and moved to history.

        Returns:
            *True* if a run was cancelled.
        """
        to_persist: RunRequest | None = None
        async with self._lock:
            target: RunRequest | None = None
            if run_id and run_id in self._running:
                target = self._running[run_id]
            elif not run_id and self._running:
                _rid, target = next(iter(self._running.items()))
            if target is not None:
                target.cancel_event.set()
                target.status = RunStatus.CANCELLED
                emit_id = target.run_id
                to_persist = target
            else:
                emit_id = None

            removed = False
            if target is None and run_id:
                for req in list(self._pending_items):
                    if req.run_id != run_id:
                        continue
                    self._pending_items.remove(req)
                    req.cancel_event.set()
                    req.status = RunStatus.CANCELLED
                    req.finished_at = time.time()
                    self._record_history(req)
                    removed = True
                    emit_id = run_id
                    to_persist = req
                    break

        if to_persist is not None:
            self._persist(to_persist)
        if removed:
            await self._prune_store_off_loop()
        if emit_id is not None:
            self.emit(QUEUE_CANCEL, {"run_id": emit_id, "timestamp": _now_iso()})
            self._emit_queue()
            return True
        return removed

    async def clear_pending(self) -> int:
        """Clear all pending runs from the queue.

        Returns:
            Number of cleared runs.
        """
        async with self._lock:
            pending = list(self._pending_items)
            self._pending_items.clear()
            for req in pending:
                req.cancel_event.set()
                req.status = RunStatus.CANCELLED
                req.finished_at = time.time()
                self._record_history(req)
        for req in pending:
            self._persist(req)
        if pending:
            await self._prune_store_off_loop()
        count = len(pending)
        self.emit(QUEUE_CLEAR, {"cleared": count})
        self._emit_queue()
        return count

    async def reorder_pending(
        self,
        run_id: str,
        index: int | None = None,
        before_run_id: str | None = None,
        after_run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Move a pending run to a new position.

        Exactly one destination may be supplied: ``index``, ``before_run_id``,
        or ``after_run_id``. Returns the updated pending queue snapshot.
        """
        destinations = [index is not None, before_run_id is not None, after_run_id is not None]
        if sum(destinations) != 1:
            raise ValueError("Specify exactly one of index, before_run_id, or after_run_id")

        async with self._lock:
            pending = self._pending_items
            current_index = next((idx for idx, req in enumerate(pending) if req.run_id == run_id), None)
            if current_index is None:
                raise KeyError(f"Pending run '{run_id}' not found")

            request = pending.pop(current_index)

            target_index: int
            if before_run_id is not None:
                if before_run_id == run_id:
                    target_index = current_index
                else:
                    before_index = next(
                        (idx for idx, req in enumerate(pending) if req.run_id == before_run_id),
                        None,
                    )
                    if before_index is None:
                        pending.insert(current_index, request)
                        raise KeyError(f"Pending run '{before_run_id}' not found")
                    target_index = before_index
            elif after_run_id is not None:
                if after_run_id == run_id:
                    target_index = current_index
                else:
                    anchor_index = next(
                        (idx for idx, req in enumerate(pending) if req.run_id == after_run_id),
                        None,
                    )
                    if anchor_index is None:
                        pending.insert(current_index, request)
                        raise KeyError(f"Pending run '{after_run_id}' not found")
                    target_index = anchor_index + 1
            else:
                target_index = min(index or 0, len(pending))

            pending.insert(target_index, request)
            snapshot = [self._run_to_dict(req, include_result=False) for req in pending]

        self.emit(
            QUEUE_REORDER,
            {"run_id": run_id, "pending": [entry["run_id"] for entry in snapshot]},
        )
        self._emit_queue()
        return snapshot

    def _go_on_from(
        self,
        checkpoint: dict[str, Any],
        workflow: dict[str, Any],
        options: dict[str, Any],
        recorded: dict[str, str],
        candidates: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """What the options of a run say that goes on from *checkpoint*, which this queue chose and not a person.

        ``resume_earlier`` tells the engine so. It names the others of
        *candidates* that cover: one of them may still be right when something
        the steps before *checkpoint* read has changed since.
        """
        registry = getattr(self.executor, "registry", None)
        covering = _covering_checkpoints(registry, workflow, options, recorded, candidates)
        return {
            "resume_checkpoint": checkpoint,
            "resume_earlier": [dict(other) for other in covering if other != checkpoint],
        }

    def _retry_from(
        self,
        run_id: str,
        workflow: dict[str, Any],
        options: dict[str, Any],
        inherited: Any,
        recorded: dict[str, str] | None,
    ) -> dict[str, Any]:
        """The options that say from which checkpoint a retry of *run_id* goes on; without one it starts from the beginning.

        *inherited* is the one the run itself resumed from: that resume is
        repeated as long as it can be planned. Otherwise the run's own
        checkpoints are looked at when it did not come to its end; *recorded*
        is then what it recorded for its steps, nothing when it was cut off,
        and None for a run that completed. When it has checkpoints and none of
        them serves, ``resume_earlier`` alone has the log of the new run say so.
        Blocking: call it from a worker thread.
        """
        registry = getattr(self.executor, "registry", None)
        candidates = CheckpointManifest(self.executor.workspace_dir).for_run(run_id) if recorded is not None else []
        checkpoint: dict[str, Any] | None = None
        if isinstance(inherited, dict) and inherited:
            if _plan_for_resume(registry, workflow, {**options, "resume_checkpoint": inherited}) is not None:
                checkpoint = inherited
        if checkpoint is None and candidates:
            checkpoint = covering_checkpoint(registry, workflow, options, recorded or {}, candidates)
        if checkpoint is not None:
            return self._go_on_from(checkpoint, workflow, options, recorded or {}, candidates)
        if inherited or candidates:
            logger.info(
                "Retry of %s starts from the beginning: no checkpoint of it covers the steps that have to run again",
                run_id,
            )
            return {"resume_earlier": []}
        return {}

    async def retry(
        self, run_id: str, new_run_id: str | None = None, client_session_id: str | None = None
    ) -> str:
        """Submit a new run using the stored workflow from an existing run.

        The new run belongs to whoever asks for it: *client_session_id* names
        that editor, and without it the run names none. It never keeps the
        session of the run it repeats, which another client may have started.
        The stored workflow passes the check of ``POST /api/runs`` first: a run
        stored by an older version may not; then :class:`RunRefusedError` is
        raised and nothing is queued.

        A run that was itself resumed is resumed from the same checkpoint
        again. One that failed, was stopped or was cut off by a restart is
        resumed from its newest checkpoint that covers every step which has to
        run again; without one the new run starts from the beginning, and
        finished steps replay from the cache. The engine takes an earlier
        checkpoint, or none, when a file or a setting before the chosen one is
        no longer the same at the start of the new run, or a person had a step
        before it run again since, and the run's log says so.
        """
        async with self._lock:
            original = self._find(run_id)
            if original is None:
                raise KeyError(f"Run '{run_id}' not found")

            try:
                workflow = copy.deepcopy(original.workflow)
            except Exception:
                workflow = dict(original.workflow)
            options = copy.deepcopy(original.options)
            metadata = copy.deepcopy(original.metadata)
            force_nodes = set(original.force_nodes)
            force = original.force
            unfinished = original.status in (RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.INTERRUPTED)
            recorded = recorded_node_statuses(original.result)

        inherited = options.pop("resume_checkpoint", None)
        options.pop("resume_earlier", None)
        metadata.pop("resume_checkpoint", None)
        go_on_from = await asyncio.to_thread(
            self._retry_from, run_id, workflow, options, inherited, recorded if unfinished else None
        )
        options |= go_on_from
        if "resume_checkpoint" in go_on_from:
            metadata["resume_checkpoint"] = go_on_from["resume_checkpoint"]
        refusal = await asyncio.to_thread(self._refusal, workflow, options)
        if refusal is not None:
            raise RunRefusedError(refusal)
        metadata["retry_of"] = run_id
        metadata.setdefault("name", f"{run_id} retry")
        metadata.pop("client_session_id", None)
        if client_session_id:
            metadata["client_session_id"] = client_session_id
        rid = new_run_id or f"{run_id}_retry_{uuid.uuid4().hex[:6]}"
        return await self.submit(
            workflow=workflow,
            run_id=rid,
            options=options,
            force=force,
            force_nodes=force_nodes,
            metadata=metadata,
        )

    def _run_to_dict(self, r: RunRequest, include_result: bool = True) -> dict[str, Any]:
        """Serialize a RunRequest to a dict with optional result fields."""
        entry: dict[str, Any] = {
            "run_id": r.run_id,
            "status": r.status.value,
            # The editor shows a run's results on the workflow it came from,
            # and not on another workflow open while someone else runs this one.
            "workflow_id": _workflow_id(r.workflow),
            "workflow_name": r.metadata.get("name", "Untitled"),
            # Which editor started the run, so it can tell its own runs apart.
            "client_session_id": r.metadata.get("client_session_id"),
            "created_at": r.created_at,
            "started_at": r.started_at,
            "finished_at": r.finished_at,
            "execution_plan": self._execution_plan_for_request(r),
            "node_statuses": [],
        }
        if include_result and r.result:
            entry["previews"] = {
                p.get("node_id", ""): p.get("path", "")
                for p in r.result.get("previews", [])
                if p.get("node_id")
            }
            entry["artifacts"] = {
                a.get("node_id", ""): a.get("path", "")
                for a in r.result.get("artifacts", [])
                if a.get("node_id")
            }
            meta = r.result.get("metadata", {})
            if meta.get("nodes"):
                entry["node_statuses"] = [
                    _node_status_entry(nid, ninfo) for nid, ninfo in meta["nodes"].items()
                ]
        if not entry["node_statuses"] and r.live_nodes:
            entry["node_statuses"] = [
                _node_status_entry(nid, ninfo) for nid, ninfo in list(r.live_nodes.items())
            ]
        return entry

    @staticmethod
    def _workflow_execution_plan(workflow: dict[str, Any]) -> list[str]:
        """Visible executable node ids of a workflow in execution order."""
        nodes_data = workflow.get("nodes", [])
        if isinstance(nodes_data, dict):
            nodes = [
                {**node, "id": str(node_id)}
                for node_id, node in nodes_data.items()
                if isinstance(node, dict)
            ]
        else:
            nodes = [
                node
                for node in list(nodes_data or [])
                if isinstance(node, dict)
            ]
        executable_ids = {
            str(node["id"])
            for node in nodes
            if node.get("id") is not None and not is_ui_only(node.get("type"))
        }
        plan_workflow = {
            "nodes": [node for node in nodes if str(node.get("id")) in executable_ids],
            "edges": [
                edge
                for edge in list(workflow.get("edges", []) or [])
                if isinstance(edge, dict)
                and edge_source(edge) in executable_ids
                and edge_target(edge) in executable_ids
            ],
        }
        try:
            ordered = topological_sort(plan_workflow)
        except ValueError:
            ordered = [str(node.get("id")) for node in nodes if str(node.get("id")) in executable_ids]
        return [node_id for node_id in ordered if node_id in executable_ids]

    @staticmethod
    def _execution_plan_for_request(r: RunRequest) -> list[str]:
        """Return visible executable node ids for queue/history progress UI."""
        result = r.result if isinstance(r.result, dict) else None
        meta = result.get("metadata", {}) if result else {}
        meta_nodes = meta.get("nodes") if isinstance(meta, dict) else None
        if isinstance(meta_nodes, dict) and meta_nodes:
            return [str(node_id) for node_id in meta_nodes.keys()]
        if r.execution_plan is None:
            r.execution_plan = RunQueue._workflow_execution_plan(r.workflow)
        return list(r.execution_plan)

    def queue_state(self) -> dict[str, Any]:
        """Waiting and running runs; a running run lists its nodes' live statuses."""
        return {
            "pending": [self._run_to_dict(r, include_result=False) for r in list(self._pending_items)],
            "running": [self._run_to_dict(r, include_result=True) for r in list(self._running.values())],
            "max_concurrent": self.max_concurrent,
        }

    def list_runs(self) -> list[dict[str, Any]]:
        """Waiting runs, then running ones."""
        state = self.queue_state()
        return [*state["pending"], *state["running"]]

    def classify(self, run_id: str) -> RunPhase:
        """Whether a run is waiting, executing, finished, or not known at all."""
        if run_id in self._running:
            return "running"
        request = self._index.get(run_id)
        if request is not None:
            return "pending" if request.status is RunStatus.PENDING else "terminal"
        return "terminal" if self._stored_status(run_id) in TERMINAL_STATUSES else "unknown"

    def _find(self, run_id: str) -> RunRequest | None:
        """A run in memory, or else read back from the store."""
        return self._index.get(run_id) or self._stored_request(run_id)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        """A run with its workflow and result, from memory or else from the store."""
        r = self._find(run_id)
        if r is None:
            return None
        entry = self._run_to_dict(r, include_result=r.status is not RunStatus.PENDING)
        entry["workflow"] = r.workflow
        entry["result"] = r.result
        return entry

    def credentials_of(self, run_id: str) -> set[str]:
        """The credentials typed into a run (:func:`run_credentials`), to hide them from a program that reads about it.

        With them those of the runs its Sub-Workflow steps started, whose
        errors it repeats, and, for such an inner run, which has no record
        here, those of the runs around it, which gave it its inputs. A run
        that started from a checkpoint hands on what an earlier run printed:
        what is known of that one is added in the same way, and so on.
        """
        registry = getattr(self.executor, "registry", None)
        found: set[str] = set()
        seen: set[str] = set()
        waiting = run_and_those_around(run_id)
        while waiting:
            name = waiting.pop()
            if name in seen:
                continue
            seen.add(name)
            r = self._find(name)
            if r is not None:
                found |= run_credentials(r.workflow, r.options, registry)
                earlier = resumed_from(r.options)
                waiting += run_and_those_around(earlier) if earlier else []
            if r is None or starts_runs(r.workflow):
                found |= inner_run_credentials(
                    self.executor.workspace_dir / "runs", name, registry,
                    given=r.options.get("parameters") if r is not None else None,
                )
        return found

    async def list_summaries(
        self, statuses: list[str] | None = None, limit: int = 50, offset: int = 0
    ) -> tuple[list[dict[str, Any]], bool]:
        """One page of runs, newest first, without workflow or result, and whether more follow.

        Reads the store, which holds every run, finished ones that left memory
        included; without a store, the runs in memory.
        """
        limit = max(1, int(limit))
        offset = max(0, int(offset))
        if self._store is not None:
            try:
                return await asyncio.to_thread(self._store.list_summaries, statuses, limit, offset)
            except Exception:
                logger.exception("Failed to list runs from the run store")
        runs = [*self._pending_items, *self._running.values(), *self._history]
        if statuses:
            runs = [r for r in runs if r.status.value in statuses]
        runs.sort(key=lambda r: (r.created_at, r.run_id), reverse=True)
        page = runs[offset : offset + limit]
        return [self._summary(r) for r in page], offset + limit < len(runs)

    @staticmethod
    def _summary(r: RunRequest) -> dict[str, Any]:
        name = r.metadata.get("name")
        session = r.metadata.get("client_session_id")
        return {
            "run_id": r.run_id,
            "status": r.status.value,
            "workflow_id": _workflow_id(r.workflow),
            "workflow_name": name if isinstance(name, str) and name else "Untitled",
            "created_at": r.created_at,
            "started_at": r.started_at,
            "finished_at": r.finished_at,
            "client_session_id": session if isinstance(session, str) and session else None,
        }

    def clear_history(self) -> int:
        """Remove all completed runs from history. Returns the number cleared."""
        cleared = len(self._history)
        for req in self._history:
            self._unindex(req)
        self._history.clear()
        if self._store is not None:
            try:
                self._store.clear_terminal(executing=tuple(self._running))
            except Exception:
                logger.exception("Failed to clear terminal runs from store")
        return cleared

    def delete_history_entry(self, run_id: str) -> bool:
        """Delete one finished run, in memory or only in the store. Returns True if removed."""
        for i, r in enumerate(self._history):
            if r.run_id == run_id:
                del self._history[i]
                self._unindex(r)
                self._forget(run_id)
                return True
        if run_id not in self._index and self._stored_status(run_id) in TERMINAL_STATUSES:
            self._forget(run_id)
            return True
        return False

    def list_history(self, limit: int | None = None, offset: int = 0) -> list[dict[str, Any]]:
        """Finished runs in memory, newest first; ``limit``/``offset`` select a page."""
        newest_first = list(reversed(self._history))
        start = max(0, int(offset))
        stop = None if limit is None else start + max(0, int(limit))
        return [self._run_to_dict(r, include_result=True) for r in newest_first[start:stop]]

    async def drain(self) -> None:
        """Wait until no run is waiting or executing."""
        while (self._pending_items or self._active_tasks) and not self._shutdown_event.is_set():
            if self._active_tasks:
                await asyncio.wait(set(self._active_tasks))
            else:
                # The scheduler has not taken the waiting runs yet.
                await self._ensure_worker()
                self._wake.set()
                await asyncio.sleep(0)

    async def shutdown(self) -> None:
        """Gracefully shut down the queue worker.

        The three parts stand on their own: a worker or a result cache that
        raises on the way out must not keep the run history open, because on
        Windows the file then stays locked for the next start. A shutdown that
        is itself cancelled still raises, so ``CancelledError`` passes through.
        """
        self._shutdown_event.set()
        self._wake.set()
        for req in self._running.values():
            req.cancel_event.set()
        for task in tuple(self._active_tasks):
            task.cancel()
        if self._worker_task and not self._worker_task.done():
            try:
                await asyncio.wait_for(self._worker_task, timeout=10.0)
            except asyncio.TimeoutError:
                self._worker_task.cancel()
                try:
                    await self._worker_task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    logger.exception("The queue worker failed while it was stopped")
            except Exception:
                logger.exception("Failed to wait for the queue worker")
        cache = getattr(self.executor, "cache", None)
        close = getattr(cache, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                logger.exception("Failed to close the result cache")
        if self._store is not None:
            try:
                self._store.close()
            except Exception:
                logger.exception("Failed to close run store")

    # ------------------------------------------------------------------
    # Worker
    # ------------------------------------------------------------------

    async def _worker(self) -> None:
        """Scheduler that keeps up to ``max_concurrent`` runs executing."""
        while not self._shutdown_event.is_set():
            request: RunRequest | None = None
            async with self._lock:
                if self._pending_items and len(self._active_tasks) < self._max_concurrent:
                    request = self._pending_items.pop(0)
                    # Running from here on, so a cancel can always find it.
                    self._running[request.run_id] = request
                    request.status = RunStatus.RUNNING
                    request.started_at = time.time()
            if request is None:
                self._wake.clear()
                await self._wake.wait()
                continue
            task = asyncio.create_task(self._run_request(request))
            self._active_tasks.add(task)
            task.add_done_callback(self._on_run_done)

        if self._active_tasks:
            await asyncio.gather(*self._active_tasks, return_exceptions=True)

    def _on_run_done(self, task: asyncio.Task[None]) -> None:
        self._active_tasks.discard(task)
        self._wake.set()

    def _on_executor_event(self, request: RunRequest, event: str, data: dict[str, Any]) -> None:
        """Stamp an executor event with its run and time, note node states, and publish it.

        May be called from a node's worker thread (logs, previews, progress).
        """
        data["run_id"] = request.run_id
        node_id = data.get("node_id")
        status = _LIVE_NODE_STATUS.get(event)
        if event == NODE_SKIP:
            status = _SKIP_STATUS.get(str(data.get("reason")), "skipped")
        # Only the steps of the run's own graph have a state here. A node in a
        # loop or try/catch body reports once per pass, and a subgraph's inner
        # node ids can repeat the outer graph's ids.
        outer = data.get("scope", SCOPE_OUTER) == SCOPE_OUTER and not data.get("subgraph_path")
        if status is not None and isinstance(node_id, str) and node_id and outer:
            node = request.live_nodes.setdefault(node_id, {})
            node["status"] = status
            if event == NODE_START and data.get("node_type"):
                node["type"] = data["node_type"]
            if event == NODE_ERROR:
                node["error"] = data.get("error")
            else:
                node.pop("error", None)
        # A copy: the executor keeps some payloads (previews) in the run result.
        self.emit(event, data if "timestamp" in data else {**data, "timestamp": _now_iso()})

    def _failure(self, request: RunRequest) -> tuple[str | None, str]:
        """The node that failed a run first, and the first line of the reason."""
        result = request.result if isinstance(request.result, dict) else {}
        meta = result.get("metadata")
        recorded = meta.get("nodes") if isinstance(meta, dict) else None
        for nodes in (recorded if isinstance(recorded, dict) else {}, request.live_nodes):
            for node_id, info in nodes.items():
                if isinstance(info, dict) and info.get("status") == "failed":
                    reason = node_failure_reason(node_id, info.get("error") or "")
                    return str(node_id), redact_error_text(_first_line(reason))
        return None, redact_error_text(_first_line(str(result.get("error") or "")))

    def _without_credentials(self, request: RunRequest, text: str) -> str:
        """An error of the engine itself, without the credentials that are recognised in it or known of the run."""
        try:
            kept = application_credentials(getattr(self.executor, "settings", None))
            return KnownValues(self.credentials_of(request.run_id) | kept).read_text(text, redact_error_text)
        except Exception as exc:
            logger.warning("The credentials of run %s could not be read (%s)", request.run_id, type(exc).__name__)
            return redact_error_text(text)

    async def _run_request(self, request: RunRequest) -> None:
        """Execute one queued request and update queue state."""
        if request.cancel_event.is_set():
            # Stopped after it left the waiting list, before it began.
            request.status = RunStatus.CANCELLED
            request.started_at = None
        else:
            self._persist(request)
            self._persist_event(request.run_id, QUEUE_START, {"status": "running"})
            self.emit(QUEUE_START, {"run_id": request.run_id, "timestamp": _now_iso()})
            self._emit_queue()
            try:
                result = await self.executor.execute(
                    run_id=request.run_id,
                    workflow=request.workflow,
                    force=request.force,
                    force_nodes=request.force_nodes,
                    options=request.options,
                    cancel_event=request.cancel_event,
                    emit=lambda event, data: self._on_executor_event(request, event, data),
                )
                request.result = result
                # Preserve a cancel/interrupt that landed while the executor was
                # finalizing — do not let a late "completed"/"failed" clobber it.
                if request.status in (RunStatus.CANCELLED, RunStatus.INTERRUPTED):
                    pass
                elif request.cancel_event.is_set() or result.get("status") == "cancelled":
                    request.status = RunStatus.CANCELLED
                elif result.get("status") == "completed":
                    request.status = RunStatus.COMPLETED
                else:
                    request.status = RunStatus.FAILED
            except Exception as exc:
                # Not in a thread: a stop while it waits would leave the run without its end.
                reason = self._without_credentials(request, str(exc))
                request.result = {"status": "failed", "error": reason}
                if request.status not in (RunStatus.CANCELLED, RunStatus.INTERRUPTED):
                    request.status = RunStatus.FAILED
                failed_node_id, error_line = self._failure(request)
                error_payload: dict[str, Any] = {
                    "run_id": request.run_id,
                    "error": reason,
                    "error_line": error_line,
                    "timestamp": _now_iso(),
                }
                if failed_node_id is not None:
                    error_payload["failed_node_id"] = failed_node_id
                self.emit(QUEUE_ERROR, error_payload)
                self._persist_event(request.run_id, QUEUE_ERROR, {"error": reason})

        request.finished_at = time.time()
        finish: dict[str, Any] = {"run_id": request.run_id, "status": request.status.value}
        if request.status is RunStatus.FAILED:
            failed_node_id, error_line = self._failure(request)
            if failed_node_id is not None:
                finish["failed_node_id"] = failed_node_id
            if error_line:
                finish["error_line"] = error_line
        # The result now holds the final node statuses.
        request.live_nodes = {}

        async with self._lock:
            active = self._running.pop(request.run_id, request)
            self._record_history(active)

        self._persist(request)
        self._persist_event(request.run_id, QUEUE_FINISH, {"status": request.status.value})
        await self._prune_store_off_loop()
        self.emit(QUEUE_FINISH, {**finish, "timestamp": _now_iso()})
        self._emit_queue()

    def _emit_queue(self) -> None:
        """Broadcast current queue state."""
        self.emit(QUEUE_STATE, self.queue_state())

    async def _ensure_worker(self) -> None:
        """Start the scheduler exactly once, even under concurrent submits."""
        async with self._worker_start_lock:
            if self._worker_task is None or self._worker_task.done():
                self._worker_task = asyncio.create_task(self._worker())
