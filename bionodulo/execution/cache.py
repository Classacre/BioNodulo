"""
CacheStore for workflow result caching.

Provides deterministic cache key generation and persistent caching of
node execution results based on parameters, inputs, and upstream cache keys.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import os
import sqlite3
import stat
import threading
import uuid
import weakref
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any, BinaryIO, Collection, Sequence

from diskcache import Cache as DiskCache
from diskcache import Timeout

from bionodulo.core.credentials import redact_tree
from bionodulo.core.editable_files import MAX_EDITED_BYTES, has_editable_ending
from bionodulo.core.paths import leads_elsewhere
from bionodulo.provenance.workflow_embed import SIDECAR_ENDING, embedded_workflow_span

# A directory given as an input is fingerprinted by a manifest of what it
# holds. The manifest lists at most this many entries; beyond that only the
# number of entries counts, and the count itself stops at the ceiling, so the
# work stays bounded on a directory of any size.
DIRECTORY_MANIFEST_MAX_ENTRIES = 20_000
DIRECTORY_COUNT_CEILING = 200_000
# In fast mode the content of a listed file is sampled the way a single input
# file is: its first, middle and last block. Files are sampled in walk order
# while both budgets allow; a file a budget no longer covers is listed by name
# and size only. The budgets bound the reads of one directory to
# DIRECTORY_SAMPLED_BYTES and the file opens to DIRECTORY_SAMPLED_FILES. An
# open costs about 0.2 ms on Windows with on-access scanning, so a folder of
# 20,000 small files takes about 0.3 s instead of 0.06 s for the names alone.
# A picture (.png) is opened also past the budgets, for the few bytes that say
# whether a run wrote its workflow into it: 20,000 of them take about 5 s.
DIRECTORY_SAMPLED_FILES = 1_000
DIRECTORY_SAMPLED_BYTES = 32 * 1024 * 1024

_SAMPLE_BLOCK = 1024 * 1024
# In fast mode a single input file is read whole up to this size, so that no
# edit of a table is missed; a larger one is sampled. Measured on an NVMe disk
# with a file that was not in memory: 0.02 s for 16 MiB, 0.08 s for 64 MiB,
# 0.33 s for 256 MiB, and 0.007 s for the samples of a file of any size. A
# network disk of 125 MB/s needs 0.5 s for 64 MiB and 2 s for 256 MiB. Every
# step that reads the file pays that again on every run, a cached one too,
# which is why the limit is not higher, and why the files of one step are read
# whole up to WHOLE_FILES_LIMIT together: a list of 500 read files stays quick.
WHOLE_FILE_LIMIT = 64 * 1024 * 1024
WHOLE_FILES_LIMIT = 1024 * 1024 * 1024
# The three samples of a file up to this size are all of it.
_SAMPLES_ARE_ALL = 2 * _SAMPLE_BLOCK

# Words in a parameter name that mark a directory the node writes to or
# scratches in. Such a directory is not an input: its content changes with
# every run, the node's own included, so fingerprinting it would only keep the
# node from ever being cached.
_WRITTEN_DIRECTORY_WORDS = frozenset(
    {
        "tmp",
        "temp",
        "tmpdir",
        "tempdir",
        "scratch",
        "work",
        "workdir",
        "working",
        "intermediate",
        "download",
        "cache",
        "out",
        "outdir",
        "output",
        "outputs",
        "log",
        "logs",
    }
)

# Builtin nodes whose parameter name reads as a place to write although the
# node reads that directory for its result. Each entry was checked in the
# node's code; a node class says the same with READ_DIRECTORY_INPUTS.
_READ_DIRECTORY_EXCEPTIONS: dict[str, frozenset[str]] = {
    # The VEP cache is the annotation database, passed as --offline
    # --full_cache_dir.
    "vep": frozenset({"cache_dir"}),
    "vep_annotate": frozenset({"cache_dir"}),
    # The lineage datasets BUSCO scores against; the node runs it --offline
    # by default, so it reads them from here and downloads nothing.
    "busco": frozenset({"download_path"}),
}


def _names_written_directory(key: str) -> bool:
    return not _WRITTEN_DIRECTORY_WORDS.isdisjoint(key.lower().replace("-", "_").split("_"))


def _declared_names(node_class: Any, attribute: str) -> frozenset[str]:
    names = getattr(node_class, attribute, None) if node_class is not None else None
    if isinstance(names, str):
        return frozenset({names})
    if isinstance(names, (set, frozenset, list, tuple, dict)):
        return frozenset(str(name) for name in names)
    return frozenset()


def directory_input_roles(node_type: str, node_class: Any) -> tuple[frozenset[str], frozenset[str]]:
    """Return the parameters of a node whose directory it writes to, and those it reads.

    The name rule (:func:`_names_written_directory`) decides for every other
    parameter. A node class corrects it where a name misleads with
    ``WRITTEN_DIRECTORY_INPUTS`` and ``READ_DIRECTORY_INPUTS`` (collections of
    parameter names; a name in both counts as written), and a few builtin
    nodes are corrected by the exception table above.
    """
    written = _declared_names(node_class, "WRITTEN_DIRECTORY_INPUTS")
    read = _declared_names(node_class, "READ_DIRECTORY_INPUTS") | _READ_DIRECTORY_EXCEPTIONS.get(
        node_type, frozenset()
    )
    return written, read - written


def writes_to_directory(name: str, written: Collection[str], read: Collection[str]) -> bool:
    """Whether the folder a node is given under parameter *name* is one it writes to.

    *written* and *read* are the roles of :func:`directory_input_roles`. The
    cache key and the engine's check of a step's inputs ask this one rule.
    """
    if name in written:
        return True
    return name not in read and _names_written_directory(name)


class _Content:
    """An open file as the step that made it left it.

    At its end a run writes its workflow into its pictures, after other steps
    have read them. Those bytes are left out here, or every step that read a
    picture would run again on the next run. Any other file is read as it is.
    """

    def __init__(self, handle: BinaryIO) -> None:
        size = os.fstat(handle.fileno()).st_size
        self._handle = handle
        self._start, end = embedded_workflow_span(handle, size)
        self._left_out = end - self._start
        self.size = size - self._left_out

    def read(self, offset: int, count: int) -> bytes:
        """Up to *count* bytes from *offset* on; fewer only at the end."""
        before = b""
        if self._left_out:
            if offset < self._start:
                self._handle.seek(offset)
                before = self._handle.read(min(count, self._start - offset))
                offset, count = self._start, count - len(before)
            offset += self._left_out
        self._handle.seek(offset)
        return before + self._handle.read(count)


def _sampled_digest(content: _Content) -> str:
    """Hash the size of a file and its first, middle and last block."""
    size = content.size
    digest = hashlib.sha256()
    digest.update(str(size).encode("utf-8"))
    if size <= _SAMPLE_BLOCK:
        # The three blocks of a small file are all of it, its second half
        # and all of it again: one read gives the same digest, and a
        # folder of small files costs one read per file instead of three.
        data = content.read(0, size)
        if len(data) == size:
            digest.update(data)
            digest.update(data[size // 2 :])
            digest.update(data)
            return digest.hexdigest()[:24]
    for offset in (0, size // 2, max(0, size - _SAMPLE_BLOCK)):
        digest.update(content.read(offset, _SAMPLE_BLOCK))
    return digest.hexdigest()[:24]


def _named_place(value: str) -> str:
    """*value* as the path it names: ``~/x`` below the person's home folder, any other text as it is.

    The nodes that open a file in the app's own Python expand it, so a
    changed file under the home folder must change the key as well. A text
    that only begins with ``~`` (a formula) is no path. Most nodes also strip
    the blanks that came with a pasted path, so where nothing is called what
    the text says, it names the path without them.
    """
    bare = value.strip()
    if bare != value and bare and not os.path.lexists(value):
        value = bare
    if value.startswith("~") and ("/" in value or os.sep in value):
        return os.path.expanduser(value)
    return value


class Fingerprints(dict[str, str | None]):
    """The fingerprint of each path a step's key asks about, and how many bytes of those files were read whole."""

    read_whole = 0


