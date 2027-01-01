"""Shared staging, download, and validation for focused workflow input nodes.

Provides nodes for importing bioinformatics data files into workflows.
These nodes serve as workflow entry points for various file formats.

URL-aware: any input that looks like an http(s)/ftp URL is fetched to a
workspace-scoped cache directory on first run; subsequent runs reuse the
cached copy, until a person has the step run again or empties the store of
results (bionodulo.nodes.stored_answers). This replaces the older "Download example data" startup
prompt — templates ship URLs directly in their node params and download on
demand instead of requiring a separate up-front fetch.
"""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import http.client
import json
import logging
import lzma
import os
import re
import shutil
import stat
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import weakref
import zipfile
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from shlex import quote
from typing import Any, ClassVar

from bionodulo.core.credentials import REDACTED
from bionodulo.core.downloads import BrokenDownload, announced_length, in_short, pieces
from bionodulo.core.netguard import assert_safe_url, reads_as_public
from bionodulo.nodes.command_node import CommandNode
from bionodulo.nodes.in_shell import ShellStep, for_each, whole, whole_in_folder
from bionodulo.nodes.packed_files import (
    is_whole,
    packed_files_in,
    require_whole,
    stop_if_asked,
    tell_the_step,
    what_is_known,
)
from bionodulo.nodes.stored_answers import last_cleared, may_use, note_asked
from bionodulo import __version__ as _BIONODULO_VERSION

logger = logging.getLogger(__name__)

URL_SCHEMES = frozenset({"http", "https", "ftp"})
_DOWNLOAD_CHUNK_BYTES = 1024 * 256

# Version comes from the package: the literal used to say 2.0, a release
# that never existed.
_HTTP_USER_AGENT = (
    f"BioNodulo/{_BIONODULO_VERSION} "
    "(https://github.com/Classacre/BioNodulo; input-node downloader)"
)
_DOWNLOAD_TIMEOUT_S = 300
# For a question that a run can go on without.
_ASK_TIMEOUT_S = 15


def _check_address(url: str) -> None:
    """Refuse a URL whose host is loopback, link-local or, unless allowed, private.

    The rule of the HTTP Request node (bionodulo.core.netguard): a workflow
    from someone else must not make this machine fetch from a server inside
    the person's own network or from a cloud machine's metadata address. A lab
    that keeps its data on an internal server sets
    BIONODULO_ALLOW_PRIVATE_EGRESS=1 for the app.
    """
    assert_safe_url(url, schemes=URL_SCHEMES)


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an address the same rule allows."""

    def redirect_request(
        self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any, newurl: str,
    ) -> urllib.request.Request | None:
        try:
            _check_address(newurl)
        except ValueError as exc:
            raise ValueError(f"Refusing the redirect to {newurl!r}: {exc}") from exc
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _urlopen(request: urllib.request.Request, *, timeout: float) -> Any:
    """Open *request* after checking its address, checking every redirect before it is followed."""
    _check_address(request.full_url)
    return urllib.request.build_opener(_CheckedRedirects).open(request, timeout=timeout)


class _CorruptDownload(BrokenDownload):
    """The downloaded bytes are not what the file must hold; a second download may mend it."""


def _warn(message: str) -> None:
    """Say it in the log of the app and in that of the step."""
    logger.warning("%s", message)
    tell_the_step("warn", message)


# The lock of each cache entry that a step looks up or fills now.
_ENTRY_LOCKS: weakref.WeakValueDictionary[str, threading.Lock] = weakref.WeakValueDictionary()
_ENTRY_LOCKS_LOCK = threading.Lock()


@contextmanager
def _alone_at(entry: Path) -> Iterator[None]:
    """Look up and fill the cache entry *entry* while no other step of this app does.

    The input steps of a run work side by side. Without this, two with the
    same address both download it, and on Windows the second cannot put its
    file in place while the first is copied. A step that waits here still ends
    when its run is stopped.
    """
    with _ENTRY_LOCKS_LOCK:
        lock = _ENTRY_LOCKS.setdefault(os.path.normcase(os.path.abspath(entry)), threading.Lock())
    while not lock.acquire(timeout=0.1):
        stop_if_asked()
    try:
        yield
    finally:
        lock.release()


# A record next to every file or folder this downloader puts in the cache:
# what it was fetched from and the digest of what was written. A cache entry
# without its record, or whose content no longer has the recorded digest,
# was not written by this downloader and is fetched again. Older versions did
# not compare what came with the length the server announced; a record without
# the mark for that is one of theirs. The record also says when the entry was
# fetched, and which emptying of the store of results was the last one then.
_RECORD_SUFFIX = ".bionodulo-download.json"
_LENGTH_COMPARED = "length_compared"
_DIGEST_CHUNK_BYTES = 1024 * 1024


def _record_path(entry: Path) -> Path:
    return entry.with_name(f".{entry.name}{_RECORD_SUFFIX}")


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_DIGEST_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _content_digest(entry: Path) -> str | None:
    """The digest of a file, or of a folder's names, links and file contents; None for anything else."""
    if entry.is_symlink():
        return None
    if entry.is_file():
        return f"file:{_file_digest(entry)}"
    if not entry.is_dir():
        return None
    digest = hashlib.sha256()
    for path in sorted(_tree(entry), key=lambda item: item.relative_to(entry).as_posix()):
        relative = path.relative_to(entry).as_posix()
        if path.is_symlink():
            digest.update(f"L\0{relative}\0{os.readlink(path)}\n".encode("utf-8", "surrogateescape"))
        elif path.is_dir():
            digest.update(f"D\0{relative}\n".encode("utf-8", "surrogateescape"))
        elif path.is_file():
            digest.update(f"F\0{relative}\0{_file_digest(path)}\n".encode("utf-8", "surrogateescape"))
        else:
            return None
    return f"folder:{digest.hexdigest()}"


def _tree(folder: Path) -> list[Path]:
    """Everything below *folder*, without following a link to a folder."""
    found: list[Path] = []
    for root, folders, files in os.walk(folder, followlinks=False):
        found.extend(Path(root) / name for name in (*folders, *files))
    return found


def _record_download(entry: Path, source: str, record_path: Path | None = None) -> None:
    """Write the record of *entry*, which this downloader has just put in place from *source*.

    The record is kept at *record_path*, next to the entry unless the caller keeps
    its records elsewhere.
    """
    record_path = record_path or _record_path(entry)
    record = {
        "source": source, "name": entry.name, "digest": _content_digest(entry), _LENGTH_COMPARED: True,
        "fetched_at": time.time(), "cleared": last_cleared(),
    }
    _write_record(record_path, record)
    note_asked(str(entry))


def _write_record(record_path: Path, record: dict[str, Any]) -> None:
    record_path.parent.mkdir(parents=True, exist_ok=True)
    staged = _temporary_path(record_path.parent, prefix=".record-", suffix=".part")
    try:
        staged.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
        os.replace(staged, record_path)
    finally:
        staged.unlink(missing_ok=True)


def _cut_short_before(entry: Path, source: str, record_path: Path, record: dict[str, Any]) -> bool:
    """Whether the server names more bytes for *source* than *entry* holds, which an older version recorded as whole.

    The server is asked until it has answered once. Without an answer the
    entry is used, so that a computer without a connection can go on.
    """
    # Closed before the content is read. Not HEAD: an address that was signed for GET refuses it, and FTP has none.
    request = urllib.request.Request(source, headers={"User-Agent": _HTTP_USER_AGENT})
    unsure = f"{entry.name} was downloaded by an older version, which did not notice when a download broke off. "
    try:
        with _urlopen(request, timeout=_ASK_TIMEOUT_S) as response:
            announced = announced_length(response)
    except urllib.error.HTTPError as exc:
        announced = None
        exc.close()
        _warn(f"{unsure}Its size could not be compared: the server answers {exc.code}. The file is used as it is")
        if exc.code >= 500 or exc.code == 429:
            return False
    except (OSError, ValueError, http.client.HTTPException) as exc:
        _warn(f"{unsure}Its size could not be compared: {exc}. The file is used as it is")
        return False
    held = entry.stat().st_size
    if announced is not None and held < announced:
        # Now, so that the next run does not take it when the server is gone by then.
        record_path.unlink(missing_ok=True)
        _warn(f"{unsure}It holds {held:,} bytes, and the server names {announced:,}. It is downloaded again")
        return True
    _write_record(record_path, {**record, _LENGTH_COMPARED: True})
    return False


