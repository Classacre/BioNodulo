"""Shared reference-data cache (perf §15 #3).

Heavy workflows re-fetch/rebuild huge references every run (STAR human index
~30 GB, kraken2 DBs tens of GB). This module lets a workflow declare the
references it needs; each is fetched ONCE into a shared object-storage bucket
(content-addressed by reference id), then staged to LOCAL NVMe per job so
random-access reads don't fight over a shared filesystem (a known bottleneck
under parallelism).

The id of an index says what it was made from, not what it is called: the whole
content of every file, the version of the tool and the settings that shape it
(`compute_ref_id`). An index is aligned against without anybody looking at it
again, so one that belongs to a nearly equal genome gives wrong results that
look right. Where any part of the id is not known there is no id, and the store
is neither read nor written.

On a shared-store hit the archive is downloaded + extracted to local scratch and
the local path is returned; the node then points its tool at that path instead
of rebuilding. On a miss the caller builds/downloads the reference, then calls
`publish()` so every later run (any user/VM) reuses it.

Config (env, from the worker contract):
  REFERENCE_CACHE_BUCKET   object-storage bucket for references (unset = disabled)
  REFERENCE_CACHE_PREFIX   key prefix (default "refcache")
  REFERENCE_LOCAL_DIR      local NVMe stage dir (default "$TEMP_DIR/refs")

Everything degrades gracefully to "no cache" so a run never fails on cache issues.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Optional

from bionodulo.execution.subprocess_runner import sanitized_parent_env


def _eprint(msg: str) -> None:
    print(f"[reference_cache] {msg}", file=sys.stderr, flush=True)


def cache_enabled() -> bool:
    return bool(os.environ.get("REFERENCE_CACHE_BUCKET", "").strip())


# Raise it when the rule for an id changes: no entry made under an earlier rule
# is found again. The first rule wrote "<kind>-<16 hex digits>", without a number.
_ID_RULE = "v2"

# What an archive holds, packed beside the files themselves.
_CONTENTS_NAME = ".bionodulo-reference.json"

# What a tool notes about its own run is small; a larger text file is data (the genome itself has several GB).
_LARGEST_NOTE_BYTES = 16 * 1024 * 1024


def file_identity(path: Any) -> Optional[str]:
    """SHA-256 of all bytes of a file, or None when it is not a file that can be read.

    Neither the name nor the size nor a sample will do: masking a genome
    replaces letters and keeps both, and a difference may stand anywhere.
    Reads several GB, so call it from a worker thread.
    """
    try:
        source = Path(os.fsdecode(path))
        # A pipe or a device would never end.
        if not source.is_file():
            return None
        with source.open("rb") as handle:
            return hashlib.file_digest(handle, "sha256").hexdigest()
    except (OSError, TypeError, ValueError):
        return None


def compute_ref_id(
    kind: str,
    files: Sequence[Any],
    tool_version: Optional[str],
    settings: Mapping[str, object],
) -> Optional[str]:
    """The id of an index in the shared store, or None when it cannot be told what the index is made from.

    `kind` is a readable prefix (e.g. "star"), `files` are the files the index
    is made from, in the order the tool gets them, `tool_version` is what the
    tool that runs says of itself and `settings` holds every setting that
    changes the index. A setting that only changes how it is made (threads) is
    left out, or two machines would never share one. Equal content anywhere
    gives an equal id, so all users share the entry.
    """
    if not files or not tool_version:
        return None
    digests = []
    for path in files:
        digest = file_identity(path)
        if digest is None:
            _eprint(f"no id for this {kind} index, the shared store is not used: cannot read {path}")
            return None
        digests.append(digest)
    made_from = json.dumps(
        {"kind": kind, "files": digests, "tool": tool_version, "settings": dict(settings)}, sort_keys=True
    )
    safe = "".join(c if (c.isalnum() or c in "-_") else "-" for c in kind)
    return f"{safe}-{_ID_RULE}-{hashlib.sha256(made_from.encode()).hexdigest()}"


def _key(ref_id: str) -> str:
    prefix = os.environ.get("REFERENCE_CACHE_PREFIX", "refcache").strip().strip("/")
    safe = "".join(c if (c.isalnum() or c in "-._") else "-" for c in ref_id)
    return f"{prefix}/{safe}.tar.zst"


def _local_dir() -> Path:
    base = os.environ.get("REFERENCE_LOCAL_DIR", "").strip()
    if not base:
        base = str(Path(os.environ.get("TEMP_DIR", "/tmp")) / "refs")
    return Path(base)


def _s3():
    import boto3
    from botocore.config import Config

    # R2/B2 need path-style addressing; boto3 honors AWS_ENDPOINT_URL_S3 for the
    # endpoint but defaults to virtual-host style, which R2 rejects. Force
    # path-style whenever a custom endpoint is configured. No endpoint set (plain
    # AWS S3) → default addressing, unchanged.
    endpoint = (
        os.environ.get("AWS_ENDPOINT_URL_S3")
        or os.environ.get("S3_ENDPOINT_URL")
        or ""
    ).strip()
    if endpoint:
        return boto3.client(
            "s3", config=Config(s3={"addressing_style": "path"})
        )
    return boto3.client("s3")


def _contents(folder: Path) -> dict[str, Any]:
    """The size of every file below *folder*, and the target of every link.

    Raises ValueError for a link that leads out of the folder: on another
    machine it names nothing, or another file.
    """
    root = folder.resolve()
    found: dict[str, Any] = {}
    for base, folders, files in os.walk(root):
        for name in (*folders, *files):
            path = Path(base, name)
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                target = os.readlink(path)
                if os.path.isabs(target) or not path.resolve().is_relative_to(root):
                    raise ValueError(f"{relative} is a link that leads out of the folder")
                found[relative] = f"-> {target}"
            elif name in files:
                found[relative] = path.stat().st_size
    return found


def stage(ref_id: str) -> Optional[Path]:
    """Return a local path to the staged reference, or None on miss/disabled.

    On a shared-store hit: download the archive → extract to local NVMe → return
    the extracted dir. Idempotent: if already staged locally, returns it without
    re-downloading.

    The archive is unpacked in a folder of its own and gets its final name only
    once it holds exactly what was packed under this id. tar alone does not say
    so: it takes an archive that ends early between two files for a whole one.
    """
    if not cache_enabled():
        return None
    local = _local_dir() / ref_id
    marker = local / ".staged"
    if marker.exists():
        _eprint(f"reference already staged: {local}")
        return local
    bucket = os.environ["REFERENCE_CACHE_BUCKET"].strip()
    key = _key(ref_id)
    try:
        s3 = _s3()
        try:
            s3.head_object(Bucket=bucket, Key=key)
        except Exception:  # noqa: BLE001 — miss → caller builds it
            _eprint(f"reference miss: {key}")
            return None
        _local_dir().mkdir(parents=True, exist_ok=True)
        _eprint(f"reference HIT {key} — staging to {local}")
        with tempfile.TemporaryDirectory(
            prefix=f"{ref_id}.", dir=_local_dir(), ignore_cleanup_errors=True
        ) as scratch:
            archive = Path(scratch, "archive.tar.zst")
            unpacked = Path(scratch, "unpacked")
            unpacked.mkdir()
            s3.download_file(bucket, key, str(archive))
            # zstd extract to local NVMe (fast sequential read of one big archive).
            proc = subprocess.run(
                ["tar", "--use-compress-program=unzstd", "-xf", str(archive), "-C", str(unpacked)],
                capture_output=True, text=True, timeout=3600, env=sanitized_parent_env(),
            )
            if proc.returncode != 0:
                _eprint(f"extract failed: {proc.stderr[-300:]}")
                return None
            listing = unpacked / _CONTENTS_NAME
            packed = json.loads(listing.read_text(encoding="utf-8"))
            listing.unlink()
            if packed != {"id": ref_id, "contents": _contents(unpacked)}:
                _eprint(f"stored reference is not what was packed (miss): {key}")
                return None
            (unpacked / marker.name).touch()
            try:
                unpacked.rename(local)
            except OSError:
                # Another process on this machine staged the same reference first.
                if not marker.exists():
                    raise
        return local
    except Exception as exc:  # noqa: BLE001
        _eprint(f"stage error (miss): {exc}")
        return None


def discard(ref_id: str) -> None:
    """Drop this machine's copy of a stored reference, so that the next `stage` asks the store again.

    For a copy that turned out to be unusable: without this, every later step
    on this machine would be handed the same copy, also when the store holds a
    good one by then.
    """
    try:
        # Out of the way in one step: a `stage` at the same moment finds all of it or nothing.
        with tempfile.TemporaryDirectory(
            prefix=f"{ref_id}.", dir=_local_dir(), ignore_cleanup_errors=True
        ) as scratch:
            (_local_dir() / ref_id).rename(Path(scratch, "discarded"))
    except FileNotFoundError:
        pass
    except OSError as exc:
        _eprint(f"could not discard {ref_id}: {exc}")


def _note_with(folder: Path, names: Iterable[str], private: Sequence[str]) -> Optional[str]:
    """The first of the text files *names* below *folder* that holds one of the *private* texts."""
    wanted = [os.fsencode(text) for text in private]
    for name in names:
        path = folder / name
        if path.is_symlink() or path.stat().st_size > _LARGEST_NOTE_BYTES:
            continue
        content = path.read_bytes()
        if b"\0" not in content[:8192] and any(text in content for text in wanted):
            return name
    return None


def publish(
    ref_id: str,
    local_path: Path,
    *,
    instead: Mapping[str, Optional[bytes]] | None = None,
    private: Sequence[str] = (),
) -> None:
    """Pack a freshly-built reference dir and upload to the shared store.

    The object appears in the store whole or not at all, so of two workers that
    publish the same reference the later one replaces the earlier.

    `instead` holds, by name below the folder, the files that others get with
    another content, or not at all (None). `local_path` itself is not changed.
    `private` are texts nobody else may see, such as the folders of the person
    who runs the step: with one of them left in a text file, nothing is stored.
    """
    if not cache_enabled():
        return
    bucket = os.environ["REFERENCE_CACHE_BUCKET"].strip()
    key = _key(ref_id)
    try:
        _local_dir().mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(
            prefix=f"{ref_id}.", dir=_local_dir(), ignore_cleanup_errors=True
        ) as scratch:
            work = Path(scratch).absolute()
            archive, names, changed = work / "archive.tar.zst", work / "names", work / "changed"
            contents = _contents(local_path)
            changes = {name: text for name, text in (instead or {}).items() if name in contents}
            as_they_are = [name for name in contents if name not in changes]
            for name, text in changes.items():
                del contents[name]
                if text is not None:
                    contents[name] = len(text)
                    (changed / name).parent.mkdir(parents=True, exist_ok=True)
                    (changed / name).write_bytes(text)
            replaced = [name for name in changes if name in contents]
            note = _note_with(local_path, as_they_are, private) or _note_with(changed, replaced, private)
            if note is not None:
                _eprint(f"{ref_id} is not shared: {note} names a folder of this run")
                return
            (work / _CONTENTS_NAME).write_text(
                json.dumps({"id": ref_id, "contents": contents}), encoding="utf-8"
            )
            names.write_bytes(b"".join(os.fsencode(name) + b"\0" for name in as_they_are))
            command = ["tar", "--use-compress-program=zstd -T0", "-cf", str(archive), "-C", str(work), _CONTENTS_NAME]
            if replaced:
                command += ["-C", str(changed), *replaced]
            # The files by name: an archive holds what its list says and nothing that lies beside it.
            command += ["-C", str(local_path.absolute()), "--null", "-T", str(names)]
            proc = subprocess.run(
                command, capture_output=True, text=True, timeout=7200, env=sanitized_parent_env(),
            )
            if proc.returncode != 0 or not archive.exists():
                _eprint(f"pack failed: {proc.stderr[-300:]}")
                return
            _s3().upload_file(str(archive), bucket, key)
        _eprint(f"published reference {ref_id} → s3://{bucket}/{key}")
    except Exception as exc:  # noqa: BLE001
        _eprint(f"publish error (ignored): {exc}")
