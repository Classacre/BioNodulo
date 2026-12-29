"""The run queue: order, concurrency, cancel, retry and what it keeps of a run."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.queue import RunQueue


@pytest.mark.asyncio
async def test_run_store_persists_and_reconciles_orphans(tmp_path: Path) -> None:
    from bionodulo.execution.run_store import RunStore

    db = tmp_path / "runs.db"

    class HangingExecutor:
        def __init__(self) -> None:
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def execute(self, **_: Any) -> dict[str, Any]:
            self.started.set()
            await self.release.wait()
            return {"status": "completed"}

    # First "process": one run finishes, a second is left running when we crash.
    store1 = RunStore(db)
    executor = HangingExecutor()
    queue1 = RunQueue(executor=executor, max_concurrent=1, store=store1)
    try:
        await queue1.submit({"nodes": [], "edges": []}, run_id="done")
        await asyncio.wait_for(executor.started.wait(), timeout=1.0)
        executor.release.set()
        for _ in range(40):
            if queue1.get_run("done") and queue1.get_run("done")["status"] == "completed":
                break
            await asyncio.sleep(0.02)

        executor.release.clear()
        executor.started.clear()
        await queue1.submit({"nodes": [], "edges": []}, run_id="orphan")
        await asyncio.wait_for(executor.started.wait(), timeout=1.0)
    finally:
        # Simulate a crash: drop in-memory state without graceful shutdown,
        # leaving "orphan" persisted as running.
        store1.close()

    # Second "process": fresh queue recovers from the same DB.
    store2 = RunStore(db)
    queue2 = RunQueue(executor=HangingExecutor(), max_concurrent=1, store=store2)
    try:
        summary = queue2.recover()
        assert "orphan" in summary["interrupted"]
        assert queue2.get_run("orphan")["status"] == "interrupted"
        assert queue2.get_run("done")["status"] == "completed"
    finally:
        await queue2.shutdown()


@pytest.mark.asyncio
async def test_run_queue_honors_max_concurrent() -> None:
    class BlockingExecutor:
        def __init__(self) -> None:
            self.active = 0
            self.max_active = 0
            self.started = 0
            self.both_started = asyncio.Event()
            self.release = asyncio.Event()

        async def execute(self, **_: Any) -> dict[str, Any]:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.started += 1
            if self.started == 2:
                self.both_started.set()
            await self.release.wait()
            self.active -= 1
            return {"status": "completed"}

    executor = BlockingExecutor()
    queue = RunQueue(executor=executor, max_concurrent=2)

    try:
        await queue.submit({"nodes": [], "edges": []}, run_id="one")
        await queue.submit({"nodes": [], "edges": []}, run_id="two")

        await asyncio.wait_for(executor.both_started.wait(), timeout=1.0)
        assert executor.max_active == 2

        executor.release.set()
        for _ in range(20):
            if len(queue.list_history()) == 2:
                break
            await asyncio.sleep(0.05)

        assert {entry["run_id"] for entry in queue.list_history()} == {"one", "two"}
    finally:
        executor.release.set()
        await queue.shutdown()


@pytest.mark.asyncio
async def test_run_queue_releases_pending_join_accounting() -> None:
    class Executor:
        async def execute(self, **_: Any) -> dict[str, Any]:
            return {"status": "completed"}

    queue = RunQueue(executor=Executor(), max_concurrent=1)
    try:
        await queue.submit({"nodes": [], "edges": []}, run_id="joinable")
        await asyncio.wait_for(queue.drain(), timeout=1.0)
        assert queue.get_run("joinable")["status"] == "completed"
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
async def test_run_queue_serializes_execution_plan_for_queue_and_history() -> None:
    class BlockingExecutor:
        def __init__(self) -> None:
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def execute(self, **_: Any) -> dict[str, Any]:
            self.started.set()
            await self.release.wait()
            return {
                "status": "completed",
                "metadata": {
                    "nodes": {
                        "input": {"status": "completed"},
                        "qc": {"status": "completed"},
                    }
                },
            }

    workflow = {
        "name": "Queue Plan",
        "nodes": [
            {"id": "note", "type": "note"},
            {"id": "input", "type": "input_fastq"},
            {"id": "qc", "type": "fastqc"},
        ],
        "edges": [
            {"source_node": "input", "source_output": "reads", "target_node": "qc", "target_input": "reads"},
        ],
    }
    executor = BlockingExecutor()
    queue = RunQueue(executor=executor, max_concurrent=1)

    try:
        await queue.submit(workflow, run_id="running", metadata={"name": "Queue Plan"})
        await asyncio.wait_for(executor.started.wait(), timeout=1.0)
        await queue.submit(workflow, run_id="pending", metadata={"name": "Queue Plan"})

        state = queue.queue_state()
        assert state["running"][0]["execution_plan"] == ["input", "qc"]
        assert state["pending"][0]["execution_plan"] == ["input", "qc"]

        executor.release.set()
        await asyncio.wait_for(queue.drain(), timeout=1.0)

        history_by_id = {entry["run_id"]: entry for entry in queue.list_history()}
        assert history_by_id["running"]["execution_plan"] == ["input", "qc"]
        assert history_by_id["running"]["node_statuses"] == [
            {"node_id": "input", "status": "completed"},
            {"node_id": "qc", "status": "completed"},
        ]
    finally:
        executor.release.set()
        await queue.shutdown()


@pytest.mark.asyncio
async def test_run_queue_reorders_pending_before_execution() -> None:
    class BlockingExecutor:
        def __init__(self) -> None:
            self.started: list[str] = []
            self.first_started = asyncio.Event()
            self.release_first = asyncio.Event()

        async def execute(self, run_id: str, **_: Any) -> dict[str, Any]:
            self.started.append(run_id)
            if run_id == "one":
                self.first_started.set()
                await self.release_first.wait()
            return {"status": "completed"}

    executor = BlockingExecutor()
    queue = RunQueue(executor=executor, max_concurrent=1)

    try:
        await queue.submit({"nodes": [], "edges": []}, run_id="one")
        await asyncio.wait_for(executor.first_started.wait(), timeout=1.0)
        await queue.submit({"nodes": [], "edges": []}, run_id="two")
        await queue.submit({"nodes": [], "edges": []}, run_id="three")

        pending = await queue.reorder_pending("three", index=0)

        assert [entry["run_id"] for entry in pending] == ["three", "two"]

        executor.release_first.set()
        await asyncio.wait_for(queue.drain(), timeout=1.0)

        assert executor.started == ["one", "three", "two"]
    finally:
        executor.release_first.set()
        await queue.shutdown()


@pytest.mark.asyncio
async def test_run_queue_cancel_pending_moves_run_to_history() -> None:
    class BlockingExecutor:
        def __init__(self) -> None:
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def execute(self, **_: Any) -> dict[str, Any]:
            self.started.set()
            await self.release.wait()
            return {"status": "completed"}

    executor = BlockingExecutor()
    queue = RunQueue(executor=executor, max_concurrent=1)

    try:
        await queue.submit({"nodes": [], "edges": []}, run_id="running")
        await asyncio.wait_for(executor.started.wait(), timeout=1.0)
        await queue.submit({"nodes": [], "edges": []}, run_id="pending")

        assert await queue.cancel("pending") is True

        state = queue.queue_state()
        assert state["pending"] == []
        assert queue.get_run("pending")["status"] == "cancelled"
    finally:
        executor.release.set()
        await queue.shutdown()


@pytest.mark.asyncio
async def test_run_queue_cancel_running_not_overwritten_by_late_completion() -> None:
    """A cancel landing while the executor finalizes must stick."""

    class LateExecutor:
        def __init__(self) -> None:
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def execute(self, *, cancel_event: asyncio.Event, **_: Any) -> dict[str, Any]:
            self.started.set()
            await self.release.wait()
            # Executor finished its work before noticing the cancel and reports
            # "completed" — the queue must not clobber the user's cancel.
            return {"status": "completed"}

    executor = LateExecutor()
    queue = RunQueue(executor=executor, max_concurrent=1)

    try:
        await queue.submit({"nodes": [], "edges": []}, run_id="running")
        await asyncio.wait_for(executor.started.wait(), timeout=1.0)

        assert await queue.cancel("running") is True
        executor.release.set()

        for _ in range(40):
            if queue.get_run("running")["status"] in {"cancelled", "completed"}:
                if "running" not in queue._running:
                    break
            await asyncio.sleep(0.02)

        assert queue.get_run("running")["status"] == "cancelled"
    finally:
        executor.release.set()
        await queue.shutdown()


@pytest.mark.asyncio
async def test_run_queue_retry_uses_stored_workflow_options_and_force_nodes() -> None:
    class RecordingExecutor:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        async def execute(self, **kwargs: Any) -> dict[str, Any]:
            self.calls.append(kwargs)
            return {"status": "completed"}

    workflow = {"name": "Retry Me", "nodes": [{"id": "a", "type": "demo"}], "edges": []}
    executor = RecordingExecutor()
    queue = RunQueue(executor=executor, max_concurrent=1)

    try:
        await queue.submit(
            workflow,
            run_id="original",
            options={"target_nodes": ["a"]},
            force_nodes={"a"},
            metadata={"name": "Retry Me"},
        )
        await asyncio.wait_for(queue.drain(), timeout=1.0)

        await queue.retry("original", new_run_id="retry")
        await asyncio.wait_for(queue.drain(), timeout=1.0)

        assert len(executor.calls) == 2
        assert executor.calls[1]["workflow"] == workflow
        assert executor.calls[1]["options"] == {"target_nodes": ["a"]}
        assert executor.calls[1]["force_nodes"] == {"a"}
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
async def test_run_queue_retry_resumes_from_latest_checkpoint_after_failure(tmp_path: Path) -> None:
    class RecordingExecutor:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []
            self.workspace_dir = tmp_path

        async def execute(self, **kwargs: Any) -> dict[str, Any]:
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                return {"status": "failed", "error": "downstream failed"}
            return {"status": "completed"}

    checkpoint_file = tmp_path / "checkpoints" / "after_qc.json"
    checkpoint_file.parent.mkdir(parents=True)
    checkpoint_file.write_text('{"version":"1.0","data":"qc-passed"}', encoding="utf-8")
    checkpoint_entry = {
        "checkpoint_name": "after_qc",
        "checkpoint_path": str(checkpoint_file),
        "run_id": "original",
        "node_id": "checkpoint",
        "node_type": "checkpoint",
    }
    (checkpoint_file.parent / "checkpoint_manifest.json").write_text(
        json.dumps(
            {
                "version": "1.0",
                "checkpoints": {str(checkpoint_file): checkpoint_entry},
                "latest_by_name": {"after_qc": checkpoint_entry},
                "latest_by_run_node": {"original:checkpoint": checkpoint_entry},
            }
        ),
        encoding="utf-8",
    )
    workflow = {
        "name": "Resume Retry",
        "nodes": [
            {"id": "checkpoint", "type": "checkpoint"},
            {"id": "downstream", "type": "demo"},
        ],
        "edges": [
            {"source_node": "checkpoint", "target_node": "downstream", "source_output": "passthrough", "target_input": "input"},
        ],
    }
    executor = RecordingExecutor()
    queue = RunQueue(executor=executor, max_concurrent=1)

    try:
        await queue.submit(workflow, run_id="original", metadata={"name": "Resume Retry"})
        await asyncio.wait_for(queue.drain(), timeout=1.0)

        await queue.retry("original", new_run_id="retry")
        await asyncio.wait_for(queue.drain(), timeout=1.0)

        assert len(executor.calls) == 2
        assert executor.calls[1]["options"]["resume_checkpoint"] == checkpoint_entry
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
async def test_a_retried_run_does_not_keep_the_session_of_the_run_it_repeats() -> None:
    class Executor:
        async def execute(self, **_: Any) -> dict[str, Any]:
            return {"status": "completed"}

    queue = RunQueue(executor=Executor(), max_concurrent=1)
    try:
        await queue.submit(
            {"nodes": [], "edges": []}, run_id="original", metadata={"name": "Mine", "client_session_id": "tab-1"}
        )
        await queue.retry("original", new_run_id="by-someone")
        await queue.retry("original", new_run_id="by-the-assistant", client_session_id="assistant")
        await asyncio.wait_for(queue.drain(), timeout=1.0)

        assert queue.get_run("original")["client_session_id"] == "tab-1"
        # Whoever asked for the retry, it was not necessarily the first tab.
        assert queue.get_run("by-someone")["client_session_id"] is None
        assert queue.get_run("by-the-assistant")["client_session_id"] == "assistant"
        assert queue.get_run("by-someone")["workflow_name"] == "Mine"
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
async def test_run_queue_keeps_live_node_states_for_the_steps_of_the_run_only() -> None:
    """A node in a loop body or a subgraph reports once per pass; it is not a step of the run."""

    class Executor:
        def __init__(self) -> None:
            self.reported = asyncio.Event()
            self.release = asyncio.Event()

        async def execute(self, emit: Any, **_: Any) -> dict[str, Any]:
            emit("node_start", {"node_id": "loop", "node_type": "foreach", "scope": "outer"})
            body = {"scope": "loop_body", "scoped_id": "loop@0001/work", "loop_parent": "loop", "iteration": 1}
            emit("node_start", {"node_id": "work", "node_type": "tool", **body})
            emit("node_error", {"node_id": "work", "error": "one item failed", **body})
            emit("node_start", {"node_id": "inner", "scope": "subgraph", "scoped_id": "sg/inner", "subgraph_path": "sg"})
            # An engine that does not say where a node runs means the run's own graph.
            emit("node_complete", {"node_id": "before", "outputs": {}})
            self.reported.set()
            await self.release.wait()
            return {"status": "completed"}

    executor = Executor()
    seen: list[tuple[str, dict[str, Any]]] = []
    queue = RunQueue(executor=executor, max_concurrent=1, emit=lambda event, data: seen.append((event, data)))
    try:
        await queue.submit({"nodes": [{"id": "loop", "type": "foreach"}], "edges": []}, run_id="looped")
        await asyncio.wait_for(executor.reported.wait(), timeout=1.0)

        statuses = {entry["node_id"]: entry["status"] for entry in queue.get_run("looped")["node_statuses"]}
        assert statuses == {"loop": "running", "before": "completed"}
        # The events themselves still reach every listener.
        assert [data["node_id"] for event, data in seen if event in ("node_start", "node_error")] == [
            "loop",
            "work",
            "work",
            "inner",
        ]
    finally:
        executor.release.set()
        await queue.shutdown()


@pytest.mark.asyncio
async def test_a_cancel_between_leaving_the_wait_list_and_starting_stops_the_run() -> None:
    class Executor:
        def __init__(self) -> None:
            self.calls = 0

        async def execute(self, **_: Any) -> dict[str, Any]:
            self.calls += 1
            return {"status": "completed"}

    executor = Executor()
    seen: list[tuple[str, dict[str, Any]]] = []
    queue = RunQueue(executor=executor, max_concurrent=1, emit=lambda event, data: seen.append((event, data)))
    start_run = queue._run_request

    async def cancel_then_start(request: Any) -> None:
        # The run has left the wait list and counts as running; its task has not begun.
        assert await queue.cancel(request.run_id) is True
        await start_run(request)

    queue._run_request = cancel_then_start  # type: ignore[method-assign]
    try:
        await queue.submit({"nodes": [], "edges": []}, run_id="stopped")
        await asyncio.wait_for(queue.drain(), timeout=1.0)

        assert executor.calls == 0
        stopped = queue.get_run("stopped")
        assert (stopped["status"], stopped["started_at"]) == ("cancelled", None)
        names = [event for event, data in seen if data.get("run_id") == "stopped"]
        assert "queue_start" not in names
        assert [data["status"] for event, data in seen if event == "queue_finish"] == ["cancelled"]
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
async def test_run_retention_is_applied_off_the_event_loop(tmp_path: Path) -> None:
    """The first prune copies the database and deletes in bulk: the loop must stay free meanwhile."""
    import threading

    from bionodulo.execution.run_store import RunStore

    class Executor:
        workspace_dir = tmp_path

        async def execute(self, **_: Any) -> dict[str, Any]:
            return {"status": "completed"}

    store = RunStore(tmp_path / "runs.db")
    pruned_on: list[bool] = []
    prune = store.prune

    def recording_prune(keep: int, executing: Any = ()) -> int:
        pruned_on.append(threading.current_thread() is threading.main_thread())
        return prune(keep, executing=executing)

    store.prune = recording_prune  # type: ignore[method-assign]
    queue = RunQueue(executor=Executor(), max_concurrent=1, store=store, retention=1)
    try:
        for run_id in ("first", "second", "third"):
            await queue.submit({"nodes": [], "edges": []}, run_id=run_id)
        await asyncio.wait_for(queue.drain(), timeout=5.0)
        for _ in range(100):
            if len(pruned_on) >= 3:
                break
            await asyncio.sleep(0.02)

        assert pruned_on and not any(pruned_on)
        assert [summary["run_id"] for summary in store.list_summaries(None, 10, 0)[0]] == ["third"]
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
async def test_run_queue_shutdown_closes_executor_cache() -> None:
    class Cache:
        def __init__(self) -> None:
            self.closed = False

        def close(self) -> None:
            self.closed = True

    class Executor:
        def __init__(self) -> None:
            self.cache = Cache()

    executor = Executor()
    queue = RunQueue(executor=executor)

    await queue.shutdown()

    assert executor.cache.closed