def place_of(path: str) -> str:
    """Where the file or folder is that a key asked about as *path*, whatever folder the app is started in later."""
    return os.path.abspath(_named_place(path))


def fingerprint_now(path: str, before: str, mode: str) -> str | None:
    """The fingerprint *path* has now, made the way *before* was; None when it is no longer there.

    Which files of a step are still read whole depends on the others beside
    them (``WHOLE_FILES_LIMIT``), so *before* says how this one was read.
    """
    try:
        if before.startswith("dir:"):
            return _fingerprint_directory(path, mode) if os.path.isdir(path) else None
        with open(path, "rb") as handle:
            content = _Content(handle)
            if before.startswith("sc:"):
                return f"sc:{_sampled_digest(content)}"
            return f"sha256:{_sha256_content(content)}"
    except OSError:
        return None


# The stores this process has open. Folders are fingerprinted without a store in
# many places (a step such as Memoize, the check of a checkpoint), and each of
# them has to know which files were edited in the app.
_open_stores: weakref.WeakSet[CacheStore] = weakref.WeakSet()
_open_stores_lock = threading.Lock()


class _Edits:
    """Which files of a folder were edited in the app (:meth:`CacheStore.note_edited`), as every open store knows it."""

    def __init__(self) -> None:
        with _open_stores_lock:
            stores = list(_open_stores)
        self._stores = [store for store in stores if store.knows_edit(_EDITED)]
        self._sizes: dict[int, bool] = {}
        self._folder = ("", "")

    def _known(self, name: str) -> bool:
        return any(store.knows_edit(name) for store in self._stores)

    def content_of(self, directory: str, name: str, size: int) -> str | None:
        """The SHA-256 of the file *name* in *directory* if it was edited, or holds what an edit wrote; else None.

        It is read only when it lies where a file was edited or has the size of one.
        """
        if not self._stores or size > MAX_EDITED_BYTES or not has_editable_ending(name):
            return None
        if self._folder[0] != directory:
            self._folder = (directory, os.path.realpath(directory))
        edited = self._known(_edited_place(os.path.join(self._folder[1], name)))
        if not edited:
            if size not in self._sizes:
                self._sizes[size] = self._known(_edited_size(size))
            if not self._sizes[size]:
                return None
        content = _content_hash(os.path.join(directory, name))
        return content if content is not None and (edited or self._known(_EDITED + content)) else None


def _is_directory_input(value: str) -> bool:
    """Return whether *value* is written as a path and names an existing directory.

    A bare name is not taken for one: it would be looked up in the server's
    working directory, where a folder called ``data`` or ``docs`` may exist
    while the tool means something else. The current directory, its parents
    and a file system root are left alone too.
    """
    if not (os.path.isabs(value) or "/" in value or os.sep in value):
        return False
    normalized = os.path.normpath(value)
    if not normalized.strip("./\\") or os.path.dirname(normalized) == normalized:
        return False
    return os.path.isdir(value)