def _downloaded_here(entry: Path, source: str, record_path: Path | None = None, *, as_sent: bool = False) -> bool:
    """Whether *entry* is what this downloader fetched from *source* and recorded (at *record_path*).

    A file that breaks off is not: the connection may have ended early. A
    packed one shows it. Any other is compared with the size the server names
    when it holds the bytes *as_sent* and an older version recorded it. One
    that is whole does not count either when a person asked for a new one.
    The log of the step says when the one it uses was fetched.
    """
    if not (entry.exists() or entry.is_symlink()):
        return False
    record_path = record_path or _record_path(entry)
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = None
    if isinstance(record, dict) and not may_use(str(entry), record.get("cleared")):
        logger.info("Fetching %s again, because a new result was asked for", entry)
        return False
    usable = (
        isinstance(record, dict)
        and record.get("source") == source
        and record.get("name") == entry.name
        and isinstance(record.get("digest"), str)
        and record["digest"] == _content_digest(entry)
        and (entry.is_dir() or is_whole(entry))
    )
    if not usable:
        logger.warning(
            "Not using %s from the download cache: it breaks off, or this downloader did not write it as it is now; "
            "fetching it again",
            entry,
        )
        return False
    if as_sent and not record.get(_LENGTH_COMPARED) and _cut_short_before(entry, source, record_path, record):
        return False
    fetched_at = record.get("fetched_at")
    moment = datetime.fromtimestamp(
        fetched_at if isinstance(fetched_at, (int, float)) else record_path.stat().st_mtime, timezone.utc
    )
    tell_the_step(
        "info",
        f"Uses the download of {entry.name} from {moment:%Y-%m-%d %H:%M} UTC. Run the step again without the cache to "
        "fetch it anew",
    )
    return True


def _set_aside(entry: Path) -> Path | None:
    """Move a cache entry that is not to be used out of the way (deleted after its replacement is in place)."""
    if not (entry.exists() or entry.is_symlink()):
        return None
    aside = Path(tempfile.mkdtemp(prefix=f".{entry.name}.stale-", dir=entry.parent))
    aside.rmdir()
    os.replace(entry, aside)
    return aside


def _remove_entry(path: Path | None) -> None:
    if path is None:
        return
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _looks_like_url(value: Any) -> bool:
    """Return True when *value* is a plausible http(s)/ftp URL string."""
    if not isinstance(value, str):
        return False
    if "://" not in value:
        return False
    try:
        parsed = urllib.parse.urlparse(value)
    except ValueError:
        return False
    return parsed.scheme.lower() in URL_SCHEMES and bool(parsed.netloc)


# NCBI E-utilities efetch endpoint. Used so a single input node can pull a
# record by accession instead of needing a separate fetch node.
_NCBI_EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"


def _ncbi_efetch_url(
    accession: str,
    *,
    email: str,
    db: str = "nuccore",
    rettype: str = "fasta",
) -> str:
    """Build an identified NCBI EFetch URL using the audited service adapter."""
    from bionodulo.nodes.builtin.ncbi_family.adapter import identified_params

    ids = ",".join(part.strip() for part in str(accession).split(",") if part.strip())
    query = urllib.parse.urlencode(
        {
            "db": db,
            "id": ids,
            "rettype": rettype,
            "retmode": "text",
            **identified_params(email=email),
        }
    )
    return f"{_NCBI_EFETCH}?{query}"


def _safe_filename(url: str) -> str:
    """Derive a display-safe basename while cache identity remains URL-scoped."""
    parsed = urllib.parse.urlparse(url)
    name = Path(parsed.path).name or "download"
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "download"


def _url_cache_key(url: str) -> str:
    """Return a collision-resistant identity for the complete URL."""

    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def _source_basename(value: Any) -> str:
    """Return the path basename of a local path or URL, excluding its query."""

    raw = os.fsdecode(os.fspath(value))
    parsed = urllib.parse.urlparse(raw)
    path = parsed.path if parsed.scheme and parsed.netloc else raw
    return Path(path).name


def _is_compressed_vcf(value: Any) -> bool:
    name = _source_basename(value).lower()
    return name.endswith((".vcf.gz", ".vcf.bgz", ".bgz"))


def _vcf_index_suffix(value: Any) -> str:
    name = _source_basename(value).lower()
    for suffix in (".tbi", ".csi"):
        if name.endswith(suffix):
            return suffix
    return ""


def _cache_root(context: Any) -> Path:
    """Workspace-scoped URL download cache root.

    Keeping the cache inside the workspace makes provenance obvious (the
    user can `ls` it) and means moving / archiving the workspace also moves
    the cached inputs. The legacy `manager/example_data.py` path is *not*
    reused because templates may now reference any URL, not just curated
    ones.
    """
    if context is not None:
        workspace = getattr(context, "workspace_dir", None)
        if workspace:
            return Path(workspace) / ".bionodulo" / "url_cache"
    return Path.home() / ".bionodulo" / "url_cache"


def _temporary_path(directory: Path, *, prefix: str, suffix: str) -> Path:
    descriptor, value = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=directory)
    os.close(descriptor)
    return Path(value)


# Emit at most this often, so a fast download cannot flood the event stream.
_PROGRESS_INTERVAL_S = 0.25


def _copy_with_progress(response: Any, fh: Any, context: Any, url: str) -> None:
    """Stream `response` into `fh`, emitting node_download_progress as it goes.

    Downloads were previously a silent `shutil.copyfileobj`, so a node fetching
    a multi-GB reference looked identical to a hung one. The UI renders these
    events as a progress bar on the node itself.

    Emission is throttled and best-effort: a context without `emit` (unit tests,
    the CLI) just copies, and a failing emit must never abort a download that is
    otherwise fine.

    Raises BrokenDownload when the connection ends before the announced length.
    """
    emit = getattr(context, "emit", None)
    node_id = getattr(context, "node_id", None)
    run_id = getattr(context, "run_id", None)

    total = announced_length(response) or 0
    read = 0
    last = 0.0
    for chunk in pieces(response, url, _DOWNLOAD_CHUNK_BYTES):
        stop_if_asked()
        fh.write(chunk)
        read += len(chunk)
        if emit is None or node_id is None:
            continue
        now = time.monotonic()
        if now - last < _PROGRESS_INTERVAL_S:
            continue
        last = now
        try:
            emit(
                "node_download_progress",
                {
                    "run_id": run_id,
                    "node_id": node_id,
                    "url": url,
                    "downloaded_bytes": read,
                    # 0 when the server sends no Content-Length; the UI shows an
                    # indeterminate bar rather than a wrong percentage.
                    "total_bytes": total,
                },
            )
        except Exception:  # noqa: BLE001 - progress must never fail a download
            logger.debug("download progress emit failed", exc_info=True)

    if emit is not None and node_id is not None:
        try:
            emit(
                "node_download_progress",
                {
                    "run_id": run_id,
                    "node_id": node_id,
                    "url": url,
                    "downloaded_bytes": read,
                    "total_bytes": total or read,
                    "done": True,
                },
            )
        except Exception:  # noqa: BLE001
            logger.debug("final download progress emit failed", exc_info=True)


def _validate_fasta_lines(path: Path, max_report: int = 3) -> None:
    """Reject a decompressed FASTA whose sequence lines break uniform width.

    samtools faidx and most indexers require equal-length sequence lines; a
    torn write (short line followed by more sequence) makes every downstream
    index build fail with an opaque format error. Observed live: a cached
    GRCh38 reference carried 833,444 truncated lines for months and killed
    five workflow attempts at the first faidx. The scan accepts the final
    line of each record being shorter (normal FASTA tail); a short line
    followed by another sequence line is the defect. Returns the first
    offending line numbers in the raised message.
    """
    bad: list[int] = []
    current_width: int | None = None
    pending_short: int | None = None  # lineno of a shorter line awaiting its successor
    with path.open("rb") as fh:
        for lineno, raw in enumerate(fh, 1):
            line = raw.rstrip(b"\r\n")
            if line.startswith(b">"):
                # A shorter line right before a header is the record tail: legal.
                pending_short = None
                current_width = None
                continue
            if not line:
                continue
            if pending_short is not None:
                # Sequence continued after a short line: that short line was a defect.
                bad.append(pending_short)
                pending_short = None
                if len(bad) >= max_report:
                    break
            if current_width is None:
                current_width = len(line)
            elif len(line) == current_width:
                pass
            elif len(line) < current_width:
                pending_short = lineno  # legal only if a header (or EOF) follows
            else:
                bad.append(lineno)  # longer than the record width cannot be a tail
                if len(bad) >= max_report:
                    break
    # EOF after a short line is a legal tail; pending_short simply expires.
    if bad:
        raise _CorruptDownload(
            f"Downloaded FASTA has non-uniform sequence line lengths "
            f"(first bad lines: {bad}); the transfer is corrupt. "
            f"Delete {path} and retry, or verify the source."
        )


def _say_again(name: str, exc: BrokenDownload) -> None:
    _warn(f"Downloads {name} a second time, because the first try failed: {in_short(exc)}")


