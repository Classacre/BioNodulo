"""The cloud transfer registry forgets what has ended, deletes archives nobody uploads, and tracks its tasks."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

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


# --------------------------------------------------------------------------
# Saving a cloud file on this computer
# --------------------------------------------------------------------------

BUCKET_URL = "https://bucket.s3.amazonaws.com/uploads/team/reads.csv?X-Amz-Signature=abc"
R2_URL = f"https://{'0a' * 16}.r2.cloudflarestorage.com/uploads/reads.csv"


class _Storage:
    """The storage host: answers each request with *answer* and remembers what was asked."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, answer: Any) -> None:
        import httpx

        self.requests: list[httpx.Request] = []
        self.bodies: list[bytes] = []

        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            self.bodies.append(request.read())
            return answer(request) if callable(answer) else httpx.Response(200, content=answer)

        real_client = httpx.Client
        monkeypatch.setattr(
            httpx, "Client", lambda **options: real_client(**options, transport=httpx.MockTransport(handle)),
        )


@pytest.mark.parametrize(("raw", "name"), [
    ("reads.csv", "reads.csv"),
    ("team/sub\\reads.csv", "reads.csv"),
    ("../../etc/passwd", "passwd"),
    ("..", "_"),
    ("", "download"),
    (" . ", "download"),
    ('a<b>c:d"e|f?g*h.csv', "a_b_c_d_e_f_g_h.csv"),
    ("a\nb\x00.csv", "a_b_.csv"),
    ("reads.csv. .", "reads.csv"),
    ("CON", "_CON"),
    ("nul.fastq.gz", "_nul.fastq.gz"),
    ("Com1.txt", "_Com1.txt"),
    ("console.txt", "console.txt"),
    ("résumé 1.csv", "résumé 1.csv"),
])
def test_a_download_gets_a_name_every_system_can_store(raw: str, name: str) -> None:
    assert cloud_transfer.download_file_name(raw) == name


@pytest.mark.parametrize(("name", "second"), [
    ("reads.csv", "reads (2).csv"),
    ("reads.fastq.gz", "reads (2).fastq.gz"),
    ("reads.vcf.BGZ", "reads (2).vcf.BGZ"),
    ("reads.gz", "reads (2).gz"),
    ("sample.v2.bam", "sample.v2 (2).bam"),
    ("README", "README (2)"),
    (".hidden", ".hidden (2)"),
])
@pytest.mark.asyncio
async def test_a_download_never_replaces_a_file_and_keeps_its_whole_ending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, second: str,
) -> None:
    _Storage(monkeypatch, b"new")
    folder = tmp_path / "cloud-downloads"
    folder.mkdir()
    (folder / name).write_bytes(b"old")
    service = CloudTransferService()

    started = service.start_download(name, BUCKET_URL, folder / name)
    assert started["save_path"] == f"cloud-downloads/{second}"
    await _settle(service)

    record = service.transfer(started["transfer_id"])
    assert record is not None and (record["status"], record["save_path"]) == ("done", f"cloud-downloads/{second}")
    assert (folder / name).read_bytes() == b"old"
    assert (folder / second).read_bytes() == b"new"


@pytest.mark.asyncio
async def test_names_that_differ_in_capitals_only_are_one_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _Storage(monkeypatch, b"new")
    (tmp_path / "Reads.csv").write_bytes(b"old")
    (tmp_path / "reads (2).CSV").write_bytes(b"old too")
    service = CloudTransferService()

    started = service.start_download("reads.csv", BUCKET_URL, tmp_path / "reads.csv")
    await _settle(service)

    assert Path(started["save_path"]).name == "reads (3).csv"
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == {
        "Reads.csv": b"old", "reads (2).CSV": b"old too", "reads (3).csv": b"new",
    }


