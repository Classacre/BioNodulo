"""Writes the text file a person edited in the app: what may be written, and how.

The file window (web/src/features/fileEditor) opens a file, and a person
changes it. A file of the workspace is replaced; of a result only a copy is
made. The rules stand here once: the listing of a folder says by the same
function how a file in it can be saved.
"""

from __future__ import annotations

import codecs
import contextlib
import logging
import os
import re
import sqlite3
import stat
import threading
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from diskcache import Timeout
from fastapi import HTTPException

from bionodulo.core.config import Settings
from bionodulo.core.editable_files import MAX_EDITED_BYTES, has_editable_ending
from bionodulo.core.paths import ensure_within, is_sensitive_workspace_path
from bionodulo.execution.cache import CacheStore

logger = logging.getLogger(__name__)

# Where copies of results go; made when it is not there, like the folder of pasted files.
COPIES_FOLDER = "uploads"

Saving = Literal["here", "copy", "no"]
"""A file is saved in its place, only as a copy somewhere else, or not at all."""

# Two saves of one file must not both find it as it was opened.
_one_save_at_a_time = threading.Lock()


def _lies_in(place: Path, folders: Iterable[Path]) -> bool:
    """Whether *place*, a resolved path, is one of *folders* or lies below one, under whatever spelling."""
    found = []
    for folder in folders:
        with contextlib.suppress(OSError):
            found.append(os.stat(folder))
    for above in (place, *place.parents):
        with contextlib.suppress(OSError):
            info = os.stat(above)
            if any(os.path.samestat(info, folder) for folder in found):
                return True
    return False


def saving_in(place: Path, settings: Settings) -> Saving:
    """How a file at *place*, a resolved path of the workspace, can be saved.

    What a run made and the stored results stay as they are: the record of a
    run names the content of its files. The app loads the files of
    ``custom_nodes`` as code, and the other two folders hold what a step asks
    of a person and which workflows start by themselves.
    """
    root = settings.project_root
    if _lies_in(place, (settings.custom_nodes_dir, root / "pause_requests", root / "workflow_triggers")):
        return "no"
    return "copy" if _lies_in(place, (settings.runs_dir, settings.cache_dir)) else "here"


def _is_text(data: bytes) -> bool:
    """Whether the file window would show *data* as text (``decodeText`` in ``fileStart.ts``): it saves a file as it was written."""
    if data.startswith(codecs.BOM_UTF16_LE):
        encoding = "utf-16"
    elif b"\x00" in data:
        return False
    else:
        encoding = "utf-8"
    try:
        data.decode(encoding)
    except UnicodeDecodeError:
        # The older code page of Windows gives every byte a letter, but no text has these.
        return encoding == "utf-8" and re.search(rb"[\x01-\x08\x0e-\x1f]", data) is None
    return True


def _refuse(status: int, why: str) -> HTTPException:
    return HTTPException(status_code=status, detail=why)


def _place_to_write(path: str, settings: Settings) -> Path:
    """The resolved place of *path*, or the refusal. Nothing it answers tells whether a protected file is there."""
    root = settings.project_root
    # No file system takes it, and each answers it in its own way.
    if "\x00" in path:
        raise _refuse(400, "This is not the name of a file")
    try:
        target = ensure_within(Path(path), root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise _refuse(400, f"Path '{path}' is outside the workspace") from exc
    if is_sensitive_workspace_path(target, settings):
        raise _refuse(403, "This workspace file is not accessible")
    # On Windows a colon names a hidden part of another file.
    if not target.name.isprintable() or (os.name == "nt" and ":" in str(target.relative_to(root.resolve()))):
        raise _refuse(400, "This is not the name of a file")
    saving = saving_in(target, settings)
    if saving == "copy":
        raise _refuse(403, "Results of runs are not changed. Save a copy in another folder")
    if saving == "no":
        raise _refuse(403, "Files in this folder are not changed here")
    if target.is_dir():
        raise _refuse(400, f"Not a file: '{path}'")
    # Python and R files are among them: a script of the workspace runs only when
    # a workflow names it, and who can call this route can run a command anyway.
    if not has_editable_ending(target.name):
        raise _refuse(415, "Files of this kind are not edited here")
    return target


def _write_beside(target: Path, data: bytes, mode: int) -> Path:
    """*data* on the disk in the folder of *target*, under a name no listing shows."""
    temporary = target.parent / f".{uuid.uuid4().hex}.part"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), mode)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        _remove(temporary)
        raise
    return temporary


