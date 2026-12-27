"""The run log and run records report what the run recorded, not request-time guesses."""

from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.execution.engine import node_runner
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import NODE_ERROR_MAX_CHARS, RunQueue
from bionodulo.execution.run_store import RunStore

FAILED_REASON = "Source not found: X"


def _write_run(root: Path, run_id: str, *, nodes: dict[str, Any], status: str = "failed") -> Path:
    run_dir = root / "runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "run_metadata.json").write_text(
        json.dumps({"run_id": run_id, "status": status, "nodes": nodes}), encoding="utf-8"
    )
    return run_dir


def _failed_run(root: Path, run_id: str) -> Path:
    run_dir = _write_run(
        root,
        run_id,
        nodes={
            "a": {"type": "string_primitive", "status": "completed", "cache_key": "k" * 64},
            "b": {
                "type": "input_file",
                "status": "failed",
                "cache_key": None,
                "error": f"Execution failed for b: {FAILED_REASON}",
            },
        },
    )
    (run_dir / "a").mkdir()
    (run_dir / "a" / "stdout.log").write_text("hello from a\n", encoding="utf-8")
    (run_dir / "b").mkdir()
    (run_dir / "b" / "stderr.log").write_text("could not open X\n", encoding="utf-8")
    return run_dir


def _age_tree(path: Path, seconds: float) -> float:
    """Move every modification time under *path* back by *seconds*; returns the new time."""
    then = time.time() - seconds
    for child in sorted(path.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        os.utime(child, (then, then))
    os.utime(path, (then, then))
    return then


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


def _times(body: dict[str, Any]) -> list[str]:
    stamps = [entry["timestamp"] for entry in body["logs"]]
    stamps += [body["started_at"], body["finished_at"]]
    return stamps


class _FakeQueue:
    """The two queue reads the log endpoint uses, with recorded times."""

    def __init__(self, record: dict[str, Any] | None, events: list[dict[str, Any]]) -> None:
        self.record = record
        self.events = events

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        return self.record

    def get_run_events(self, run_id: str, limit: int = 1000) -> list[dict[str, Any]]:
        return self.events

    async def shutdown(self) -> None:
        return None


def test_failed_node_line_carries_the_stored_reason(monkeypatch, tmp_path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    _failed_run(tmp_path, "run_failed")

    with TestClient(create_app()) as client:
        body = client.get("/api/runs/run_failed/logs").json()

    failed = [line for line in body["logs"] if line["node_id"] == "b" and line["stream"] == "event"]
    assert failed == [
        {
            "node_id": "b",
            "level": "error",
            "message": f"Node failed: {FAILED_REASON}",
            "timestamp": failed[0]["timestamp"],
            "stream": "event",
            "status": "failed",
            "error": FAILED_REASON,
        }
    ]
    completed = [line for line in body["logs"] if line["node_id"] == "a" and line["stream"] == "event"]
    assert [(line["level"], line["message"], line["status"]) for line in completed] == [
        ("info", "Node completed", "completed")
    ]
    assert body["status"] == "failed"
    assert body["logs"][-1]["message"] == "Workflow failed"


@pytest.mark.parametrize(
    ("folder", "shown"), [("a-run2", "hello from the second run of a"), ("../other", "hello from a"), (None, "hello from a")]
)
def test_the_log_comes_from_the_folder_the_step_worked_in(monkeypatch, tmp_path, folder: str | None, shown: str) -> None:
    """The folder with the step's own name can hold the files of an older result."""
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    run_dir = _failed_run(tmp_path, "run_failed")
    for place, text in ((run_dir / "a-run2", "hello from the second run of a\n"), (tmp_path / "runs" / "other", "secret\n")):
        place.mkdir()
        (place / "stdout.log").write_text(text, encoding="utf-8")
    metadata = json.loads((run_dir / "run_metadata.json").read_text(encoding="utf-8"))
    metadata["nodes"]["a"]["folder"] = folder
    (run_dir / "run_metadata.json").write_text(json.dumps(metadata), encoding="utf-8")

    with TestClient(create_app()) as client:
        body = client.get("/api/runs/run_failed/logs").json()

    assert [line["message"] for line in body["logs"] if line["stream"] == "stdout"] == [shown]


def test_the_log_says_from_which_checkpoint_the_run_went_on(monkeypatch, tmp_path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    run_dir = _write_run(tmp_path, "run_notes", nodes={"a": {"type": "string_primitive", "status": "completed"}})
    (run_dir / "a").mkdir()
    record = json.loads((run_dir / "run_metadata.json").read_text(encoding="utf-8"))
    record["start_notes"] = [{"level": "warn", "message": "Does not go on from there"}, {"level": "info", "message": "Goes on"}]
    (run_dir / "run_metadata.json").write_text(json.dumps(record), encoding="utf-8")

    with TestClient(create_app()) as client:
        lines = client.get("/api/runs/run_notes/logs").json()["logs"]

    assert [(line["node_id"], line["level"], line["message"]) for line in lines[1:4]] == [
        ("engine", "warn", "Does not go on from there"), ("engine", "info", "Goes on"), ("a", "info", "Node completed"),
    ]  # fmt: skip


def test_reason_without_the_engine_prefix_is_kept_whole(monkeypatch, tmp_path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    # A node that failed before it had a directory still reports why.
    _write_run(
        tmp_path,
        "run_inputs",
        nodes={"c": {"type": "debug", "status": "failed", "error": "Input resolution failed for c: boom"}},
    )

    with TestClient(create_app()) as client:
        body = client.get("/api/runs/run_inputs/logs").json()

    line = next(entry for entry in body["logs"] if entry["node_id"] == "c")
    assert line["level"] == "error"
    assert line["error"] == "Input resolution failed for c: boom"
    assert line["message"] == "Node failed: Input resolution failed for c: boom"


def test_timestamps_come_from_the_run_not_the_request(monkeypatch, tmp_path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    run_dir = _failed_run(tmp_path, "run_old")
    then = _age_tree(run_dir, 3600)

    with TestClient(create_app()) as client:
        first = client.get("/api/runs/run_old/logs").json()
        time.sleep(1.1)
        second = client.get("/api/runs/run_old/logs").json()

    assert first == second
    now = time.time()
    for stamp in _times(first):
        assert stamp is not None
        moment = datetime.fromisoformat(stamp).timestamp()
        assert abs(moment - now) > 300, stamp
        assert abs(moment - then) < 5, stamp


def test_node_lines_use_recorded_event_times_and_order(monkeypatch, tmp_path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    run_dir = _write_run(
        tmp_path,
        "run_events",
        nodes={
            # Listed in the opposite order of execution on purpose.
            "b": {"type": "input_file", "status": "failed", "error": f"Execution failed for b: {FAILED_REASON}"},
            "a": {"type": "string_primitive", "status": "completed"},
        },
    )
    (run_dir / "a").mkdir()
    (run_dir / "b").mkdir()
    t0 = 1_780_000_000.0
    events = [
        {"seq": 1, "ts": t0, "type": "queue_start", "payload": {"status": "running"}},
        {"seq": 2, "ts": t0 + 1, "type": "node_start", "payload": {"node_id": "a"}},
        # An inner node of a subgraph that reuses the id "a" must not move a.
        {"seq": 3, "ts": t0 + 2, "type": "node_finished", "payload": {"node_id": "a", "subgraph_path": "sg"}},
        {"seq": 4, "ts": t0 + 5, "type": "node_finished", "payload": {"node_id": "a"}},
        {"seq": 5, "ts": t0 + 6, "type": "node_start", "payload": {"node_id": "b"}},
        {"seq": 6, "ts": t0 + 7, "type": "node_error", "payload": {"node_id": "b", "error": "x"}},
        {"seq": 7, "ts": t0 + 9, "type": "queue_finish", "payload": {"status": "failed"}},
    ]

    with TestClient(create_app()) as client:
        client.app.state.run_queue = _FakeQueue(None, events)
        body = client.get("/api/runs/run_events/logs").json()

    event_lines = [(line["node_id"], line["timestamp"]) for line in body["logs"] if line["stream"] == "event"]
    assert event_lines == [
        ("engine", _iso(t0)),
        ("a", _iso(t0 + 5)),
        ("b", _iso(t0 + 7)),
        ("engine", _iso(t0 + 9)),
    ]
    assert body["started_at"] == _iso(t0)
    assert body["finished_at"] == _iso(t0 + 9)


def test_failed_attempts_stand_with_their_step(monkeypatch, tmp_path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    run_dir = _write_run(tmp_path, "run_tries", nodes={"b": {"type": "filter_rows", "status": "completed"}}, status="completed")
    (run_dir / "b").mkdir()
    t0 = 1_780_000_000.0
    retry = {"node_id": "b", "attempt": 2, "max_attempts": 3, "error": "no such column", "delay_seconds": 3.0}
    events = [
        {"seq": 1, "ts": t0, "type": "node_start", "payload": {"node_id": "b"}},
        {"seq": 2, "ts": t0 + 1, "type": "node_retry", "payload": retry},
        # A step of a subgraph that reuses the id is another step.
        {"seq": 3, "ts": t0 + 2, "type": "node_retry", "payload": {**retry, "subgraph_path": "sg"}},
        {"seq": 4, "ts": t0 + 5, "type": "node_finished", "payload": {"node_id": "b"}},
    ]

    with TestClient(create_app()) as client:
        client.app.state.run_queue = _FakeQueue(None, events)
        body = client.get("/api/runs/run_tries/logs").json()

    assert [line for line in body["logs"] if "Attempt" in line["message"]] == [{
        "node_id": "b",
        "level": "warn",
        "message": "Attempt 1 of 3 failed, tried again 3 s later: no such column",
        "stream": "event",
        "timestamp": _iso(t0 + 1),
    }]


def test_run_record_times_and_status_win(monkeypatch, tmp_path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    _failed_run(tmp_path, "run_record")
    record = {"run_id": "run_record", "status": "cancelled", "started_at": 1_780_000_100.0, "finished_at": 1_780_000_160.0}

    with TestClient(create_app()) as client:
        client.app.state.run_queue = _FakeQueue(record, [])
        body = client.get("/api/runs/run_record/logs").json()

    assert body["status"] == "cancelled"
    assert body["started_at"] == _iso(1_780_000_100.0)
    assert body["finished_at"] == _iso(1_780_000_160.0)
    assert body["logs"][0]["timestamp"] == _iso(1_780_000_100.0)
    assert body["logs"][-1] == {
        "node_id": "engine",
        "level": "info",
        "message": "Workflow cancelled",
        "timestamp": _iso(1_780_000_160.0),
        "stream": "event",
    }


def test_run_in_progress_has_no_finish_line(monkeypatch, tmp_path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    (tmp_path / "runs" / "run_live").mkdir(parents=True)
    record = {"run_id": "run_live", "status": "running", "started_at": 1_780_000_000.0, "finished_at": None}

    with TestClient(create_app()) as client:
        client.app.state.run_queue = _FakeQueue(record, [])
        body = client.get("/api/runs/run_live/logs").json()

    assert body["status"] == "running"
    assert body["finished_at"] is None
    assert [line["message"] for line in body["logs"]] == ["Workflow started (0 nodes)"]


# ---------------------------------------------------------------------------
# Engine records that the log reads
# ---------------------------------------------------------------------------


class _EchoNode:
    RETURN_NAMES = ("default",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        return {"outputs": {"default": "ok"}}


class _Registry:
    def get(self, node_type: str) -> Any:
        return {"echo": _EchoNode}.get(node_type)


def _settings() -> SimpleNamespace:
    return SimpleNamespace(
        execution=SimpleNamespace(max_workers=1, env_isolation="off", content_hashing="off", on_interrupt="manual"),
        api_secrets={},
    )


@pytest.mark.asyncio
async def test_executor_records_durable_node_start(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")
    executor = WorkflowExecutor(
        workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry(), settings=_settings(), run_store=store
    )
    result = await executor.execute(
        run_id="run-start", workflow={"nodes": [{"id": "only", "type": "echo"}], "edges": []}, force=True
    )

    assert result["status"] == "completed"
    types = [(event["type"], event["payload"].get("node_id")) for event in store.get_events("run-start")]
    assert types.index(("node_start", "only")) < types.index(("node_finished", "only"))
    store.close()


@pytest.mark.asyncio
async def test_input_resolution_failure_is_stored_in_run_metadata(tmp_path: Path, monkeypatch) -> None:
    executor = WorkflowExecutor(
        workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry(), settings=_settings()
    )

    def _fail(*_: Any, **__: Any) -> dict[str, Any]:
        raise ValueError("upstream value missing")

    monkeypatch.setattr(node_runner, "resolve_inputs", _fail)
    result = await executor.execute(
        run_id="run-inputs", workflow={"nodes": [{"id": "only", "type": "echo"}], "edges": []}, force=True
    )

    assert result["status"] == "failed"
    stored = json.loads((tmp_path / "runs" / "run-inputs" / "run_metadata.json").read_text(encoding="utf-8"))
    entry = dict(stored["nodes"]["only"])
    # The node's own times are kept with it, so the run log survives pruning.
    assert entry.pop("started_at") <= entry.pop("finished_at")
    assert entry == {
        "type": "echo",
        "status": "failed",
        "cache_key": None,
        "error": "Input resolution failed for only: upstream value missing",
    }


@pytest.mark.asyncio
async def test_history_node_statuses_carry_type_and_reason() -> None:
    long_reason = "Execution failed for b: " + "x" * (NODE_ERROR_MAX_CHARS * 2)

    class _Executor:
        async def execute(self, **_: Any) -> dict[str, Any]:
            return {
                "status": "failed",
                "metadata": {
                    "nodes": {
                        "a": {"type": "string_primitive", "status": "completed"},
                        "b": {"type": "input_file", "status": "failed", "error": long_reason},
                    }
                },
            }

    queue = RunQueue(executor=_Executor(), max_concurrent=1)
    try:
        await queue.submit({"nodes": [], "edges": []}, run_id="history-run")
        await asyncio.wait_for(queue.drain(), timeout=5.0)
        entry = queue.list_history()[0]
        detail = queue.get_run("history-run")
    finally:
        await queue.shutdown()

    for record in (entry, detail):
        assert record is not None
        assert record["node_statuses"] == [
            {"node_id": "a", "status": "completed", "type": "string_primitive"},
            {"node_id": "b", "status": "failed", "type": "input_file", "error": long_reason[:NODE_ERROR_MAX_CHARS]},
        ]


@pytest.mark.asyncio
async def test_run_records_name_the_workflow_they_were_submitted_from() -> None:
    release = asyncio.Event()

    class _Executor:
        async def execute(self, **_: Any) -> dict[str, Any]:
            await release.wait()
            return {"status": "completed", "metadata": {"nodes": {}}}

    queue = RunQueue(executor=_Executor(), max_concurrent=1)
    try:
        await queue.submit({"id": "wf-open", "nodes": [], "edges": []}, run_id="mine")
        await queue.submit({"nodes": [], "edges": []}, run_id="agent")
        for _ in range(100):
            if "mine" in queue._running:
                break
            await asyncio.sleep(0.01)
        state = queue.queue_state()
        assert [(run["run_id"], run["workflow_id"]) for run in state["running"]] == [("mine", "wf-open")]
        assert [(run["run_id"], run["workflow_id"]) for run in state["pending"]] == [("agent", None)]
        release.set()
        await asyncio.wait_for(queue.drain(), timeout=5.0)
        history = {run["run_id"]: run["workflow_id"] for run in queue.list_history()}
        detail = queue.get_run("mine")
    finally:
        await queue.shutdown()

    assert history == {"mine": "wf-open", "agent": None}
    assert detail is not None and detail["workflow_id"] == "wf-open"


def test_run_details_point_at_the_run_directory(monkeypatch, tmp_path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    run_dir = tmp_path / "runs" / "run_here"
    run_dir.mkdir(parents=True)

    with TestClient(create_app()) as client:
        client.app.state.run_queue = _FakeQueue({"run_id": "x", "status": "completed"}, [])
        here = client.get("/api/runs/run_here").json()
        missing = client.get("/api/runs/run_elsewhere").json()
        client.app.state.cloud_settings = SimpleNamespace(editor_mode=True)
        editor = client.get("/api/runs/run_here")

    assert Path(here["run_dir"]) == run_dir.resolve()
    assert missing["status"] == "completed"
    assert "run_dir" not in missing
    assert editor.status_code == 200
    assert "run_dir" not in editor.json()