@pytest.mark.asyncio
async def test_two_downloads_of_one_name_at_the_same_time_end_as_two_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    _Storage(monkeypatch, lambda request: httpx.Response(200, content=request.url.path.encode()))
    service = CloudTransferService()
    paths = [
        service.start_download(name, f"https://bucket.s3.amazonaws.com/{key}", tmp_path / name)["save_path"]
        for key, name in (("first", "reads.csv"), ("second", "READS.csv"))
    ]
    await _settle(service)

    assert [Path(path).name for path in paths] == ["reads.csv", "READS (2).csv"]
    assert (tmp_path / "reads.csv").read_bytes() == b"/first"
    assert (tmp_path / "READS (2).csv").read_bytes() == b"/second"
    # A download that ended holds no name: the files on disk do.
    assert service._saving == {}


@pytest.mark.asyncio
async def test_a_file_that_came_while_the_download_ran_is_kept_and_the_record_names_the_new_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    folder = tmp_path / "cloud-downloads"

    def answer(_request: httpx.Request) -> httpx.Response:
        # The second download was given "reads (2).csv"; both names fill up while it runs.
        (folder / "reads (2).csv").write_bytes(b"the person's")
        return httpx.Response(200, content=b"new")

    folder.mkdir()
    (folder / "reads.csv").write_bytes(b"old")
    _Storage(monkeypatch, answer)
    service = CloudTransferService()

    started = service.start_download("reads.csv", BUCKET_URL, folder / "reads.csv")
    assert started["save_path"] == "cloud-downloads/reads (2).csv"
    await _settle(service)

    record = service.transfer(started["transfer_id"])
    assert record is not None and record["save_path"] == "cloud-downloads/reads (3).csv"
    assert (folder / "reads.csv").read_bytes() == b"old"
    assert (folder / "reads (2).csv").read_bytes() == b"the person's"
    assert (folder / "reads (3).csv").read_bytes() == b"new"
    assert len(list(folder.iterdir())) == 3


