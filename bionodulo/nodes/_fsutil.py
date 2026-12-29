"""File helpers shared by the declarative CWL importers and runtimes."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname


def sha256_file(path: Path) -> str:
    """Return ``sha256:<hex>`` of the file's bytes, read in 1 MiB blocks."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Replace *path* with *data* so a reader sees the old or the new file, never a part."""

    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            # On disk before the name is, so a crash cannot leave a short file under it.
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def atomic_write_json(path: Path, value: object) -> None:
    """Write *value* as indented JSON with a final newline, atomically."""

    text = json.dumps(value, indent=2, allow_nan=False) + "\n"
    atomic_write_bytes(path, text.encode("utf-8"))


def coerce_local_file(value: object, *, label: str) -> Path:
    """Resolve a path, a ``file://`` URI or a CWL File object to an existing local file.

    A URI of another scheme or a ``file://`` URI naming another host is
    refused rather than read as a relative path.
    """

    if isinstance(value, Mapping):
        raw = value.get("path", value.get("location"))
    else:
        raw = value
    if not isinstance(raw, (str, os.PathLike)):
        raise ValueError(f"{label} must be a path or File object")
    text = os.fspath(raw)
    if text.startswith("file://"):
        parsed = urlsplit(text)
        if parsed.netloc not in ("", "localhost"):
            raise ValueError(f"{label} has a nonlocal file URI")
        text = url2pathname(parsed.path)
    elif "://" in text:
        raise ValueError(f"{label} must use a local file location")
    path = Path(text).expanduser().absolute()
    if not path.is_file():
        raise ValueError(f"{label} is not an existing regular file: {path}")
    return path


__all__ = ["atomic_write_bytes", "atomic_write_json", "coerce_local_file", "sha256_file"]
