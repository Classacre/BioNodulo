"""How a run ends when something fails, or is cancelled, outside a node's own work.

An output check that fails on a result replayed from the cache, and an error
while a step is prepared, are failures of that step: the run ends as any other
failed run, with its record and its last event. None of its steps is still
running when the run has ended, also when the engine itself breaks or the task
that runs it is cancelled.
"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine import node_runner
from bionodulo.execution.engine.scheduler import drive_node_scheduler
from bionodulo.execution.events import NODE_ERROR, RUN_COMPLETE
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue
from bionodulo.nodes.registry import NodeRegistry

CALLS: list[tuple[str, ...]] = []


class FileMaker:
    RETURN_NAMES = ("file",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        path = Path(context.node_dir) / "f.txt"
        path.write_bytes(b"hello\n")
        return {"outputs": {"file": str(path)}}


class Slow:
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {},
            "optional": {"value": ("ANY", {"default": ""}), "ref": ("ANY", {"default": "-"})},
            "hidden": {},
        }

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        CALLS.append((context.run_id, context.node_id, "start"))
        await asyncio.sleep(0.5)
        CALLS.append((context.run_id, context.node_id, "end"))
        return {"outputs": {"out": "slow"}}


class Registry:
    """The shipped nodes and the stand-in steps of this file."""

    STUBS = {"filemaker": FileMaker, "slow": Slow}

    def __init__(self) -> None:
        self._real = NodeRegistry.create_isolated()
        self.asked_for: list[str] = []

    def get(self, node_type: str) -> Any:
        self.asked_for.append(node_type)
        return self.STUBS.get(node_type) or self._real.get(node_type)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


def _workflow(min_size_bytes: int | None = None, ref: str = "-") -> dict[str, Any]:
    """Two steps side by side; the first one's file may have to have a size, *ref* makes the second one run again."""
    make: dict[str, Any] = {"id": "make", "type": "filemaker", "position": [0, 0], "params": {}}
    if min_size_bytes is not None:
        make["ui"] = {"validation": {"outputs": {"file": {"enabled": True, "min_size_bytes": min_size_bytes}}}}
    other = {"id": "other", "type": "slow", "position": [0, 0], "params": {"ref": ref}}
    return {"name": "two steps", "nodes": [make, other], "edges": []}


@pytest.fixture()
def executor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> WorkflowExecutor:
    monkeypatch.setenv("BIONODULO_MAX_WORKERS", "2")
    CALLS.clear()
    return WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())


async def _fill_the_cache(executor: WorkflowExecutor) -> None:
    result = await executor.execute("run1", _workflow(), force=False)
    assert {node_id: info["status"] for node_id, info in result["node_results"].items()} == {
        "make": "completed",
        "other": "completed",
    }


@pytest.mark.asyncio
async def test_a_check_that_fails_on_a_replayed_result_fails_the_step(
    executor: WorkflowExecutor, tmp_path: Path
) -> None:
    await _fill_the_cache(executor)
    events: list[tuple[str, Any]] = []

    result = await executor.execute(
        "run2",
        _workflow(min_size_bytes=1_000_000, ref="changed"),
        force=False,
        emit=lambda event, data: events.append((event, data.get("node_id"))),
    )
    calls = list(CALLS)

    assert result["status"] == "failed"
    assert result["node_results"]["make"]["status"] == "failed"
    assert "File too small" in result["node_results"]["make"]["error"]
    record = json.loads((tmp_path / "runs" / "run2" / "run_metadata.json").read_text(encoding="utf-8"))
    assert record["nodes"]["make"]["status"] == "failed"
    assert (NODE_ERROR, "make") in events
    assert events[-1][0] == RUN_COMPLETE
    # The step that was running beside it is not left behind.
    assert ("run2", "other", "end") in calls


@pytest.mark.asyncio
async def test_the_queue_stores_the_failed_replay_with_its_reason(executor: WorkflowExecutor) -> None:
    await _fill_the_cache(executor)
    queue = RunQueue(executor=executor, max_concurrent=1)
    try:
        await queue.submit(_workflow(min_size_bytes=1_000_000, ref="changed"), run_id="queued")
        await asyncio.wait_for(queue.drain(), 60)
        calls = list(CALLS)

        run = queue.get_run("queued")
        assert run is not None and run["status"] == "failed"
        make = next(entry for entry in run["node_statuses"] if entry["node_id"] == "make")
        assert make["status"] == "failed"
        assert "File too small" in make["error"]
        assert ("queued", "other", "end") in calls
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
async def test_a_check_that_passes_on_a_replayed_result_leaves_the_step_cached(executor: WorkflowExecutor) -> None:
    await _fill_the_cache(executor)

    result = await executor.execute("run2", _workflow(min_size_bytes=1, ref="changed"), force=False)

    assert result["status"] == "completed"
    assert result["node_results"]["make"]["status"] == "cached"