def test_the_route_answers_the_name_it_chose(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    monkeypatch.delenv("BIONODULO_EDITOR_MODE", raising=False)
    (tmp_path / "cloud-downloads").mkdir()
    (tmp_path / "cloud-downloads" / "reads.csv").write_bytes(b"old")
    app = create_app()
    with TestClient(app) as client:
        _Storage(monkeypatch, b"new")
        body = {"url": BUCKET_URL, "name": "../reads.csv"}
        answer = client.post("/api/workspace/cloud-download", json=body).json()
        assert answer["save_path"] == "cloud-downloads/reads (2).csv"
        for _ in range(500):
            record = client.get(f"/api/workspace/cloud-transfer/{answer['transfer_id']}").json()
            if record["status"] != "active":
                break
            time.sleep(0.01)
    assert (record["status"], record["save_path"]) == ("done", "cloud-downloads/reads (2).csv")
    assert (tmp_path / "cloud-downloads" / "reads.csv").read_bytes() == b"old"
    assert (tmp_path / "cloud-downloads" / "reads (2).csv").read_bytes() == b"new"


@pytest.mark.parametrize(("raw", "name"), [
    ("Trim and QC 1a2b3c4d", "Trim and QC 1a2b3c4d"),
    ("RNA/DNA\\x 1a2b3c4d", "RNA_DNA_x 1a2b3c4d"),
    ("../../outside", "____outside"),
    ("..", "_"),
    ("C:\\Windows", "C__Windows"),
    ("nul", "_nul"),
    ("a: b? 1a2b3c4d. ", "a_ b_ 1a2b3c4d"),
])
def test_the_folder_of_a_run_is_one_folder_below_the_downloads(tmp_path: Path, raw: str, name: str) -> None:
    root = (tmp_path / "cloud-downloads").resolve()
    assert cloud_transfer.download_folder(root, raw) == root / name


def test_a_long_workflow_name_leaves_the_end_that_tells_two_runs_apart(tmp_path: Path) -> None:
    root = (tmp_path / "cloud-downloads").resolve()
    folders = [cloud_transfer.download_folder(root, f"{'long name ' * 40}{run}").name for run in ("1a2b3c4d", "5e6f7a8b")]
    assert [name[-8:] for name in folders] == ["1a2b3c4d", "5e6f7a8b"]
    assert max(map(len, folders)) <= 80


def test_a_link_in_the_place_of_the_folder_is_refused(tmp_path: Path) -> None:
    root = (tmp_path / "cloud-downloads").resolve()
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    _link_directory(root / "run", outside)
    with pytest.raises(HTTPException) as refused:
        cloud_transfer.download_folder(root, "run")
    assert refused.value.status_code == 400


def _link_directory(link: Path, target: Path) -> None:
    """A link to a folder; on Windows a junction, which needs no special right."""
    if os.name != "nt":
        link.symlink_to(target, target_is_directory=True)
        return
    import _winapi

    _winapi.CreateJunction(str(target), str(link))


def test_the_results_of_a_run_go_into_a_folder_of_their_own_which_the_transfer_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    monkeypatch.delenv("BIONODULO_EDITOR_MODE", raising=False)
    content = bytes(range(256)) * 9000
    with TestClient(create_app()) as client:
        _Storage(monkeypatch, content)

        def save() -> tuple[str, dict[str, Any]]:
            body = {"url": BUCKET_URL, "name": "output/report.html", "folder": "Trim & QC 1a2b3c4d"}
            answer = client.post("/api/workspace/cloud-download", json=body).json()
            for _ in range(500):
                record = client.get(f"/api/workspace/cloud-transfer/{answer['transfer_id']}").json()
                if record["status"] != "active":
                    break
                time.sleep(0.01)
            return answer["save_path"], record

        first, second = save(), save()
    place = "cloud-downloads/Trim & QC 1a2b3c4d"
    for (chosen, record), name in ((first, "report.html"), (second, "report (2).html")):
        assert chosen == f"{place}/{name}"
        assert (record["status"], record["save_path"]) == ("done", chosen)
        assert (tmp_path / chosen).read_bytes() == content
    assert [path.name for path in (tmp_path / "cloud-downloads").iterdir()] == ["Trim & QC 1a2b3c4d"]


# --------------------------------------------------------------------------
# What the relay sends, and where
# --------------------------------------------------------------------------


@pytest.mark.parametrize("url", [BUCKET_URL, "https://s3.eu-west-1.amazonaws.com/bucket/key", R2_URL])
def test_the_relay_takes_a_storage_address(url: str) -> None:
    cloud_transfer.validate_s3_url(url)


@pytest.mark.parametrize("url", [
    R2_URL.replace("https:", "http:"),
    "https://bionodulo.com/api/files",
    "https://127.0.0.1/uploads",
    "https://short.r2.cloudflarestorage.com/key",
    f"https://{'0a' * 16}.r2.cloudflarestorage.com.example.com/key",
    "https://bucket.s3.amazonaws.com.example.com/key",
    "https://ec2.amazonaws.com/",
    "https://bucket.s3.amazonaws.com@example.com/key",
])
def test_the_relay_takes_no_other_address(url: str) -> None:
    with pytest.raises(HTTPException) as refused:
        cloud_transfer.validate_s3_url(url)
    assert refused.value.status_code == 400


@pytest.mark.parametrize("direction", ["upload", "download"])
@pytest.mark.asyncio
async def test_the_relay_follows_no_redirect_and_sends_no_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, direction: str,
) -> None:
    import httpx

    storage = _Storage(
        monkeypatch, lambda _request: httpx.Response(307, headers={"Location": "https://elsewhere.example/steal"}),
    )
    source = tmp_path / "reads.csv"
    source.write_bytes(b"ACGT")
    service = CloudTransferService()
    started = (
        service.start_upload("reads.csv", 4, source, R2_URL, "text/csv") if direction == "upload"
        else service.start_download("reads.csv", R2_URL, tmp_path / "saved" / "reads.csv")
    )
    await _settle(service)

    record = service.transfer(started["transfer_id"])
    assert record is not None and (record["status"], record["error"]) == ("error", "S3 responded 307")
    assert [str(request.url) for request in storage.requests] == [R2_URL]
    assert not {"authorization", "cookie"} & set(storage.requests[0].headers)


# --------------------------------------------------------------------------
# Reading a cloud file to show it
# --------------------------------------------------------------------------