def _fingerprint_directory(path: str, mode: str) -> str:
    """Fingerprint a directory by a manifest of its content.

    The walk is sorted, so the result does not depend on the order the file
    system lists entries in. A file adds its path relative to the directory
    and its size. In ``"fast"`` mode a regular file also adds a sampled hash
    of its content (its first, middle and last 1 MiB block, as for a single
    input file) while the budgets allow: files are sampled in walk order, at
    most ``DIRECTORY_SAMPLED_FILES`` of them and ``DIRECTORY_SAMPLED_BYTES``
    of sampled reads (up to 3 MiB a file); a file that does not fit is listed
    by name and size only, a picture by its size without the workflow in it. In ``"strong"`` mode every listed regular file adds
    the SHA-256 of all its bytes. A sub-directory is walked in turn and adds
    nothing of its own: it counts only through the files in it, so an empty
    one is not seen. A checkpoint in object storage holds files only, and a
    folder restored from it after a spot reclaim comes back without its empty
    sub-directories; it keeps its fingerprint all the same. A link to a
    directory is listed like a file and then walked like a sub-directory,
    because a tool that reads the directory reads what is behind the link
    too; one that leads back to a directory it lies in is only listed. Hidden
    entries count like any other, as a hidden file given as an input does.

    Modification times are not part of it: a folder downloaded again with the
    same bytes (a cloud run retried after its machine was reclaimed restores
    its inputs and its checkpoint that way) keeps its fingerprint, wherever it
    is mounted. Nor is what a run writes at its end into a picture and beside
    any other result (``<name>.bionodulo.json``): a folder read before that
    keeps its fingerprint too. An addition, removal, rename or change of size among the
    listed files changes it, and so does a change inside a sampled block of
    a sampled file. In fast mode a change that keeps the size is not seen when
    it lies outside the sampled blocks or in a file the budgets left out,
    unless it was made in the app: a file that was edited there adds the
    SHA-256 of all its bytes where nothing else tells them, also past the end
    of the list (:class:`_Edits`). A folder without such a file keeps the
    fingerprint it always had.

    Only the first ``DIRECTORY_MANIFEST_MAX_ENTRIES`` files of the walk are
    listed. The number of files is always part of the fingerprint; the walk
    stops after ``DIRECTORY_COUNT_CEILING`` entries, directories included.
    """
    digest = hashlib.sha256()
    listed = 0
    counted = 0
    walked = 0
    sampled_files = 0
    sampled_bytes = 0
    edits = _Edits()
    # The third part names the real directories the walk is in: the one it
    # began with and the target of every link it followed on the way.
    pending: list[tuple[str, str, tuple[str, ...]]] = [("", path, (os.path.realpath(path),))]

    def fits(size: int) -> bool:
        cost = min(size, 3 * _SAMPLE_BLOCK)
        return sampled_files < DIRECTORY_SAMPLED_FILES and sampled_bytes + cost <= DIRECTORY_SAMPLED_BYTES

    while pending and walked < DIRECTORY_COUNT_CEILING:
        relative, directory, inside = pending.pop()
        try:
            with os.scandir(directory) as scan:
                entries = sorted(scan, key=lambda entry: entry.name)
            names = {entry.name for entry in entries}
            entries = [
                entry for entry in entries
                if not entry.name.endswith(SIDECAR_ENDING) or entry.name.removesuffix(SIDECAR_ENDING) not in names
            ]
        except OSError:
            digest.update(f"unreadable {relative}\n".encode("utf-8", "surrogateescape"))
            continue
        children: list[tuple[str, str, tuple[str, ...]]] = []
        for entry in entries:
            if walked >= DIRECTORY_COUNT_CEILING:
                break
            walked += 1
            name = f"{relative}/{entry.name}" if relative else entry.name
            try:
                is_directory = entry.is_dir(follow_symlinks=False)
            except OSError:
                is_directory = False
            if is_directory:
                children.append((name, entry.path, inside))
                continue
            counted += 1
            if listed >= DIRECTORY_MANIFEST_MAX_ENTRIES:
                with contextlib.suppress(OSError):
                    if has_editable_ending(entry.name) and stat.S_ISREG((status := entry.stat()).st_mode):
                        edited = edits.content_of(directory, entry.name, status.st_size)
                        if edited:
                            digest.update(f"file {name} {edited}\n".encode("utf-8", "surrogateescape"))
                continue
            listed += 1
            try:
                status = entry.stat()
                size = status.st_size
                line = f"file {name} {size}"
                # Only a regular file is read: a pipe or a device would
                # block the walk or never end.
                if stat.S_ISREG(status.st_mode):
                    # The size of a picture counts without the workflow in it,
                    # here and against the budget, so its head is read also
                    # when the budgets are used up.
                    is_picture = entry.name.lower().endswith(".png")
                    all_told = mode == "strong"
                    if mode == "strong" or is_picture or fits(size):
                        with open(entry.path, "rb") as handle:
                            content = _Content(handle)
                            line = f"file {name} {content.size}"
                            if mode == "strong":
                                line += f" {_sha256_content(content)}"
                            elif fits(content.size):
                                sampled_files += 1
                                sampled_bytes += min(content.size, 3 * _SAMPLE_BLOCK)
                                line += f" {_sampled_digest(content)}"
                                all_told = content.size <= _SAMPLES_ARE_ALL
                    if not all_told and (edited := edits.content_of(directory, entry.name, size)):
                        line += f" {edited}"
                elif stat.S_ISDIR(status.st_mode):
                    target = os.path.realpath(entry.path)
                    if not any(_holds_directory(target, directory_above) for directory_above in inside):
                        children.append((name, entry.path, (*inside, target)))
            except OSError:
                line = f"unreadable {name}"
            digest.update(line.encode("utf-8", "surrogateescape") + b"\n")
        pending.extend(reversed(children))
    total = f"{counted}+" if walked >= DIRECTORY_COUNT_CEILING else str(counted)
    digest.update(f"entries {total}".encode("utf-8"))
    return f"dir:{digest.hexdigest()[:24]}"


def _holds_directory(directory: str, other: str) -> bool:
    """Whether the real path *other* is *directory* or lies in it."""
    return os.path.join(other, "").startswith(os.path.join(directory, ""))


def _sha256_content(content: _Content) -> str:
    digest = hashlib.sha256()
    offset = 0
    while chunk := content.read(offset, _SAMPLE_BLOCK):
        digest.update(chunk)
        offset += len(chunk)
    return digest.hexdigest()


# A stored result also holds what its files were when the step had made them.
# Every file counts with its size and its modification time, which a check reads
# without opening it: 20,000 files take 0.1 s, a file of 200 GB no longer than an
# empty one. The content of small files is noted as well, for the case that only
# the time differs (a copy, a restored checkpoint, a picture a run wrote its
# workflow into): of files up to WHOLE_FILE_LIMIT, up to this many of them and
# this many bytes for one result. The step has just written them, so they are
# still in memory: 1,000 files take 0.2 s on Windows, 256 MiB 0.2 s.
NOTED_CONTENT_FILES = 1_000
NOTED_CONTENT_BYTES = 256 * 1024 * 1024