def _remove(temporary: Path) -> None:
    with contextlib.suppress(OSError):
        temporary.unlink(missing_ok=True)


def _note_edit(place: Path, data: bytes, settings: Settings) -> None:
    """Tell the store of results that *place* holds *data* from a person, so that a step which reads its folder runs again.

    What a person typed is saved also when that cannot be noted.
    """
    try:
        store = CacheStore(settings.cache_dir)
        try:
            store.note_edited(place, data)
        finally:
            store.close()
    except (OSError, sqlite3.Error, Timeout) as exc:
        logger.warning("The edit of %s was not noted. A step that reads its folder may use its older result: %s", place, exc)


def _replace(target: Path, data: bytes, opened: bytes, settings: Settings) -> None:
    """Put *data* in the place of a file that still holds *opened*. The rights of the file stay."""
    try:
        info = os.stat(target)
    except FileNotFoundError as exc:
        raise _refuse(404, f"File not found: '{target.name}'") from exc
    if not stat.S_ISREG(info.st_mode):
        raise _refuse(400, f"Not a file: '{target.name}'")
    # A rename asks only for the rights of the folder.
    if not os.access(target, os.W_OK):
        raise _refuse(403, f"'{target.name}' is write-protected")
    # Nobody else may read it before it has the rights of the file.
    temporary = _write_beside(target, data, 0o600)
    try:
        if os.name != "nt":
            with contextlib.suppress(OSError):
                os.chown(temporary, info.st_uid, info.st_gid)
        os.chmod(temporary, stat.S_IMODE(info.st_mode))
        with open(target, "rb") as handle:
            now = handle.read(len(opened) + 1)
        if now != opened:
            raise _refuse(409, f"'{target.name}' changed since it was opened")
        # Before the file changes: the app may be stopped between the two.
        _note_edit(target, data, settings)
        os.replace(temporary, target)
    finally:
        _remove(temporary)


def _give_name(temporary: Path, target: Path) -> None:
    """Move *temporary* to *target*; FileExistsError when something is there."""
    try:
        os.link(temporary, target)
    except FileExistsError:
        raise
    except OSError:
        # A file system without links. On Windows a rename never replaces a file.
        if os.name != "nt" and os.path.lexists(target):
            raise FileExistsError(str(target)) from None
        os.rename(temporary, target)


def _write_new(target: Path, data: bytes, settings: Settings) -> Path:
    """Write *data* as a new file: under the name of *target*, or with a number behind it where that is taken."""
    if not target.parent.is_dir():
        if target.parent != settings.project_root.resolve() / COPIES_FOLDER:
            raise _refuse(404, "The folder is not there")
        target.parent.mkdir(exist_ok=True)
    temporary = _write_beside(target, data, 0o666)
    try:
        for number in range(1, 1000):
            place = target if number == 1 else target.with_name(f"{target.stem}-{number}{target.suffix}")
            with contextlib.suppress(FileExistsError):
                _give_name(temporary, place)
                _note_edit(place, data, settings)
                return place
    finally:
        _remove(temporary)
    raise _refuse(409, f"There are too many files named '{target.stem}'")


def write_edited_file(path: str, data: bytes, opened: bytes | None, settings: Settings) -> Path:
    """Write the text file *data* and return where it lies.

    With *opened*, the content the person began with, the file at *path* is
    replaced, unless it holds anything else by now (409). Without it a new
    file is made and none is ever replaced. Blocking: call it from a worker
    thread.
    """
    target = _place_to_write(path, settings)
    if max(len(data), len(opened or b"")) > MAX_EDITED_BYTES:
        raise _refuse(413, "File too large (>5MB)")
    if not _is_text(data):
        raise _refuse(415, "This is no text")
    try:
        if opened is None:
            return _write_new(target, data, settings)
        with _one_save_at_a_time:
            _replace(target, data, opened, settings)
        return target
    except PermissionError as exc:
        # On Windows also a file that another program keeps open, as Excel does.
        raise _refuse(403, f"'{target.name}' could not be written. It may be open in another program") from exc
    except OSError as exc:
        raise _refuse(500, f"Could not write '{target.name}': {exc.strerror}") from exc
