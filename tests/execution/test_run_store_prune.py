"""Stored runs are user data: nothing is deleted unless retention is set, and old runs stay reachable."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bionodulo.api.routes import router
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore


class _Executor:
    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir

    async def execute(self, **_: Any) -> dict[str, Any]:
        return {"status": "completed"}


def _fill(store: RunStore, count: int, *, status: str = "completed", first: int = 0, events: int = 2) -> None:
    for number in range(first, first + count):
        run_id = f"run-{number:04d}"
        store.upsert({
            "run_id": run_id, "status": status, "workflow": {"id": f"wf-{number}", "nodes": []},
            "metadata": {"name": f"Run {number}"}, "created_at": 1_000.0 + number, "finished_at": 1_001.0 + number,
        })
        for _ in range(events):
            store.append_event(run_id, "queue_finish", {"status": status})


def _rows(db: Path, table: str) -> int:
    with sqlite3.connect(db) as connection:
        return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def _backups(db: Path) -> list[Path]:
    return sorted(db.parent.glob(f"{db.name}.pre-prune-*.bak"))


@pytest.mark.asyncio
async def test_by_default_recovery_deletes_no_run_and_every_run_stays_listable(tmp_path: Path) -> None:
    db = tmp_path / "runs.db"
    store = RunStore(db)
    _fill(store, 500)
    queue = RunQueue(executor=_Executor(tmp_path), store=store, max_history=100)
    try:
        summary = queue.recover()

        assert summary["restored"] == 100
        assert len(queue.list_history()) == 100
        assert _rows(db, "runs") == 500 and _rows(db, "run_events") == 1000
        assert _backups(db) == []
        listed: list[str] = []
        offset = 0
        while True:
            page, has_more = await queue.list_summaries(limit=150, offset=offset)
            listed += [run["run_id"] for run in page]
            offset += len(page)
            if not has_more:
                break
        assert listed == [f"run-{number:04d}" for number in range(499, -1, -1)]
        # The oldest run left memory at start-up and is read from the store.
        oldest = queue.get_run("run-0000")
        assert oldest is not None and oldest["status"] == "completed" and oldest["workflow"]["id"] == "wf-0"
        assert queue.classify("run-0000") == "terminal"
        assert len(queue.get_run_events("run-0000") or []) == 2
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
async def test_retention_keeps_the_newest_runs_deletes_their_events_and_backs_up_once(tmp_path: Path) -> None:
    db = tmp_path / "runs.db"
    store = RunStore(db)
    _fill(store, 500)
    queue = RunQueue(executor=_Executor(tmp_path), store=store, retention=100)
    try:
        queue.recover()

        assert _rows(db, "runs") == 100
        assert _rows(db, "run_events") == 200
        assert queue.get_run("run-0399") is None
        assert queue.get_run("run-0400") is not None
        (backup,) = _backups(db)
        # The copy holds everything as it was before the prune.
        assert _rows(backup, "runs") == 500 and _rows(backup, "run_events") == 1000

        # A finished run beyond the limit is pruned when it leaves memory,
        # and no second backup is written.
        await queue.submit({"nodes": [], "edges": []}, run_id="fresh")
        await asyncio.wait_for(queue.drain(), timeout=10)
        assert _rows(db, "runs") == 100
        assert queue.get_run("run-0400") is None and queue.get_run("fresh") is not None
        assert _backups(db) == [backup]
        assert len(queue.list_history()) == 100
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
async def test_recovery_keeps_old_pending_runs_whatever_the_history_size(tmp_path: Path) -> None:
    db = tmp_path / "runs.db"
    store = RunStore(db)
    _fill(store, 1, status="pending", first=0)
    _fill(store, 300, first=1)
    executor = _Executor(tmp_path)
    executor.settings = SimpleNamespace(execution=SimpleNamespace(on_interrupt="auto_resume"))
    queue = RunQueue(executor=executor, store=store, max_history=5)
    try:
        loaded = store.load_for_recovery(5)
        # The finished runs in the order they finished, then the unfinished one.
        assert [record["run_id"] for record in loaded] == [*[f"run-{n:04d}" for n in range(296, 301)], "run-0000"]

        summary = queue.recover()
        await asyncio.wait_for(queue.drain(), timeout=10)

        # Older than every finished run kept in memory, and still started again.
        assert summary["requeued"] == ["run-0000"]
        assert queue.get_run("run-0000")["status"] == "completed"
        assert _rows(db, "runs") == 301
    finally:
        await queue.shutdown()



def test_retention_keeps_the_runs_that_finished_last_not_the_runs_created_last(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")
    store.upsert({"run_id": "long", "status": "completed", "workflow": {}, "created_at": 1.0, "finished_at": 50.0})
    for number in range(3):
        store.upsert({
            "run_id": f"short{number}", "status": "completed", "workflow": {},
            "created_at": 2.0 + number, "finished_at": 10.0 + number,
        })
        store.append_event(f"short{number}", "queue_finish", {"status": "completed"})
    store.append_event("long", "queue_finish", {"status": "completed"})

    assert store.prune(2) == 2

    assert store.get("long") is not None and len(store.get_events("long")) == 1
    assert store.get("short2") is not None
    assert store.get("short0") is None and store.get("short1") is None
    # Start-up loads the same runs, in the order they finished.
    assert [record["run_id"] for record in store.load_for_recovery(2)] == ["short2", "long"]
    store.close()


class _HeldExecutor(_Executor):
    """Holds the run named ``long`` until released; every other run ends at once."""

    def __init__(self, workspace_dir: Path) -> None:
        super().__init__(workspace_dir)
        self.release = asyncio.Event()

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        if kwargs["run_id"] == "long":
            await self.release.wait()
        return {"status": "completed"}


@pytest.mark.asyncio
async def test_a_long_run_created_first_and_finished_last_stays_in_memory_and_on_disk(tmp_path: Path) -> None:
    db = tmp_path / "runs.db"
    store = RunStore(db)
    executor = _HeldExecutor(tmp_path)
    queue = RunQueue(executor=executor, store=store, max_concurrent=2, retention=2)
    try:
        await queue.submit({"nodes": [], "edges": []}, run_id="long")
        for number in range(3):
            await queue.submit({"nodes": [], "edges": []}, run_id=f"short{number}")
            for _ in range(500):
                if (queue.get_run(f"short{number}") or {}).get("status") == "completed":
                    break
                await asyncio.sleep(0.01)
            assert queue.get_run(f"short{number}")["status"] == "completed"
        executor.release.set()
        await asyncio.wait_for(queue.drain(), timeout=10)

        history = [run["run_id"] for run in queue.list_history()]
        stored = [run["run_id"] for run in store.load_for_recovery(10)]
        assert history == ["long", "short2"]
        assert sorted(stored) == sorted(history)
        assert store.get_events("long")
    finally:
        await queue.shutdown()

    # Shutting the queue down closed the store; a restart opens runs.db again.
    restarted = RunQueue(executor=_Executor(tmp_path), store=RunStore(db), retention=2)
    try:
        restarted.recover()
        assert [run["run_id"] for run in restarted.list_history()] == ["long", "short2"]
        assert _rows(db, "runs") == 2
    finally:
        await restarted.shutdown()

def test_deleting_runs_deletes_their_events(tmp_path: Path) -> None:
    db = tmp_path / "runs.db"
    store = RunStore(db)
    _fill(store, 3)
    _fill(store, 1, status="running", first=3)

    store.delete("run-0000")
    assert store.get("run-0000") is None and store.get_events("run-0000") == []
    assert store.clear_terminal() == 2
    assert _rows(db, "runs") == 1 and _rows(db, "run_events") == 2
    assert store.get("run-0003") is not None
    store.close()


def test_event_numbers_continue_after_a_restart_and_after_a_delete(tmp_path: Path) -> None:
    db = tmp_path / "runs.db"
    store = RunStore(db)
    assert [store.append_event("r", "tick", {}) for _ in range(3)] == [1, 2, 3]
    store.close()

    reopened = RunStore(db)
    assert reopened.append_event("r", "tick", {}) == 4
    reopened.delete("r")
    assert reopened.append_event("r", "tick", {}) == 1
    reopened.close()


def test_a_run_outside_the_in_memory_window_is_served_by_the_api(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")
    _fill(store, 20)
    queue = RunQueue(executor=_Executor(tmp_path), store=store, max_history=5)
    queue.recover()
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.state.run_queue = queue
    app.state.settings = SimpleNamespace(project_root=tmp_path)
    client = TestClient(app)

    assert "run-0001" not in {entry["run_id"] for entry in client.get("/api/history").json()["history"]}
    detail = client.get("/api/runs/run-0001")
    assert detail.status_code == 200 and detail.json()["workflow_name"] == "Run 1"
    events = client.get("/api/runs/run-0001/events").json()
    assert [event["type"] for event in events["events"]] == ["queue_finish", "queue_finish"]
    assert client.post("/api/queue/run-0001/cancel").json() == {"run_id": "run-0001", "status": "already_finished"}
    assert client.post("/api/runs/run-0001/retry").status_code == 200
    assert client.delete("/api/history/run-0001").json()["status"] == "deleted"
    assert client.get("/api/runs/run-0001").status_code == 404
