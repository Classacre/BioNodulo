"""Moving workspace files to and from cloud storage for the browser, and staging folders for upload.

The bucket's CORS rules let a page of the local app put a file there but not
read one, and a page has no path to a workspace file. So the local backend
performs the S3 transfer server-side (no browser CORS) and keeps a small
progress registry the frontend polls. The presigned URL is minted by the cloud
(Clerk-authed) and passed in; it is restricted to real S3 hosts so the relay
cannot be turned into an SSRF primitive. It is the whole authorization: no
token goes along, and no redirect is followed to another host.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import os
import re
import stat as stat_module
import tarfile
import tempfile
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from bionodulo.core.config import Settings
from bionodulo.core.paths import sensitive_path_check

logger = logging.getLogger(__name__)

_CLOUD_TRANSFER_CHUNK = 1024 * 1024
CLOUD_MAX_UPLOAD_BYTES = 5 * 1024 * 1024 * 1024
# How much of a cloud file is read to show it; the editor asks for no more of
# a file on this computer either (FILE_START_BYTES in fileStart.ts).
CLOUD_READ_MAX_BYTES = 32 * 1024 * 1024
# A person waits for it in front of an open window.
_CLOUD_READ_TIMEOUT = 30.0
_CLOUD_DIRECTORY_MAX_ENTRIES = 10_000
_CLOUD_DIRECTORY_MAX_DEPTH = 64
_CLOUD_DIRECTORY_MAX_PATH_BYTES = 1024
CLOUD_DIRECTORY_MAX_EXCLUDED_LISTED = 50
# A prepared folder archive is a temporary tar of up to 5 GB: it is removed
# when nobody uploads it within this time.
_CLOUD_DIRECTORY_ARCHIVE_TTL = 15 * 60
# The progress of a finished transfer stays readable this long, so a client
# that polls late still learns how it ended; then the record is dropped.
_FINISHED_TRANSFER_TTL = 60 * 60
# The folder of a cloud run is named after its workflow, whose name has no
# limit of its own; a whole path has one on Windows.
_MAX_FOLDER_NAME = 80


# What a file name may not hold on Windows, and the device names no file can
# have there, whatever its ending. Applied everywhere: a workspace moves.
_FORBIDDEN_IN_NAMES = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = frozenset({
    "con", "prn", "aux", "nul", "conin$", "conout$",
    *(f"{device}{number}" for device in ("com", "lpt") for number in "123456789\u00b9\u00b2\u00b3"),
})
_COMPRESSION_ENDINGS = frozenset({".gz", ".bgz", ".bz2", ".xz", ".zst"})
# Held while a finished download looks for its name and takes it.
_PLACING = threading.Lock()


def download_file_name(raw: str) -> str:
    """The name a cloud file called *raw* gets in the workspace: one path segment every system can store."""
    name = raw.replace("\\", "/").rsplit("/", 1)[-1].replace("..", "_")
    name = _FORBIDDEN_IN_NAMES.sub("_", name).strip().rstrip(". ") or "download"
    return f"_{name}" if name.split(".", 1)[0].rstrip().lower() in _RESERVED_NAMES else name


def download_folder(downloads_root: Path, raw: str) -> Path:
    """The folder below *downloads_root* for the files of one cloud run, cleaned as a file's name is.

    It is one folder, never a path. Refused when something in its place leads
    elsewhere: a link there would take the files out of the workspace.
    """
    name = download_file_name(re.sub(r"[/\\]", "_", raw))
    # The end tells the runs of one workflow apart, so a long name loses its middle.
    if len(name) > _MAX_FOLDER_NAME:
        name = f"{name[: _MAX_FOLDER_NAME - 24].rstrip()} {name[-23:].lstrip()}"
    folder = (downloads_root / name).resolve()
    if folder.parent != downloads_root or _name_key(folder.name) != _name_key(name):
        raise HTTPException(status_code=400, detail="Invalid save path")
    return folder


def _numbered_names(name: str) -> Iterator[str]:
    """*name*, then "name (2)", "name (3)" and so on, with the number before the whole ending.

    A compression is only the last part of an ending: "reads (2).fastq.gz" is
    still FASTQ to the steps that go by the name, "reads.fastq (2).gz" is not.
    """
    path = Path(name)
    ending = path.suffix
    if ending.lower() in _COMPRESSION_ENDINGS:
        ending = Path(path.stem).suffix + ending
    stem = name[: len(name) - len(ending)]
    yield name
    for number in itertools.count(2):
        yield f"{stem} ({number}){ending}"


def _name_key(name: str) -> str:
    """Equal for names Windows or macOS hold for the same file."""
    return unicodedata.normalize("NFC", name).casefold()


def _names_in(directory: Path) -> set[str]:
    try:
        return {_name_key(name) for name in os.listdir(directory)}
    except FileNotFoundError:
        return set()


def _free_path(directory: Path, name: str, taken: set[str]) -> Path:
    return directory / next(candidate for candidate in _numbered_names(name) if _name_key(candidate) not in taken)


def _safe_archive_relative_path(path: Path) -> str:
    """Return one worker-safe POSIX archive member path."""
    parts = path.parts
    if (
        not parts
        or len(parts) > _CLOUD_DIRECTORY_MAX_DEPTH
        or any(
            part in {"", ".", ".."}
            or "\\" in part
            or "\x00" in part
            or len(part.encode("utf-8")) > 255
            for part in parts
        )
    ):
        raise HTTPException(status_code=400, detail="Directory contains an unsafe path")
    value = path.as_posix()
    if len(value.encode("utf-8")) > _CLOUD_DIRECTORY_MAX_PATH_BYTES:
        raise HTTPException(status_code=400, detail="Directory contains an overlong path")
    return value


def scan_cloud_directory(target: Path, settings: Settings) -> dict[str, Any]:
    """Snapshot regular files/directories without following symbolic links.

    Hidden entries (a name starting with '.', such as .DS_Store, ._name, .git
    or .snakemake) are left out together with everything under them and are
    reported, the way workflow tools ignore hidden files. Any other entry the
    single-file gate refuses (credential and key files, this install's
    settings or config) makes the whole directory a 403 naming it.
    """
    is_sensitive = sensitive_path_check(settings)
    directories: list[tuple[str, Path, os.stat_result]] = []
    files: list[tuple[str, Path, os.stat_result]] = []
    excluded: list[str] = []
    total_bytes = 0
    pending: list[tuple[Path, Path]] = [(target, Path())]

    while pending:
        current, relative_root = pending.pop()
        try:
            with os.scandir(current) as iterator:
                entries = sorted(iterator, key=lambda entry: entry.name)
        except OSError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Could not inspect directory input: {exc}",
            ) from exc
        for entry in entries:
            relative = relative_root / entry.name
            shown = relative.as_posix()
            try:
                # Not entry.stat(): on Windows a DirEntry reports st_ino and
                # st_dev as 0, so the identity check at archive time would
                # see every entry as replaced.
                info = os.lstat(entry.path)
            except OSError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"Could not inspect directory entry: {shown}",
                ) from exc
            # Links are refused before the hidden-name exclusion, so a hidden
            # link is refused rather than skipped unseen. os.lstat reports a
            # Windows directory junction as a plain directory; only its reparse
            # tag tells it apart. Other reparse tags (OneDrive placeholders, for
            # one) are ordinary files.
            if stat_module.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == getattr(
                stat_module, "IO_REPARSE_TAG_MOUNT_POINT", -1
            ):
                raise HTTPException(
                    status_code=400,
                    detail=f"Directory inputs cannot contain symbolic links: {shown}",
                )
            if entry.name.startswith("."):
                # Not descended into: what is under a hidden directory is
                # neither inspected nor uploaded.
                excluded.append(shown)
            else:
                relative_name = _safe_archive_relative_path(relative)
                if is_sensitive(Path(entry.path)):
                    raise HTTPException(
                        status_code=403,
                        detail=f"Directory contains a protected file: {relative_name}",
                    )
                if stat_module.S_ISDIR(info.st_mode):
                    directories.append((relative_name, Path(entry.path), info))
                    pending.append((Path(entry.path), relative))
                elif stat_module.S_ISREG(info.st_mode):
                    total_bytes += info.st_size
                    if total_bytes > CLOUD_MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail="Directory exceeds the 5 GB cloud upload limit",
                        )
                    files.append((relative_name, Path(entry.path), info))
                else:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Directory inputs may contain only regular files and directories: {relative_name}",
                    )
            # Excluded entries count too: the bound is on the work the scan does.
            if len(directories) + len(files) + len(excluded) > _CLOUD_DIRECTORY_MAX_ENTRIES:
                raise HTTPException(
                    status_code=413,
                    detail=f"Directory exceeds {_CLOUD_DIRECTORY_MAX_ENTRIES} entries",
                )

    return {
        "directories": sorted(directories, key=lambda item: item[0]),
        "files": sorted(files, key=lambda item: item[0]),
        "bytes": total_bytes,
        "entries": len(directories) + len(files),
        "excluded": sorted(excluded),
    }


def cloud_directory_exclusions(snapshot: dict[str, Any]) -> dict[str, Any]:
    """The hidden entries a directory input leaves out: a count and a capped list."""
    excluded: list[str] = snapshot["excluded"]
    return {
        "excluded": len(excluded),
        "excluded_paths": excluded[:CLOUD_DIRECTORY_MAX_EXCLUDED_LISTED],
    }


def _same_file_snapshot(before: os.stat_result, after: os.stat_result) -> bool:
    return (
        stat_module.S_ISREG(after.st_mode)
        and before.st_dev == after.st_dev
        and before.st_ino == after.st_ino
        and before.st_size == after.st_size
        and before.st_mtime_ns == after.st_mtime_ns
    )


def write_cloud_directory_archive(snapshot: dict[str, Any], destination: Path) -> int:
    """Write a deterministic, link-free tar from a previously bounded snapshot."""
    try:
        with tarfile.open(destination, mode="w", format=tarfile.PAX_FORMAT) as archive:
            for relative, path, before in snapshot["directories"]:
                try:
                    after = path.lstat()
                except OSError as exc:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Directory changed while it was being staged: {relative}",
                    ) from exc
                if (
                    not stat_module.S_ISDIR(after.st_mode)
                    or before.st_dev != after.st_dev
                    or before.st_ino != after.st_ino
                ):
                    raise HTTPException(
                        status_code=409,
                        detail=f"Directory changed while it was being staged: {relative}",
                    )
                member = tarfile.TarInfo(f"{relative}/")
                member.type = tarfile.DIRTYPE
                member.mode = 0o755
                member.mtime = 0
                archive.addfile(member)

            for relative, path, before in snapshot["files"]:
                flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
                try:
                    descriptor = os.open(path, flags)
                except OSError as exc:
                    raise HTTPException(
                        status_code=409,
                        detail=f"File changed while it was being staged: {relative}",
                    ) from exc
                with os.fdopen(descriptor, "rb") as source:
                    after = os.fstat(source.fileno())
                    if not _same_file_snapshot(before, after):
                        raise HTTPException(
                            status_code=409,
                            detail=f"File changed while it was being staged: {relative}",
                        )
                    member = tarfile.TarInfo(relative)
                    member.size = after.st_size
                    member.mode = 0o644
                    member.mtime = 0
                    archive.addfile(member, source)
    except HTTPException:
        destination.unlink(missing_ok=True)
        raise
    except (OSError, tarfile.TarError) as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="Could not prepare directory upload") from exc

    size = destination.stat().st_size
    if size > CLOUD_MAX_UPLOAD_BYTES:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=413, detail="Directory archive exceeds the 5 GB upload limit")
    return size


def validate_s3_url(url: str) -> None:
    from urllib.parse import urlparse
    p = urlparse(url)
    if p.scheme != "https":
        raise HTTPException(status_code=400, detail="Only https S3 URLs are allowed")
    host = (p.hostname or "").lower()
    # AWS S3 plus the production Cloudflare R2 S3-compatible endpoint. Keep the
    # allowlist structural and suffix-anchored so a caller cannot turn this
    # relay into a generic SSRF primitive.
    aws_s3 = host.endswith(".amazonaws.com") and (
        ".s3." in host or host.startswith("s3.") or ".s3-" in host
    )
    cloudflare_r2 = re.fullmatch(
        r"[0-9a-f]{32}\.r2\.cloudflarestorage\.com", host
    ) is not None
    ok = aws_s3 or cloudflare_r2
    if not ok:
        raise HTTPException(status_code=400, detail="URL is not an S3 endpoint")


def _sync_s3_put(info: dict[str, Any], local_path: Path, url: str, content_type: str) -> None:
    import httpx
    try:
        size = local_path.stat().st_size
        info["total"] = size

        def gen() -> Any:
            with open(local_path, "rb") as fh:
                while True:
                    chunk = fh.read(_CLOUD_TRANSFER_CHUNK)
                    if not chunk:
                        break
                    info["loaded"] += len(chunk)
                    yield chunk

        with httpx.Client(timeout=None, follow_redirects=False) as client:
            resp = client.put(
                url,
                content=gen(),
                headers={"Content-Type": content_type, "Content-Length": str(size)},
            )
        if resp.status_code // 100 == 2:
            info["loaded"] = size
            info["status"] = "done"
        else:
            info["status"] = "error"
            info["error"] = f"S3 responded {resp.status_code}"
    except Exception as exc:  # noqa: BLE001 - surfaced to the client via the registry
        info["status"] = "error"
        info["error"] = str(exc)


def _sync_s3_get(info: dict[str, Any], url: str, save_path: Path) -> None:
    """Fetch *url* into *save_path*, or beside it when a file came there meanwhile; ``info["save_path"]`` says where."""
    import httpx
    temporary_path: Path | None = None
    try:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        with httpx.Client(timeout=None, follow_redirects=False) as client:
            with client.stream("GET", url) as resp:
                if resp.status_code // 100 != 2:
                    info["status"] = "error"
                    info["error"] = f"S3 responded {resp.status_code}"
                    return
                info["total"] = int(resp.headers.get("content-length") or 0)
                if info["total"] > CLOUD_MAX_UPLOAD_BYTES:
                    raise ValueError("Cloud download exceeds the maximum file size")
                descriptor, temporary_name = tempfile.mkstemp(
                    prefix=f".{save_path.name}.", suffix=".part", dir=save_path.parent,
                )
                temporary_path = Path(temporary_name)
                with os.fdopen(descriptor, "wb") as fh:
                    for chunk in resp.iter_bytes(_CLOUD_TRANSFER_CHUNK):
                        if info["loaded"] + len(chunk) > CLOUD_MAX_UPLOAD_BYTES:
                            raise ValueError("Cloud download exceeds the maximum file size")
                        fh.write(chunk)
                        info["loaded"] += len(chunk)
        # The transfer can have taken hours: the name that was free at its
        # start is looked at once more, and no file is ever replaced.
        with _PLACING:
            taken = _names_in(save_path.parent)
            if _name_key(save_path.name) in taken:
                save_path = _free_path(save_path.parent, info.get("name") or save_path.name, taken)
            os.replace(temporary_path, save_path)
        temporary_path = None
        shown_folder = str(info.get("save_path") or "").rpartition("/")[0] or save_path.parent.name
        info["save_path"] = f"{shown_folder}/{save_path.name}"
        info["status"] = "done"
    except Exception as exc:  # noqa: BLE001
        info["status"] = "error"
        info["error"] = str(exc)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def read_cloud_start(url: str) -> tuple[bytes, int]:
    """The first bytes of the file at *url*, at most ``CLOUD_READ_MAX_BYTES``, and the size of the whole.

    HTTPException when the storage does not hand it out: 404 and 403 as it
    says them (an address that has run out is a 403), anything else as 502.
    """
    import httpx

    data = bytearray()
    try:
        with httpx.Client(timeout=_CLOUD_READ_TIMEOUT, follow_redirects=False) as client:
            with client.stream("GET", url, headers={"Range": f"bytes=0-{CLOUD_READ_MAX_BYTES - 1}"}) as resp:
                if resp.status_code == 416:  # An empty file has no byte to give a part of.
                    return b"", 0
                if resp.status_code not in (200, 206):
                    status = resp.status_code if resp.status_code in (403, 404) else 502
                    raise HTTPException(status_code=status, detail=f"The storage answered {resp.status_code}")
                ranged = resp.headers.get("content-range", "").rpartition("/")[2]
                named = ranged if resp.status_code == 206 else resp.headers.get("content-length", "")
                # As it is stored: unpacking on the way could make any number of bytes of a few.
                for chunk in resp.iter_raw():
                    data += chunk[: CLOUD_READ_MAX_BYTES - len(data)]
                    # A storage that knows no ranges sends the whole file.
                    if len(data) >= CLOUD_READ_MAX_BYTES:
                        break
    except httpx.HTTPError as exc:
        # Not the message: it can hold the address, which is the right to read the file.
        raise HTTPException(status_code=502, detail="The cloud storage could not be reached") from exc
    return bytes(data), max(len(data), int(named) if named.isdigit() else 0)


class CloudTransferService:
    """The transfers this app runs between the workspace and cloud storage, and the folder archives awaiting upload.

    One lives on ``app.state`` (see ``AppState.cloud_transfers``). Each
    transfer runs on a worker thread in a task the service keeps a reference
    to and whose failure is logged. Expired records are dropped whenever the
    service is used, and the archives left on disk are deleted at shutdown. A
    file that cannot be deleted (on Windows another process may hold it open)
    is logged and tried again by the next call that prunes and at shutdown;
    it never fails the request that happened to prune.
    """

    def __init__(
        self,
        *,
        finished_ttl: float = _FINISHED_TRANSFER_TTL,
        archive_ttl: float = _CLOUD_DIRECTORY_ARCHIVE_TTL,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._finished_ttl = finished_ttl
        self._archive_ttl = archive_ttl
        self._clock = clock
        self._transfers: dict[str, dict[str, Any]] = {}
        self._finished_at: dict[str, float] = {}
        # Where the downloads that are still running will save their file.
        self._saving: dict[str, Path] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        # Archives are recorded by the worker thread that wrote them.
        self._archives_lock = threading.Lock()
        self._archives: dict[str, dict[str, Any]] = {}
        # Archive files that could not be deleted, guarded by _archives_lock.
        self._undeleted: set[Path] = set()

    def start_upload(
        self, name: str, total: int, local_path: Path, url: str, content_type: str, *, remove_after: bool = False,
    ) -> dict[str, Any]:
        """Start sending *local_path* to the presigned *url*; returns the new transfer with its ``transfer_id``."""
        info = {"direction": "upload", "name": name, "loaded": 0, "total": total, "status": "active", "error": None}

        def send() -> None:
            try:
                _sync_s3_put(info, local_path, url, content_type)
            finally:
                if remove_after:
                    self._remove_file(local_path)

        return self._start(info, "cloud upload", send)

    def start_download(
        self, name: str, url: str, save_path: Path, *, downloads_root: Path | None = None,
    ) -> dict[str, Any]:
        """Start fetching the presigned *url*; returns the new transfer with its ``transfer_id``.

        The file is saved as *save_path*, or beside it under the next free
        name: no file is replaced, neither one that is there nor one another
        download is still fetching. The record's ``save_path`` says where,
        from *downloads_root* on when the file goes into a folder below it.
        """
        shown = save_path.parent.relative_to((downloads_root or save_path.parent).parent).as_posix()
        running = {_name_key(path.name) for path in self._saving.values() if path.parent == save_path.parent}
        chosen = _free_path(save_path.parent, save_path.name, _names_in(save_path.parent) | running)
        info: dict[str, Any] = {
            "direction": "download", "name": name, "loaded": 0, "total": 0, "status": "active", "error": None,
            "save_path": f"{shown}/{chosen.name}",
        }
        started = self._start(info, "cloud download", lambda: _sync_s3_get(info, url, chosen))
        self._saving[started["transfer_id"]] = chosen
        return started

    def _start(self, info: dict[str, Any], label: str, work: Callable[[], None]) -> dict[str, Any]:
        self.prune()
        tid = uuid.uuid4().hex
        self._transfers[tid] = info
        task = asyncio.create_task(asyncio.to_thread(work))
        self._tasks.add(task)
        task.add_done_callback(lambda done: self._finished(tid, f"{label} {tid}", done))
        return {"transfer_id": tid, **info}

    def _finished(self, tid: str, label: str, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        self._saving.pop(tid, None)
        self._finished_at[tid] = self._clock()
        try:
            task.result()
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("%s failed", label)

    def transfer(self, tid: str) -> dict[str, Any] | None:
        """A copy of one transfer's progress, or None when it is unknown or expired."""
        self.prune()
        info = self._transfers.get(tid)
        return dict(info) if info is not None else None

    def prepare_archive(self, target: Path, settings: Settings) -> tuple[str, dict[str, Any], dict[str, Any]]:
        """Archive *target* and record it; returns the archive id, its record and the scan snapshot. Blocking.

        The record is made here rather than by the request handler, so an archive
        finished after its request went away still expires with the others.
        """
        snapshot = scan_cloud_directory(target, settings)
        descriptor, temporary_name = tempfile.mkstemp(prefix="bionodulo-cloud-input-", suffix=".tar")
        os.close(descriptor)
        temporary_path = Path(temporary_name)
        size = write_cloud_directory_archive(snapshot, temporary_path)
        archive_id = uuid.uuid4().hex
        record = {
            "path": str(temporary_path),
            "size": size,
            "entries": snapshot["entries"],
            "created_at": self._clock(),
            "name": f"{target.name or 'directory'}.tar",
        }
        with self._archives_lock:
            self._archives[archive_id] = record
            # A stuck file someone removed frees its name for a new archive,
            # which must not be deleted as a leftover.
            self._undeleted.discard(temporary_path)
        return archive_id, dict(record), snapshot

    def archive(self, archive_id: str) -> dict[str, Any] | None:
        """The record of a prepared archive, or None when it is unknown or expired."""
        self.prune()
        with self._archives_lock:
            return self._archives.get(archive_id)

    def take_archive(self, archive_id: str) -> dict[str, Any] | None:
        """Remove a prepared archive's record and hand it over; its file is now the caller's."""
        with self._archives_lock:
            return self._archives.pop(archive_id, None)

    def discard_archive(self, archive_id: str) -> None:
        """Forget a prepared archive and delete its file (a file that cannot be deleted is tried again later)."""
        record = self.take_archive(archive_id)
        if record:
            self._remove_file(Path(record["path"]))

    def _remove_file(self, path: Path) -> None:
        """Delete an archive file; one that cannot be deleted is remembered, logged, and tried again later."""
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            with self._archives_lock:
                first = path not in self._undeleted
                self._undeleted.add(path)
            log = logger.warning if first else logger.debug
            log("Cannot delete the archive %s (%s); it will be tried again later", path, error)
        else:
            with self._archives_lock:
                self._undeleted.discard(path)

    def _retryable_paths(self) -> list[Path]:
        """The undeleted files that no live record owns; the caller holds ``_archives_lock``."""
        live = {Path(record["path"]) for record in self._archives.values()}
        return [path for path in self._undeleted if path not in live]

    def prune(self) -> None:
        """Drop expired archives (deleting their files) and transfers that ended long enough ago."""
        now = self._clock()
        with self._archives_lock:
            expired = [
                archive_id
                for archive_id, record in self._archives.items()
                if float(record.get("created_at", 0)) < now - self._archive_ttl
            ]
            paths = [Path(self._archives.pop(archive_id)["path"]) for archive_id in expired]
            paths.extend(path for path in self._retryable_paths() if path not in paths)
        for path in paths:
            self._remove_file(path)
        for tid, finished_at in list(self._finished_at.items()):
            if finished_at < now - self._finished_ttl:
                self._finished_at.pop(tid, None)
                self._transfers.pop(tid, None)

    def shutdown(self) -> None:
        """Delete every archive still waiting for its upload; a transfer in flight finishes on its thread.

        Never raises: the files that stay behind are named in one warning.
        """
        with self._archives_lock:
            paths = [Path(record["path"]) for record in self._archives.values()]
            self._archives.clear()
            paths.extend(path for path in self._undeleted if path not in paths)
        for path in paths:
            self._remove_file(path)
        with self._archives_lock:
            left = sorted(str(path) for path in self._undeleted)
        if left:
            logger.warning("Archives left in the temporary folder: %s", ", ".join(left))