def _not_complete(name: str, reason: str) -> str:
    # Without the address, which can hold a key.
    return (
        f"The download of {name} is not complete, or damaged: {reason}. Run the workflow again to download it again, or "
        "check the file on the server"
    )


def _download_to_cache(
    url: str,
    context: Any,
    *,
    decompress_gzip: bool = True,
    filename: str = "",
) -> Path:
    """Download *url* into the workspace cache, returning the local path.

    The complete URL SHA-256 selects an isolated cache directory, so unrelated
    URLs with the same basename cannot alias. Downloaded and decompressed bytes
    are promoted with ``os.replace`` only after the whole operation succeeds,
    and FASTA outputs are structurally validated before promotion so a torn
    transfer cannot poison the cache.

    When ``decompress_gzip`` is true, URLs ending in ``.gz`` are transparently
    decompressed and the cached filename loses that suffix. Callers such as
    ``InputVCFNode`` disable this to preserve bgzip bytes and sidecar identity.

    A cached file is used only with the record this downloader wrote when it
    put the file in place, and only while the file still has the recorded
    digest; anything else found there is fetched again. Every address, and
    every address a server redirects to, is checked before it is fetched.
    """
    cache_dir = _cache_root(context) / _url_cache_key(url)
    cache_dir.mkdir(parents=True, exist_ok=True)
    fname = _safe_filename(filename or url)
    gunzip = decompress_gzip and fname.lower().endswith(".gz")
    if gunzip:
        fname = fname[:-3] or "download"
    dest = cache_dir / fname
    with _alone_at(cache_dir):
        if _downloaded_here(dest, url, as_sent=not gunzip):
            logger.debug("URL cache hit: %s -> %s", url, dest)
        else:
            _fetch_file(url, dest, context, gunzip=gunzip)
    return dest


def _fetch_file(url: str, dest: Path, context: Any, *, gunzip: bool) -> None:
    """Download *url* to *dest*, unpacked with *gunzip*, and record it; a second time when the first is damaged."""
    cache_dir, fname = dest.parent, dest.name
    is_fasta = fname.lower().endswith((".fa", ".fasta", ".fna"))
    logger.info("Downloading URL cache key %s -> %s", _url_cache_key(url)[:12], dest)
    for attempt in (1, 2):
        req = urllib.request.Request(url, headers={"User-Agent": _HTTP_USER_AGENT})
        fetched = _temporary_path(
            cache_dir,
            prefix=".download-",
            suffix=".part",
        )
        download_path: Path | None = fetched
        decoded_path: Path | None = None
        try:
            with _urlopen(req, timeout=_DOWNLOAD_TIMEOUT_S) as response:
                with download_path.open("wb") as fh:
                    _copy_with_progress(response, fh, context, url)
            if gunzip:
                decoded_path = _temporary_path(cache_dir, prefix=".decoded-", suffix=".part")
                try:
                    with gzip.open(download_path, "rb") as gz_fh, decoded_path.open("wb") as out_fh:
                        shutil.copyfileobj(gz_fh, out_fh)
                except (EOFError, zlib.error) as exc:
                    raise _CorruptDownload(_not_complete(fname, str(exc))) from exc
                if is_fasta:
                    _validate_fasta_lines(decoded_path)
                stale = _set_aside(dest) if dest.is_dir() and not dest.is_symlink() else None
                os.replace(decoded_path, dest)
                decoded_path = None
            else:
                if is_fasta:
                    _validate_fasta_lines(download_path)
                if not is_whole(fetched):
                    raise _CorruptDownload(_not_complete(fname, "the packed file could not be read to its end"))
                note_whole = what_is_known(fetched)
                stale = _set_aside(dest) if dest.is_dir() and not dest.is_symlink() else None
                os.replace(download_path, dest)
                note_whole(dest)
                download_path = None
            _remove_entry(stale)
            _record_download(dest, url)
        except BrokenDownload as exc:
            # The bytes on disk are not what the file must hold.
            # Drop them and retry once; a second failure propagates.
            if download_path is not None:
                download_path.unlink(missing_ok=True)
            if decoded_path is not None:
                decoded_path.unlink(missing_ok=True)
            if attempt == 2:
                raise
            _say_again(dest.name, exc)
            continue
        finally:
            if download_path is not None:
                download_path.unlink(missing_ok=True)
            if decoded_path is not None:
                decoded_path.unlink(missing_ok=True)
        return


_ARCHIVE_SUFFIXES = (".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz", ".tar", ".zip")


def _looks_like_archive(name: str) -> bool:
    return name.lower().endswith(_ARCHIVE_SUFFIXES)


def _safe_extract_members(archive_root: Path, names: list[str]) -> None:
    """Reject any member that would land outside *archive_root*.

    Archive members are attacker-controlled text: an entry named ``../../etc/x``
    or an absolute path escapes the extraction directory (the "tar slip" class).
    Resolve each destination and require it stay inside the root.
    """
    root = archive_root.resolve()
    for name in names:
        target = (root / name).resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"Refusing to extract archive member outside the target directory: {name}")


def _extract_archive(archive: Path, destination: Path) -> None:
    """Extract a tar/zip archive into *destination*, refusing unsafe members."""
    destination.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as zf:
            _safe_extract_members(destination, zf.namelist())
            zf.extractall(destination)
        return
    with tarfile.open(archive) as tf:
        members = tf.getmembers()
        # Symlinks/hardlinks can also point outside the root even when the
        # member name itself looks benign, so check their targets too.
        for member in members:
            if member.issym() or member.islnk():
                link = member.linkname
                resolved = (destination / Path(member.name).parent / link).resolve()
                root = destination.resolve()
                if resolved != root and root not in resolved.parents:
                    raise ValueError(
                        f"Refusing to extract archive link pointing outside the target: {member.name}"
                    )
        _safe_extract_members(destination, [member.name for member in members])
        # `filter="data"` is CPython's own hardening (default from 3.14): it
        # strips absolute paths, ".." components, links escaping the root, and
        # unsafe modes/device files. Belt and braces with the checks above,
        # which give a clearer error and cover older interpreters.
        try:
            tf.extractall(destination, filter="data")
        except TypeError:  # Python < 3.12 has no `filter` argument
            tf.extractall(destination)


def _flatten_single_root(directory: Path) -> Path:
    """Return the real content root of an extracted archive.

    Archives conventionally wrap everything in one top-level directory
    (``k2_viral_20240112/...``), so returning the extraction directory itself
    would hand consumers a folder containing exactly one folder.
    """
    entries = [entry for entry in directory.iterdir() if entry.name not in (".", "..")]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return directory


def _wrap_file_in_directory(downloaded: Path) -> Path:
    """Return a directory containing `downloaded`, for directory inputs.

    Some tools only accept a directory (dorado scans a POD5 *directory*), while
    the public dataset is published as a single file. Without this, pointing a
    directory input at that URL downloads the file and then fails validation
    with "Expected a directory input, got file" -- forcing the file to be
    committed to the repo instead of fetched from its real source.

    Deliberately URL-only: a *local* path that is a file is more likely a
    mistake than an intent, and should keep failing loudly.
    """
    wrapper = downloaded.parent / f"{downloaded.name}.asdir"
    target = wrapper / downloaded.name
    with _alone_at(downloaded.parent):
        # The folder is handed to the tool whole: it holds the downloaded file
        # and nothing else, whatever was left in it.
        if wrapper.is_symlink() or (wrapper.exists() and not wrapper.is_dir()):
            _remove_entry(wrapper)
        wrapper.mkdir(parents=True, exist_ok=True)
        for entry in list(wrapper.iterdir()):
            if entry.name != downloaded.name or entry.is_symlink() or not entry.is_file():
                _remove_entry(entry)
        if target.exists() and not (
            os.path.samefile(downloaded, target) or _file_digest(target) == _file_digest(downloaded)
        ):
            target.unlink()
        if not target.exists():
            try:
                os.link(downloaded, target)
            except OSError:
                shutil.copy2(downloaded, target)
    return wrapper


def _download_archive_to_cache(url: str, context: Any) -> Path:
    """Download and extract an archive URL, returning the extracted directory.

    Extraction is atomic: a partially-unpacked tree is never promoted to the
    cache path, so an interrupted download can't be mistaken for a complete
    reference database on the next run.
    """
    cache_dir = _cache_root(context) / _url_cache_key(url)
    cache_dir.mkdir(parents=True, exist_ok=True)
    dest = cache_dir / "extracted"
    with _alone_at(cache_dir):
        if _downloaded_here(dest, url):
            logger.debug("URL archive cache hit: %s -> %s", url, dest)
        else:
            _fetch_archive(url, dest, context)
    return _flatten_single_root(dest)


