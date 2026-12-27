"""Whether a packed file is whole, found out before a program uses it.

A download that was interrupted leaves a file that begins like any other. bwa,
minimap2, kallisto, hisat2, seqtk and others take the place where it breaks off
for its end and leave with exit code 0, so a run would go on with a part of the
reads. Each packed file that a person brings into a workflow is therefore read
to its end before a step uses it, and one that breaks off stops the step with
its name.

Reading costs about 20 seconds for a packed gigabyte of gzip. So a file is read
once: what was found is kept by path, size, times and inode, in the memory of the
app and beside the stored results. Steps that need the same file at the same
time wait for one reading.

Which files a step is given is worked out by the engine
(:func:`~bionodulo.execution.engine.inputs.files_brought_in`). A step that
brings in files itself, such as an input step, calls :func:`require_whole`.
"""

from __future__ import annotations

import bz2
import contextvars
import hashlib
import json
import lzma
import os
import threading
import time
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, Protocol

from bionodulo.execution.cache import DIRECTORY_COUNT_CEILING
from bionodulo.execution.errors import NodeCancelledError
from bionodulo.execution.events import NODE_DOWNLOAD_PROGRESS

# How a packed file begins. bzip2 names its block size next, see packing_of.
_BEGINS = {"gzip": b"\x1f\x8b", "bzip2": b"BZh", "xz": b"\xfd7zXZ\x00", "zstd": b"\x28\xb5\x2f\xfd"}
# What follows the block size in a bzip2 file: a block, or the end of an empty file.
_BZIP2_GOES_ON = (b"1AY&SY", b"\x17rE8P\x90")
# Python reads no zstd before 3.14.
CANNOT_BE_CHECKED = frozenset({"zstd"})
# The empty block at the end of every file that bgzip wrote (SAM/BAM specification, 4.1.2).
_LAST_BLOCK_OF_BGZIP = bytes.fromhex("1f8b08040000000000ff0600424302001b0003000000000000000000")
# In a folder a name says whether a file is looked into: a database can hold hundreds of thousands of others.
_PACKED_ENDINGS = (".gz", ".bgz", ".tgz", ".bz2", ".tbz2", ".xz", ".txz", ".bam")

# An empty file with one of these endings is worth a word. Every program refuses an empty BAM file by itself.
_EMPTY_ENDINGS = (".gz", ".bgz", ".tgz", ".bz2", ".tbz2", ".xz", ".txz", ".zst")

_READ_AT_A_TIME = 1 << 18
_UNPACKED_AT_A_TIME = 1 << 20
_UNREADABLE = (EOFError, OSError, zlib.error, lzma.LZMAError)
_BREAKS_OFF = "the data breaks off"
# From this size on a person is told what the step is waiting for: it takes a second or more.
_WORTH_A_WORD = 64 * 1024 * 1024
_SAY_EVERY_S = 0.25
# A smaller file is read again after a restart, which is quicker than keeping a note of each.
_WORTH_A_NOTE = 1024 * 1024
_REMEMBERED = 50_000


@dataclass(frozen=True)
class Finding:
    """What reading a packed file to its end has shown."""

    broken: str = ""
    """Why it could not be read to its end, empty when it could."""
    unreadable: bool = False
    """The computer failed to read it, which says nothing about the file."""
    no_last_block: bool = False
    """bgzip made it, and the block that ends such a file is missing."""
    more_behind: bool = False
    """Something that is not packed follows the last packed part. Programs leave it out."""
    empty: bool = False
    """It holds nothing at all, although its name says that it is packed."""


_WHOLE = Finding()


class Notes(Protocol):
    """Where findings outlive the app (:class:`~bionodulo.execution.cache.CacheStore`)."""

    def whole_file(self, name: str) -> Any: ...

    def note_whole_file(self, name: str, found: Any) -> None: ...


