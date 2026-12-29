"""GET /api/runs pages over every run; run records carry the submitting editor session; logs by node."""

from __future__ import annotations

import asyncio
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bionodulo.api.routes import router
from bionodulo.core.events import EventHub
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore


class _HoldingExecutor:
    """Starts node n1 of each run and finishes the run when released."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.started = threading.Event()
        self.release = asyncio.Event()

    def check_semantics(self, workflow: dict[str, Any], options: dict[str, Any]) -> Any:
        return SimpleNamespace(ok=True, to_dict=dict)

    async def execute(self, *, emit: Any, **_: Any) -> dict[str, Any]:
        emit("node_start", {"node_id": "n1", "node_type": "fastqc"})
        self.started.set()
        await self.release.wait()
        return {"status": "completed", "metadata": {"nodes": {"n1": {"status": "completed", "type": "fastqc"}}}}


def _app(tmp_path: Path, queue: RunQueue | None) -> FastAPI:
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.state.run_queue = queue
    app.state.event_hub = EventHub()
    app.state.settings = SimpleNamespace(project_root=tmp_path)
    return app


def test_the_submitting_session_comes_back_with_the_run_everywhere(tmp_path: Path) -> None:
    executor = _HoldingExecutor(tmp_path)
    queue = RunQueue(executor=executor, store=RunStore(tmp_path / "runs.db"))
    workflow = {"id": "wf-1", "name": "Align", "nodes": [], "edges": []}
    with TestClient(_app(tmp_path, queue)) as client:
        mine = client.post("/api/runs", json={"workflow": workflow, "name": "Align", "client_session_id": "tab-1"})
        assert mine.status_code == 200
        run_id = mine.json()["run_id"]
        assert executor.started.wait(10)
        other = client.post("/api/runs", json={"workflow": workflow, "name": "Align"}).json()["run_id"]

        state = client.get("/api/queue").json()
        assert [(run["run_id"], run["client_session_id"]) for run in state["running"]] == [(run_id, "tab-1")]
        assert [(run["run_id"], run["client_session_id"]) for run in state["pending"]] == [(other, None)]
        assert client.get(f"/api/runs/{run_id}").json()["client_session_id"] == "tab-1"
        listed = client.get("/api/runs").json()["runs"]
        assert [(run["run_id"], run["client_session_id"]) for run in listed] == [(other, None), (run_id, "tab-1")]

        client.portal.call(executor.release.set)
        client.portal.call(queue.drain)
        history = client.get("/api/history").json()["history"]
        assert {run["run_id"]: run["client_session_id"] for run in history} == {run_id: "tab-1", other: None}
        assert client.post(
            "/api/runs", json={"workflow": workflow, "client_session_id": "x" * 129}
        ).status_code == 422
        client.portal.call(queue.shutdown)


def _stored(tmp_path: Path) -> RunQueue:
    store = RunStore(tmp_path / "runs.db")
    for number, status in enumerate(["completed", "failed", "completed", "cancelled", "failed", "completed"]):
        store.upsert({
            "run_id": f"r{number}", "status": status, "created_at": 100.0 + number,
            "workflow": {"id": f"wf-{number}", "nodes": [{"id": "big", "params": {"x": "y" * 1000}}]},
            "metadata": {"name": f"Run {number}"}, "result": {"status": status, "outputs": {"big": "z" * 1000}},
        })
    return RunQueue(executor=_HoldingExecutor(tmp_path), store=store)


def test_runs_are_listed_newest_first_in_pages_without_workflow_or_result(tmp_path: Path) -> None:
    client = TestClient(_app(tmp_path, _stored(tmp_path)))

    first = client.get("/api/runs?limit=4").json()
    second = client.get("/api/runs?limit=4&offset=4").json()

    assert [run["run_id"] for run in first["runs"]] == ["r5", "r4", "r3", "r2"]
    assert first["has_more"] is True and (first["limit"], first["offset"]) == (4, 0)
    assert [run["run_id"] for run in second["runs"]] == ["r1", "r0"]
    assert second["has_more"] is False
    assert first["runs"][1] == {
        "run_id": "r4", "status": "failed", "workflow_id": "wf-4", "workflow_name": "Run 4",
        "created_at": 104.0, "started_at": None, "finished_at": None, "client_session_id": None,
    }


def test_runs_can_be_filtered_by_status(tmp_path: Path) -> None:
    client = TestClient(_app(tmp_path, _stored(tmp_path)))

    failed = client.get("/api/runs?status=failed").json()["runs"]
    ended_badly = client.get("/api/runs?status=failed,cancelled").json()["runs"]

    assert [run["run_id"] for run in failed] == ["r4", "r1"]
    assert [run["run_id"] for run in ended_badly] == ["r4", "r3", "r1"]
    assert client.get("/api/runs?status=exploded").status_code == 400
    assert client.get("/api/runs?limit=0").status_code == 422


def test_runs_without_a_store_are_listed_from_memory(tmp_path: Path) -> None:
    queue = RunQueue(executor=_HoldingExecutor(tmp_path))
    with TestClient(_app(tmp_path, queue)) as client:
        run_id = client.post("/api/runs", json={"workflow": {"nodes": [], "edges": []}, "name": "Solo"}).json()["run_id"]
        listed = client.get("/api/runs").json()
        client.portal.call(queue.executor.release.set)
        client.portal.call(queue.shutdown)

    assert [(run["run_id"], run["workflow_name"]) for run in listed["runs"]] == [(run_id, "Solo")]
    assert listed["has_more"] is False


def test_history_pages_only_when_asked(tmp_path: Path) -> None:
    queue = _stored(tmp_path)
    queue.recover()
    client = TestClient(_app(tmp_path, queue))

    whole = client.get("/api/history").json()
    page = client.get("/api/history?limit=2&offset=1").json()
    last = client.get("/api/history?limit=2&offset=4").json()

    assert set(whole) == {"history", "count"} and whole["count"] == 6
    assert [run["run_id"] for run in page["history"]] == ["r4", "r3"]
    assert (page["count"], page["has_more"], page["limit"], page["offset"]) == (2, True, 2, 1)
    assert [run["run_id"] for run in last["history"]] == ["r1", "r0"] and last["has_more"] is False


def _run_with_logs(tmp_path: Path) -> None:
    run_dir = tmp_path / "runs" / "logged"
    for node in ("align", "sort"):
        (run_dir / node).mkdir(parents=True)
    (run_dir / "run_metadata.json").write_text(json.dumps({
        "run_id": "logged", "status": "failed",
        "nodes": {
            "align": {"type": "bwa_mem", "status": "completed", "started_at": 1_780_000_000.0,
                      "finished_at": 1_780_000_060.0},
            "sort": {"type": "samtools_sort", "status": "failed", "error": "Execution failed for sort: out of space"},
        },
    }), encoding="utf-8")
    # More than one read block, with Windows and progress-bar line ends.
    lines = [f"aligned read {index}" for index in range(20_000)]
    (run_dir / "align" / "stdout.log").write_bytes(("\r\n".join(lines) + "\r\n\r\n").encode())
    (run_dir / "align" / "stderr.log").write_bytes(b"10%\r50%\r100%\n")
    (run_dir / "sort" / "stderr.log").write_text("disk full\n", encoding="utf-8")


def test_the_log_of_one_node_and_the_tail_of_each_output(tmp_path: Path) -> None:
    _run_with_logs(tmp_path)
    client = TestClient(_app(tmp_path, None))

    whole = client.get("/api/runs/logged/logs").json()
    align = client.get("/api/runs/logged/logs?node_id=align&tail=2").json()
    sort = client.get("/api/runs/logged/logs?node_id=sort").json()

    assert {line["node_id"] for line in align["logs"]} == {"align"}
    assert [(line["stream"], line["message"]) for line in align["logs"]] == [
        ("event", "Node completed"),
        ("stdout", "aligned read 19998"),
        ("stdout", "aligned read 19999"),
        ("stderr", "50%"),
        ("stderr", "100%"),
    ]
    assert align["truncated_files"] == []
    # The node's own times from run_metadata.json date its lines.
    assert align["logs"][0]["timestamp"] == datetime.fromtimestamp(1_780_000_060.0, tz=timezone.utc).isoformat()
    assert [(line["level"], line["message"]) for line in sort["logs"]] == [
        ("error", "Node failed: out of space"), ("stderr", "disk full"),
    ]
    assert sort["logs"][0]["error"] == "out of space"
    # The run's own fields do not depend on the filter.
    for field in ("status", "started_at", "finished_at"):
        assert align[field] == sort[field] == whole[field]
    every_align_line = client.get("/api/runs/logged/logs?node_id=align&limit=50000").json()["logs"]
    assert len([line for line in every_align_line if line["stream"] == "stdout"]) == 20_000
    assert client.get("/api/runs/logged/logs?tail=0").status_code == 422


@pytest.mark.parametrize("count", [1, 3, 7])
def test_reading_the_last_lines_stops_at_the_byte_limit(tmp_path: Path, count: int) -> None:
    from bionodulo.api.routes.run_logs import _read_last_lines

    log = tmp_path / "stdout.log"
    log.write_text("".join(f"line {index}\n" for index in range(5)) + "\n", encoding="utf-8")

    assert _read_last_lines(log, count, max_bytes=1_000) == ([f"line {index}" for index in range(5)][-count:], False)
    lines, truncated = _read_last_lines(log, 7, max_bytes=20)
    assert truncated is True and lines == ["line 3", "line 4"]