# How many files the reason a stored result is not used names.
_NAMED_FILES = 3

# What a result's file was: [size, modification time, hash or None]. A link in a
# folder counts with where it leads and the size there: [size, None, None, target].
_Noted = list[Any]


def output_paths(outputs: Any) -> Iterator[str]:
    """Every absolute path in *outputs*. Other values are ignored: numbers, inline JSON, relative names."""
    if isinstance(outputs, (str, Path)):
        text = str(outputs)
        if text and len(text) < 4096 and os.path.isabs(text):
            yield text
    elif isinstance(outputs, dict):
        for value in outputs.values():
            yield from output_paths(value)
    elif isinstance(outputs, (list, tuple)):
        for value in outputs:
            yield from output_paths(value)


def _exists(path: str) -> bool:
    try:
        return os.path.exists(path)
    except (OSError, ValueError):
        return False


def _comes_from_looking(name: str) -> bool:
    """Whether a file of this name is what a file manager or an office program leaves when somebody looks at a folder.

    Finder and the Windows Explorer keep their view of it there, macOS the
    attributes of a file, and LibreOffice and Office a lock beside an open table.
    """
    return (
        name.lower() in {".ds_store", "thumbs.db", "desktop.ini"}
        or name.startswith(("._", "~$"))
        or (name.startswith(".~lock.") and name.endswith("#"))
    )


def _files_below(folder: str, own: Collection[str]) -> dict[str, tuple[str, os.stat_result | None]]:
    """Every file and link below *folder* by its name there, with its path and, for a file, its size and time.

    What a run adds beside its results at its end (``<name>.bionodulo.json``)
    is no part of them, nor is what looking at the folder leaves there. An empty
    sub-folder is none that a checkpoint could keep, and the files in *own* are
    outputs that are noted themselves.
    """
    found: dict[str, tuple[str, os.stat_result | None]] = {}
    pending = [("", folder)]
    while pending:
        inside, directory = pending.pop()
        try:
            with os.scandir(directory) as scan:
                entries = list(scan)
        except OSError:
            continue
        names = {entry.name for entry in entries}
        for entry in entries:
            if entry.name.endswith(SIDECAR_ENDING) and entry.name.removesuffix(SIDECAR_ENDING) in names:
                continue
            try:
                if leads_elsewhere(entry):
                    found[inside + entry.name] = entry.path, None
                elif entry.is_dir(follow_symlinks=False):
                    pending.append((f"{inside}{entry.name}/", entry.path))
                elif os.path.normcase(entry.path) not in own and not _comes_from_looking(entry.name):
                    found[inside + entry.name] = entry.path, entry.stat(follow_symlinks=False)
            except OSError:
                continue
    return found


def _content_hash(path: str) -> str | None:
    """The SHA-256 of a file without the workflow a run wrote into it, or None when it cannot be read."""
    try:
        with open(path, "rb") as handle:
            return _sha256_content(_Content(handle))
    except OSError:
        return None


def _linked(path: str) -> _Noted:
    try:
        size: int | None = os.stat(path).st_size if os.path.isfile(path) else None
        return [size, None, None, os.readlink(path)]
    except (OSError, ValueError):
        return [None, None, None, ""]


class _Notes:
    """What the files of one result were, while the budget for their content lasts."""

    def __init__(self) -> None:
        self._files, self._bytes = 0, 0

    def of(self, path: str, status: os.stat_result, *, is_output: bool) -> _Noted:
        size = status.st_size
        # A run writes into a picture that is an output itself, whatever its size.
        always = is_output and path.lower().endswith(".png")
        fits = (
            size <= WHOLE_FILE_LIMIT
            and self._files < NOTED_CONTENT_FILES
            and self._bytes + size <= NOTED_CONTENT_BYTES
        )
        if not stat.S_ISREG(status.st_mode) or not (always or fits):
            return [size, status.st_mtime_ns, None]
        self._files += 1
        self._bytes += size
        return [size, status.st_mtime_ns, _content_hash(path)]


def lies_in_a_step(path: str, runs: str) -> bool:
    """Whether *path* is a file in the folder of a run below *runs*, or a folder in one of its steps, that included."""
    place = os.path.normcase(os.path.abspath(path))
    if not place.startswith(os.path.join(runs, "")):
        return False
    return len(Path(place).relative_to(runs).parts) >= 2


def files_of_result(outputs: dict[str, Any], runs: str | Path | None) -> str:
    """What the files in *outputs*, and those in every folder there, are now: what :func:`why_not_whole` compares with.

    *runs* is the folder all runs work in. Only what lies in a step there is
    noted, whichever step it is. Any other path is one the step was given, and
    an output can be any text: a person's whole data folder, or the root of a
    disk. The content of an input is part of the key.

    A folder of 20,000 files takes 150 kB, packed as it is. It reads files,
    so the engine calls it in a worker thread.
    """
    notes = _Notes()
    noted: dict[str, Any] = {}
    root = os.path.normcase(os.path.abspath(runs)) if runs is not None else None
    paths = {
        os.path.normcase(path): path
        for path in output_paths(outputs)
        if root is not None and lies_in_a_step(path, root) and _exists(path)
    }
    own = frozenset(paths)
    for path in sorted(paths.values(), key=os.path.isdir):  # Files first: they are named by the step itself.
        if root is not None and os.path.islink(path) and not lies_in_a_step(os.path.realpath(path), os.path.realpath(root)):
            # A link to an input, which comes down again with another time on another machine.
            noted[path] = _linked(path)
        elif os.path.isdir(path):
            noted[path] = {
                name: _linked(place) if status is None else notes.of(place, status, is_output=False)
                for name, (place, status) in sorted(_files_below(path, own).items())
            }
        else:
            try:
                noted[path] = notes.of(path, os.stat(path), is_output=True)
            except OSError:
                continue
    packed = zlib.compress(json.dumps(noted, separators=(",", ":")).encode("ascii"), 1)
    return base64.b64encode(packed).decode("ascii")