@dataclass
class Reading:
    """For whom files are read: when to stop, whom to tell, and how many to read side by side."""

    stopped: Callable[[], bool] = lambda: False
    log: Callable[[str, str], None] = lambda _level, _message: None
    progress: Callable[[str, int, int, bool], None] = lambda _what, _done, _of, _ended: None
    notes: Notes | None = None
    cores: int = field(default_factory=lambda: os.cpu_count() or 1)
    over: bool = False
    warned: set[str] = field(default_factory=set)

    def warn(self, message: str) -> None:
        """Say *message* once: an input step looks at its files itself, after the engine has."""
        if message not in self.warned:
            self.warned.add(message)
            self.log("warn", message)

    def stop_if_asked(self) -> None:
        if self.over or self.stopped():
            raise NodeCancelledError("The run was stopped while the step brought in its files")


_READING: contextvars.ContextVar[Reading | None] = contextvars.ContextVar("bionodulo_reading", default=None)


@contextmanager
def reading_for(reading: Reading) -> Iterator[Reading]:
    """Read every file that is asked about in this block, also from a thread it starts, on behalf of *reading*.

    A thread that still reads when the block is left ends at once: a cancelled
    ``asyncio.to_thread`` leaves its thread running.
    """
    token = _READING.set(reading)
    try:
        yield reading
    finally:
        reading.over = True
        _READING.reset(token)


def stop_if_asked() -> None:
    """Raise :class:`NodeCancelledError` when the run of the step that this thread works for was stopped."""
    (_READING.get() or Reading()).stop_if_asked()


def tell_the_step(level: str, message: str) -> None:
    """Write *message* into the log of the step that this thread works for, if it works for one."""
    (_READING.get() or Reading()).log(level, message)


def reading_of_step(ctx: Any, cores: int) -> Reading:
    """The reading of the step that *ctx* belongs to. The editor draws the progress on the step."""

    def progress(what: str, done: int, of: int, ended: bool) -> None:
        ctx.emit(
            NODE_DOWNLOAD_PROGRESS,
            {
                "run_id": ctx.run_id, "node_id": ctx.node_id, "url": what, "downloaded_bytes": done, "total_bytes": of,
                **({"done": True} if ended else {}),
            },
        )

    return Reading(ctx.cancel_event.is_set, ctx.log, progress, getattr(ctx.executor, "cache", None), max(1, cores))


def packing_of(path: Path) -> str | None:
    """How *path* is packed, by its first bytes, whatever its name says; None for a file that is not."""
    with path.open("rb") as raw:
        start = raw.read(10)
    if start == b"\x1f":  # Broken off behind its first byte. No text begins with it.
        return "gzip"
    packing = next((packing for packing, begins in _BEGINS.items() if start.startswith(begins)), None)
    if packing == "bzip2" and not (
        start[3:4] in b"123456789" and any(goes_on.startswith(start[4:]) for goes_on in _BZIP2_GOES_ON)
    ):
        return None  # A text that begins with these three letters.
    return packing


def _begins_as_bgzip_begins(data: bytes) -> bool:
    return data[3:4] == b"\x04" and b"BC\x02\x00" in data[12 : 12 + int.from_bytes(data[10:12], "little")]


def made_by_bgzip(path: Path) -> bool:
    """Whether *path* is packed in the blocks of bgzip, which some programs read where they take other gzip for text."""
    with path.open("rb") as raw:
        data = raw.read(_READ_AT_A_TIME)
    return data.startswith(_BEGINS["gzip"]) and _begins_as_bgzip_begins(data)


def _ends_as_bgzip_ends(path: Path) -> bool:
    with path.open("rb") as raw:
        raw.seek(max(0, path.stat().st_size - len(_LAST_BLOCK_OF_BGZIP)))
        return raw.read() == _LAST_BLOCK_OF_BGZIP


class _Told:
    """An open file that tells how much of it was read."""

    def __init__(self, raw: IO[bytes], tell: Callable[[int], None]) -> None:
        self._raw, self._tell = raw, tell

    def read(self, size: int = -1) -> bytes:
        data = self._raw.read(size)
        self._tell(len(data))
        return data

    def seekable(self) -> bool:
        return False


