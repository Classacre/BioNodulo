from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from bionodulo.api.routes import router
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore


def _store(tmp_path: Path, runs: dict[str, list[str]]) -> RunStore:
    """A store holding finished runs, each with events of the given types."""
    store = RunStore(tmp_path / "runs.db")
    for created, (run_id, event_types) in enumerate(runs.items()):
        store.upsert({"run_id": run_id, "status": "completed", "workflow": {}, "created_at": float(created)})
        for event_type in event_types:
            store.append_event(run_id, event_type, {})
    return store


def _client(queue: RunQueue) -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.state.run_queue = queue
    return TestClient(app)


def test_run_events_endpoint_returns_ordered_events(fake_run_queue, tmp_path: Path) -> None:
    queue = fake_run_queue(store=_store(tmp_path, {"run-1": ["queue_submit", "queue_finish"]}))

    response = _client(queue).get("/api/runs/run-1/events")

    assert response.status_code == 200
    body = response.json()
    assert body["run_id"] == "run-1"
    assert body["event_count"] == 2
    assert [event["seq"] for event in body["events"]] == [1, 2]
    assert [event["type"] for event in body["events"]] == ["queue_submit", "queue_finish"]


def test_run_events_endpoint_limits_results(fake_run_queue, tmp_path: Path) -> None:
    queue = fake_run_queue(store=_store(tmp_path, {"r": ["tick"] * 5}))

    body = _client(queue).get("/api/runs/r/events?limit=2").json()

    assert [event["seq"] for event in body["events"]] == [4, 5]
    assert body["event_count"] == 2


def test_run_events_endpoint_404_for_unknown_run(fake_run_queue, tmp_path: Path) -> None:
    response = _client(fake_run_queue(store=_store(tmp_path, {}))).get("/api/runs/nope/events")

    assert response.status_code == 404
