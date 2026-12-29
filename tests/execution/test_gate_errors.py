"""An error in the code that decides whether a step runs at all is a failure of that step.

That code runs before the step's own work: is it muted, is it fed, is it
restored from a checkpoint. When it raises, the run ends like after any other
failure of the step: the step is named, with its reason and its time, and the
run keeps its record.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from bionodulo.execution.engine import node_runner
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore
from tests.execution.test_retry_resume_coverage import CALLS, FAIL, Registry, _link, _node

Events = list[tuple[str, dict[str, Any]]]


@pytest.fixture(autouse=True)
def _the_gate_breaks_at_the_step_called_broken(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    decide = node_runner.skip_decision

    def skip_decision(registry: Any, node_id: str, *args: Any, **kwargs: Any) -> Any:
        if node_id == "broken":
            raise KeyError("no such port")
        return decide(registry, node_id, *args, **kwargs)

    monkeypatch.setattr(node_runner, "skip_decision", skip_decision)
    CALLS.clear()
    FAIL.clear()
    yield
    CALLS.clear()


@pytest_asyncio.fixture()
async def engine(tmp_path: Path) -> AsyncIterator[tuple[RunQueue, RunStore, Events]]:
    events: Events = []
    store = RunStore(tmp_path / "runs.db")
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())
    queue = RunQueue(executor=executor, store=store, emit=lambda event, data: events.append((event, data)))
    yield queue, store, events
    await queue.shutdown()
    store.close()


async def _run(queue: RunQueue, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, Any]:
    await queue.submit({"name": "gate", "nodes": nodes, "edges": edges}, run_id="run")
    await queue.drain()
    run = queue.get_run("run")
    assert run is not None
    return run


def _recorded(tmp_path: Path) -> dict[str, Any]:
    return json.loads((tmp_path / "runs" / "run" / "run_metadata.json").read_text(encoding="utf-8"))


def _of(events: Events, event_type: str, node_id: str | None = None) -> list[dict[str, Any]]:
    return [data for event, data in events if event == event_type and (node_id is None or data["node_id"] == node_id)]


def _stored(store: RunStore, event_type: str, node_id: str) -> list[dict[str, Any]]:
    return [
        event["payload"]
        for event in store.get_events("run")
        if event["type"] == event_type and event["payload"]["node_id"] == node_id
    ]


@pytest.mark.asyncio
async def test_the_run_fails_at_the_step_and_keeps_its_record(
    tmp_path: Path, engine: tuple[RunQueue, RunStore, Events]
) -> None:
    queue, store, events = engine
    before = time.time()

    run = await _run(
        queue,
        [_node("src", "source"), _node("broken"), _node("behind")],
        [_link("src", "value", "broken"), _link("broken", "out", "behind")],
    )

    assert run["status"] == "failed"
    results = run["result"]["node_results"]
    assert (results["src"]["status"], results["broken"]["status"]) == ("completed", "failed")
    assert results["behind"]["status"] == "skipped_cancelled"
    assert "no such port" in results["broken"]["error"]
    record = _recorded(tmp_path)
    assert (record["status"], record["failed_nodes"]) == ("failed", ["broken"])
    assert "no such port" in record["nodes"]["broken"]["error"]
    assert before <= record["nodes"]["broken"]["started_at"] <= record["nodes"]["broken"]["finished_at"]
    assert len(_of(events, "node_error", "broken")) == len(_stored(store, "node_error", "broken")) == 1
    (finish,) = _of(events, "queue_finish")
    assert finish["failed_node_id"] == "broken"
    assert "no such port" in finish["error_line"]


@pytest.mark.asyncio
async def test_inside_a_subgraph_the_subgraph_step_fails_and_names_the_inner_one(
    tmp_path: Path, engine: tuple[RunQueue, RunStore, Events]
) -> None:
    queue, store, _events = engine
    inner = {"nodes": [_node("t", "source"), _node("broken")], "edges": [_link("t", "value", "broken")]}

    run = await _run(queue, [_node("sub", "subgraph", params={"workflow": inner})], [])

    assert run["status"] == "failed"
    assert "broken: Execution failed for broken: 'no such port'" in run["result"]["node_results"]["sub"]["error"]
    assert _recorded(tmp_path)["failed_nodes"] == ["sub"]
    (stored,) = _stored(store, "node_error", "broken")
    assert (stored["scope"], stored["scoped_id"]) == ("subgraph", "sub/broken")


def _loop(**risky: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    return (
        [_node("loop", "foreach", params={"items": ["a", "b"]}), _node("broken", **risky), _node("last")],
        [
            _link("loop", "iteration", "broken"),
            _link("broken", "out", "last"),
            _link("last", "out", "loop", "body_result"),
        ],
    )


@pytest.mark.asyncio
async def test_in_a_loop_the_body_step_ends_with_an_error_of_its_own(
    tmp_path: Path, engine: tuple[RunQueue, RunStore, Events]
) -> None:
    queue, store, events = engine

    run = await _run(queue, *_loop())

    assert run["status"] == "failed"
    assert run["result"]["node_results"]["loop"]["status"] == "failed"
    assert "no such port" in run["result"]["node_results"]["loop"]["error"]
    assert _recorded(tmp_path)["failed_nodes"] == ["loop"]
    for errors in (_of(events, "node_error", "broken"), _stored(store, "node_error", "broken")):
        (error,) = errors
        assert (error["scope"], error["scoped_id"]) == ("loop_body", "loop@0001/broken")
        assert "no such port" in error["error"]


@pytest.mark.asyncio
async def test_with_continue_on_failure_the_run_goes_on(engine: tuple[RunQueue, RunStore, Events]) -> None:
    queue, _store, _events = engine

    run = await _run(
        queue,
        [_node("src", "source"), _node("broken", continueOnFail=True, outputs={"out": {}}), _node("behind")],
        [_link("src", "value", "broken"), _link("broken", "out", "behind")],
    )

    assert run["status"] == "completed", run["result"]
    results = run["result"]["node_results"]
    assert (results["broken"]["status"], results["broken"]["continue_on_fail"]) == ("failed", True)
    assert results["behind"]["status"] == "completed"


@pytest.mark.asyncio
async def test_with_continue_on_failure_a_loop_goes_on(engine: tuple[RunQueue, RunStore, Events]) -> None:
    queue, store, _events = engine

    run = await _run(queue, *_loop(continueOnFail=True, outputs={"out": {}}))

    assert run["status"] == "completed", run["result"]
    assert len(run["result"]["node_results"]["loop"]["outputs"]["results"]) == 2
    assert len(_stored(store, "node_error", "broken")) == 2


@pytest.mark.asyncio
async def test_an_error_while_the_checkpoint_is_put_back_is_a_failure_of_the_resumed_step(tmp_path: Path) -> None:
    artifact = tmp_path / "cp.json"
    artifact.write_text(json.dumps({"version": "1.0", "data": "kept"}), encoding="utf-8")
    checkpoint = {"node_id": "cp", "node_type": "checkpoint", "checkpoint_path": str(artifact)}
    workflow = {
        "nodes": [_node("cp", "checkpoint"), _node("behind")],
        "edges": [_link("cp", "passthrough", "behind")],
    }

    def emit(event: str, _data: dict[str, Any]) -> None:
        if event == "node_resume":
            raise ConnectionError("the listener is gone")

    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())
    before = time.time()

    result = await executor.execute("run", workflow, options={"resume_checkpoint": checkpoint}, emit=emit)

    assert result["status"] == "failed"
    assert result["node_results"]["cp"]["status"] == "failed"
    assert result["node_results"]["behind"]["status"] == "skipped_cancelled"
    record = _recorded(tmp_path)["nodes"]["cp"]
    assert "the listener is gone" in record["error"]
    assert before <= record["started_at"] <= time.time()


@pytest.mark.asyncio
async def test_a_body_step_that_cannot_start_is_reported_once(
    tmp_path: Path, engine: tuple[RunQueue, RunStore, Events]
) -> None:
    queue, store, events = engine
    in_the_way = tmp_path / "runs" / "run" / "loop" / "iterations" / "0001" / "work"
    in_the_way.parent.mkdir(parents=True)
    in_the_way.write_text("in the way", encoding="utf-8")

    run = await _run(
        queue,
        [_node("loop", "foreach", params={"items": ["a"]}), _node("work")],
        [_link("loop", "iteration", "work"), _link("work", "out", "loop", "body_result")],
    )

    assert run["status"] == "failed"
    assert len(_of(events, "node_error", "work")) == len(_stored(store, "node_error", "work")) == 1