def _fetch_archive(url: str, dest: Path, context: Any) -> None:
    """Download the archive *url*, unpack it to *dest* and record it; a second time when the first is damaged."""
    logger.info("Downloading archive %s -> %s", _url_cache_key(url)[:12], dest)
    try:
        _fetch_archive_once(url, dest, context)
    except BrokenDownload as exc:
        _say_again(_safe_filename(url), exc)
        _fetch_archive_once(url, dest, context)


def _fetch_archive_once(url: str, dest: Path, context: Any) -> None:
    cache_dir = dest.parent
    req = urllib.request.Request(url, headers={"User-Agent": _HTTP_USER_AGENT})
    download_path = _temporary_path(cache_dir, prefix=".archive-", suffix=".part")
    staging = Path(tempfile.mkdtemp(prefix=".extract-", dir=cache_dir))
    try:
        with _urlopen(req, timeout=_DOWNLOAD_TIMEOUT_S) as response:
            with download_path.open("wb") as fh:
                _copy_with_progress(response, fh, context, url)
        try:
            _extract_archive(download_path, staging)
        except (EOFError, tarfile.ReadError, zlib.error, lzma.LZMAError) as exc:
            raise _CorruptDownload(_not_complete(_safe_filename(url), str(exc))) from exc
        stale = _set_aside(dest)
        os.replace(staging, dest)
        staging = None  # type: ignore[assignment]
        _remove_entry(stale)
        _record_download(dest, url)
    finally:
        download_path.unlink(missing_ok=True)
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)


def _example_source(entry: Any) -> str:
    return str(getattr(entry, "url", None) or f"generated:{entry.category}/{entry.filename}")


def _is_kept_as_sent(entry: Any) -> bool:
    """Whether the file of an example-data entry holds the bytes of its address, unchanged."""
    return bool(getattr(entry, "url", None)) and not any(
        getattr(entry, change, None) for change in ("gunzip", "archive_member", "rename_columns")
    )


# An example-data folder is handed to a tool whole, so the records of its
# files are kept beside the category folders, not in them:
# <cache>/examples_data/.records/<category>/<folders>/.<file>.bionodulo-download.json.
_EXAMPLE_RECORDS = ".records"


def _example_record_path(dest: Path, examples_root: Path) -> Path:
    """Where the record of the example-data entry *dest*, below *examples_root*, is kept."""
    return _record_path(examples_root / _EXAMPLE_RECORDS / dest.relative_to(examples_root))


def _move_record_out(dest: Path, record_path: Path) -> None:
    """Move a record an earlier version wrote next to *dest* to *record_path*.

    A cache that version filled stays usable: the record is checked as before,
    only from its new place.
    """
    beside = _record_path(dest)
    if beside.is_symlink() or not beside.is_file():
        return
    if record_path.exists():
        beside.unlink()
        return
    record_path.parent.mkdir(parents=True, exist_ok=True)
    os.replace(beside, record_path)


def _materialise_example_entry(entry: Any, dest: Path, examples_root: Path) -> bool:
    """Download or generate a single manifest entry into *dest*, and record it."""
    record_path = _example_record_path(dest, examples_root)
    with _alone_at(dest):
        _move_record_out(dest, record_path)
        if _downloaded_here(dest, _example_source(entry), record_path, as_sent=_is_kept_as_sent(entry)):
            return True
        stale = _set_aside(dest)
        made = False
        try:
            made = _make_example_entry(entry, dest)
        finally:
            if stale is not None and not made:
                # Back in its place: it can be whole, and only a new one was asked for.
                _remove_entry(dest)
                os.replace(stale, dest)
            else:
                _remove_entry(stale)
        if made:
            _record_download(dest, _example_source(entry), record_path)
        return made


# How long a temporary file of a download stays untouched while that download
# is still in progress (the downloader waits up to 300 s for each read).
_DOWNLOAD_IN_PROGRESS_SECONDS = 15 * 60


def _download_in_progress(path: Path, entries: set[Path]) -> bool:
    """Whether *path* is the temporary file of a download of one of *entries* that is still being written.

    Another input node of the same run, another run or another app on the
    same workspace may be fetching an entry of the same folder right now
    (bionodulo.manager.example_data._download_url writes ".<name>.download-*.part"
    and ".<name>.decoded-*.part" beside the entry). Removing that file would
    fail the other download (on Windows it fails this one: the file is open).
    One left behind by a download that stopped is removed once it is stale.
    """
    name = path.name
    if not name.endswith(".part") or not any(
        path.parent == entry.parent and name.startswith((f".{entry.name}.download-", f".{entry.name}.decoded-"))
        for entry in entries
    ):
        return False
    try:
        status = path.lstat()
    except OSError:
        return False
    return stat.S_ISREG(status.st_mode) and time.time() - status.st_mtime < _DOWNLOAD_IN_PROGRESS_SECONDS


def _clear_strays(folder: Path, entries: list[Path]) -> None:
    """Remove from *folder* all but *entries* and the folders that hold them.

    Such a folder is handed to a tool whole, so a file this downloader did not
    put there must not travel with it. A download of one of the entries that
    another worker has in progress is left alone (:func:`_download_in_progress`).
    """
    keep = set(entries)
    for path in sorted(_tree(folder), key=lambda item: len(item.parts), reverse=True):
        if path in keep or _download_in_progress(path, keep):
            continue
        if path.is_dir() and not path.is_symlink() and any(kept.is_relative_to(path) for kept in keep):
            continue
        logger.warning("Removing %s from the example data cache: this downloader did not write it", path)
        _remove_entry(path)


def _make_example_entry(entry: Any, dest: Path) -> bool:
    if getattr(entry, "url", None):
        try:
            # Use the manifest downloader so the entry's `gunzip` flag is honoured
            # consistently (the generic cache helper decompresses by extension,
            # which is wrong for entries we want to keep gzipped, e.g. *.fastq.gz).
            from bionodulo.manager.example_data import _download_url

            dest.parent.mkdir(parents=True, exist_ok=True)
            _download_url(
                entry.url,
                dest,
                gunzip=getattr(entry, "gunzip", False),
                archive_member=getattr(entry, "archive_member", None),
                rename_columns=getattr(entry, "rename_columns", None),
            )
            return dest.exists()
        except BrokenDownload:
            raise  # Else the step would say that the file does not exist.
        except Exception as exc:
            _warn(f"Failed to download example data {entry.category}/{entry.filename}: {exc}")
            return False
    generator = getattr(entry, "generator", None)
    if callable(generator):
        try:
            generator(dest)
            return dest.exists()
        except Exception as exc:
            logger.warning(
                "Failed to generate example data %s/%s: %s",
                entry.category, entry.filename, exc,
            )
            return False
    return False


def _resolve_example_data_fallback(source: Any, context: Any) -> Path | None:
    """Materialise an `examples/data/<category>[/file]` path on demand.

    A template that ships synthetic example data (chip-seq, metagenomics,
    single-cell, biopython, phylogenetics) references local paths under
    ``examples/data/<category>/<file>``. Those files used to be created by
    the up-front Example Data download in the start menu; that flow was
    removed when input nodes learned to fetch URLs, so a missing path here
    is the cue to consult the same ``EXAMPLE_DATA_MANIFEST`` and either
    download (URL entries) or run the generator (synthetic entries) into
    the workspace cache.

    Category-level paths (``examples/data/<category>``, no filename)
    materialise *every* manifest entry for that category and return the
    cached directory — this covers `InputDirectoryNode` templates such as
    single-cell which expect a folder of pre-staged FASTQs.
    """
    if not isinstance(source, str):
        return None
    parts = [p for p in source.replace("\\", "/").split("/") if p]
    try:
        idx = parts.index("examples")
    except ValueError:
        return None
    if idx + 2 >= len(parts) or parts[idx + 1] != "data":
        return None
    category = parts[idx + 2]
    filename = "/".join(parts[idx + 3:]) if len(parts) > idx + 3 else None
    try:
        from bionodulo.manager.example_data import EXAMPLE_DATA_MANIFEST
    except Exception:
        return None
    examples_root = _cache_root(context) / "examples_data"
    cache_dir = examples_root / category
    cache_dir.mkdir(parents=True, exist_ok=True)

    if filename is None:
        entries = [df for df in EXAMPLE_DATA_MANIFEST if df.category == category]
        if not entries:
            return None
        complete = True
        for entry in entries:
            dest = cache_dir / entry.filename
            if not _materialise_example_entry(entry, dest, examples_root):
                complete = False
        if not complete:
            return None
        _clear_strays(cache_dir, [cache_dir / entry.filename for entry in entries])
        return cache_dir

    entry = next(
        (df for df in EXAMPLE_DATA_MANIFEST if df.category == category and df.filename == filename),
        None,
    )
    if entry is not None:
        dest = cache_dir / filename
        logger.info("Materialising example data: %s/%s -> %s", category, filename, dest)
        return dest if _materialise_example_entry(entry, dest, examples_root) else None

    # Directory reference (e.g. long_read/pod5, spatial_transcriptomics/visium_outs):
    # materialise every manifest entry whose filename lives under that directory.
    prefix = filename + "/"
    sub_entries = [
        df for df in EXAMPLE_DATA_MANIFEST
        if df.category == category and df.filename.startswith(prefix)
    ]
    if not sub_entries:
        return None
    complete = True
    for df in sub_entries:
        dest = cache_dir / df.filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not _materialise_example_entry(df, dest, examples_root):
            complete = False
    if not complete:
        return None
    _clear_strays(cache_dir / filename, [cache_dir / df.filename for df in sub_entries])
    return cache_dir / filename


