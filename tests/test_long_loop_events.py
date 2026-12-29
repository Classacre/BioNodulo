"""The stored event list of a run with a long loop still says how the run began.

The list holds a limited number of events. A loop writes two per step and pass,
so it could push out everything before it: when the run was submitted, when it
started, its first steps. The events from inside a step make room first.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution import run_store
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RUN_EVENT_RETENTION, RunStore
from tests.execution.test_retry_resume_coverage import Registry, _link, _node


@pytest.fixture()
def store(tmp_path: Path) -> Iterator[RunStore]:
    opened = RunStore(tmp_path / "runs.db")
    yield opened
    opened.close()


def _begin(store: RunStore) -> list[int]:
    """queue_submit, queue_start and five events of the run's own steps."""
    seqs = [store.append_event("run", "queue_submit", {"status": "pending"})]
    seqs.append(store.append_event("run", "queue_start", {"status": "running"}))
    for number in range(5):
        seqs.append(store.append_event("run", "node_start", {"node_id": f"n{number}", "scope": "outer"}))
    return seqs


def _inside(number: int, scope: str = "loop_body", scoped_id: str = "loop@{:04d}/work") -> dict[str, Any]:
    return {"node_id": "work", "scope": scope, "scoped_id": scoped_id.format(number)}


@pytest.mark.parametrize(
    ("scope", "scoped_id"),
    [
        ("loop_body", "loop@{:04d}/work"),
        ("try_catch", "guard@try-{}/work"),
        ("subgraph", "sub/work{}"),
        ("loop_body", "sub/loop@{:04d}/work"),
    ],
    ids=["a loop", "a try/catch", "a subgraph", "a loop in a subgraph"],
)
def test_the_beginning_stays_and_the_oldest_events_from_inside_a_step_go(
    store: RunStore, scope: str, scoped_id: str
) -> None:
    own = _begin(store)
    inside = [store.append_event("run", "node_start", _inside(number, scope, scoped_id)) for number in range(1200)]
    own.append(store.append_event("run", "node_finished", {"node_id": "last", "scope": "outer"}))

    events = store.get_events("run")

    assert len(events) == store.event_count("run") == RUN_EVENT_RETENTION
    assert [event["seq"] for event in events] == [*own[:-1], *inside[-(RUN_EVENT_RETENTION - len(own)):], own[-1]]
    assert events[0]["type"] == "queue_submit"


def test_a_run_with_no_event_from_inside_a_step_keeps_its_newest(store: RunStore) -> None:
    for number in range(RUN_EVENT_RETENTION + 5):
        store.append_event("run", "node_start", {"node_id": f"n{number}"})

    events = store.get_events("run")

    assert [event["seq"] for event in events] == list(range(6, RUN_EVENT_RETENTION + 6))


def test_an_event_of_a_pass_does_not_replace_one_of_the_run_s_own(store: RunStore) -> None:
    for number in range(RUN_EVENT_RETENTION):
        store.append_event("run", "node_start", {"node_id": f"n{number}", "scope": "outer"})

    of_the_pass = store.append_event("run", "node_start", _inside(1))
    own = store.append_event("run", "queue_finish", {"status": "completed"})

    seqs = [event["seq"] for event in store.get_events("run")]
    assert of_the_pass not in seqs
    assert seqs == [*range(2, RUN_EVENT_RETENTION + 1), own]


def test_a_payload_the_database_cannot_read_as_json_is_stored_and_makes_room_like_any(store: RunStore) -> None:
    for number in range(RUN_EVENT_RETENTION + 5):
        store.append_event("run", "tick", {"n": float("nan"), "number": number})
    store.append_event("run", "tick", ["no", "object"])
    store.append_event("run", "node_start", _inside(1))

    events = store.get_events("run")

    assert len(events) == RUN_EVENT_RETENTION
    assert events[-1]["payload"] == ["no", "object"]
    assert events[0]["payload"]["number"] == 6


def test_a_store_opened_again_during_the_loop_goes_on_by_the_same_rule(tmp_path: Path) -> None:
    path = tmp_path / "runs.db"
    first = RunStore(path)
    own = _begin(first)
    for number in range(1100):
        first.append_event("run", "node_start", _inside(number))
    first.close()

    second = RunStore(path)
    try:
        last = [second.append_event("run", "node_start", _inside(number)) for number in range(1100, 1200)][-1]
        events = second.get_events("run")
        assert last == len(own) + 1200
        assert len(events) == RUN_EVENT_RETENTION
        assert [event["seq"] for event in events[: len(own)]] == own
        assert [event["seq"] for event in events[len(own):]] == list(
            range(last - (RUN_EVENT_RETENTION - len(own)) + 1, last + 1)
        )
    finally:
        second.close()


@pytest.mark.asyncio
async def test_a_real_loop_leaves_the_beginning_and_the_end_of_its_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: RunStore
) -> None:
    monkeypatch.setattr(run_store, "RUN_EVENT_RETENTION", 100)
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())
    queue = RunQueue(executor=executor, store=store)
    workflow = {
        "name": "long loop",
        "nodes": [_node("loop", "foreach", params={"items": [str(item) for item in range(60)]}), _node("work")],
        "edges": [_link("loop", "iteration", "work"), _link("work", "out", "loop", "body_result")],
    }
    try:
        await queue.submit(workflow, run_id="run")
        await queue.drain()
        events = queue.get_run_events("run")
    finally:
        await queue.shutdown()

    assert events is not None and len(events) == 100
    assert [event["type"] for event in events[:3]] == ["queue_submit", "queue_start", "node_start"]
    assert events[2]["payload"]["node_id"] == "loop"
    assert [event["type"] for event in events[-2:]] == ["node_finished", "queue_finish"]
    inside = [event["payload"] for event in events if event["payload"].get("scope") == "loop_body"]
    assert len(inside) == 100 - 5
    assert inside[-1]["iteration"] == 60
