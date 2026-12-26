"""A Sub-Workflow that takes too long fails like any other step, and nothing else in the run ends because of it."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine import scheduler
from bionodulo.execution.engine.scheduler import run_within
from bionodulo.execution.errors import NodeCancelledError
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue
from tests.execution.test_stored_results_keep_their_files import Policy, Step, edge, executor_for, node, step
from tests.support.builtin_registry import builtin_node_class

LIMIT = 1
WAITS: list[str] = []


class Waits(Step):
    """Takes far longer than the limit, and notes when it is stopped."""

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        WAITS.append("began")
        try:
            await asyncio.wait_for(context.cancel_event.wait(), 60)
        finally:
            WAITS.append("stopped")
        raise NodeCancelledError("stopped")


def _executor(tmp_path: Path) -> WorkflowExecutor:
    WAITS.clear()
    (tmp_path / "workflows").mkdir()
    (tmp_path / "workflows" / "long.json").write_text(
        json.dumps({"name": "Long one", "nodes": [node("waits")], "edges": []}), encoding="utf-8"
    )
    return executor_for(tmp_path, {
        "waits": Waits, "say": step(lambda folder, **_: "said"), "policy": type("Tries", (Policy,), {"targets": ("sub",), "retries": 2}),
        "sub_workflow": builtin_node_class("sub_workflow"), "try_catch": builtin_node_class("try_catch"),
    })  # fmt: skip


def _sub(**more: Any) -> dict[str, Any]:
    params = {"workflow_path": "long", "timeout_seconds": LIMIT}
    return {"id": "sub", "type": "sub_workflow", "params": params, "outputs": {"outputs": {}, "run_metadata": {}}, **more}


async def _run(tmp_path: Path, nodes: list[dict[str, Any]], edges: list[dict[str, Any]], **options: Any) -> dict[str, Any]:
    queue = RunQueue(executor=_executor(tmp_path))
    try:
        run_id = await queue.submit({"nodes": nodes, "edges": edges}, options=options)
        await asyncio.wait_for(queue.drain(), 60)
        run = queue.get_run(run_id)
        assert run is not None
        return run
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
async def test_a_sub_workflow_over_its_limit_fails_its_own_step(tmp_path: Path) -> None:
    links = [edge("say", "after", "after")]
    run = await _run(tmp_path, [_sub(), node("say"), node("after", "say")], links, stop_on_error=False)

    results = run["result"]["node_results"]
    assert run["status"] == run["result"]["status"] == "failed"
    assert {name: info["status"] for name, info in results.items()} == {
        "sub": "failed", "say": "completed", "after": "completed",
    }  # fmt: skip
    # It names the workflow, the limit and the setting.
    assert "'Long one'" in results["sub"]["error"]
    assert f"after {LIMIT} seconds" in results["sub"]["error"] and "timeout_seconds" in results["sub"]["error"]
    assert results["sub"]["error_code"] == "node_timeout"
    assert WAITS == ["began", "stopped"]
    # Its own run was stopped in good order and says so itself.
    (record,) = (tmp_path / "runs").glob("*_sub_sub/run_metadata.json")
    assert json.loads(record.read_text(encoding="utf-8"))["status"] == "cancelled"


@pytest.mark.asyncio
async def test_a_run_set_to_go_on_behind_the_step_goes_on(tmp_path: Path) -> None:
    run = await _run(tmp_path, [_sub(continueOnFail=True), node("say")], [edge("sub", "say", "after", "run_metadata")])

    assert run["status"] == "completed"
    assert run["result"]["node_results"]["sub"]["status"] == "failed"


@pytest.mark.asyncio
async def test_a_retry_policy_tries_it_again(tmp_path: Path) -> None:
    run = await _run(tmp_path, [node("policy"), _sub()], [edge("policy", "sub", "none")])

    assert run["status"] == "failed"
    assert run["result"]["node_results"]["sub"]["attempts"] == 3
    assert WAITS == ["began", "stopped"] * 3


@pytest.mark.asyncio
async def test_a_catch_branch_handles_it(tmp_path: Path) -> None:
    guard = {"id": "guard", "type": "try_catch", "params": {"try_input": "x"}, "outputs": {}}
    links = [
        edge("guard", "sub", "none", "try"), edge("sub", "guard", "_try_result", "outputs"),
        edge("guard", "say", "value", "catch"), edge("say", "guard", "_catch_result"),
    ]  # fmt: skip
    run = await _run(tmp_path, [guard, _sub(), node("say")], links)

    assert run["status"] == "completed", run["result"]
    assert run["result"]["outputs"]["guard"]["output"] == "said"
    assert "timed out" in run["result"]["outputs"]["guard"]["error_info"]


@pytest.mark.asyncio
async def test_stop_still_ends_the_run_inside(tmp_path: Path) -> None:
    executor, cancel = _executor(tmp_path), asyncio.Event()
    slow = _sub()
    slow["params"]["timeout_seconds"] = 60
    run = asyncio.create_task(executor.execute("run", {"nodes": [slow], "edges": []}, cancel_event=cancel))
    while not WAITS:
        await asyncio.sleep(0.01)
    cancel.set()
    result = await asyncio.wait_for(run, 20)

    assert (result["status"], result["node_results"]["sub"]["status"]) == ("cancelled", "cancelled")
    assert WAITS == ["began", "stopped"]


@pytest.mark.asyncio
async def test_a_step_that_calls_itself_cancelled_does_not_cancel_the_run(tmp_path: Path) -> None:
    class Says(Step):
        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            raise NodeCancelledError("somebody stopped my own tool")

    executor = executor_for(tmp_path, {"says": Says, "say": step(lambda folder, **_: "said")})
    result = await executor.execute(
        "run", {"nodes": [node("says"), node("say")], "edges": []}, options={"stop_on_error": False}
    )
    assert result["status"] == "failed"
    assert {name: info["status"] for name, info in result["node_results"].items()} == {"says": "failed", "say": "completed"}


# --- run_within ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_run_inside_its_time_gives_its_result_or_its_error() -> None:
    outer = asyncio.Event()

    async def good(own: asyncio.Event) -> str:
        return "done" if not own.is_set() else "stopped"

    async def bad(own: asyncio.Event) -> str:
        raise TimeoutError("its own")

    assert await run_within(5, outer, good) == "done"
    with pytest.raises(TimeoutError, match="its own"):
        await run_within(5, outer, bad)
    assert not outer.is_set()
    outer.set()
    assert await run_within(5, outer, good) == "stopped"


@pytest.mark.asyncio
async def test_a_run_that_does_not_stop_by_itself_is_broken_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scheduler, "STOP_GRACE_SECONDS", 0.2)
    ended: list[str] = []

    async def deaf(own: asyncio.Event) -> str:
        try:
            await asyncio.sleep(60)
        finally:
            ended.append("broken off")
        return "never"

    started = time.monotonic()
    assert await run_within(0.1, None, deaf) is None
    assert ended == ["broken off"] and time.monotonic() - started < 10


@pytest.mark.asyncio
async def test_a_step_that_is_broken_off_takes_the_run_inside_with_it() -> None:
    began, ended = asyncio.Event(), []

    async def inner(own: asyncio.Event) -> None:
        began.set()
        try:
            await asyncio.sleep(60)
        finally:
            ended.append("ended")

    task = asyncio.create_task(run_within(60, asyncio.Event(), inner))
    await began.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ended == ["ended"]