def why_not_whole(marker: dict[str, Any], *, trust_times: bool = True) -> str | None:
    """Why the files of a stored result are not what the step made, as part of a sentence, or None when they are.

    A file that is gone, that was written to, or that somebody added to a
    folder the step handed on: the steps behind it would calculate with it.
    A path outside the folders of the runs counts while it exists.
    With *trust_times* off, a file whose content is known is read although its
    size and time are right, as after a restore from a checkpoint.

    A result stored before this was noted counts when its paths exist.
    """
    outputs = marker.get("outputs")
    paths = {os.path.normcase(path): path for path in output_paths(outputs)}
    gone = [path for path in paths.values() if not _exists(path)]
    if gone:
        return _counted(gone, "is gone", "are gone")
    record = marker.get("files")
    if record is None:
        return None
    changed: list[str] = []
    added: list[str] = []

    def compare(path: str, before: _Noted, status: os.stat_result | None) -> None:
        if len(before) == 4:
            same = _linked(path) == before
        else:
            same = status is not None and _is_the_same(path, before, status, trust_times)
        if not same:
            changed.append(path)

    try:
        noted = json.loads(zlib.decompress(base64.b64decode(record)))
    except (ValueError, TypeError, zlib.error):
        return "the note of its files cannot be read"
    own = frozenset(paths)
    for path, before in noted.items():
        if isinstance(before, dict):
            now = _files_below(path, own)
            gone += [os.path.join(path, *name.split("/")) for name in before if name not in now]
            for name, (place, status) in now.items():
                if name in before:
                    compare(place, before[name], status)
                else:
                    added.append(place)
        elif len(before) == 3 and os.path.isdir(path):
            changed.append(path)
        else:
            try:
                compare(path, before, os.stat(path))
            except OSError:
                gone.append(path)
    if gone:
        return _counted(gone, "is gone", "are gone")
    if changed:
        return _counted(changed, "is not as the step left it", "are not as the step left them")
    return _counted(added, "was added since", "were added since") if added else None


def _is_the_same(path: str, before: _Noted, status: os.stat_result, trust_times: bool) -> bool:
    size, modified, content = before
    same_time = status.st_size == size and status.st_mtime_ns == modified
    if content is None or (same_time and trust_times):
        return same_time
    if status.st_size != size and not path.lower().endswith(".png"):
        return False
    return _content_hash(path) == content


def _counted(paths: list[str], one: str, several: str) -> str:
    paths = sorted(paths)
    named = ", ".join(paths[:_NAMED_FILES])
    more = f" and {len(paths) - _NAMED_FILES:,} more" if len(paths) > _NAMED_FILES else ""
    return f"{named}{more} {one if len(paths) == 1 else several}"


# In front of a key: which making of its result counts (CacheStore.made_again).
_MADE_AGAIN = "made again:"
# In front of the name of a packed file that was read to its end (CacheStore.note_whole_file).
_WHOLE_FILE = "whole file:"
# Which emptying of the store was the last one (CacheStore.last_cleared).
_CLEARED = "cleared"
# What is known of the files edited in the app (CacheStore.note_edited): by itself that there is one, and
# before a place, a size or a content that one had.
_EDITED = "edited:"


def _edited_place(path: str) -> str:
    return f"{_EDITED}place:{hashlib.sha256(os.fsencode(os.path.normcase(path))).hexdigest()}"


def _edited_size(size: int) -> str:
    return f"{_EDITED}size:{size}"


def _making_of(run_id: str) -> str:
    return hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:12]