def _whole_in_a_shell(path: str, packages: dict[str, None]) -> str:
    """The line that stops at the packed file *path* when it breaks off; *packages* gets what brings the program for that."""
    for program, endings in {"bzip2": (".bz2", ".tbz2"), "xz": (".xz", ".txz")}.items():
        if path.lower().endswith(endings):
            packages[program] = None
            return for_each([path], f'{program} -cd < "$file" > /dev/null', "breaks off or is damaged")
    return whole([path])


class CopyInputNode(CommandNode):
    """Shared copy behavior for workflow input nodes."""

    # Input nodes return the absolute path of the staged copy inside the
    # CURRENT run's directory. Caching that output across runs serves the
    # previous run's path on a cache hit — a directory that has typically been
    # cleaned up — so input nodes are always re-executed (they only copy or
    # resume a workspace-level URL cache, which is cheap). See
    # WorkflowExecutor._executor_cache_policy: "always_run" forces a fresh
    # cache key (None) every run.
    EXECUTOR_CACHE_POLICY = "always_run"

    SOURCE_KEYS: ClassVar[tuple[str, ...]] = ()
    OUTPUT_KEYS: ClassVar[tuple[str, ...]] = ()
    ALLOW_MULTIPLE: ClassVar[bool] = False
    ALLOW_EMPTY: ClassVar[bool] = False
    MISSING_INPUT_MESSAGE: ClassVar[str] = "No input provided"
    EXPECTED_KIND: ClassVar[str] = "any"
    DECOMPRESS_GZIP: ClassVar[bool] = False
    VERSION = "2.1.0"
    GIT_URL = "https://github.com/Classacre/BioNodulo.git"
    PRODUCT_SOURCE_COMMIT = "a32a426c03ce4c925bf7dcdbd2cf08fbdedd55e9"
    FOCUSED_OWNERSHIP_COMMIT = "827ffffc57530d60becfc66f190c35e79d2df7fc"
    PYTHON_VERSION = "3.12.13"
    PYTHON_SOURCE_COMMIT = "3bb231a6a5dc02b95658877318bf61501a7209e9"
    GIT_COMMIT = PRODUCT_SOURCE_COMMIT
    SOURCE_URL = (
        "https://github.com/Classacre/BioNodulo/blob/"
        f"{PRODUCT_SOURCE_COMMIT}/bionodulo/nodes/builtin/inputs.py"
    )
    UPSTREAM_SOURCE = "bionodulo/nodes/builtin/inputs.py"
    SOURCE_AUTHORITIES = {
        "product_contract": SOURCE_URL,
        "focused_ownership": (
            "https://github.com/Classacre/BioNodulo/blob/"
            f"{FOCUSED_OWNERSHIP_COMMIT}/bionodulo/nodes/builtin/input_family/adapter.py"
        ),
        "python_copy_runtime": (
            "https://github.com/python/cpython/blob/"
            f"{PYTHON_SOURCE_COMMIT}/Lib/shutil.py"
        ),
        "python_url_runtime": (
            "https://github.com/python/cpython/blob/"
            f"{PYTHON_SOURCE_COMMIT}/Lib/urllib/request.py"
        ),
        "python_gzip_runtime": (
            "https://github.com/python/cpython/blob/"
            f"{PYTHON_SOURCE_COMMIT}/Lib/gzip.py"
        ),
        "ncbi_efetch_contract": "https://www.ncbi.nlm.nih.gov/books/NBK25499/",
    }
    AUDIT_STATUS = "contract-checked-no-external-network-execution"
    EXIT_SEMANTICS = (
        "This in-process node has no subprocess exit code. Missing inputs, failed downloads, "
        "invalid source modes, duplicate destination names, and staging failures raise before "
        "an output is returned; downloads and staged artifacts are promoted atomically."
    )

    @classmethod
    def _source_value(cls, kwargs: dict[str, Any]) -> Any:
        for key in cls.SOURCE_KEYS:
            value = kwargs.get(key)
            if value:
                return value
        return [] if cls.ALLOW_MULTIPLE else None

    @staticmethod
    def _output_dir(context: Any, output_dir: Any) -> Path:
        if output_dir is None and context is not None:
            output_dir = getattr(context, "node_dir", ".")
        if output_dir is None:
            output_dir = "."
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        return out_dir

    @classmethod
    def _resolve_source(
        cls,
        source: Any,
        context: Any,
        mode: str = "auto",
        *,
        ncbi_email: Any = "",
    ) -> Path:
        """Resolve a source path, URL, or NCBI accession to a concrete file.

        ``mode`` selects how *source* is interpreted:
        - ``"auto"`` (default): a string that looks like an http(s)/ftp URL is
          downloaded; anything else is treated as a local path.
        - ``"url"``: *source* is always downloaded as a URL.
        - ``"ncbi"``: *source* is one or more NCBI accessions, fetched via the
          E-utilities efetch endpoint (FASTA by default).
        - ``"local"``: *source* is always treated as a local path.

        URLs are downloaded into a workspace-scoped cache directory on first
        use; the cached path is returned. Relative paths are resolved against
        the run workspace directory. Absolute local paths pass through
        unchanged. Missing ``examples/data/<category>/<file>`` paths fall back
        to the ``EXAMPLE_DATA_MANIFEST`` so templates that ship synthetic
        example data keep working without an up-front bulk download.
        """
        if mode != "local" and isinstance(source, str) and "://" in source:
            parsed = urllib.parse.urlparse(source)
            if parsed.scheme.lower() not in URL_SCHEMES:
                supported = ", ".join(sorted(URL_SCHEMES))
                raise ValueError(
                    f"Unsupported URL scheme '{parsed.scheme}'; supported schemes: {supported}"
                )
        if mode == "ncbi" and isinstance(source, str) and source.strip():
            from bionodulo.nodes.builtin.ncbi_family.adapter import (
                resolve_email,
                validate_email,
            )

            email = resolve_email(ncbi_email)
            if not email:
                raise ValueError(
                    "Input 'email' is required for source=ncbi; alternatively use ncbi_efetch"
                )
            validation = validate_email(email)
            if validation is not True:
                raise ValueError(str(validation))
            accessions = [part.strip() for part in str(source).split(",") if part.strip()]
            # The last part of the efetch address is efetch.fcgi, so without a
            # name the staged file would be called that and lose the extension
            # the FASTA check and the next steps go by.
            return _download_to_cache(
                _ncbi_efetch_url(source, email=email),
                context,
                decompress_gzip=cls.DECOMPRESS_GZIP,
                filename=f"{accessions[0]}.fasta" if len(accessions) == 1 else "ncbi.fasta",
            )
        if mode == "url" and isinstance(source, str) and source.strip():
            if cls.EXPECTED_KIND == "directory" and _looks_like_archive(_safe_filename(source)):
                return _download_archive_to_cache(source, context)
            downloaded = _download_to_cache(
                source,
                context,
                decompress_gzip=cls.DECOMPRESS_GZIP,
            )
            if cls.EXPECTED_KIND == "directory" and downloaded.is_file():
                return _wrap_file_in_directory(downloaded)
            return downloaded
        if mode in ("auto", "") and isinstance(source, str) and _looks_like_url(source):
            # A directory input pointed at a .tar.gz means "unpack this and give
            # me the tree" — reference bundles (kraken2 DBs, Space Ranger
            # references) are only published as archives.
            if cls.EXPECTED_KIND == "directory" and _looks_like_archive(_safe_filename(source)):
                return _download_archive_to_cache(source, context)
            downloaded = _download_to_cache(
                source,
                context,
                decompress_gzip=cls.DECOMPRESS_GZIP,
            )
            if cls.EXPECTED_KIND == "directory" and downloaded.is_file():
                return _wrap_file_in_directory(downloaded)
            return downloaded
        src = Path(source)
        if not src.is_absolute() and context is not None:
            workspace = getattr(context, "workspace_dir", Path("."))
            src = Path(workspace) / src
            # The copy is named after the path that was given, not after what a link leads to.
            src = src.parent.resolve() / src.name if src.is_symlink() else src.resolve()
        if not src.exists():
            fallback = _resolve_example_data_fallback(source, context)
            if fallback is not None:
                return fallback
        return src

    @classmethod
    def _validate_resolved_source(cls, src: Path) -> None:
        if not src.exists():
            raise FileNotFoundError(f"Source not found: {src}")
        if cls.EXPECTED_KIND == "file" and not src.is_file():
            raise ValueError(f"Expected a file input, got directory: {src}")
        if cls.EXPECTED_KIND == "directory" and not src.is_dir():
            raise ValueError(f"Expected a directory input, got file: {src}")

    @staticmethod
    def _require_whole_sources(sources: list[Path]) -> None:
        """Raise ValueError when a packed file breaks off, before the steps behind this one take it for a whole one."""
        files = {str(source): "" for source in sources if source.is_file()}
        for folder in (source for source in sources if source.is_dir()):
            files |= packed_files_in(folder)
        require_whole(files)

    @staticmethod
    def _remove_path(path: Path) -> None:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)

    @classmethod
    def _promote_staged_path(cls, staged: Path, destination: Path) -> None:
        destination_exists = destination.exists() or destination.is_symlink()
        if not destination_exists or (staged.is_file() and destination.is_file()):
            os.replace(staged, destination)
            return

        backup = Path(
            tempfile.mkdtemp(
                prefix=f".{destination.name}.backup-",
                dir=destination.parent,
            )
        )
        backup.rmdir()
        os.replace(destination, backup)
        try:
            os.replace(staged, destination)
        except Exception:
            os.replace(backup, destination)
            raise
        else:
            cls._remove_path(backup)

    @classmethod
    def _promote_staged_bundle(
        cls,
        staged_destinations: list[tuple[Path, Path]],
    ) -> list[Path]:
        """Promote a related artifact bundle with rollback on any failure."""

        backups: list[tuple[Path, Path]] = []
        promoted: list[Path] = []
        try:
            for _staged, destination in staged_destinations:
                if not (destination.exists() or destination.is_symlink()):
                    continue
                backup = Path(
                    tempfile.mkdtemp(
                        prefix=f".{destination.name}.backup-",
                        dir=destination.parent,
                    )
                )
                backup.rmdir()
                os.replace(destination, backup)
                backups.append((backup, destination))

            for staged, destination in staged_destinations:
                os.replace(staged, destination)
                promoted.append(destination)
        except Exception:
            for destination in reversed(promoted):
                cls._remove_path(destination)
            for backup, destination in reversed(backups):
                if backup.exists() or backup.is_symlink():
                    os.replace(backup, destination)
            raise
        else:
            for backup, _destination in backups:
                cls._remove_path(backup)
        return [destination.resolve() for _staged, destination in staged_destinations]

    @classmethod
    def _stage_resolved_source(
        cls,
        src: Path,
        out_dir: Path,
        *,
        destination_name: str | None = None,
    ) -> Path:
        cls._validate_resolved_source(src)
        dst = out_dir / (destination_name or src.name)
        if src.resolve() == dst.resolve():
            return src.resolve()

        if src.is_dir():
            staged = Path(
                tempfile.mkdtemp(prefix=f".{dst.name}.staging-", dir=out_dir)
            )
            try:
                shutil.copytree(src, staged, dirs_exist_ok=True)
                cls._promote_staged_path(staged, dst)
            finally:
                if staged.exists():
                    cls._remove_path(staged)
            for packed in map(Path, packed_files_in(src)):
                what_is_known(packed)(dst / packed.relative_to(src))
        else:
            staged = _temporary_path(
                out_dir,
                prefix=f".{dst.name}.staging-",
                suffix=".part",
            )
            try:
                shutil.copy2(src, staged)
                cls._promote_staged_path(staged, dst)
            finally:
                staged.unlink(missing_ok=True)
            what_is_known(src)(dst)
        return dst.resolve()

    @classmethod
    def _copy_one(cls, source: Any, out_dir: Path, context: Any, mode: str = "auto") -> Path:
        src = cls._resolve_source(source, context, mode)
        return cls._stage_resolved_source(src, out_dir)

    @classmethod
    def _format_outputs(cls, copied: list[Path]) -> dict[str, Any]:
        if cls.ALLOW_MULTIPLE:
            return {cls.OUTPUT_KEYS[0]: [str(path) for path in copied]}
        copied_path = str(copied[0])
        return {key: copied_path for key in cls.OUTPUT_KEYS}

    @classmethod
    def _name_brought_in(cls, source: Any, mode: str) -> str | None:
        """The name the copy of *source* gets, None when only the download can tell."""
        if not isinstance(source, (str, Path)) or mode == "ncbi":
            return None
        if mode == "url" or (mode != "local" and _looks_like_url(source)):
            if cls.EXPECTED_KIND == "directory":
                return None  # the one folder in an archive decides
            name = _safe_filename(str(source))
            return (name[:-3] or "download") if cls.DECOMPRESS_GZIP and name.lower().endswith(".gz") else name
        return Path(source).name or None

    @classmethod
    def OUTPUTS_BEFORE_THE_RUN(cls, inputs: dict[str, Any], step_dir: Path) -> dict[str, Any] | None:
        value = cls._source_value(inputs)
        values = value if isinstance(value, (list, tuple)) else [value]
        mode = str(inputs.get("source") or "auto").strip().lower()
        names = [cls._name_brought_in(source, mode) for source in values]
        if not names or None in names or (len(names) > 1 and not cls.ALLOW_MULTIPLE):
            return None
        return cls._format_outputs([step_dir / str(name) for name in names])

    @classmethod
    def IN_A_SHELL(cls, inputs: dict[str, Any], step_dir: Path) -> ShellStep | None:
        value = cls._source_value(inputs)
        values = value if isinstance(value, (list, tuple)) else [value]
        mode = str(inputs.get("source") or "auto").strip().lower()
        names = [cls._name_brought_in(source, mode) for source in values]
        if None in names or len({str(name).casefold() for name in names}) < len(names):
            return None
        lines: list[str] = []
        packages: dict[str, None] = {}
        for source, name in zip(map(str, values), names):
            target = (step_dir / str(name)).as_posix()
            if mode == "url" or (mode != "local" and _looks_like_url(source)):
                # curl does not ask whether an address lies inside the person's network, as the run does.
                if not _looks_like_url(source) or REDACTED in source or not reads_as_public(source):
                    return None
                lines += cls._download_in_a_shell(source, target)
                packages["curl"] = None
            elif not Path(source).is_absolute() and re.search(r"(?:^|[\\/])examples[\\/]+data[\\/]", source):
                return None  # data that the app downloads or makes when it is not there
            elif cls.EXPECTED_KIND == "directory":
                lines += [for_each([source], 'test -d "$file"', "is missing or no folder"), whole_in_folder(source)]
                lines.append(f"cp -RL {quote(source)} {quote(target)}")
            else:
                lines += [for_each([source], 'test -f "$file"', "is missing or no file"), _whole_in_a_shell(source, packages)]
                lines.append(f"cp -L {quote(source)} {quote(target)}")
        return ShellStep(tuple(lines), tuple(packages))

    @classmethod
    def _download_in_a_shell(cls, url: str, target: str) -> list[str]:
        unpack = cls.DECOMPRESS_GZIP and _safe_filename(url).lower().endswith(".gz")
        fetched = f"{target}.part"
        # Without -g a bracket in the address would stand for several addresses.
        get = f"curl -fsSLg --retry 2 -o {quote(fetched)} {quote(url)}"
        if unpack:
            return [get, f"gzip -dc < {quote(fetched)} > {quote(target)}", f"rm {quote(fetched)}"]
        return [get, f"mv {quote(fetched)} {quote(target)}", _whole_in_a_shell(target, {})]

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        """Copy input path(s) into the node directory and return copied paths."""
        # Off the event loop: it downloads, reads packed files to their end and copies.
        return await asyncio.to_thread(self._bring_in, kwargs)

    def _bring_in(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        validation = self.__class__.VALIDATE_INPUTS(kwargs)
        if validation is not True:
            raise ValueError(str(validation))
        value = self.__class__._source_value(kwargs)
        if not value and not self.__class__.ALLOW_EMPTY:
            raise ValueError(self.__class__.MISSING_INPUT_MESSAGE)

        values = value if self.__class__.ALLOW_MULTIPLE else [value]
        if isinstance(values, str):
            values = [values]

        # How to interpret the source string: local path, URL, or NCBI
        # accession. "auto" keeps the historical behaviour (download when it
        # looks like a URL, else local), so existing templates are unaffected.
        mode = str(kwargs.get("source") or "auto").strip().lower()
        context = kwargs.get("context")
        out_dir = self.__class__._output_dir(context, kwargs.get("output_dir"))
        resolved = [
            self.__class__._resolve_source(
                src,
                context,
                mode,
                ncbi_email=kwargs.get("email", ""),
            )
            for src in values
        ]
        for source in resolved:
            self.__class__._validate_resolved_source(source)

        normalized_names = [source.name.casefold() for source in resolved]
        duplicates = sorted(
            name for name in set(normalized_names) if normalized_names.count(name) > 1
        )
        if duplicates:
            rendered = ", ".join(duplicates)
            raise ValueError(
                "Input sources resolve to duplicate destination basenames; "
                f"rename them before staging: {rendered}"
            )

        self.__class__._require_whole_sources(resolved)
        copied = [
            self.__class__._stage_resolved_source(source, out_dir)
            for source in resolved
        ]
        return {"outputs": self.__class__._format_outputs(copied)}

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        value = cls._source_value(inputs)
        if not value and not cls.ALLOW_EMPTY:
            return cls.MISSING_INPUT_MESSAGE
        mode = str(inputs.get("source") or "auto").strip().lower()
        if mode not in {"auto", "local", "url", "ncbi"}:
            return "Input 'source' must be one of: auto, local, url, ncbi"
        if mode == "ncbi":
            from bionodulo.nodes.builtin.ncbi_family.adapter import (
                resolve_email,
                validate_email,
            )

            email = resolve_email(inputs.get("email", ""))
            if not email:
                return "Input 'email' is required for source=ncbi; alternatively use ncbi_efetch"
            return validate_email(email)
        return True


class _InputFASTQContract(CopyInputNode):
    """Input FASTQ read files (single or paired-end)."""
    LEGACY_NODE_ID = "input_fastq"
    DISPLAY_NAME = "Input FASTQ"
    CATEGORY = "input"
    DESCRIPTION = "Import single-end or paired-end FASTQ read files"
    SEARCH_ALIASES = ["reads", "fastq", "input", "import reads"]
    RETURN_TYPES = ("FASTQ_LIST", "FASTQ", "FASTQ")
    RETURN_NAMES = ("reads", "read1", "read2")
    REQUIRES_EXTERNAL_TOOLS = False
    DOCUMENTATION_URL = "https://en.wikipedia.org/wiki/FASTQ_format"
    COMMAND = ["cp", "-r", "{inputs.reads}", "{output}"]
    SOURCE_KEYS = ("reads",)
    OUTPUT_KEYS = ("reads",)
    ALLOW_MULTIPLE = True
    MISSING_INPUT_MESSAGE = (
        "Input 'reads' must contain one single-end file or two paired-end files"
    )
    EXPECTED_KIND = "file"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "reads": ("FASTQ_LIST", {
                    "description": "Path(s) or URL(s) to FASTQ file(s). For paired-end, provide two. URLs (http/https/ftp) are downloaded to the workspace cache on first run. A packed file that is not complete stops the run.",
                }),
            },
            "optional": {
                "sample_name": (
                    "STRING",
                    {
                        "default": "sample",
                        "description": (
                            "A label for this read set. It stays in the workflow: no tool reads it and no "
                            "output file is named after it"
                        ),
                    },
                ),
            },
            "hidden": {},
        }

    @classmethod
    def _format_outputs(cls, copied: list[Path]) -> dict[str, Any]:
        outputs = super()._format_outputs(copied)
        outputs["read1"] = outputs["reads"][0]
        if len(copied) == 2:
            outputs["read2"] = outputs["reads"][1]
        return outputs

    @classmethod
    def OUTPUTS_BEFORE_THE_RUN(cls, inputs: dict[str, Any], step_dir: Path) -> dict[str, Any] | None:
        return super().OUTPUTS_BEFORE_THE_RUN(inputs, step_dir)

    @classmethod
    def IN_A_SHELL(cls, inputs: dict[str, Any], step_dir: Path) -> ShellStep | None:
        return super().IN_A_SHELL(inputs, step_dir)

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        """Copy reads and expose both collection and scalar mate ports."""
        reads = kwargs.get("reads", [])
        if isinstance(reads, str):
            reads = [reads]

        # Paired-end naming validation (lenient — warns but doesn't block)
        if len(reads) == 2:
            names = [Path(r).name for r in reads]
            lower_names = [n.lower() for n in names]
            has_r1 = any(marker in n for n in lower_names for marker in ("r1", "_1", "forward", "read1"))
            has_r2 = any(marker in n for n in lower_names for marker in ("r2", "_2", "reverse", "read2"))
            if not (has_r1 and has_r2):
                logger.warning(
                    "Paired-end reads filenames don't follow typical naming (R1/R2, _1/_2, "
                    "forward/reverse, read1/read2). Got: %s",
                    names,
                )

        return await super().run(**kwargs)

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        reads = inputs.get("reads", [])
        if isinstance(reads, str):
            reads = [reads]
        if len(reads) not in {1, 2}:
            return "Input 'reads' must contain one single-end file or two paired-end files"
        return True


