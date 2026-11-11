"""The HTML run report renders metadata whose fields are null."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from bionodulo.provenance.reports import generate_execution_report


def _metadata(run_id: str) -> dict[str, object]:
    return {
        "run_id": run_id,
        "status": "failed",
        "nodes": {
            "input_file_1": {"type": "input_file", "status": "failed", "cache_key": None, "error": "Source not found"},
            "skipped_1": {"type": None, "status": None, "cache_key": None},
            "done_1": {"type": "debug", "status": "completed", "cache_key": "abcdef0123456789abcdef"},
        },
        "failed_nodes": ["input_file_1"],
        "skipped_nodes": None,
        "artifacts": [{"node_id": None, "port": None, "path": None, "size": None}],
    }


def test_report_renders_null_cache_key_type_and_status() -> None:
    html = generate_execution_report(_metadata("run-null"))

    assert "input_file_1" in html
    assert "abcdef0123456789..." in html
    assert "UNKNOWN" in html


def test_report_renders_when_top_level_fields_are_null() -> None:
    html = generate_execution_report(
        {"run_id": None, "status": None, "nodes": None, "failed_nodes": None, "artifacts": None}
    )

    assert "No nodes executed" in html


def test_report_endpoint_returns_200_for_null_cache_key(monkeypatch, tmp_path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    run_dir = tmp_path / "runs" / "run-null"
    run_dir.mkdir(parents=True)
    (run_dir / "run_metadata.json").write_text(json.dumps(_metadata("run-null")), encoding="utf-8")

    with TestClient(create_app()) as client:
        response = client.get("/api/runs/run-null/report")

    assert response.status_code == 200
    assert "input_file_1" in response.text
