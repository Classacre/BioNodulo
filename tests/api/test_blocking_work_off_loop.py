"""Disk-heavy and network-bound request work runs in a worker thread, not on the event loop."""

from __future__ import annotations

import asyncio
import tarfile
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.api.routes import environments, runs, workflow, workspace
from bionodulo.api.services import cloud_transfer


def _on_event_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


@pytest.fixture()
def app_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    from server import create_app

    workspace = tmp_path / "ws"
    (workspace / "custom_nodes").mkdir(parents=True)
    project = workspace / "project"
    (project / "nested").mkdir(parents=True)
    (project / "reads.fq").write_text("@r\nACGT\n+\n!!!!\n", encoding="utf-8")
    (project / "nested" / "ref.fa").write_text(">r\nACGT\n", encoding="utf-8")

    calls: dict[str, list[bool]] = {}

    def watch(module: ModuleType, name: str) -> None:
        original: Callable[..., Any] = getattr(module, name)

        def _watched(*args: Any, **kwargs: Any) -> Any:
            calls.setdefault(name, []).append(_on_event_loop())
            return original(*args, **kwargs)

        monkeypatch.setattr(module, name, _watched)

    monkeypatch.setenv("BIONODULO_ROOT", str(workspace))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-off-loop-routes-32-bytes")
    with TestClient(create_app()) as client:
        yield SimpleNamespace(http=client, workspace=workspace, watch=watch, calls=calls)


def test_directory_archive_is_scanned_and_written_off_the_loop(app_client: SimpleNamespace) -> None:
    app_client.watch(cloud_transfer, "scan_cloud_directory")
    app_client.watch(cloud_transfer, "write_cloud_directory_archive")

    response = app_client.http.post("/api/workspace/cloud-directory-archive", json={"path": "project"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["entries"] == 3 and body["name"] == "project.tar"
    record = app_client.http.app.state.cloud_transfers.take_archive(body["archive_id"])
    try:
        assert record["size"] == body["size"]
        with tarfile.open(record["path"]) as archive:
            assert sorted(archive.getnames()) == ["nested", "nested/ref.fa", "reads.fq"]
    finally:
        Path(record["path"]).unlink(missing_ok=True)
    assert app_client.calls == {"scan_cloud_directory": [False], "write_cloud_directory_archive": [False]}


def test_directory_info_is_scanned_off_the_loop(app_client: SimpleNamespace) -> None:
    app_client.watch(cloud_transfer, "scan_cloud_directory")

    response = app_client.http.post("/api/workspace/cloud-directory-info", json={"path": "project"})

    assert response.status_code == 200, response.text
    assert response.json()["entries"] == 3
    assert app_client.calls == {"scan_cloud_directory": [False]}


def test_a_refused_directory_still_answers_with_its_status(app_client: SimpleNamespace) -> None:
    (app_client.workspace / "project" / "credentials.json").write_text("{}", encoding="utf-8")

    response = app_client.http.post("/api/workspace/cloud-directory-archive", json={"path": "project"})

    assert response.status_code == 403
    assert "credentials.json" in response.json()["detail"]


def test_workflow_validation_and_readiness_run_off_the_loop(app_client: SimpleNamespace) -> None:
    app_client.watch(workflow, "validate_selection")
    app_client.watch(workflow, "_environment_readiness")

    response = app_client.http.post("/api/workflow/validate", json={"workflow": {"nodes": [], "edges": []}})

    assert response.status_code == 200, response.text
    assert response.json()["valid"] is True
    assert app_client.calls == {"validate_selection": [False], "_environment_readiness": [False]}


def test_the_check_before_a_run_is_queued_runs_off_the_loop(app_client: SimpleNamespace) -> None:
    app_client.watch(runs, "validate_for_run")

    response = app_client.http.post(
        "/api/runs", json={"workflow": {"nodes": [], "edges": []}, "name": "Empty", "dry_run": True}
    )

    assert response.status_code == 200, response.text
    assert app_client.calls == {"validate_for_run": [False]}


def test_diagnosing_a_workflow_validates_it_off_the_loop(app_client: SimpleNamespace) -> None:
    app_client.watch(environments, "validate_workflow")

    response = app_client.http.post("/api/manager/diagnose", json={"workflow": {"nodes": [], "edges": []}})

    assert response.status_code == 200, response.text
    assert response.json()["valid"] is True
    assert app_client.calls == {"validate_workflow": [False]}


def test_workspace_listing_runs_off_the_loop(app_client: SimpleNamespace) -> None:
    app_client.watch(workspace, "_list_directory")

    response = app_client.http.get("/api/workspace/files", params={"path": "project"})

    assert response.status_code == 200, response.text
    assert [(entry["name"], entry["type"]) for entry in response.json()["entries"]] == [
        ("nested", "directory"), ("reads.fq", "file"),
    ]
    assert app_client.calls == {"_list_directory": [False]}


def test_an_upload_is_written_off_the_loop(app_client: SimpleNamespace) -> None:
    app_client.watch(workspace, "_save_upload")
    payload = bytes(range(256)) * 9000  # larger than one copy chunk

    response = app_client.http.post(
        "/api/workspace/upload",
        files={"file": ("pasted image.png", payload, "image/png")},
        data={"subdir": "uploads"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["size"] == len(payload)
    assert (app_client.workspace / body["path"]).read_bytes() == payload
    assert app_client.calls == {"_save_upload": [False]}


def test_an_edited_file_is_written_off_the_loop(app_client: SimpleNamespace) -> None:
    app_client.watch(workspace, "write_edited_file")
    (app_client.workspace / "notes.txt").write_bytes(b"before\n")

    response = app_client.http.put(
        "/api/workspace/file", data={"path": "notes.txt"}, files={"file": ("f", b"after\n"), "opened": ("o", b"before\n")},
    )

    assert response.status_code == 200, response.text
    assert (app_client.workspace / "notes.txt").read_bytes() == b"after\n"
    assert app_client.calls == {"write_edited_file": [False]}
