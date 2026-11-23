"""
RunQueue - async queue for workflow execution.

Manages pending, running, and completed workflow runs with support for
interruption, clearing, and state broadcast.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from bionodulo.core.credentials import redact_error_text
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.run_store import RunStore
from bionodulo.workflow.graph import edge_source, edge_target, topological_sort
from bionodulo.workflow.ui_nodes import is_ui_only

logger = logging.getLogger(__name__)

# A failed tool can put a whole traceback in its error; history lists every
# run, so keep each node's reason to a size the run list can carry.
NODE_ERROR_MAX_CHARS = 4000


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


class RunQueue:
    """Async queue for managing workflow execution runs.

    Uses a single worker asyncio task to process runs sequentially
    (or with configurable concurrency).
    """

    def __init__(
        self,
        executor: WorkflowExecutor | None = None,
        max_concurrent: int = 0,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
        max_history: int = 100,
        store: RunStore | None = None,
    ) -> None:
        self.executor = executor or WorkflowExecutor()
        self.max_concurrent = max_concurrent if max_concurrent > 0 else min(4, os.cpu_count() or 1)
        self.max_history = max(1, int(max_history))
        self.emit = emit or (lambda _evt, _data: None)
        self._store = store
        # Thread the durable store into the executor (same handle the queue
        # persists run records through) so per-node events reach run_events.
        if store is not None and isinstance(self.executor, WorkflowExecutor):
            if getattr(self.executor, "run_store", None) is None:
                self.executor.run_store = store

        self._pending: asyncio.Queue[RunRequest] = asyncio.Queue()
        self._pending_items: list[RunRequest] = []
        self._running: dict[str, RunRequest] = {}
        self._history: list[RunRequest] = []
        self._worker_task: asyncio.Task[None] | None = None
        self._active_tasks: set[asyncio.Task[None]] = set()
        self._shutdown_event = asyncio.Event()
        self._lock = asyncio.Lock()
        self._worker_start_lock = asyncio.Lock()

    def _record_history(self, req: RunRequest) -> None:
        """Append a finished run and cap history to max_history (bounds memory
        and honours the bionodulo.queueHistorySize setting)."""
        self._history.append(req)
        if len(self._history) > self.max_history:
            del self._history[: len(self._history) - self.max_history]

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

    def _persist_event(self, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        """Mirror a queue-level event into the durable run-event log."""
        if self._store is None:
            return
        try:
            self._store.append_event(run_id, event_type, payload)
        except Exception:
            logger.exception("Failed to persist run event %s for run %s", event_type, run_id)

    def get_run_events(self, run_id: str, limit: int = 1000) -> list[dict[str, Any]] | None:
        """Return a run's durable events, or None when no store is configured."""
        if self._store is None:
            return None
        try:
            return self._store.get_events(run_id, limit)
        except Exception:
            logger.exception("Failed to read run events for %s", run_id)
            return []

    def _on_interrupt_policy(self) -> str:
        """Recovery mode from ``settings.execution.on_interrupt``."""
        settings = getattr(self.executor, "settings", None)
        execution = getattr(settings, "execution", None)
        policy = str(getattr(execution, "on_interrupt", "manual") or "manual").lower()
        return policy if policy in ("manual", "auto_resume") else "manual"

    def recover(self) -> dict[str, Any]:
        """Reconcile persisted runs at startup.

        Runs left non-terminal by a dead process are marked ``interrupted``;
        all persisted runs are loaded back into history so the UI keeps showing
        them. With ``execution.on_interrupt == "auto_resume"`` (see
        docs/decisions/0001) interrupted runs that have a locatable checkpoint
        are resubmitted with ``resume_checkpoint`` set and metadata tagged
        ``resumed_after_interrupt``; runs that were still pending are re-enqueued
        instead of only becoming history. Returns a summary dict with the
        interrupted run_ids, the count restored into history, and the run_ids
        auto-resumed / re-enqueued.
        """
        if self._store is None:
            return {"interrupted": [], "restored": 0}

        auto_resume = self._on_interrupt_policy() == "auto_resume"
        try:
            # Snapshot BEFORE marking orphans so pending runs are still
            # distinguishable from runs that were actually executing.
            snapshot = self._store.load_all()
            orphan_ids = self._store.mark_orphans_interrupted()
            records = snapshot if auto_resume else self._store.load_all()
        except Exception:
            logger.exception("Run store recovery failed")
            return {"interrupted": [], "restored": 0}

        resumed_ids: list[str] = []
        requeued_ids: list[str] = []
        restored = 0
        for rec in records:
            run_id = str(rec["run_id"])
            status_value = str(rec.get("status", "interrupted"))
            try:
                status = RunStatus(status_value)
            except ValueError:
                status = RunStatus.INTERRUPTED
            if auto_resume and status not in (
                RunStatus.PENDING,
                RunStatus.COMPLETED,
                RunStatus.FAILED,
                RunStatus.CANCELLED,
                RunStatus.INTERRUPTED,
            ):
                status = RunStatus.INTERRUPTED
            req = RunRequest(
                run_id=run_id,
                workflow=rec.get("workflow", {}) or {},
                options=rec.get("options", {}) or {},
                force=bool(rec.get("force", False)),
                force_nodes=set(rec.get("force_nodes", []) or []),
                metadata=rec.get("metadata", {}) or {},
                status=status,
                result=rec.get("result"),
                created_at=rec.get("created_at") or time.time(),
                started_at=rec.get("started_at"),
                finished_at=rec.get("finished_at"),
            )

            if auto_resume and status is RunStatus.PENDING:
                # Never-started run: re-enqueue under its original id instead
                # of only restoring it as (interrupted) history.
                if self._enqueue_recovered(req, event_type="queue_requeued"):
                    requeued_ids.append(run_id)
                continue

            self._record_history(req)
            restored += 1

            # Only runs orphaned by THIS restart auto-resume; older
            # ``interrupted`` rows stay manual so restarts cannot loop.
            if not auto_resume or run_id not in orphan_ids:
                continue
            checkpoint = self._latest_checkpoint_for_run(run_id)
            if checkpoint is None:
                continue
            resume_id = f"{run_id}_resume_{uuid.uuid4().hex[:6]}"
            metadata = dict(req.metadata)
            metadata["resumed_after_interrupt"] = True
            metadata["interrupted_run_id"] = run_id
            metadata.setdefault("name", f"{run_id} resume")
            options = dict(req.options)
            options["resume_checkpoint"] = checkpoint
            resume_req = RunRequest(
                run_id=resume_id,
                workflow=req.workflow,
                options=options,
                force=req.force,
                force_nodes=set(req.force_nodes),
                metadata=metadata,
            )
            if self._enqueue_recovered(resume_req, event_type="queue_submit", auto_resume=True):
                resumed_ids.append(resume_id)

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
        self._pending_items.append(req)
        try:
            self._pending.put_nowait(req)
        except Exception:
            self._pending_items.remove(req)
            logger.exception("Failed to enqueue recovered run %s", req.run_id)
            return False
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
        )
        async with self._lock:
            self._pending_items.append(request)
        self._persist(request)
        self._persist_event(rid, "queue_submit", {"status": "pending"})
        await self._pending.put(request)
        self.emit("queue_submit", {"run_id": rid, "status": "pending"})
        await self._emit_queue()

        await self._ensure_worker()

        return rid

    async def interrupt(self, run_id: str | None = None) -> bool:
        """Interrupt a running or pending run.

        If *run_id* is *None*, interrupts the currently running run.
        If the run is pending, it is removed from the queue.

        Returns:
            *True* if a run was interrupted.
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
                target.status = RunStatus.INTERRUPTED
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
                    req.status = RunStatus.INTERRUPTED
                    req.finished_at = time.time()
                    self._record_history(req)
                    removed = True
                    emit_id = run_id
                    to_persist = req
                    break

        if to_persist is not None:
            self._persist(to_persist)
        if emit_id is not None:
            self.emit("queue_interrupt", {"run_id": emit_id})
            await self._emit_queue()
            return True
        return removed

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
        if emit_id is not None:
            self.emit("queue_cancel", {"run_id": emit_id})
            await self._emit_queue()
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
        count = len(pending)
        self.emit("queue_clear", {"cleared": count})
        await self._emit_queue()
        return count

    async def clear(self) -> int:
        """Compatibility alias for clearing all pending runs."""
        return await self.clear_pending()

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

            if before_run_id is not None:
                if before_run_id == run_id:
                    target_index = current_index
                else:
                    target_index = next(
                        (idx for idx, req in enumerate(pending) if req.run_id == before_run_id),
                        None,
                    )
                    if target_index is None:
                        pending.insert(current_index, request)
                        raise KeyError(f"Pending run '{before_run_id}' not found")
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
            "queue_reorder",
            {"run_id": run_id, "pending": [entry["run_id"] for entry in snapshot]},
        )
        await self._emit_queue()
        return snapshot

    async def retry(self, run_id: str, new_run_id: str | None = None) -> str:
        """Submit a new run using the stored workflow from an existing run."""
        async with self._lock:
            original = self._find_request_locked(run_id)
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
            status = original.status

        metadata["retry_of"] = run_id
        metadata.setdefault("name", f"{run_id} retry")
        if status is RunStatus.FAILED and not options.get("resume_checkpoint"):
            resume_checkpoint = self._latest_checkpoint_for_run(run_id)
            if resume_checkpoint is not None:
                options["resume_checkpoint"] = resume_checkpoint
                metadata["resume_checkpoint"] = resume_checkpoint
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
            "created_at": r.created_at,
            "started_at": r.started_at,
            "finished_at": r.finished_at,
            "execution_plan": self._execution_plan_for_request(r),
            "node_statuses": [],
            "event_count": self._event_count(r.run_id),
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
        return entry

    def _event_count(self, run_id: str) -> int:
        """Durable event count for a run (0 when no store is configured)."""
        if self._store is None:
            return 0
        try:
            return self._store.event_count(run_id)
        except Exception:
            return 0

    @staticmethod
    def _execution_plan_for_request(r: RunRequest) -> list[str]:
        """Return visible executable node ids for queue/history progress UI."""
        result = r.result if isinstance(r.result, dict) else None
        meta = result.get("metadata", {}) if result else {}
        meta_nodes = meta.get("nodes") if isinstance(meta, dict) else None
        if isinstance(meta_nodes, dict) and meta_nodes:
            return [str(node_id) for node_id in meta_nodes.keys()]

        nodes_data = r.workflow.get("nodes", [])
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
                for edge in list(r.workflow.get("edges", []) or [])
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

    def queue_state(self) -> dict[str, Any]:
        """Get the current queue state."""
        return {
            "pending": [self._run_to_dict(r, include_result=False) for r in self._queue_items()],
            "running": [self._run_to_dict(r, include_result=True) for r in self._running.values()],
            "max_concurrent": self.max_concurrent,
        }

    async def get_state(self) -> dict[str, Any]:
        """Async wrapper for queue_state."""
        return self.queue_state()

    def list_runs(self) -> list[dict[str, Any]]:
        """List all runs (pending + running)."""
        runs: list[dict[str, Any]] = []
        for r in self._queue_items():
            runs.append(self._run_to_dict(r, include_result=False))
        for r in self._running.values():
            runs.append(self._run_to_dict(r, include_result=True))
        return runs

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        """Get a specific run by ID."""
        for r in self._queue_items():
            if r.run_id == run_id:
                entry = self._run_to_dict(r, include_result=False)
                entry.update({
                    "run_id": r.run_id,
                    "status": r.status.value,
                    "workflow_name": r.metadata.get("name", "Untitled"),
                    "workflow": r.workflow,
                    "created_at": r.created_at,
                    "result": r.result,
                })
                return entry
        if run_id in self._running:
            r = self._running[run_id]
            entry = self._run_to_dict(r, include_result=True)
            entry.update({
                "run_id": r.run_id,
                "status": r.status.value,
                "workflow_name": r.metadata.get("name", "Untitled"),
                "workflow": r.workflow,
                "created_at": r.created_at,
                "started_at": r.started_at,
                "result": r.result,
            })
            return entry
        for r in self._history:
            if r.run_id == run_id:
                entry = self._run_to_dict(r, include_result=True)
                entry.update({
                    "run_id": r.run_id,
                    "status": r.status.value,
                    "workflow_name": r.metadata.get("name", "Untitled"),
                    "workflow": r.workflow,
                    "created_at": r.created_at,
                    "started_at": r.started_at,
                    "finished_at": r.finished_at,
                    "result": r.result,
                })
                return entry
        return None

    def clear_history(self) -> int:
        """Remove all completed runs from history. Returns the number cleared."""
        cleared = len(self._history)
        self._history.clear()
        if self._store is not None:
            try:
                self._store.clear_terminal()
            except Exception:
                logger.exception("Failed to clear terminal runs from store")
        return cleared

    def delete_history_entry(self, run_id: str) -> bool:
        """Remove a single completed run from history. Returns True if removed."""
        for i, r in enumerate(self._history):
            if r.run_id == run_id:
                del self._history[i]
                self._forget(run_id)
                return True
        return False

    def list_history(self) -> list[dict[str, Any]]:
        """List completed (historic) runs."""
        history = []
        for r in reversed(self._history):
            entry = self._run_to_dict(r, include_result=True)
            if r.result:
                # Extract previews as a node_id -> path mapping
                previews: dict[str, str] = {}
                for p in r.result.get("previews", []):
                    nid = p.get("node_id", "")
                    if nid:
                        previews[nid] = p.get("path", "")
                if previews:
                    entry["previews"] = previews
                # Extract artifacts as a node_id -> path mapping
                artifacts: dict[str, str] = {}
                for a in r.result.get("artifacts", []):
                    nid = a.get("node_id", "")
                    if nid:
                        artifacts[nid] = a.get("path", "")
                if artifacts:
                    entry["artifacts"] = artifacts
            history.append(entry)
        return history

    async def shutdown(self) -> None:
        """Gracefully shut down the queue worker."""
        self._shutdown_event.set()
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
        cache = getattr(self.executor, "cache", None)
        close = getattr(cache, "close", None)
        if callable(close):
            close()
        if self._store is not None:
            try:
                self._store.close()
            except Exception:
                logger.exception("Failed to close run store")

    # ------------------------------------------------------------------
    # Worker
    # ------------------------------------------------------------------

    async def _worker(self) -> None:
        """Async scheduler that keeps up to ``max_concurrent`` runs active."""
        while not self._shutdown_event.is_set():
            if len(self._active_tasks) >= self.max_concurrent:
                await asyncio.wait(self._active_tasks, return_when=asyncio.FIRST_COMPLETED)
                continue

            try:
                await asyncio.wait_for(
                    self._pending.get(), timeout=0.5
                )
            except asyncio.TimeoutError:
                continue

            async with self._lock:
                if not self._pending_items:
                    self._pending.task_done()
                    continue
                request = self._pending_items.pop(0)
                if request.status is not RunStatus.PENDING:
                    self._pending.task_done()
                    continue

            task = asyncio.create_task(self._run_and_mark_done(request))
            self._active_tasks.add(task)
            task.add_done_callback(self._active_tasks.discard)

        if self._active_tasks:
            await asyncio.gather(*self._active_tasks, return_exceptions=True)

    async def _run_and_mark_done(self, request: RunRequest) -> None:
        """Run one request and release the pending queue accounting."""
        try:
            await self._run_request(request)
        finally:
            self._pending.task_done()

    async def _run_request(self, request: RunRequest) -> None:
        """Execute one queued request and update queue state."""
        async with self._lock:
            self._running[request.run_id] = request
            request.status = RunStatus.RUNNING
            request.started_at = time.time()

        self._persist(request)
        self._persist_event(request.run_id, "queue_start", {"status": "running"})
        self.emit("queue_start", {"run_id": request.run_id})
        await self._emit_queue()

        try:
            def _emit_wrapper(event: str, data: dict[str, Any]) -> None:
                data["run_id"] = request.run_id
                self.emit(event, data)

            result = await self.executor.execute(
                run_id=request.run_id,
                workflow=request.workflow,
                force=request.force,
                force_nodes=request.force_nodes,
                options=request.options,
                cancel_event=request.cancel_event,
                emit=_emit_wrapper,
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
            reason = redact_error_text(str(exc))
            request.result = {"status": "failed", "error": reason}
            if request.status not in (RunStatus.CANCELLED, RunStatus.INTERRUPTED):
                request.status = RunStatus.FAILED
            self.emit("queue_error", {"run_id": request.run_id, "error": reason})
            self._persist_event(request.run_id, "queue_error", {"error": reason})

        request.finished_at = time.time()

        async with self._lock:
            active = self._running.pop(request.run_id, request)
            self._record_history(active)

        self._persist(request)
        self._persist_event(
            request.run_id,
            "queue_finish",
            {"status": request.status.value},
        )
        self.emit(
            "queue_finish",
            {
                "run_id": request.run_id,
                "status": request.status.value,
            },
        )
        await self._emit_queue()

    async def _emit_queue(self) -> None:
        """Broadcast current queue state."""
        self.emit("queue_state", self.queue_state())

    async def _ensure_worker(self) -> None:
        """Start the scheduler exactly once, even under concurrent submits."""
        async with self._worker_start_lock:
            if self._worker_task is None or self._worker_task.done():
                self._worker_task = asyncio.create_task(self._worker())

    def _queue_items(self) -> list[RunRequest]:
        """Return a snapshot of items currently in the pending queue."""
        return list(self._pending_items)

    def _find_request_locked(self, run_id: str) -> RunRequest | None:
        """Find a run while ``self._lock`` is held."""
        for req in self._pending_items:
            if req.run_id == run_id:
                return req
        if run_id in self._running:
            return self._running[run_id]
        for req in self._history:
            if req.run_id == run_id:
                return req
        return None

    def _latest_checkpoint_for_run(self, run_id: str) -> dict[str, Any] | None:
        workspace_dir = getattr(self.executor, "workspace_dir", None)
        if workspace_dir is None:
            return None
        manifest_path = Path(workspace_dir) / "checkpoints" / "checkpoint_manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        latest_by_run_node = manifest.get("latest_by_run_node", {})
        if not isinstance(latest_by_run_node, dict):
            return None
        candidates = [
            entry
            for key, entry in latest_by_run_node.items()
            if isinstance(key, str)
            and key.startswith(f"{run_id}:")
            and isinstance(entry, dict)
            and str(entry.get("checkpoint_path", "") or "")
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda entry: float(entry.get("timestamp", 0.0) or 0.0), reverse=True)
        return dict(candidates[0])