class _InputFASTAContract(CopyInputNode):
    """Input FASTA reference or sequence file."""
    LEGACY_NODE_ID = "input_fasta"
    DISPLAY_NAME = "Input FASTA"
    CATEGORY = "input"
    DESCRIPTION = "Import a FASTA reference or sequence file"
    SEARCH_ALIASES = ["reference", "fasta", "genome", "input ref"]
    RETURN_TYPES = ("FASTA",)
    RETURN_NAMES = ("reference",)
    REQUIRES_EXTERNAL_TOOLS = False
    DOCUMENTATION_URL = "https://en.wikipedia.org/wiki/FASTA_format"
    COMMAND = ["cp", "-r", "{inputs.reference}", "{output}"]
    SOURCE_KEYS = ("reference", "file_path")
    OUTPUT_KEYS = ("reference",)
    MISSING_INPUT_MESSAGE = "No reference or file_path provided"
    EXPECTED_KIND = "file"
    DECOMPRESS_GZIP = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "reference": ("FASTA", {"description": "Local path, URL, or NCBI accession for the FASTA. With source=auto, http(s)/ftp URLs are downloaded (gzip auto-decompressed) and everything else is a local path. A packed file that is not complete stops the run."}),
            },
            "optional": {
                "source": ("STRING", {
                    "default": "auto",
                    "options": ["auto", "local", "url", "ncbi"],
                    "description": "How to interpret the value: auto (URL or local), local file, URL download, or NCBI accession (efetch).",
                }),
                "email": (
                    "STRING",
                    {
                        "default": "",
                        "advanced": True,
                        "description": "NCBI contact email required when source=ncbi",
                    },
                ),
            },
            "hidden": {
                "file_path": ("STRING", {"description": "Alias for reference (backward compatibility)"}),
            },
        }


