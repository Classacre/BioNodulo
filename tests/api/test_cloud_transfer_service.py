"""The cloud transfer registry forgets what has ended, deletes archives nobody uploads, and tracks its tasks."""

from __future__ import annotations

import asyncio
import logging
import os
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
    def fake_put(info: dict[str, Any], local_path: Path, url: str, content_type: str) -> None:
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


class _StuckFiles:
    """Makes chosen files impossible to delete, the way a handle held by a virus scanner does on Windows.

    Holding a file open blocks deletion on Windows only, so the failure is
    simulated on every OS by making ``Path.unlink`` refuse the chosen paths until
    ``release`` is called.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.stuck: set[Path] = set()
        real_unlink = Path.unlink

        def unlink(path: Path, missing_ok: bool = False) -> None:
            if path in self.stuck:
                raise PermissionError(13, "The process cannot access the file because it is being used", str(path))
            real_unlink(path, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", unlink)

    def hold(self, path: str | Path) -> Path:
        self.stuck.add(Path(path))
        return Path(path)

    def release(self) -> None:
        self.stuck.clear()


def _folder(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir(exist_ok=True)
    (folder / "reads.fq").write_bytes(b"ACGT")
    return folder


def test_an_expired_archive_that_cannot_be_deleted_does_not_fail_other_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = _folder(tmp_path)
    clock = Clock()
    service = CloudTransferService(archive_ttl=900, clock=clock)
    stuck = _StuckFiles(monkeypatch)
    first_id, first, _ = service.prepare_archive(folder, _settings(tmp_path))
    _, second, _ = service.prepare_archive(folder, _settings(tmp_path))
    _, third, _ = service.prepare_archive(folder, _settings(tmp_path))
    first_path = stuck.hold(first["path"])

    clock.now += 901

    assert service.transfer("unknown") is None
    # An expired archive is never offered for upload again, deleted or not.
    assert service.archive(first_id) is None
    assert first_path.exists()
    assert not Path(second["path"]).exists()
    assert not Path(third["path"]).exists()

    stuck.release()
    service.prune()
    assert not first_path.exists()


def test_shutdown_deletes_what_it_can_and_reports_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    folder = _folder(tmp_path)
    service = CloudTransferService()
    stuck = _StuckFiles(monkeypatch)
    _, first, _ = service.prepare_archive(folder, _settings(tmp_path))
    _, second, _ = service.prepare_archive(folder, _settings(tmp_path))
    first_path = stuck.hold(first["path"])

    with caplog.at_level(logging.WARNING, logger=cloud_transfer.__name__):
        service.shutdown()

    assert not Path(second["path"]).exists()
    assert first_path.exists()
    assert str(first_path) in caplog.text

    # The leftover is remembered, not forgotten: a later pass deletes it.
    stuck.release()
    service.shutdown()
    assert not first_path.exists()


def test_discarding_an_archive_that_cannot_be_deleted_answers_and_retries_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = _folder(tmp_path)
    service = CloudTransferService()
    stuck = _StuckFiles(monkeypatch)
    archive_id, record, _ = service.prepare_archive(folder, _settings(tmp_path))
    path = stuck.hold(record["path"])

    service.discard_archive(archive_id)

    assert service.archive(archive_id) is None
    assert path.exists()
    stuck.release()
    service.prune()
    assert not path.exists()


def test_a_failed_delete_is_logged_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    folder = _folder(tmp_path)
    clock = Clock()
    service = CloudTransferService(archive_ttl=900, clock=clock)
    stuck = _StuckFiles(monkeypatch)
    _, record, _ = service.prepare_archive(folder, _settings(tmp_path))
    path = stuck.hold(record["path"])
    clock.now += 901

    with caplog.at_level(logging.DEBUG, logger=cloud_transfer.__name__):
        for _ in range(3):
            service.prune()

    warnings = [entry for entry in caplog.records if entry.levelno == logging.WARNING and str(path) in entry.message]
    assert len(warnings) == 1
    stuck.release()
    service.prune()
    assert not path.exists()


def test_a_stuck_file_whose_name_is_reused_by_a_live_archive_is_not_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = _folder(tmp_path)
    clock = Clock()
    service = CloudTransferService(archive_ttl=900, clock=clock)
    stuck = _StuckFiles(monkeypatch)
    _, old, _ = service.prepare_archive(folder, _settings(tmp_path))
    old_path = stuck.hold(old["path"])
    clock.now += 901
    service.prune()
    assert old_path.exists()

    # The holder lets go, someone removes the file, and the next archive is handed the same name.
    stuck.release()
    old_path.unlink()

    def same_name(**_: Any) -> tuple[int, str]:
        return os.open(old_path, os.O_CREAT | os.O_RDWR), str(old_path)

    monkeypatch.setattr(cloud_transfer.tempfile, "mkstemp", same_name)
    live_id, live, _ = service.prepare_archive(folder, _settings(tmp_path))
    assert Path(live["path"]) == old_path

    service.prune()
    assert service.archive(live_id) is not None
    assert old_path.is_file()
    service.discard_archive(live_id)


def test_a_failing_archive_cleanup_does_not_stop_the_app_shutdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    monkeypatch.delenv("BIONODULO_EDITOR_MODE", raising=False)
    ran: list[str] = []

    class Tunnel:
        returncode: int | None = None

        def terminate(self) -> None:
            ran.append("tunnel terminated")
            self.returncode = 0

        def kill(self) -> None:
            ran.append("tunnel killed")
            self.returncode = -9

        async def wait(self) -> int:
            return 0

    class Installer:
        async def shutdown(self) -> None:
            ran.append("installer shut down")

    def failing_shutdown(self: CloudTransferService) -> None:
        raise PermissionError(13, "in use")

    monkeypatch.setattr(CloudTransferService, "shutdown", failing_shutdown)

    with TestClient(create_app()) as client:
        # The service is made on first use, which nothing in this test would trigger.
        client.app.state.cloud_transfers = CloudTransferService()
        client.app.state.dependency_installer = Installer()
        client.app.state.collab_tunnel_process = Tunnel()

    assert ran == ["installer shut down", "tunnel terminated"]


@pytest.mark.asyncio
async def test_an_uploaded_archive_that_cannot_be_deleted_leaves_the_upload_done_and_goes_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    def fake_put(info: dict[str, Any], local_path: Path, url: str, content_type: str) -> None:
        assert local_path.is_file()
        info["status"] = "done"

    monkeypatch.setattr(cloud_transfer, "_sync_s3_put", fake_put)
    service = CloudTransferService()
    stuck = _StuckFiles(monkeypatch)
    archive_id, _, _ = service.prepare_archive(_folder(tmp_path), _settings(tmp_path))
    record = service.take_archive(archive_id)
    assert record is not None
    path = stuck.hold(record["path"])

    with caplog.at_level(logging.WARNING, logger=cloud_transfer.__name__):
        started = service.start_upload(
            record["name"], record["size"], path, "https://bucket.s3.amazonaws.com/k", "application/x-tar",
            remove_after=True,
        )
        await _settle(service)

    assert service.transfer(started["transfer_id"])["status"] == "done"
    assert "failed" not in caplog.text
    assert [entry.levelno for entry in caplog.records if str(path) in entry.message] == [logging.WARNING]
    assert path.exists()

    stuck.release()
    service.prune()
    assert not path.exists()


@pytest.mark.asyncio
async def test_the_archive_of_a_failed_upload_is_deleted_and_a_workspace_file_never_is(tmp_path: Path) -> None:
    service = CloudTransferService()
    archive_id, _, _ = service.prepare_archive(_folder(tmp_path), _settings(tmp_path))
    record = service.take_archive(archive_id)
    assert record is not None
    source = tmp_path / "project" / "reads.fq"

    # The real transfer: an address httpx refuses before it connects to anything.
    archived = service.start_upload(
        record["name"], record["size"], Path(record["path"]), "no-address", "application/x-tar", remove_after=True,
    )
    plain = service.start_upload("reads.fq", 4, source, "no-address", "text/plain")
    await _settle(service)

    assert service.transfer(archived["transfer_id"])["status"] == "error"
    assert service.transfer(plain["transfer_id"])["status"] == "error"
    assert not Path(record["path"]).exists()
    assert source.is_file()
