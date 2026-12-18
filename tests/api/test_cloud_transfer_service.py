"""The cloud transfer registry forgets what has ended, deletes archives nobody uploads, and tracks its tasks."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.api.services import cloud_transfer
from bionodulo.api.services.cloud_transfer import CloudTransferService


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


def _settings(root: Path) -> Any:
    return SimpleNamespace(project_root=root, settings_file=root / "bionodulo.settings.json", config_file=None)


async def _settle(service: CloudTransferService) -> None:
    while service._tasks:
        await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_a_finished_transfer_stays_readable_until_its_time_runs_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_put(info: dict[str, Any], local_path: Path, url: str, content_type: str, *, remove_after: bool) -> None:
        info["loaded"] = info["total"]
        info["status"] = "done"

    monkeypatch.setattr(cloud_transfer, "_sync_s3_put", fake_put)
    clock = Clock()
    service = CloudTransferService(finished_ttl=60, clock=clock)
    source = tmp_path / "reads.fq"
    source.write_bytes(b"ACGT")

    started = service.start_upload("reads.fq", 4, source, "https://bucket.s3.amazonaws.com/k", "text/plain")
    assert started["status"] == "active"
    await _settle(service)

    clock.now += 59
    assert service.transfer(started["transfer_id"]) == {
        "direction": "upload", "name": "reads.fq", "loaded": 4, "total": 4, "status": "done", "error": None,
    }
    clock.now += 2
    assert service.transfer(started["transfer_id"]) is None


@pytest.mark.asyncio
async def test_a_transfer_still_running_is_never_dropped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    release = asyncio.Event()
    loop = asyncio.get_running_loop()

    def slow_get(info: dict[str, Any], url: str, save_path: Path) -> None:
        asyncio.run_coroutine_threadsafe(release.wait(), loop).result(timeout=10)
        info["status"] = "done"

    monkeypatch.setattr(cloud_transfer, "_sync_s3_get", slow_get)
    clock = Clock()
    service = CloudTransferService(finished_ttl=60, clock=clock)

    started = service.start_download("data.txt", "https://bucket.s3.amazonaws.com/k", tmp_path / "data.txt")
    clock.now += 3_600
    assert service.transfer(started["transfer_id"])["status"] == "active"
    # The download runs in a task the service holds, not one left to the garbage collector.
    assert len(service._tasks) == 1

    release.set()
    await _settle(service)
    assert service.transfer(started["transfer_id"])["status"] == "done"


@pytest.mark.asyncio
async def test_a_transfer_that_raises_is_logged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    def broken_get(info: dict[str, Any], url: str, save_path: Path) -> None:
        raise RuntimeError("disk vanished")

    monkeypatch.setattr(cloud_transfer, "_sync_s3_get", broken_get)
    service = CloudTransferService()

    with caplog.at_level(logging.ERROR, logger=cloud_transfer.__name__):
        started = service.start_download("data.txt", "https://bucket.s3.amazonaws.com/k", tmp_path / "data.txt")
        await _settle(service)

    assert f"cloud download {started['transfer_id']} failed" in caplog.text
    assert "disk vanished" in caplog.text


def test_an_archive_nobody_uploads_is_deleted_when_it_expires(tmp_path: Path) -> None:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "reads.fq").write_bytes(b"ACGT")
    clock = Clock()
    service = CloudTransferService(archive_ttl=900, clock=clock)

    archive_id, record, snapshot = service.prepare_archive(folder, _settings(tmp_path))
    archive_path = Path(record["path"])
    assert archive_path.is_file() and snapshot["entries"] == 1
    assert service.archive(archive_id) == record

    clock.now += 899
    assert service.archive(archive_id) is not None
    clock.now += 2
    assert service.archive(archive_id) is None
    assert not archive_path.exists()


def test_shutdown_deletes_the_archives_still_waiting(tmp_path: Path) -> None:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "reads.fq").write_bytes(b"ACGT")
    service = CloudTransferService()
    first_id, first, _ = service.prepare_archive(folder, _settings(tmp_path))
    _second_id, second, _ = service.prepare_archive(folder, _settings(tmp_path))
    taken = service.take_archive(first_id)

    service.shutdown()

    # An archive handed to an upload belongs to that upload, which removes it when it ends.
    assert taken == first and Path(first["path"]).is_file()
    assert not Path(second["path"]).exists()
    Path(first["path"]).unlink()


def test_the_app_deletes_waiting_archives_when_it_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from server import create_app

    workspace = tmp_path / "ws"
    (workspace / "project").mkdir(parents=True)
    (workspace / "project" / "reads.fq").write_bytes(b"ACGT")
    monkeypatch.setenv("BIONODULO_ROOT", str(workspace))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    monkeypatch.delenv("BIONODULO_EDITOR_MODE", raising=False)

    with TestClient(create_app()) as client:
        response = client.post("/api/workspace/cloud-directory-archive", json={"path": "project"})
        assert response.status_code == 200, response.text
        record = client.app.state.cloud_transfers.archive(response.json()["archive_id"])
        assert Path(record["path"]).is_file()

    assert not Path(record["path"]).exists()