@pytest.mark.asyncio
async def test_the_check_gets_its_node_through_the_registry(executor: WorkflowExecutor) -> None:
    # The registry imports builtin node modules under its lock; the engine
    # must not start that import on its own.
    await executor.execute("run1", _workflow(min_size_bytes=1), force=False)

    assert "data_validator" in executor.registry.asked_for


@pytest.mark.asyncio
async def test_an_error_while_a_step_is_prepared_fails_the_step(
    executor: WorkflowExecutor, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = node_runner.node_cache_key

    def unreadable(*args: Any, **kwargs: Any) -> Any:
        if kwargs["node_type"] == "filemaker":
            raise OSError("unreadable input")
        return real(*args, **kwargs)

    monkeypatch.setattr(node_runner, "node_cache_key", unreadable)

    result = await executor.execute("run", _workflow(), force=False)
    calls = list(CALLS)

    assert result["status"] == "failed"
    assert result["node_results"]["make"]["status"] == "failed"
    assert "unreadable input" in result["node_results"]["make"]["error"]
    assert ("run", "other", "end") in calls


# --- The scheduler ----------------------------------------------------------------------------------


async def _drive(order: list[str], edges: list[tuple[str, str]], run_node: Any, cancel_event: asyncio.Event) -> None:
    await drive_node_scheduler(
        execution_order=order,
        upstream_of={node_id: [source for source, target in edges if target == node_id] for node_id in order},
        downstream_of={node_id: [target for source, target in edges if source == node_id] for node_id in order},
        run_node=run_node,
        cancel_event=cancel_event,
        max_parallel=2,
    )


@pytest.mark.asyncio
async def test_an_error_in_the_runner_arrives_after_the_running_nodes_have_finished() -> None:
    started: list[str] = []
    finished: list[str] = []

    async def run_node(_index: int, node_id: str) -> str:
        started.append(node_id)
        if node_id == "broken":
            await asyncio.sleep(0.01)
            raise RuntimeError("the runner itself broke")
        await asyncio.sleep(0.1)
        finished.append(node_id)
        return "done"

    with pytest.raises(RuntimeError, match="the runner itself broke"):
        await _drive(["broken", "slow", "behind_slow"], [("slow", "behind_slow")], run_node, asyncio.Event())

    assert finished == ["slow"]
    assert "behind_slow" not in started


@pytest.mark.asyncio
@pytest.mark.parametrize("stopping", [False, True], ids=["while it runs", "while it waits for the last nodes"])
async def test_cancelling_the_run_s_task_ends_its_nodes_first(stopping: bool) -> None:
    running = asyncio.Event()
    ended: list[str] = []

    async def run_node(_index: int, node_id: str) -> str:
        if node_id == "first" and stopping:
            return "stop"
        running.set()
        try:
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(0)
            ended.append(node_id)
        return "done"

    cancel_event = asyncio.Event()
    run = asyncio.create_task(_drive(["second", "first"], [], run_node, cancel_event))
    await running.wait()
    # Let the scheduler take in the stop of the first node.
    await asyncio.sleep(0.01)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run

    assert sorted(ended) == (["second"] if stopping else ["first", "second"])
    assert cancel_event.is_set()


@pytest.mark.asyncio
async def test_a_step_in_its_input_check_does_not_run_when_the_run_s_task_is_cancelled(
    executor: WorkflowExecutor, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, released, left = threading.Event(), threading.Event(), threading.Event()

    def held(*_: Any, **__: Any) -> None:
        entered.set()
        released.wait(30)
        left.set()

    monkeypatch.setattr(node_runner, "refuse_app_files", held)
    workflow = _workflow()
    workflow["nodes"] = workflow["nodes"][1:]
    others = asyncio.all_tasks()
    run = asyncio.create_task(executor.execute("run", workflow, force=False))
    try:
        assert await asyncio.to_thread(entered.wait, 30)
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run
        # The step's task is over, so nothing is left that could go on to run it.
        assert asyncio.all_tasks() - others == set()
    finally:
        released.set()
    assert await asyncio.to_thread(left.wait, 30)
    await asyncio.sleep(0.05)
    assert CALLS == []