class _InputFileContract(CopyInputNode):
    """Input a generic file."""
    LEGACY_NODE_ID = "input_file"
    DISPLAY_NAME = "Input File"
    CATEGORY = "input"
    DESCRIPTION = "Import any file into the workflow"
    SEARCH_ALIASES = ["file", "input", "import file"]
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("file",)
    REQUIRES_EXTERNAL_TOOLS = False
    DOCUMENTATION_URL = "https://en.wikipedia.org/wiki/Computer_file"
    COMMAND = ["cp", "-r", "{inputs.file}", "{output}"]
    SOURCE_KEYS = ("file", "file_path")
    OUTPUT_KEYS = ("file",)
    MISSING_INPUT_MESSAGE = "No file or file_path provided"
    EXPECTED_KIND = "file"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "file": ("FILE", {"description": "Local path, URL, or NCBI accession for the file. With source=auto, http(s)/ftp URLs are downloaded byte-for-byte and everything else is a local path. A packed file that is not complete stops the run."}),
            },
            "optional": {
                "source": ("STRING", {
                    "default": "auto",
                    "options": ["auto", "local", "url", "ncbi"],
                    "description": "How to interpret the value: auto (URL or local), local file, URL download, or NCBI accession (efetch).",
                }),
                "email": (
                    "STRING",
                    {
                        "default": "",
                        "advanced": True,
                        "description": "NCBI contact email required when source=ncbi",
                    },
                ),
            },
            "hidden": {
                "file_path": ("STRING", {"description": "Alias for file (backward compatibility)"}),
            },
        }


