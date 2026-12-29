"""Answers of the workspace, import and pause-request routes that a person reads."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bionodulo.execution.pause_state import PauseStateStore


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    monkeypatch.delenv("BIONODULO_EDITOR_MODE", raising=False)
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.mark.parametrize(
    ("route", "params", "status", "detail"),
    [
        ("/api/workspace/files", {"path": "nowhere"}, 404, "Path not found: 'nowhere'"),
        ("/api/workspace/file", {"path": "missing.txt"}, 404, "File not found: 'missing.txt'"),
        ("/api/workspace/file", {"path": "folder"}, 400, "Not a file: 'folder'"),
    ],
)
def test_workspace_errors_quote_the_path_plainly(
    client: TestClient, tmp_path: Path, route: str, params: dict[str, str], status: int, detail: str,
) -> None:
    (tmp_path / "folder").mkdir()

    response = client.get(route, params=params)

    assert response.status_code == status
    assert response.json()["detail"] == detail


def test_an_unknown_import_format_is_named_plainly(client: TestClient) -> None:
    response = client.post("/api/workflow/import", json={"source": "makefile", "content": "all:"})

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsupported import format: 'makefile'"


def test_a_pause_request_is_found_under_the_name_the_pause_node_saved_it(client: TestClient, tmp_path: Path) -> None:
    saved = PauseStateStore(tmp_path / "pause_requests").save(
        {"run_id": "run-7", "node_id": "review", "status": "waiting"}
    )

    response = client.post(
        "/api/pause_requests/resolve", json={"run_id": "run-7", "node_id": "review", "action": "approve"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["pause_request"]["pause_file"] == str(saved.resolve())
    assert PauseStateStore(saved.parent).load(saved)["status"] == "approved"


def test_a_blank_node_id_names_no_pause_request(client: TestClient) -> None:
    response = client.post("/api/pause_requests/resolve", json={"node_id": "  ", "action": "approve"})

    assert response.status_code == 400
    assert response.json()["detail"] == "run_id and node_id, node_id, or pause_file is required"
