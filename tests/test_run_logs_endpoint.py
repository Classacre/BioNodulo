"""Contract tests for the run-logs endpoint hardening: path safety + paging."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient


def _make_run(root, run_id: str, *, stdout_lines: int = 0, big_bytes: int = 0) -> None:
    run_dir = root / "runs" / run_id / "node_a"
    run_dir.mkdir(parents=True)
    meta = {
        "status": "completed",
        "started_at": "2026-06-16T00:00:00Z",
        "nodes": {"node_a": {"type": "fastqc", "status": "completed"}},
    }
    (root / "runs" / run_id / "run_metadata.json").write_text(
        json.dumps(meta), encoding="utf-8"
    )
    if stdout_lines:
        (run_dir / "stdout.log").write_text(
            "\n".join(f"line-{i}" for i in range(stdout_lines)) + "\n",
            encoding="utf-8",
        )
    if big_bytes:
        (run_dir / "stderr.log").write_text("x" * big_bytes, encoding="utf-8")


def test_run_logs_rejects_path_traversal(monkeypatch, tmp_path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    with TestClient(create_app()) as client:
        resp = client.get("/api/runs/..%2f..%2fetc/logs")
    # Either rejected as a bad run id (400) or simply not found — never a 200
    # that reads outside runs/.
    assert resp.status_code in (400, 404)


def test_run_logs_paginates(monkeypatch, tmp_path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    _make_run(tmp_path, "run_paged", stdout_lines=100)

    with TestClient(create_app()) as client:
        resp = client.get("/api/runs/run_paged/logs", params={"offset": 0, "limit": 10})

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["logs"]) == 10
    assert body["total"] > 100  # 100 lines + synthetic engine/node events
    assert body["has_more"] is True
    assert body["limit"] == 10


def test_run_logs_caps_huge_file(monkeypatch, tmp_path) -> None:
    from bionodulo.api.routes.run_logs import LOG_MAX_BYTES_PER_FILE
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    _make_run(tmp_path, "run_big", big_bytes=LOG_MAX_BYTES_PER_FILE * 2)

    with TestClient(create_app()) as client:
        resp = client.get("/api/runs/run_big/logs", params={"limit": 50000})

    assert resp.status_code == 200
    body = resp.json()
    assert "node_a/stderr.log" in body["truncated_files"]


def test_run_logs_keep_a_note_of_a_step_without_a_section(monkeypatch, tmp_path) -> None:
    """A result step noted by a loop inside a loop's body has no section: its line ends the run's log."""
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    _make_run(tmp_path, "run_noted")
    meta_path = tmp_path / "runs" / "run_noted" / "run_metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["result_steps"] = [
        {"node_id": "node_a", "step": "x", "message": "node_a takes x"},
        {"node_id": "inner_loop", "step": "y", "message": "inner_loop takes y"},
    ]
    meta["made_again"] = [{"node_id": "node_a", "message": "Runs again, because out.txt is gone"}]
    meta["subgraph_notes"] = [
        {"subgraph_path": "node_a.deep", "node_id": "t", "level": "warn", "message": "deep warning"},
        {"subgraph_path": "", "node_id": "t", "level": "info", "message": "a note without a path is dropped"},
    ]
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    with TestClient(create_app()) as client:
        body = client.get("/api/runs/run_noted/logs").json()

    assert [(line["node_id"], line["level"], line["message"]) for line in body["logs"]] == [
        ("engine", "info", "Workflow started (1 nodes)"),
        ("node_a", "info", "Node completed"),
        ("node_a", "info", "node_a takes x"),
        ("node_a", "info", "Runs again, because out.txt is gone"),
        ("node_a", "warn", "deep warning"),
        ("inner_loop", "info", "inner_loop takes y"),
        ("engine", "success", "Workflow completed"),
    ]
    assert body["logs"][4]["subgraph_path"] == "node_a.deep"
    assert body["logs"][4]["inner_node_id"] == "t"