def _gzip_to_end(raw: _Told) -> Finding:
    """Unpack every part of a gzip file. zlib compares the length and the checksum of each."""
    data = raw.read(_READ_AT_A_TIME)
    by_bgzip = _begins_as_bgzip_begins(data)
    while True:
        part = zlib.decompressobj(wbits=31)
        while True:
            part.decompress(data, _UNPACKED_AT_A_TIME)
            if part.eof:
                break
            data = part.unconsumed_tail or raw.read(_READ_AT_A_TIME)
            if not data:
                while part.decompress(b"", _UNPACKED_AT_A_TIME):
                    pass
                if not part.eof:
                    raise EOFError(_BREAKS_OFF)
                break
        # A copy from a tape or a device can end in zeros.
        data = part.unused_data.lstrip(b"\0")
        while len(data) < 2 and (more := raw.read(_READ_AT_A_TIME)):
            data = (data + more).lstrip(b"\0")
        if not data:
            return Finding(no_last_block=by_bgzip)
        if data == b"\x1f":
            raise EOFError(_BREAKS_OFF)
        if not data.startswith(_BEGINS["gzip"]):
            return Finding(more_behind=True)


def _read_to_end(path: Path, packing: str, tell: Callable[[int], None]) -> Finding:
    try:
        with path.open("rb") as file:
            raw = _Told(file, tell)
            if packing == "gzip":
                return _gzip_to_end(raw)
            opener: Any = bz2.open if packing == "bzip2" else lzma.open
            with opener(raw) as unpacked:
                while unpacked.read(_UNPACKED_AT_A_TIME):
                    pass
            return _WHOLE
    except _UNREADABLE as exc:
        return Finding(broken=str(exc), unreadable=getattr(exc, "errno", None) is not None)


def _name_of(path: Path) -> str:
    """One name for the file at *path* as it is now: another one after any change to it."""
    status = path.stat()
    place = os.path.normcase(os.path.abspath(path))
    said = json.dumps([place, status.st_size, status.st_mtime_ns, status.st_ctime_ns, status.st_ino])
    return hashlib.sha256(said.encode("utf-8", "surrogatepass")).hexdigest()


class _OneReading:
    """A file that is being read, for all who wait for it."""

    def __init__(self) -> None:
        self.ended = threading.Event()
        self.found: Finding | None = None  # None after the end: whoever read it was stopped.


