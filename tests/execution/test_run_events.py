"""Run events and node statuses: what a run records, and what survives a restart.

Everything the API and the run dict show about a run (per-node statuses and the
event stream) must be reconstructable from the RunStore alone after a close and
reopen plus recover(), for a successful run and a cancelled one.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution.errors import NodeMemoryError
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RUN_EVENT_RETENTION, RunStore
from bionodulo.execution.subprocess_runner import CommandCancelledError
from tests.support.executor_doubles import StubRegistry, execution_settings


class FastNode:
    RETURN_NAMES = ("default",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        return {"outputs": {"default": str(context.node_dir / "out.txt")}}


class BlockerNode:
    """Runs until the run is cancelled; ``started`` tells a test that it is in flight."""

    RETURN_NAMES = ("default",)
    started: asyncio.Event

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        self.started.set()
        await context.cancel_event.wait()
        raise CommandCancelledError("blocker command")


class FlakyMemoryNode:
    RETURN_NAMES = ("default",)
    fail_times = 1
    calls = 0

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        FlakyMemoryNode.calls += 1
        if FlakyMemoryNode.calls <= FlakyMemoryNode.fail_times:
            raise NodeMemoryError("std::bad_alloc")
        return {"outputs": {"default": str(context.node_dir / "out.txt")}}


class PolicyNode:
    RETURN_NAMES = ("default",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        context.run_metadata.setdefault("retry_policies", []).append(
            {
                "node_id": "policy",
                "max_retries": 2,
                "retry_on": "memory",
                "delay_seconds": 0.0,
            }
        )
        return {"outputs": {"default": str(context.node_dir / "policy.txt")}}


class StaticNode:
    """Run-independent output path so cross-run cache hits are possible."""

    RETURN_NAMES = ("default",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        out = Path(context.workspace_dir) / "static_out.txt"
        out.write_text("stable", encoding="utf-8")
        return {"outputs": {"default": str(out)}}


STEPS = {
    "blocker": BlockerNode,
    "fast": FastNode,
    "flaky": FlakyMemoryNode,
    "policy": PolicyNode,
    "static": StaticNode,
}


def _settings(max_workers: int = 1) -> SimpleNamespace:
    return execution_settings(max_workers=max_workers, env_isolation="off", on_interrupt="manual")


def _cancel_workflow() -> dict[str, Any]:
    return {
        "name": "cancel-markers",
        "nodes": [
            {"id": "blocker", "type": "blocker"},
            {"id": "sibling", "type": "fast"},
            {"id": "downstream", "type": "fast"},
        ],
        "edges": [
            {
                "from": {"node": "sibling", "output": "default"},
                "to": {"node": "downstream", "input": "input"},
            },
        ],
    }


@pytest.fixture
def blocker_started(monkeypatch: pytest.MonkeyPatch) -> asyncio.Event:
    started = asyncio.Event()
    monkeypatch.setattr(BlockerNode, "started", started, raising=False)
    return started


def test_run_store_append_and_get_events_ordered(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")

    store.append_event("a", "queue_submit", {"status": "pending"})
    store.append_event("a", "queue_start", {"status": "running"})
    store.append_event("a", "queue_finish", {"status": "completed"})
    store.append_event("b", "queue_submit", {"status": "pending"})

    events = store.get_events("a")
    assert [event["type"] for event in events] == [
        "queue_submit",
        "queue_start",
        "queue_finish",
    ]
    assert [event["seq"] for event in events] == [1, 2, 3]
    assert events[0]["payload"] == {"status": "pending"}
    assert events[0]["ts"] > 0
    # Per-run sequences are independent.
    assert store.get_events("b")[0]["seq"] == 1
    assert store.event_count("a") == 3
    store.close()


def test_run_store_events_survive_close_and_reopen(tmp_path: Path) -> None:
    db_path = tmp_path / "runs.db"
    store = RunStore(db_path)
    store.append_event("run-1", "queue_submit", {"n": 1})
    store.close()

    reopened = RunStore(db_path)
    events = reopened.get_events("run-1")
    assert len(events) == 1
    assert events[0]["type"] == "queue_submit"
    assert events[0]["payload"] == {"n": 1}
    reopened.close()


def test_run_store_prunes_to_last_1000_events_per_run(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")
    for seq in range(RUN_EVENT_RETENTION + 5):
        store.append_event("busy", "tick", {"n": seq})

    events = store.get_events("busy", limit=RUN_EVENT_RETENTION + 100)
    assert len(events) == RUN_EVENT_RETENTION
    assert events[0]["seq"] == 6
    assert events[-1]["seq"] == RUN_EVENT_RETENTION + 5
    # Other runs are untouched.
    store.append_event("quiet", "tick", {"n": 0})
    assert store.event_count("quiet") == 1
    store.close()


def test_run_store_upgrades_existing_database_in_place(tmp_path: Path) -> None:
    import sqlite3

    db_path = tmp_path / "runs.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE runs (run_id TEXT PRIMARY KEY, status TEXT, workflow TEXT,"
        " options TEXT, metadata TEXT, force INTEGER, force_nodes TEXT, result TEXT,"
        " created_at REAL, started_at REAL, finished_at REAL, updated_at REAL)"
    )
    conn.execute(
        "INSERT INTO runs (run_id, status, workflow, options, metadata, force,"
        " force_nodes, updated_at) VALUES ('legacy', 'completed', '{}', '{}', '{}', 0, '[]', 0)"
    )
    conn.commit()
    conn.close()

    store = RunStore(db_path)
    store.append_event("legacy", "queue_submit", {"upgraded": True})
    assert store.get("legacy")["status"] == "completed"
    assert store.get_events("legacy")[0]["payload"] == {"upgraded": True}
    store.close()


@pytest.mark.asyncio
async def test_queue_persists_retry_and_typed_error_events(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry(STEPS),
        settings=_settings(),
    )
    queue = RunQueue(executor=executor, max_concurrent=1, store=store)
    assert executor.run_store is store

    def _workflow() -> dict[str, Any]:
        return {
            "name": "retry-flow",
            "nodes": [
                {"id": "policy", "type": "policy"},
                {"id": "flaky", "type": "flaky"},
            ],
            "edges": [
                {
                    "from": {"node": "policy", "output": "default"},
                    "to": {"node": "flaky", "input": "input"},
                },
            ],
        }

    try:
        # Retry path: OOM once, then succeed -> node_retry is persisted.
        FlakyMemoryNode.calls = 0
        FlakyMemoryNode.fail_times = 1
        await queue.submit(_workflow(), run_id="run-retry")
        await asyncio.wait_for(queue.drain(), timeout=5.0)

        # Failure path: OOM every attempt -> node_error carries taxonomy code.
        # force=True so the node cache (primed by the successful retry run for
        # an identical graph) cannot swallow the failing execution.
        FlakyMemoryNode.calls = 0
        FlakyMemoryNode.fail_times = 99
        await queue.submit(_workflow(), run_id="run-fail", force=True)
        await asyncio.wait_for(queue.drain(), timeout=5.0)
    finally:
        # Shutdown closes the queue's store handle; reads below reopen the db
        # to prove the events are durable, not in-memory.
        await queue.shutdown()

    reopened = RunStore(tmp_path / "runs.db")
    retry_events = reopened.get_events("run-retry")
    retry_types = [event["type"] for event in retry_events]
    assert retry_types[0] == "queue_submit"
    assert "queue_start" in retry_types
    assert "node_retry" in retry_types
    assert retry_types[-1] == "queue_finish"
    seqs = [event["seq"] for event in retry_events]
    assert seqs == sorted(seqs)

    fail_events = reopened.get_events("run-fail")
    error_events = [event for event in fail_events if event["type"] == "node_error"]
    assert error_events
    assert error_events[0]["payload"]["error_code"] == "node_memory"
    reopened.close()


@pytest.mark.asyncio
async def test_store_counts_the_events_of_a_queued_run(tmp_path: Path) -> None:
    FlakyMemoryNode.calls = 0
    FlakyMemoryNode.fail_times = 0
    store = RunStore(tmp_path / "runs.db")
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry(STEPS),
        settings=_settings(),
    )
    queue = RunQueue(executor=executor, max_concurrent=1, store=store)
    try:
        await queue.submit(
            {"name": "counted", "nodes": [{"id": "flaky", "type": "flaky"}], "edges": []},
            run_id="run-count",
        )
        await asyncio.wait_for(queue.drain(), timeout=5.0)

        assert queue.get_run("run-count") is not None
        assert store.event_count("run-count") >= 3  # submit + start + finish
        assert store.event_count("run-count") == len(queue.get_run_events("run-count"))
        assert queue.get_run_events("run-count")[0]["type"] == "queue_submit"
    finally:
        await queue.shutdown()
    store.close()


@pytest.mark.asyncio
async def test_queue_persists_node_progress_events(tmp_path: Path) -> None:
    """Healthy runs must leave durable progress evidence in run_events.

    Field incident: a 15h run showed only queue_submit/queue_start in the DB
    while the workspace filled normally — node completions were live-only, so
    a healthy run was indistinguishable from a hung one after the fact.
    """
    store = RunStore(tmp_path / "runs.db")
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry(STEPS),
        settings=_settings(),
    )
    queue = RunQueue(executor=executor, max_concurrent=1, store=store)

    def _workflow() -> dict[str, Any]:
        return {
            "name": "progress-flow",
            "nodes": [
                {"id": "policy", "type": "policy"},
                {"id": "flaky", "type": "flaky"},
            ],
            "edges": [
                {
                    "from": {"node": "policy", "output": "default"},
                    "to": {"node": "flaky", "input": "input"},
                },
            ],
        }

    cache_wf = {
        "name": "cache-flow",
        "nodes": [{"id": "only", "type": "static"}],
        "edges": [],
    }

    try:
        FlakyMemoryNode.calls = 0
        FlakyMemoryNode.fail_times = 0  # never fail
        await queue.submit(_workflow(), run_id="run-fresh")
        await asyncio.wait_for(queue.drain(), timeout=5.0)
        # Run-independent output path -> identical cache key. First pass
        # executes; the second is a pure cache replay.
        await queue.submit(cache_wf, run_id="run-cached")
        await asyncio.wait_for(queue.drain(), timeout=5.0)
        await queue.submit(cache_wf, run_id="run-cached-2")
        await asyncio.wait_for(queue.drain(), timeout=5.0)
    finally:
        await queue.shutdown()

    reopened = RunStore(tmp_path / "runs.db")
    fresh = reopened.get_events("run-fresh")
    finished = [e for e in fresh if e["type"] == "node_finished"]
    assert finished, "successful nodes must persist node_finished events"
    assert {e["payload"]["node_id"] for e in finished} == {"policy", "flaky"}

    cached = reopened.get_events("run-cached-2")
    hits = [e for e in cached if e["type"] == "node_cache_hit"]
    assert hits, "cache-replayed nodes must persist node_cache_hit events"
    reopened.close()


@pytest.mark.asyncio
async def test_cancelled_run_marks_unstarted_nodes_skipped_cancelled(
    tmp_path: Path, blocker_started: asyncio.Event
) -> None:
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry(STEPS),
        settings=_settings(),
    )
    events: list[tuple[str, dict[str, Any]]] = []
    cancel_event = asyncio.Event()

    async def _cancel_soon() -> None:
        await asyncio.wait_for(blocker_started.wait(), timeout=5.0)
        cancel_event.set()

    canceller = asyncio.create_task(_cancel_soon())
    try:
        result = await executor.execute(
            run_id="run-cancel",
            workflow=_cancel_workflow(),
            cancel_event=cancel_event,
            emit=lambda evt, data: events.append((evt, data)),
        )
    finally:
        await canceller

    assert result["status"] == "cancelled"
    # The in-flight node is "cancelled"; never-started nodes are marked.
    assert result["node_results"]["blocker"]["status"] == "cancelled"
    assert result["node_results"]["sibling"]["status"] == "skipped_cancelled"
    assert result["node_results"]["downstream"]["status"] == "skipped_cancelled"

    metadata_path = tmp_path / "runs" / "run-cancel" / "run_metadata.json"
    on_disk = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert on_disk["nodes"]["sibling"]["status"] == "skipped_cancelled"
    assert on_disk["nodes"]["downstream"]["status"] == "skipped_cancelled"

    skip_events = [
        data
        for evt, data in events
        if evt == "node_skip" and data.get("reason") == "skipped_cancelled"
    ]
    assert {entry["node_id"] for entry in skip_events} == {"sibling", "downstream"}


@pytest.mark.asyncio
async def test_cancelled_marker_is_distinct_from_inflight_cancelled(tmp_path: Path) -> None:
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry(STEPS),
        settings=_settings(),
    )
    cancel_event = asyncio.Event()
    cancel_event.set()

    result = await executor.execute(
        run_id="run-pre-cancelled",
        workflow=_cancel_workflow(),
        cancel_event=cancel_event,
        emit=lambda *_: None,
    )

    assert result["status"] == "cancelled"
    statuses = {node_id: entry["status"] for node_id, entry in result["node_results"].items()}
    assert statuses == {
        "blocker": "skipped_cancelled",
        "sibling": "skipped_cancelled",
        "downstream": "skipped_cancelled",
    }


@pytest.mark.asyncio
async def test_completed_run_leaves_no_skipped_cancelled_markers(tmp_path: Path) -> None:
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry(STEPS),
        settings=_settings(),
    )
    workflow = {
        "name": "all-fast",
        "nodes": [
            {"id": "a", "type": "fast"},
            {"id": "b", "type": "fast"},
        ],
        "edges": [
            {
                "from": {"node": "a", "output": "default"},
                "to": {"node": "b", "input": "input"},
            },
        ],
    }

    result = await executor.execute(run_id="run-ok", workflow=workflow)

    assert result["status"] == "completed"
    assert all(
        entry["status"] != "skipped_cancelled" for entry in result["node_results"].values()
    )
    assert set(result["metadata"]["nodes"]) == {"a", "b"}


@pytest.mark.asyncio
async def test_skipped_cancelled_markers_persist_to_run_event_log(
    tmp_path: Path, blocker_started: asyncio.Event
) -> None:
    store = RunStore(tmp_path / "runs" / "runs.db")
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry(STEPS),
        settings=_settings(),
        run_store=store,
    )
    cancel_event = asyncio.Event()

    async def _cancel_soon() -> None:
        await asyncio.wait_for(blocker_started.wait(), timeout=5.0)
        cancel_event.set()

    canceller = asyncio.create_task(_cancel_soon())
    try:
        await executor.execute(
            run_id="run-events",
            workflow=_cancel_workflow(),
            cancel_event=cancel_event,
            emit=lambda *_: None,
        )
    finally:
        await canceller

    events = store.get_events("run-events")
    marked = [event for event in events if event["type"] == "node_skipped_cancelled"]
    assert {event["payload"]["node_id"] for event in marked} == {"sibling", "downstream"}
    store.close()


@pytest.mark.asyncio
async def test_statuses_and_events_reconstructable_from_store(
    tmp_path: Path, blocker_started: asyncio.Event
) -> None:
    store = RunStore(tmp_path / "runs.db")
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry(STEPS),
        settings=_settings(),
        run_store=store,
    )
    streamed: list[tuple[str, str, dict[str, Any]]] = []

    def _record(event: str, data: dict[str, Any]) -> None:
        streamed.append((str(data.get("run_id", "")), event, data))

    queue = RunQueue(executor=executor, max_concurrent=1, emit=_record, store=store)

    async def _run_success() -> None:
        await queue.submit(
            {
                "name": "ok",
                "nodes": [
                    {"id": "a", "type": "fast"},
                    {"id": "b", "type": "fast"},
                ],
                "edges": [
                    {
                        "from": {"node": "a", "output": "default"},
                        "to": {"node": "b", "input": "input"},
                    },
                ],
            },
            run_id="ok-run",
        )
        await asyncio.wait_for(queue.drain(), timeout=5.0)

    async def _run_cancelled() -> None:
        await queue.submit(
            {
                "name": "cancel",
                "nodes": [
                    {"id": "blocker", "type": "blocker"},
                    {"id": "sibling", "type": "fast"},
                ],
                "edges": [],
            },
            run_id="cancel-run",
        )
        await asyncio.wait_for(blocker_started.wait(), timeout=5.0)
        await queue.cancel("cancel-run")
        await asyncio.wait_for(queue.drain(), timeout=5.0)

    try:
        await _run_success()
        await _run_cancelled()
        # Read the live view while the store handle is still open (shutdown
        # below closes it); the reopened store must reproduce both views.
        ok_entry = queue.get_run("ok-run")
        cancel_entry = queue.get_run("cancel-run")
    finally:
        await queue.shutdown()

    assert ok_entry is not None and cancel_entry is not None
    ok_statuses = {entry["node_id"]: entry["status"] for entry in ok_entry["node_statuses"]}
    cancel_statuses = {entry["node_id"]: entry["status"] for entry in cancel_entry["node_statuses"]}
    assert ok_statuses == {"a": "completed", "b": "completed"}
    assert cancel_statuses["blocker"] == "cancelled"
    assert cancel_statuses["sibling"] == "skipped_cancelled"

    def _node_events(run_id: str) -> set[str]:
        return {
            event
            for rid, event, data in streamed
            if rid == run_id and event.startswith("node_")
        }

    streamed_ok = _node_events("ok-run")
    streamed_cancel = _node_events("cancel-run")
    assert "node_complete" in streamed_ok
    assert "node_skip" in streamed_cancel

    # ---- Simulate restart: close, reopen, recover, re-derive everything. ----
    store.close()
    reopened_store = RunStore(tmp_path / "runs.db")
    recovered_queue = RunQueue(
        executor=WorkflowExecutor(
            workspace_dir=tmp_path,
            cache_dir=tmp_path / "cache",
            registry=StubRegistry(STEPS),
            settings=_settings(),
        ),
        store=reopened_store,
    )
    summary = recovered_queue.recover()
    assert summary["restored"] >= 2

    recovered_ok = recovered_queue.get_run("ok-run")
    recovered_cancel = recovered_queue.get_run("cancel-run")
    assert recovered_ok is not None and recovered_cancel is not None
    assert {entry["node_id"]: entry["status"] for entry in recovered_ok["node_statuses"]} == ok_statuses
    assert (
        {entry["node_id"]: entry["status"] for entry in recovered_cancel["node_statuses"]}
        == cancel_statuses
    )

    # Every per-node status visible in the stream has a terminal marker event
    # in the durable log, and queue lifecycle transitions are persisted.
    ok_events = reopened_store.get_events("ok-run")
    cancel_events = reopened_store.get_events("cancel-run")
    assert [event["type"] for event in ok_events][0] == "queue_submit"
    assert [event["type"] for event in ok_events][-1] == "queue_finish"
    persisted_cancel_types = {event["type"] for event in cancel_events}
    assert "node_skipped_cancelled" in persisted_cancel_types
    assert "queue_finish" in persisted_cancel_types
    assert reopened_store.event_count("ok-run") == len(ok_events)

    # Streams are ordered by sequence and timestamps are monotonic.
    for events in (ok_events, cancel_events):
        seqs = [event["seq"] for event in events]
        assert seqs == sorted(seqs)
        stamps = [event["ts"] for event in events]
        assert stamps == sorted(stamps)
    await recovered_queue.shutdown()
    reopened_store.close()