class _InputDirectoryContract(CopyInputNode):
    """Input a directory."""
    LEGACY_NODE_ID = "input_directory"
    DISPLAY_NAME = "Input Directory"
    CATEGORY = "input"
    DESCRIPTION = "Import a directory into the workflow"
    SEARCH_ALIASES = ["directory", "folder", "input dir"]
    RETURN_TYPES = ("DIRECTORY",)
    RETURN_NAMES = ("directory",)
    REQUIRES_EXTERNAL_TOOLS = False
    DOCUMENTATION_URL = "https://en.wikipedia.org/wiki/Directory_(computing)"
    COMMAND = ["cp", "-r", "{inputs.directory}", "{output}"]
    SOURCE_KEYS = ("directory", "dir_path")
    OUTPUT_KEYS = ("directory",)
    MISSING_INPUT_MESSAGE = "No directory or dir_path provided"
    EXPECTED_KIND = "directory"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "directory": ("DIRECTORY", {"description": "Path to directory. A packed file in it that is not complete stops the run."}),
            },
            "optional": {},
            "hidden": {},
        }


class _InputVCFContract(CopyInputNode):
    """Input VCF variant file."""
    LEGACY_NODE_ID = "input_vcf"
    DISPLAY_NAME = "Input VCF"
    CATEGORY = "input"
    DESCRIPTION = "Import a VCF variant call file"
    SEARCH_ALIASES = ["vcf", "variants", "input variants"]
    RETURN_TYPES = ("VCF", "VCF_GZ", "VCF_INDEX")
    RETURN_NAMES = ("vcf", "vcf_gz", "vcf_index")
    REQUIRES_EXTERNAL_TOOLS = False
    FORMAT_SPEC_GIT_COMMIT = "da617203a9527537746e200abda2885bec3a822c"
    DOCUMENTATION_URL = (
        "https://github.com/samtools/hts-specs/blob/"
        f"{FORMAT_SPEC_GIT_COMMIT}/VCFv4.5.tex"
    )
    SOURCE_AUTHORITIES = {
        **CopyInputNode.SOURCE_AUTHORITIES,
        "vcf_format_and_indexing": DOCUMENTATION_URL,
    }
    COMMAND = ["cp", "-r", "{inputs.vcf}", "{output}"]
    SOURCE_KEYS = ("vcf", "file_path")
    OUTPUT_KEYS = ("vcf", "vcf_gz", "vcf_index")
    MISSING_INPUT_MESSAGE = "No vcf or file_path provided"
    EXPECTED_KIND = "file"
    DECOMPRESS_GZIP = False
    SIDECAR_SEMANTICS = (
        "A supplied TBI or CSI is staged as the exact <vcf>.tbi or <vcf>.csi sibling. "
        "The index is optional because sequential consumers do not require random access."
    )

    @classmethod
    def _format_outputs(cls, copied: list[Path]) -> dict[str, Any]:
        copied_path = str(copied[0])
        index_path = str(copied[1]) if len(copied) == 2 else ""
        if _is_compressed_vcf(copied[0]):
            return {"vcf": "", "vcf_gz": copied_path, "vcf_index": index_path}
        return {"vcf": copied_path, "vcf_gz": "", "vcf_index": ""}

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "vcf": (
                    ("VCF", "VCF_GZ"),
                    {
                        "description": (
                            "Path or URL to a VCF file; remote bgzip bytes are preserved."
                            " A packed file that is not complete stops the run."
                        )
                    },
                ),
            },
            "optional": {
                "vcf_index": (
                    "VCF_INDEX",
                    {
                        "default": "",
                        "description": (
                            "Optional TBI or CSI staged as an exact compressed-VCF sibling"
                        ),
                    },
                ),
            },
            "hidden": {},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation

        vcf = cls._source_value(inputs)
        index = inputs.get("vcf_index")
        if index in (None, ""):
            return True
        if not _is_compressed_vcf(vcf):
            return "Input 'vcf_index' is only valid with a bgzip-compressed VCF"
        if not _vcf_index_suffix(index):
            return "Input 'vcf_index' must end in .tbi or .csi"
        return True

    @classmethod
    def OUTPUTS_BEFORE_THE_RUN(cls, inputs: dict[str, Any], step_dir: Path) -> dict[str, Any] | None:
        # The run names the index after the file it belongs to.
        return None if inputs.get("vcf_index") else super().OUTPUTS_BEFORE_THE_RUN(inputs, step_dir)

    @classmethod
    def IN_A_SHELL(cls, inputs: dict[str, Any], step_dir: Path) -> ShellStep | None:
        return None if inputs.get("vcf_index") else super().IN_A_SHELL(inputs, step_dir)

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        validation = self.__class__.VALIDATE_INPUTS(kwargs)
        if validation is not True:
            raise ValueError(str(validation))

        cls = self.__class__
        context = kwargs.get("context")
        out_dir = cls._output_dir(context, kwargs.get("output_dir"))
        mode = str(kwargs.get("source") or "auto").strip().lower()

        vcf_source = cls._resolve_source(
            cls._source_value(kwargs),
            context,
            mode,
            ncbi_email=kwargs.get("email", ""),
        )
        cls._validate_resolved_source(vcf_source)
        index_value = kwargs.get("vcf_index")
        index_source: Path | None = None
        index_suffix = ""
        if index_value not in (None, ""):
            index_source = cls._resolve_source(
                index_value,
                context,
                mode,
                ncbi_email=kwargs.get("email", ""),
            )
            cls._validate_resolved_source(index_source)
            index_suffix = _vcf_index_suffix(index_value)

        cls._require_whole_sources([vcf_source, *([index_source] if index_source else [])])
        if index_source is None:
            staged_vcf = cls._stage_resolved_source(vcf_source, out_dir)
            return {"outputs": cls._format_outputs([staged_vcf])}

        bundle_dir = Path(tempfile.mkdtemp(prefix=".vcf-bundle-", dir=out_dir))
        try:
            bundled_vcf = cls._stage_resolved_source(vcf_source, bundle_dir)
            bundled_index = cls._stage_resolved_source(
                index_source,
                bundle_dir,
                destination_name=f"{vcf_source.name}{index_suffix}",
            )
            copied = cls._promote_staged_bundle(
                [
                    (bundled_vcf, out_dir / vcf_source.name),
                    (
                        bundled_index,
                        out_dir / f"{vcf_source.name}{index_suffix}",
                    ),
                ]
            )
        finally:
            if bundle_dir.exists():
                cls._remove_path(bundle_dir)
        return {"outputs": cls._format_outputs(copied)}


class _InputGFFContract(CopyInputNode):
    """Input GFF/GTF annotation file."""
    LEGACY_NODE_ID = "input_gff"
    DISPLAY_NAME = "Input GFF/GTF"
    CATEGORY = "input"
    DESCRIPTION = "Import a GFF3 or GTF annotation file"
    SEARCH_ALIASES = ["gff", "gtf", "annotation", "input annotation"]
    RETURN_TYPES = ("GFF_GTF",)
    RETURN_NAMES = ("annotation",)
    REQUIRES_EXTERNAL_TOOLS = False
    DOCUMENTATION_URL = "https://github.com/The-Sequence-Ontology/Specifications/blob/master/gff3.md"
    COMMAND = ["cp", "-r", "{inputs.annotation}", "{output}"]
    SOURCE_KEYS = ("annotation", "file_path")
    OUTPUT_KEYS = ("annotation",)
    MISSING_INPUT_MESSAGE = "No annotation or file_path provided"
    EXPECTED_KIND = "file"
    DECOMPRESS_GZIP = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "annotation": ("GFF_GTF", {"description": "Path or URL to a GFF3/GTF file. http(s)/ftp URLs are downloaded on first use (gzip auto-decompressed). A packed file that is not complete stops the run."}),
            },
            "optional": {},
            "hidden": {
                "file_path": ("STRING", {"description": "Alias for annotation (backward compatibility)"}),
            },
        }


class _SampleSheetContract(CopyInputNode):
    """Input sample sheet / metadata CSV."""
    LEGACY_NODE_ID = "input_sample_sheet"
    DISPLAY_NAME = "Sample Sheet"
    CATEGORY = "input"
    DESCRIPTION = "Import a sample sheet CSV with sample metadata"
    SEARCH_ALIASES = ["sample sheet", "metadata", "samples", "csv"]
    RETURN_TYPES = ("SAMPLE_SHEET",)
    RETURN_NAMES = ("sample_sheet",)
    REQUIRES_EXTERNAL_TOOLS = False
    COMMAND = ["cp", "-r", "{inputs.sample_sheet}", "{output}"]
    SOURCE_KEYS = ("sample_sheet", "file_path")
    OUTPUT_KEYS = ("sample_sheet",)
    MISSING_INPUT_MESSAGE = "No sample_sheet or file_path provided"
    EXPECTED_KIND = "file"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "sample_sheet": ("SAMPLE_SHEET", {
                    "description": "Path or URL to sample sheet CSV (columns: sample, fastq_1, fastq_2, condition). http(s) URLs are downloaded on first use.",
                }),
            },
            "optional": {},
            "hidden": {},
        }
