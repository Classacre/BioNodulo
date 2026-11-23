"""The event hub never loses the end of a run, and the event names are declared once."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any

import pytest

from bionodulo.core.events import EventHub
from bionodulo.execution import events
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore


def _drain(queue: asyncio.Queue[Any]) -> list[Any]:
    taken = []
    while not queue.empty():
        taken.append(queue.get_nowait())
    return taken


@pytest.mark.asyncio
async def test_a_flood_of_log_lines_never_evicts_the_end_of_a_run() -> None:
    hub = EventHub(queue_size=10)
    queue = hub.subscribe()

    hub.publish(events.QUEUE_START, {"run_id": "r"})
    for index in range(50):
        hub.publish(events.LOG, {"run_id": "r", "message": f"line {index}"})
        if index == 20:
            hub.publish(events.RUN_COMPLETE, {"run_id": "r", "status": "completed"})
            hub.publish(events.QUEUE_FINISH, {"run_id": "r", "status": "completed"})
    received = _drain(queue)

    types = [event.type for event in received]
    assert len(received) == 10
    assert types[:3] == [events.QUEUE_START, events.RUN_COMPLETE, events.QUEUE_FINISH]
    assert events.RESYNC not in types
    # The log lines that made room were the oldest ones.
    assert [event.data["message"] for event in received[3:]] == [f"line {index}" for index in range(43, 50)]


@pytest.mark.asyncio
async def test_overflow_without_droppable_events_leaves_one_resync() -> None:
    hub = EventHub(queue_size=5)
    queue = hub.subscribe()

    for index in range(12):
        hub.publish(events.NODE_START, {"run_id": "r", "node_id": f"n{index}"})
    received = _drain(queue)

    types = [event.type for event in received]
    assert types.count(events.RESYNC) == 1
    # Everything published after the last overflow is still there, after the marker.
    assert types[0] == events.RESYNC
    assert [event.data["node_id"] for event in received[1:]] == ["n9", "n10", "n11"]


@pytest.mark.asyncio
async def test_an_event_published_from_another_thread_is_delivered() -> None:
    hub = EventHub()
    queue = hub.subscribe()

    thread = threading.Thread(target=hub.publish, args=(events.LOG, {"message": "from a worker"}), kwargs={"source": "t"})
    thread.start()
    thread.join()
    event = await asyncio.wait_for(queue.get(), timeout=5)

    assert (event.type, event.data, event.source) == (events.LOG, {"message": "from a worker"}, "t")


@pytest.mark.asyncio
async def test_an_event_published_from_a_private_event_loop_is_delivered_on_the_owner_loop() -> None:
    hub = EventHub()
    queue = hub.subscribe()

    async def node_body() -> None:
        hub.publish(events.PREVIEW, {"path": "plot.png"})

    # A node that is async but never awaits runs in its own loop on a worker thread.
    await asyncio.to_thread(asyncio.run, node_body())
    event = await asyncio.wait_for(queue.get(), timeout=5)

    assert event.type == events.PREVIEW


@pytest.mark.asyncio
async def test_publishing_without_subscribers_and_after_unsubscribing_delivers_nothing() -> None:
    hub = EventHub()
    hub.publish(events.LOG, {"message": "nobody listens"})
    queue = hub.subscribe()
    hub.unsubscribe(queue)

    hub.publish(events.LOG, {"message": "too late"})

    assert queue.empty()


def test_the_event_sets_are_made_of_declared_names() -> None:
    declared = {value for name, value in vars(events).items() if name.isupper() and isinstance(value, str)}
    for group in (events.RUN_TERMINAL_EVENTS, events.NODE_TERMINAL_EVENTS, events.DURABLE_EVENTS, events.DROPPABLE_EVENTS):
        assert group <= declared
    # Nothing that ends a run or a node may be dropped for a slow client.
    assert not events.DROPPABLE_EVENTS & (events.RUN_TERMINAL_EVENTS | events.NODE_TERMINAL_EVENTS)
    assert events.PROTOCOL_VERSION == 1


class _Done:
    RETURN_NAMES = ("done",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any = None, **_: Any) -> dict[str, Any]:
        context.log("info", "working")
        return {"outputs": {"done": "ok"}}


class _Fails:
    RETURN_NAMES = ("done",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any = None, **_: Any) -> dict[str, Any]:
        raise RuntimeError("reference genome missing\nsecond line of the traceback")


class _Registry:
    def get(self, node_type: str) -> Any:
        return {"done": _Done, "fails": _Fails}.get(node_type)

    def object_info(self, node_type: str | None = None) -> Any:
        data = {name: {"display_name": name, "category": "Test", "return_names": ["done"]} for name in ("done", "fails")}
        return data if node_type is None else data.get(node_type)


@pytest.mark.asyncio
async def test_queued_runs_publish_timestamps_and_name_the_failed_node(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")
    published: list[tuple[str, dict[str, Any]]] = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry())
    queue = RunQueue(executor=executor, store=store, emit=lambda event, data: published.append((event, data)))
    try:
        await queue.submit({"nodes": [{"id": "a", "type": "done"}], "edges": []}, run_id="ok")
        await queue.submit({"nodes": [{"id": "a", "type": "done"}, {"id": "b", "type": "fails"}], "edges": []}, run_id="bad")
        await asyncio.wait_for(queue.drain(), timeout=30)
        stored_types = {event["type"] for run_id in ("ok", "bad") for event in store.get_events(run_id)}
    finally:
        await queue.shutdown()

    run_events = [(event, data) for event, data in published if event != events.QUEUE_STATE]
    # Every event about a run says when the server saw it.
    for event, data in run_events:
        if data.get("run_id"):
            assert data.get("timestamp"), event
    finishes = {data["run_id"]: data for event, data in published if event == events.QUEUE_FINISH}
    assert finishes["ok"]["status"] == "completed"
    assert "failed_node_id" not in finishes["ok"]
    assert finishes["bad"]["status"] == "failed"
    assert finishes["bad"]["failed_node_id"] == "b"
    assert finishes["bad"]["error_line"] == "reference genome missing"
    # The durable log holds only names declared durable.
    assert stored_types <= events.DURABLE_EVENTS
    assert {events.QUEUE_SUBMIT, events.QUEUE_START, events.QUEUE_FINISH, events.NODE_START} <= stored_types