class _Findings:
    """What this app knows of the packed files it has read, and which it is reading now."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._known: dict[str, Finding] = {}
        self._now: dict[str, _OneReading] = {}

    def known(self, name: str, notes: Notes | None) -> Finding | None:
        with self._lock:
            found = self._known.get(name)
        if found is None and notes is not None:
            kept = notes.whole_file(name)
            if isinstance(kept, (list, tuple)) and len(kept) == 2:
                found = Finding(no_last_block=bool(kept[0]), more_behind=bool(kept[1]))
                self.keep(name, found)
        return found

    def keep(self, name: str, found: Finding) -> None:
        with self._lock:
            while len(self._known) >= _REMEMBERED:
                self._known.pop(next(iter(self._known)))
            self._known[name] = found

    def forget_all(self) -> None:
        with self._lock:
            self._known.clear()

    def ask(self, path: Path, packing: str, reading: Reading, tell: Callable[[int], None]) -> Finding:
        """What is found in *path*, from memory, from a reading that is under way, or by reading it."""
        while True:
            name = _name_of(path)
            found = self.known(name, reading.notes)
            if found is not None:
                return found
            with self._lock:
                if name in self._known:  # A reading has just ended.
                    return self._known[name]
                other = self._now.get(name)
                if other is None:
                    mine = self._now[name] = _OneReading()
            if other is None:
                return self._read(path, name, packing, reading, tell, mine)
            while not other.ended.wait(0.1):
                reading.stop_if_asked()
            if other.found is not None:
                return other.found

    def _read(
        self, path: Path, name: str, packing: str, reading: Reading, tell: Callable[[int], None], mine: _OneReading
    ) -> Finding:
        try:
            found = _read_to_end(path, packing, tell)
            # A broken file is not kept: it can be mended in a way that no time or size shows.
            if not found.broken and _name_of(path) == name:
                self.keep(name, found)
                if reading.notes is not None and path.stat().st_size >= _WORTH_A_NOTE:
                    reading.notes.note_whole_file(name, [found.no_last_block, found.more_behind])
            mine.found = found
            return found
        finally:
            with self._lock:
                self._now.pop(name, None)
            mine.ended.set()


_FINDINGS = _Findings()


class _Progress:
    """How far the files of one step are read, all together."""

    def __init__(self, sizes: Mapping[Path, int], reading: Reading) -> None:
        self._lock = threading.Lock()
        self._of = sum(sizes.values())
        self._done, self._said = 0, 0.0
        self._report = reading.progress if self._of >= _WORTH_A_WORD else None
        first = next(iter(sizes)).name
        self._what = f"Reading {first if len(sizes) == 1 else f'{len(sizes)} packed files'} to the end"
        if self._report is not None:
            named = first if len(sizes) == 1 else f"{len(sizes)} packed files ({first} and others)"
            reading.log(
                "info",
                f"Reads {named}, {self._of / 1e9:.1f} GB, to the end first, to see that nothing is missing. "
                "This is done once for each file",
            )

    def add(self, count: int) -> None:
        if self._report is None:
            return
        with self._lock:
            self._done += count
            now = time.monotonic()
            if now - self._said < _SAY_EVERY_S:
                return
            self._said = now
            done = self._done
        self._report(self._what, min(done, self._of), self._of, False)

    def end(self) -> None:
        if self._report is not None:
            self._report(self._what, self._of, self._of, True)


def look_into(paths: Iterable[str | Path]) -> dict[Path, Finding]:
    """What is found in each of *paths* that is packed; the first broken one ends the reading of the others.

    Left out are files that are not packed, that cannot be opened (the program
    says so itself) or whose packing Python does not read. One that ends the
    way bgzip ends a file is whole and is not read.
    """
    reading = _READING.get() or Reading()
    found: dict[Path, Finding] = {}
    to_read: dict[Path, str] = {}
    for path in dict.fromkeys(map(Path, paths)):
        reading.stop_if_asked()
        try:
            packing = packing_of(path)
            if packing is None and path.name.lower().endswith(_EMPTY_ENDINGS) and path.stat().st_size == 0:
                found[path] = Finding(empty=True)
            if packing is None or packing in CANNOT_BE_CHECKED:
                continue
            if packing == "gzip" and _ends_as_bgzip_ends(path):
                found[path] = _WHOLE
                continue
            known = _FINDINGS.known(_name_of(path), reading.notes)
        except OSError:
            continue
        if known is None:
            to_read[path] = packing
        else:
            found[path] = known
    return found | _read_side_by_side(to_read, reading) if to_read else found


def _read_side_by_side(to_read: Mapping[Path, str], reading: Reading) -> dict[Path, Finding]:
    progress = _Progress({path: path.stat().st_size for path in to_read}, reading)
    enough = threading.Event()

    def tell(count: int) -> None:
        reading.stop_if_asked()
        if enough.is_set():
            raise NodeCancelledError("Another file is broken")
        progress.add(count)

    def ask(path: Path) -> Finding:
        tell(0)
        try:
            return _FINDINGS.ask(path, to_read[path], reading, tell)
        except OSError as exc:  # It went away meanwhile.
            return Finding(broken=str(exc), unreadable=True)

    found: dict[Path, Finding] = {}
    try:
        with ThreadPoolExecutor(min(len(to_read), reading.cores), "packed-file") as pool:
            asked = {pool.submit(ask, path): path for path in to_read}
            try:
                for answer in as_completed(asked):
                    found[asked[answer]] = answer.result()
                    if answer.result().broken:
                        break
            finally:
                enough.set()
    finally:
        progress.end()
    return found


def not_whole(path: Path, found: Finding, besides: str = "") -> ValueError:
    """The error for a packed file that could not be read to its end. *besides* is a sentence for the end of it."""
    said = f"{path.name} could not be read to its end: {found.broken}"
    if found.unreadable:
        return ValueError(said)
    return ValueError(f"{said}. The file is not complete, or damaged. Copy or download it again: {path}{besides}")


def require_whole(paths: Iterable[str | Path] | Mapping[str, str], *, nothing_behind: bool = False) -> None:
    """Raise ValueError when one of *paths* is packed and breaks off. It reads files: call it in a worker thread.

    A mapping gives a sentence for the end of the message about each. With
    *nothing_behind* a file is refused as well when something that is not
    packed follows its last packed part; otherwise the log of the step says so.
    """
    besides = {Path(path): sentence for path, sentence in paths.items()} if isinstance(paths, Mapping) else {}
    warn = (_READING.get() or Reading()).warn
    for path, found in look_into(paths).items():
        if found.more_behind and nothing_behind:
            found = Finding(broken="what follows its last packed part is not packed")
        if found.broken:
            raise not_whole(path, found, besides.get(path, ""))
        if found.no_last_block:
            warn(
                f"{path.name} was made by bgzip and lacks the block that ends such a file. Some instruments write whole "
                "files that way, but a copy that broke off between two blocks looks the same. Compare its size with the "
                f"original: {path}",
            )
        if found.empty:
            warn(
                f"{path.name} is empty, it holds 0 bytes. Some programs, fastp among them, write such a file when they have "
                f"nothing to write, but a copy that broke off at its start looks the same: {path}",
            )
        if found.more_behind:
            warn(f"In {path.name} something follows that is not packed. Most programs leave it out: {path}")


def is_whole(path: Path) -> bool:
    """Whether *path* is anything but a packed file that breaks off."""
    return not any(found.broken and not found.unreadable for found in look_into([path]).values())


def what_is_known(path: Path) -> Callable[[Path], None]:
    """A function that notes what was found in *path* for a file with the same content.

    It is asked for before *path* is moved, and called with the new place.
    """
    try:
        found = _FINDINGS.known(_name_of(path), None)
    except OSError:
        found = None

    def note(copy: Path) -> None:
        try:
            if found is not None:
                _FINDINGS.keep(_name_of(copy), found)
        except OSError:  # Whoever wants the copy reads it.
            return

    return note


def packed_files_in(folder: str | Path, *, leave_out: str = "") -> dict[str, str]:
    """The files below *folder* with the ending of a packed file, each with a sentence for :func:`require_whole`.

    The walk goes through a link to a folder, as a program does, but into each
    folder once, and not into *leave_out*. It ends where the key of a stored
    result also stops to look, and says so in the log of the step.
    """
    found: dict[str, str] = {}
    besides = f". It lies in the folder {folder}: a file that does not belong there can be taken out"
    seen = {os.path.realpath(leave_out)} if leave_out else set()
    count = 0
    reading = _READING.get() or Reading()
    for root, folders, files in os.walk(folder, followlinks=True):
        reading.stop_if_asked()
        real = os.path.realpath(root)
        if real in seen:
            folders.clear()
            continue
        seen.add(real)
        folders.sort()
        count += len(folders) + len(files)
        found.update((os.path.join(root, name), besides) for name in sorted(files) if name.lower().endswith(_PACKED_ENDINGS))
        if count > DIRECTORY_COUNT_CEILING:
            reading.log(
                "warn",
                f"{folder} holds more than {DIRECTORY_COUNT_CEILING:,} files. Nobody looked whether every packed file in it "
                "is complete",
            )
            break
    return found