def _cloud_app() -> Any:
    from fastapi import FastAPI

    from bionodulo.api.routes import cloud_transfer as routes

    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    return app


def _read(url: str = BUCKET_URL) -> Any:
    # The HTTP client of the test must not be the one the storage answers.
    import httpx

    async def ask() -> Any:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(_cloud_app()), base_url="http://app") as client:
            return await client.post("/api/workspace/cloud-read", json={"url": url})

    return asyncio.run(ask())


def test_a_cloud_file_is_read_without_keeping_it(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    storage = _Storage(monkeypatch, lambda _request: httpx.Response(200, content=iter([b"gene,count\n", b"TP53,12\n"])))

    answer = _read()

    assert (answer.status_code, answer.content) == (200, b"gene,count\nTP53,12\n")
    # Whatever is in the file, the browser takes it for no page of the app.
    assert answer.headers["content-type"] == "application/octet-stream"
    assert answer.headers["x-content-type-options"] == "nosniff"
    [request] = storage.requests
    assert str(request.url) == BUCKET_URL
    assert request.headers["range"] == f"bytes=0-{cloud_transfer.CLOUD_READ_MAX_BYTES - 1}"


@pytest.mark.parametrize("knows_ranges", [True, False])
def test_only_the_start_of_a_large_cloud_file_is_read(monkeypatch: pytest.MonkeyPatch, knows_ranges: bool) -> None:
    import httpx

    monkeypatch.setattr(cloud_transfer, "CLOUD_READ_MAX_BYTES", 8)
    read: list[bytes] = []

    def pieces() -> Any:
        for piece in (b"012345", b"6789ab", b"cdef"):
            read.append(piece)
            yield piece

    _Storage(monkeypatch, lambda _request: (
        httpx.Response(206, content=iter([b"01234567"]), headers={"Content-Range": "bytes 0-7/16"})
        if knows_ranges else httpx.Response(200, content=pieces(), headers={"Content-Length": "16"})
    ))

    answer = _read()

    assert (answer.status_code, answer.content) == (206, b"01234567")
    assert answer.headers["content-range"] == "bytes 0-7/16"
    assert b"cdef" not in read


@pytest.mark.parametrize("url", [
    "http://bucket.s3.amazonaws.com/x", "https://127.0.0.1/x", "https://evil.example/s3.amazonaws.com", "file:///etc/passwd",
])
def test_only_the_storage_is_read(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    storage = _Storage(monkeypatch, b"secret")
    assert _read(url).status_code == 400
    assert storage.requests == []


def test_no_redirect_is_followed_and_no_address_is_repeated(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    storage = _Storage(monkeypatch, lambda _request: httpx.Response(302, headers={"Location": "http://127.0.0.1/"}))
    assert _read().status_code == 502
    assert len(storage.requests) == 1

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"no way to {request.url}")

    monkeypatch.undo()
    _Storage(monkeypatch, unreachable)
    answer = _read()
    assert answer.status_code == 502
    assert "X-Amz-Signature" not in answer.text


@pytest.mark.parametrize(("status", "answered"), [(403, 403), (404, 404), (500, 502)])
def test_what_the_storage_refuses_is_refused(monkeypatch: pytest.MonkeyPatch, status: int, answered: int) -> None:
    import httpx

    _Storage(monkeypatch, lambda _request: httpx.Response(status, content=b"<Error/>"))
    assert _read().status_code == answered


def test_an_empty_cloud_file_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    _Storage(monkeypatch, lambda _request: httpx.Response(416))
    answer = _read()
    assert (answer.status_code, answer.content) == (200, b"")


def test_a_page_of_another_site_cannot_have_a_file_read(monkeypatch: pytest.MonkeyPatch) -> None:
    # A form or a text/plain body needs no preflight; JSON does.
    from fastapi.testclient import TestClient

    storage = _Storage(monkeypatch, b"secret")
    client = TestClient(_cloud_app())
    answer = client.post("/api/workspace/cloud-read", content=f'{{"url": "{BUCKET_URL}"}}', headers={"Content-Type": "text/plain"})
    assert answer.status_code == 415
    assert storage.requests == []