class CacheStore:
    """Persistent cache store for workflow node execution results.

    Each cached entry stores metadata (key, inputs, params, outputs) in
    diskcache.

    Cache keys are SHA-256 hashes over the node's type, parameters,
    resolved inputs, and upstream cache keys, making them deterministic
    and sensitive to any change in the execution graph.
    """

    def __init__(self, cache_dir: str | Path) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._metadata = DiskCache(str(self.cache_dir / "metadata"))
        with _open_stores_lock:
            _open_stores.add(self)

    def compute_key(
        self,
        *,
        node_type: str,
        params: dict[str, Any],
        inputs: dict[str, Any],
        upstream_keys: dict[str, str | None],
        tool_version: str | None = None,
        hash_mode: str = "fast",
        is_changed: str | None = None,
        node_class: Any = None,
        read_params: dict[str, Any] | None = None,
        read_inputs: dict[str, Any] | None = None,
        also_read: Sequence[str] = (),
        seen: Fingerprints | None = None,
    ) -> str:
        """Return the cache key for one node execution.

        Equal to building the key from :meth:`fingerprint_inputs`,
        :meth:`normalize_paths` and :meth:`cache_key_for_node`, but every input
        file is fingerprinted once even though it usually appears in both
        *inputs* and *params*. It reads files, so the executor calls it off the
        event loop. *node_class* may correct which of its directory parameters
        are places it writes to (see :func:`directory_input_roles`).

        *read_params* and *read_inputs* are the same values with every path
        written as the node will open it; the files are read from there. A
        value that names no file or folder stands in the key as *params* and
        *inputs* hold it. Without them each path is read as it is written.
        *also_read* are the paths of files the node reads although no value is
        the path of them; the content of those that exist is part of the key.
        *seen* is filled with every path that was asked about.
        """
        written, read = directory_input_roles(node_type, node_class)
        seen = Fingerprints() if seen is None else seen
        input_fingerprints = self.fingerprint_inputs(
            inputs if read_inputs is None else read_inputs, hash_mode, seen=seen, written=written, read=read
        )
        param_fingerprints = self.fingerprint_inputs(
            params if read_params is None else read_params, hash_mode, seen=seen, written=written, read=read
        )
        other_fingerprints = self.fingerprint_inputs({"read": list(also_read)}, hash_mode, seen=seen)
        return self.cache_key_for_node(
            node_id="",
            node_type=node_type,
            params=self.normalize_paths(params, hash_mode, fingerprints=param_fingerprints),
            inputs=self.normalize_paths(inputs, hash_mode, fingerprints=input_fingerprints),
            upstream_keys=upstream_keys,
            tool_version=tool_version,
            input_fingerprints={
                **{f"in:{k}": v for k, v in input_fingerprints.items()},
                **{f"param:{k}": v for k, v in param_fingerprints.items()},
                **{f"also:{k}": v for k, v in other_fingerprints.items()},
            },
            is_changed=is_changed,
        )

    def cache_key_for_node(
        self,
        node_id: str,
        node_type: str,
        params: dict[str, Any],
        inputs: dict[str, Any],
        upstream_keys: dict[str, str | None],
        tool_version: str | None = None,
        input_fingerprints: dict[str, Any] | None = None,
        is_changed: str | None = None,
    ) -> str:
        """Generate a deterministic cache key for a node execution.

        The key incorporates:
        - ``node_type`` (so two nodes of different types with the same
          parameters do not collide)
        - ``params`` (sorted JSON)
        - ``inputs`` (sorted JSON of resolved input values)
        - ``upstream_keys`` (sorted mapping of input edge to upstream cache key)
        - ``tool_version`` (the node's declared version, when provided, so a
          node-implementation change invalidates stale results)
        - ``input_fingerprints`` (content fingerprints of input *files* and
          *directories*, so the cache is content-addressed rather than
          path-addressed — editing a file in place, or changing what a
          directory holds, no longer yields a false hit)
        - ``is_changed`` (the value of a node class's own ``IS_CHANGED``, for
          nodes whose result depends on more than their inputs)

        Args:
            node_id: Unique node identifier (for logging, not part of key).
            node_type: The node's type / kind.
            params: Node parameters after defaults have been filled.
            inputs: Resolved input values from upstream nodes.
            upstream_keys: Mapping from input edge name to the cache key of
                the upstream node that produced it (or *None*).
            tool_version: Optional node/tool version string.
            input_fingerprints: Optional mapping of input identifier to a
                content fingerprint (see :meth:`fingerprint_inputs`).
            is_changed: Optional ``IS_CHANGED`` value of the node class.

        Returns:
            A 64-character hex SHA-256 string.
        """
        key_obj: dict[str, Any] = {
            "node_type": node_type,
            "params": _sorted_json(params),
            "inputs": _sorted_json(inputs),
            "upstream_keys": _sorted_json(upstream_keys),
        }
        # Only add the newer fields when present so keys (and unit tests that
        # call this directly without them) stay stable for path-only inputs.
        if tool_version is not None:
            key_obj["tool_version"] = tool_version
        if input_fingerprints:
            key_obj["input_fingerprints"] = _sorted_json(input_fingerprints)
        if is_changed is not None:
            key_obj["is_changed"] = is_changed
        payload = json.dumps(
            key_obj,
            sort_keys=True,
            ensure_ascii=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def fingerprint_inputs(
        values: dict[str, Any] | None,
        mode: str = "fast",
        *,
        seen: Fingerprints | None = None,
        written: Collection[str] = (),
        read: Collection[str] = (),
    ) -> dict[str, str]:
        """Map any input value that resolves to an existing file or directory to a fingerprint.

        A directory is fingerprinted by a manifest of its content (see
        :func:`_fingerprint_directory`), unless the parameter it sits under is
        a place the node writes to: a name in *written*, or a name outside
        *read* that reads as one (``tmp_dir``, ``out_dir``, ``working_dir``).
        Such a directory is keyed by its path.

        A PNG is read without the workflow a run wrote into it (see
        :class:`_Content`).

        ``mode`` selects the trade-off for files:
        - ``"fast"`` (default): a SHA-256 of the full contents up to
          ``WHOLE_FILE_LIMIT`` (and ``WHOLE_FILES_LIMIT`` for all files of one
          step), a sampled content hash (size + first/middle/last 1 MiB
          blocks) above it — content-addressed, path-independent, and fast for
          any file size. Two files with identical content produce identical
          fingerprints regardless of when they were created or where they live,
          so a rerun on a recovered worker hits the cache instead of
          recomputing everything from scratch.
        - ``"strong"``: a SHA-256 of the full file contents — robust against
          sampled collisions, but reads every byte (prohibitive for the large
          files common in bioinformatics).
        - ``"off"``: no fingerprinting (legacy path-only behaviour).

        Nested lists/tuples/dicts are walked so multi-file ports are covered.
        ``seen`` maps a path to its fingerprint (``None`` when it is neither a
        readable file nor a directory) and can be shared across calls so a
        path is read once.
        """
        if not values or mode == "off":
            return {}

        result: dict[str, str] = {}
        known = Fingerprints() if seen is None else seen

        def _fingerprint(path: str) -> str | None:
            try:
                with open(path, "rb") as handle:
                    content = _Content(handle)
                    if mode == "strong":
                        return f"sha256:{_sha256_content(content)}"
                    if _SAMPLES_ARE_ALL < content.size <= WHOLE_FILE_LIMIT:
                        fits = known.read_whole + content.size <= WHOLE_FILES_LIMIT
                        if fits:
                            known.read_whole += content.size
                        # Whoever edits a table in the app expects its step to run
                        # again, however many files the step reads besides. The
                        # samples would be most of such a file already.
                        if fits or (content.size <= MAX_EDITED_BYTES and has_editable_ending(path)):
                            return f"sha256:{_sha256_content(content)}"
                    # Sampled content hash: fast for any file size (< 1s for a
                    # 467 GB POD5) and content-addressed, so recovery from a
                    # re-download produces the same fingerprint.
                    return f"sc:{_sampled_digest(content)}"
            except OSError:
                return None

        def _walk(prefix: str, value: Any, directories: bool) -> None:
            if isinstance(value, str):
                # Bound the length so we never stat absurd blobs, and only treat
                # values that are actually existing files or directories as
                # content inputs.
                if value and len(value) < 4096:
                    if value not in known:
                        place = _named_place(value)
                        try:
                            if os.path.isfile(place):
                                known[value] = _fingerprint(place)
                            elif not directories:
                                # Not looked at as a directory under this
                                # name; another parameter may still give it
                                # as an input.
                                return
                            elif _is_directory_input(place):
                                known[value] = _fingerprint_directory(place, mode)
                            else:
                                known[value] = None
                        except (OSError, ValueError):
                            known[value] = None
                    fingerprint = known[value]
                    if fingerprint is not None and (directories or not fingerprint.startswith("dir:")):
                        result[prefix] = fingerprint
            elif isinstance(value, (list, tuple)):
                for index, item in enumerate(value):
                    _walk(f"{prefix}[{index}]", item, directories)
            elif isinstance(value, dict):
                for key, item in value.items():
                    _walk(f"{prefix}.{key}", item, directories)

        def _written(key: str) -> bool:
            return writes_to_directory(key, written, read)

        # In the order of the names, so that which files are still read whole
        # does not depend on the order a workflow file lists its values in.
        for key, value in sorted(values.items(), key=lambda item: str(item[0])):
            _walk(str(key), value, not _written(str(key)))
        return result

    @classmethod
    def normalize_paths(
        cls,
        values: dict[str, Any] | None,
        mode: str = "fast",
        *,
        fingerprints: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Return a copy of *values* with existing file and directory paths replaced by fingerprints.

        Cache keys must be path-independent so a rerun in a fresh run directory
        still hits entries written by an earlier run: two inputs with identical
        file *contents* (in ``fast`` mode above the limit for whole files: the
        same size and the same sampled blocks) key the same even when the producing run stored them at
        different absolute paths. Non-file values (sequences, JSON blobs,
        numbers) are copied unchanged. With ``mode == 'off'`` the input is
        returned as-is (legacy path-keyed behaviour). Pass *fingerprints* (the
        :meth:`fingerprint_inputs` result for the same *values*) to avoid
        reading the files again.
        """
        if not values or mode == "off":
            return dict(values) if values else {}
        if fingerprints is None:
            fingerprints = cls.fingerprint_inputs(values, mode)

        def _convert(prefix: str, value: Any) -> Any:
            if isinstance(value, str):
                fp = fingerprints.get(prefix)
                return fp if fp is not None else value
            if isinstance(value, (list, tuple)):
                return [_convert(f"{prefix}[{i}]", item) for i, item in enumerate(value)]
            if isinstance(value, dict):
                return {k: _convert(f"{prefix}.{k}", item) for k, item in value.items()}
            return value

        return {key: _convert(str(key), value) for key, value in values.items()}

    def is_hit(self, cache_key: str) -> bool:
        """Return *True* if a usable cached result exists for *cache_key*."""
        return self.read_marker(cache_key) is not None

    def stored(self, cache_key: str) -> dict[str, Any] | None:
        """What is stored under *cache_key*, whether or not its files are still what they were."""
        marker = self._metadata.get(cache_key, default=None)
        return marker if isinstance(marker, dict) else None

    def read_marker(self, cache_key: str) -> dict[str, Any] | None:
        """Return the cached metadata for *cache_key*, or *None* when there is none or its files are not whole.

        Content-addressed keys make cross-run hits possible long after the run
        directory that produced an entry is gone; replaying such a hit hands
        downstream nodes dangling paths (seen live when old run dirs were
        reclaimed), or a folder of which half is left (:func:`why_not_whole`).
        """
        marker = self.stored(cache_key)
        if marker is None or why_not_whole(marker) is None:
            return marker
        self.drop_if_unnoted(cache_key, marker)
        return None

    async def find(self, cache_key: str, *, trust_times: bool = True) -> tuple[dict[str, Any] | None, str | None]:
        """:meth:`read_marker` off the event loop, with the reason why a result that is stored is not usable."""
        marker = self.stored(cache_key)
        if marker is None:
            return None, None
        why = await asyncio.to_thread(why_not_whole, marker, trust_times=trust_times)
        if why is None:
            return marker, None
        self.drop_if_unnoted(cache_key, marker)
        return None, why

    def drop_if_unnoted(self, cache_key: str, marker: dict[str, Any]) -> None:
        """Forget a result that is not whole when it does not say what its files were.

        A file written again under its name would make it usable again, as a
        result of something else. Any other result stays: its files may only
        be out of reach, on a disk that is not mounted.
        """
        if marker.get("files") is None:
            self._metadata.delete(cache_key)

    def note_files(self, cache_key: str, marker: dict[str, Any], files: str) -> None:
        """Add what its files are (:func:`files_of_result`) to a result that was stored without it."""
        self._metadata.set(cache_key, {**marker, "files": files})

    def key_for_readers(self, cache_key: str) -> str:
        """What the result of *cache_key* is called in the keys of the steps that read it.

        The key itself, until the result was made again although the key had
        not changed (:meth:`made_again`). The new result may differ in a place
        no key looks at, so what was made from the older one must not be found
        for it: from then on the name also says which making it is.
        """
        making = self._metadata.get(_MADE_AGAIN + cache_key, default=None)
        return f"{cache_key}+{making}" if isinstance(making, str) else cache_key

    @staticmethod
    def key_made_in(cache_key: str, run_id: str) -> str:
        """:meth:`key_for_readers` of what run *run_id* makes again, also before :meth:`made_again` has noted it.

        Two steps of a run may have the same key: both get one name.
        """
        return f"{cache_key}+{_making_of(run_id)}"

    def made_again(self, cache_key: str, run_id: str) -> str:
        """Note that run *run_id* made what *cache_key* stands for again, and return its new name for readers.

        A result stored under the key no longer counts: a person asked for a
        new one. The note does not depend on such a result, and it is kept
        apart from it. A step whose own result is not stored, such as a loop,
        needs it as well; an older result may have been dropped while what was
        made from it is still there; and the files of the new one may be gone
        some day, and then the step runs once more for the same steps.
        """
        self._metadata.set(_MADE_AGAIN + cache_key, _making_of(run_id))
        self._metadata.delete(cache_key)
        return self.key_made_in(cache_key, run_id)

    def whole_file(self, name: str) -> Any:
        """What :meth:`note_whole_file` kept about the file called *name*, or None."""
        return self._metadata.get(_WHOLE_FILE + name, default=None)

    def note_whole_file(self, name: str, found: list[bool]) -> None:
        """Keep what reading a packed file to its end has shown (:mod:`bionodulo.nodes.packed_files`).

        *name* is another one after any change to the file. Without the note
        the file is read again after a restart, so a store that is busy is no
        reason to fail.
        """
        try:
            self._metadata.set(_WHOLE_FILE + name, found)
        except Timeout:
            return

    def note_edited(self, path: str | Path, data: bytes) -> None:
        """Keep that a person edited the file at *path* in the app, which then holds *data*.

        A folder is known by samples of its files, and an edit may lie between
        them. The place is noted, and the content for a file that has another
        place later: a folder is known by what it holds wherever it lies, so
        its older result would be found there as well.

        The notes stand among the results they matter for, within the same
        limit: a full store lets go of what is oldest, and a result from before
        an edit is older than the note of it.
        """
        place = _edited_place(os.path.realpath(path))
        with self._metadata.transact():
            for name in (_EDITED, place, _edited_size(len(data)), _EDITED + hashlib.sha256(data).hexdigest()):
                self._metadata.set(name, True)

    def knows_edit(self, name: str) -> bool:
        """Whether :meth:`note_edited` kept *name*. A store that cannot be read knows none, and stops no run."""
        try:
            return name in self._metadata
        except (OSError, sqlite3.Error, Timeout):
            return False

    def folders_in_use(self, root: Path) -> frozenset[Path]:
        """The folders below *root* that the outputs of a stored result lead into, with the outputs themselves.

        Both the path an output has and the place a link there leads to count.
        A result whose files are gone counts too: a file written again under
        its name would make it a usable result again, of something else.
        Every stored result is read, so callers run this in a worker thread.
        """
        roots = {Path(os.path.abspath(root)), Path(os.path.realpath(root))}
        found: set[Path] = set()

        def _note(value: Any) -> None:
            if isinstance(value, dict):
                value = list(value.values())
            if isinstance(value, (list, tuple)):
                for item in value:
                    _note(item)
                return
            # A bare word is a value; read as a path it would lie in the folder the app was started in.
            if not isinstance(value, (str, Path)) or len(str(value)) >= 4096 or Path(value).name == str(value):
                return
            try:
                places = {Path(os.path.abspath(value)), Path(os.path.realpath(value))}
            except (OSError, ValueError):  # A text that is no path at all.
                return
            for place in places:
                for base in roots:
                    if place.is_relative_to(base):
                        inside = place.relative_to(base)
                        found.update(root / folder for folder in (inside, *inside.parents) if folder.name)

        for cache_key in self._metadata.iterkeys():
            marker = self._metadata.get(cache_key, default=None)
            if isinstance(marker, dict):
                _note(marker.get("outputs"))
        return frozenset(found)

    def write_marker(
        self,
        cache_key: str,
        outputs: dict[str, Any],
        params: dict[str, Any] | None = None,
        inputs: dict[str, Any] | None = None,
        upstream_keys: dict[str, str | None] | None = None,
        inactive_outputs: list[str] | None = None,
        skip_downstream: list[str] | None = None,
        previews: list[dict[str, Any]] | None = None,
        files: str | None = None,
    ) -> None:
        """Write metadata marker for a successful node execution.

        Args:
            cache_key: The cache key returned by :meth:`cache_key_for_node`.
            outputs: Mapping of output port names to final file paths / values.
            params: Node parameters (stored for provenance).
            inputs: Resolved inputs (stored for provenance).
            upstream_keys: Upstream cache keys (stored for provenance).
            inactive_outputs: Flow-control output ports that should not execute downstream branches.
            skip_downstream: Downstream node IDs that should be skipped when this cached result is reused.
            previews: Previews the node registered itself (path and label), shown again when the result is reused.
            files: What :func:`files_of_result` says of *outputs*. Without it the result counts while its paths exist.
        """
        marker = {
            "cache_key": cache_key,
            "outputs": outputs,
            "params": redact_tree(params or {}),
            "inputs": redact_tree(inputs or {}),
            "upstream_keys": upstream_keys or {},
        }
        if files is not None:
            marker["files"] = files
        if inactive_outputs is not None:
            marker["inactive_outputs"] = inactive_outputs
        if skip_downstream is not None:
            marker["skip_downstream"] = skip_downstream
        if previews:
            marker["previews"] = previews
        self._metadata.set(cache_key, marker)

    def clear(self) -> int:
        """Forget every stored result, without touching any file, and return how many there were.

        A checkpoint and a downloaded file are results too, kept elsewhere:
        both note :meth:`last_cleared`, and one from before no longer counts.
        Which files were edited is no result: the named caches of Memoize are
        still there, and go by it.
        """
        with self._metadata.transact(retry=True):
            keys = [str(key) for key in self._metadata.iterkeys()]
            self._metadata.clear(retry=True)
            self._metadata.set(_CLEARED, uuid.uuid4().hex, retry=True)
            for key in keys:
                if key.startswith(_EDITED):
                    self._metadata.set(key, True, retry=True)
        return sum(not key.startswith((_MADE_AGAIN, _WHOLE_FILE, _EDITED)) and key != _CLEARED for key in keys)

    def last_cleared(self) -> str | None:
        """A name for the last time a person emptied the store, or None when nobody has."""
        cleared = self._metadata.get(_CLEARED, default=None)
        return cleared if isinstance(cleared, str) else None

    def close(self) -> None:
        """Close the disk-backed metadata store."""
        with _open_stores_lock:
            _open_stores.discard(self)
        self._metadata.close()


def _sorted_json(obj: Any) -> Any:
    """Recursively sort dicts so that JSON serialization is deterministic."""
    if isinstance(obj, dict):
        return {k: _sorted_json(v) for k, v in sorted(obj.items())}
    if isinstance(obj, list):
        return [_sorted_json(v) for v in obj]
    return obj
