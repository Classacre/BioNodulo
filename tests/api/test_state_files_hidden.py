"""The app's own files at the workspace root are neither listed nor served.

The listing leaves out the collaboration, audit and document databases, their
SQLite side files, the permissions file and the settings file; every route
that reads, downloads, uploads or imports a workspace file refuses them. Files
of the same names in a sub-folder are the person's and work as before.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.api.app_state import AppState

STATE_FILES = (
    "audit.db", "audit.db-journal", "collab.db", "collab.db-shm", "collab.db-wal",
    "crdt_ystore.db", "permissions.json", "bionodulo.settings.json",
)
S3_URL = "https://bucket.s3.amazonaws.com/uploads/x"


def _sqlite(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute("create table t(x)")
        connection.commit()
    finally:
        connection.close()


@pytest.fixture()
def workspace_client(tmp_path: Path) -> Iterator[tuple[TestClient, Path]]:
    from server import create_app

    workspace = tmp_path / "ws"
    (workspace / "custom_nodes").mkdir(parents=True)
    for name in ("audit.db", "collab.db", "crdt_ystore.db"):
        _sqlite(workspace / name)
    for name in ("audit.db-journal", "collab.db-wal", "collab.db-shm"):
        (workspace / name).write_bytes(b"")
    (workspace / "permissions.json").write_text(json.dumps({"permissions": {}}), encoding="utf-8")
    (workspace / "bionodulo.settings.json").write_text("{}", encoding="utf-8")
    (workspace / "notes.txt").write_text("mine\n", encoding="utf-8")
    (workspace / ".env").write_text("TOKEN=x\n", encoding="utf-8")
    (workspace / "server.pem").write_text("key\n", encoding="utf-8")
    data = workspace / "data"
    data.mkdir()
    _sqlite(data / "collab.db")
    (data / "permissions.json").write_text('{"mine": true}', encoding="utf-8")
    (data / "reads.fq").write_text("@r\nACGT\n+\n!!!!\n", encoding="utf-8")

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("BIONODULO_ROOT", str(workspace))
        patch.delenv("BIONODULO_CONFIG", raising=False)
        patch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-state-files-hidden-32b")
        with TestClient(create_app()) as client:
            yield client, workspace


def _names(client: TestClient, path: str = "") -> list[str]:
    response = client.get("/api/workspace/files", params={"path": path})
    assert response.status_code == 200
    return [entry["name"] for entry in response.json()["entries"]]


def test_the_root_listing_leaves_out_the_apps_own_files_only(workspace_client: tuple[TestClient, Path]) -> None:
    client, _workspace = workspace_client

    names = _names(client)

    assert not set(STATE_FILES) & set(names)
    for kept in ("custom_nodes", "data", "notes.txt", ".env", "server.pem"):
        assert kept in names


def test_a_sub_folder_lists_files_of_the_same_names(workspace_client: tuple[TestClient, Path]) -> None:
    client, _workspace = workspace_client

    assert _names(client, "data") == ["collab.db", "permissions.json", "reads.fq"]


def test_reading_a_store_is_refused_and_a_persons_file_of_that_name_is_read(
    workspace_client: tuple[TestClient, Path],
) -> None:
    client, _workspace = workspace_client

    assert client.get("/api/workspace/file", params={"path": "permissions.json"}).status_code == 403
    mine = client.get("/api/workspace/file", params={"path": "data/permissions.json"})
    assert mine.status_code == 200
    assert mine.json() == {"mine": True}


@pytest.mark.parametrize("name", ["collab.db", "collab.db-wal", "crdt_ystore.db", "audit.db", "permissions.json"])
def test_downloading_a_store_is_refused(workspace_client: tuple[TestClient, Path], name: str) -> None:
    client, _workspace = workspace_client

    assert client.get("/api/workspace/download", params={"path": name}).status_code == 403
    assert client.head("/api/workspace/download", params={"path": name}).status_code == 403


def test_a_store_that_does_not_exist_is_refused_like_one_that_does(workspace_client: tuple[TestClient, Path]) -> None:
    client, _workspace = workspace_client

    assert client.get("/api/workspace/download", params={"path": "crdt_docs.db"}).status_code == 403


def test_downloading_a_persons_file_of_that_name_works(workspace_client: tuple[TestClient, Path]) -> None:
    client, workspace = workspace_client

    for method in (client.get, client.head):
        response = method("/api/workspace/download", params={"path": "data/collab.db"})
        assert response.status_code == 200
    assert client.get("/api/workspace/download", params={"path": "data/collab.db"}).content == (
        workspace / "data" / "collab.db"
    ).read_bytes()


def test_a_store_is_not_sent_to_a_cloud_run(workspace_client: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    client, workspace = workspace_client
    started: list[Any] = []
    transfers = AppState(client.app.state).cloud_transfers
    monkeypatch.setattr(transfers, "start_upload", lambda *args, **kwargs: started.append(args))

    refused = client.post(
        "/api/workspace/cloud-upload",
        json={"path": "collab.db", "url": S3_URL, "expected_size": (workspace / "collab.db").stat().st_size},
    )

    assert refused.status_code == 403
    assert started == []


def test_the_workspace_root_as_a_cloud_folder_is_refused_naming_a_store(
    workspace_client: tuple[TestClient, Path],
) -> None:
    client, _workspace = workspace_client

    for route in ("/api/workspace/cloud-directory-info", "/api/workspace/cloud-directory-archive"):
        refused = client.post(route, json={"path": "."})
        assert refused.status_code == 403
        detail = refused.json()["detail"]
        assert detail.startswith("Directory contains a protected file: ")
        # The settings file alone was refused before; the stores are named now.
        assert detail.removeprefix("Directory contains a protected file: ") in STATE_FILES[:-1]
    data = client.post("/api/workspace/cloud-directory-info", json={"path": "data"})
    assert data.status_code == 200
    assert data.json()["entries"] == 3


def test_a_store_is_not_served_as_a_preview(workspace_client: tuple[TestClient, Path]) -> None:
    client, _workspace = workspace_client

    assert client.get("/api/previews/run-1/node-1", params={"path": "audit.db"}).status_code == 403


def test_a_store_is_not_imported_as_a_workflow(workspace_client: tuple[TestClient, Path]) -> None:
    client, _workspace = workspace_client

    imported = client.post("/api/workflow/import", json={"source": "snakemake", "file_path": "permissions.json"})

    assert imported.status_code == 403
