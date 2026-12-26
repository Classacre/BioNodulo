"""What a step asks of a table before a program reads it: the columns it names, and a packed file that is whole.

Some programs do not mind a number behind the last column: taxonkit reads the
last column instead, bedtools groups by nothing or writes an empty result, and
Krona puts every read under "No hits". Others unpack a table by themselves and
take the place where a broken copy breaks off for its end. All of them end well.
"""

from __future__ import annotations

import bz2
import gzip
import lzma
import os
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import IO, Any, ClassVar

from bionodulo.core.files_read import paths_in, text_shapes
from bionodulo.nodes.command_node import CommandNode

# How a packed file begins, and what opens it. Python reads no zstd before 3.14.
_PACKINGS: dict[str, tuple[bytes, Callable[..., Any] | None]] = {
    "gzip": (b"\x1f\x8b", gzip.open),
    "bzip2": (b"BZh", bz2.open),
    "xz": (b"\xfd7zXZ\x00", lzma.open),
    "zstd": (b"\x28\xb5\x2f\xfd", None),
}
# The empty block at the end of every file that bgzip wrote (SAM/BAM specification, 4.1.2).
_LAST_BLOCK_OF_BGZIP = bytes.fromhex("1f8b08040000000000ff0600424302001b0003000000000000000000")
_AT_A_TIME = 1 << 20
_UNREADABLE = (EOFError, OSError, zlib.error, lzma.LZMAError)


def _packing(path: Path) -> str | None:
    """How *path* is packed, by its first bytes, whatever its name says."""
    with path.open("rb") as raw:
        start = raw.read(6)
    return next((packing for packing, (magic, _opener) in _PACKINGS.items() if start.startswith(magic)), None)


def open_table(path: Path, program: str, reads: tuple[str, ...] = ()) -> IO[bytes]:
    """*path* as *program* reads it, unpacked when it is packed in one of the ways *reads* names.

    Raises ValueError for another packing, whose bytes the program would take
    for text, and for one that only the program can unpack.
    """
    packing = _packing(path)
    if packing is None:
        return path.open("rb")
    if packing not in reads:
        raise ValueError(f"{path.name} is packed with {packing}, which {program} does not read. Unpack it first")
    opener = _PACKINGS[packing][1]
    if opener is None:
        raise ValueError(
            f"{path.name} is packed with {packing}. {program} goes on without a word where such a file breaks off, and "
            "whether this one is whole cannot be checked here. Unpack it first, or pack it with gzip"
        )
    unpacked: IO[bytes] = opener(path, "rb")
    return unpacked


def _not_read(path: Path, exc: Exception) -> ValueError:
    """The error for a table of which *exc* kept the end from being read."""
    said = f"{path.name} could not be read to its end: {exc}"
    if getattr(exc, "errno", None) is not None:  # The computer could not read it; of the file it says nothing.
        return ValueError(said)
    return ValueError(f"{said}. The file is not complete, or damaged. Copy or download it again")


def _ends_as_bgzip_ends(path: Path) -> bool:
    with path.open("rb") as raw:
        raw.seek(max(0, path.stat().st_size - len(_LAST_BLOCK_OF_BGZIP)))
        return raw.read() == _LAST_BLOCK_OF_BGZIP


def require_whole(path: Path, program: str, reads: tuple[str, ...]) -> None:
    """Raise ValueError when *path* is packed in one of the ways *reads* names and breaks off.

    The file is unpacked to its end, which takes about as long as the program
    needs to unpack it. Not so one that ends the way bgzip ends a file. A table
    that is not packed, or in a way *program* does not read, is not looked into.
    """
    if _packing(path) not in reads or _ends_as_bgzip_ends(path):
        return
    try:
        with open_table(path, program, reads) as unpacked:
            while unpacked.read(_AT_A_TIME):
                pass
    except _UNREADABLE as exc:
        raise _not_read(path, exc) from exc


def table_rows(lines: Iterable[bytes], not_rows: tuple[bytes, ...] = ()) -> Iterator[tuple[int, int]]:
    """Line number and number of columns of each row, without blank lines and those that begin with one of *not_rows*."""
    for number, line in enumerate(lines, start=1):
        if line.strip(b"\r\n ") and not line.startswith(not_rows):
            yield number, line.count(b"\t") + 1


def no_column(table: str, there: int, line: int, column: int, input_name: str) -> str:
    """The sentence for a *column* that a row with *there* columns does not have."""
    return (
        f"{table} has {there} column{'' if there == 1 else 's'} in line {line}, so it has no column {column} there, which "
        f"{input_name} asks for. Columns are counted from 1 and stand between tabs"
    )


def require_columns(
    path: Any,
    columns: Mapping[str, Any],
    program: str,
    *,
    not_rows: tuple[bytes, ...] = (),
    reads: tuple[str, ...] = (),
    besides: str = "",
) -> None:
    """Raise ValueError unless every row of the table *path* has the column that each input in *columns* names.

    *besides* is a sentence for the end of the message. A file that does not
    exist and a value that is no number are left to the program.
    """
    table = Path(str(path))
    wanted = {name: int(column) for name, column in columns.items() if str(column).strip().lstrip("+-").isdecimal()}
    if not wanted or not table.is_file():
        return
    below = next((name for name, column in wanted.items() if column < 1), None)
    if below is not None:
        raise ValueError(f"{below} asks for column {wanted[below]} of {table.name}, but columns are counted from 1")
    last = max(wanted.values())
    if last == 1:  # Every row has it, and the file can be large.
        return
    try:
        with open_table(table, program, reads) as lines:
            for number, there in table_rows(lines, not_rows):
                if there < last:
                    name, column = next(item for item in wanted.items() if item[1] > there)
                    raise ValueError(no_column(table.name, there, number, column, name) + besides)
    except _UNREADABLE as exc:
        raise _not_read(table, exc) from exc


class UnpacksTablesNode(CommandNode):
    """A step whose program unpacks a table by itself and ends well where the file breaks off.

    The step reads such a table to its end first and stops when it is not
    whole. Results from tables that are not packed stay stored: only a packed
    one makes another key.
    """

    # The inputs that hold such tables: by name, and every one of these types. A name can have a list of files.
    PACKED_TABLES: ClassVar[tuple[str, ...]] = ()
    PACKED_TABLE_TYPES: ClassVar[tuple[str, ...]] = ()
    # The packings the program reads.
    PACKINGS: ClassVar[tuple[str, ...]] = ("gzip",)

    @classmethod
    def packed_tables(cls, inputs: Mapping[str, Any]) -> list[Path]:
        """The files in these inputs that are packed in a way the program reads."""
        names = dict.fromkeys(cls.PACKED_TABLES)
        if cls.PACKED_TABLE_TYPES:
            declared = cls.INPUT_TYPES()
            for name, spec in {**declared.get("required", {}), **declared.get("optional", {})}.items():
                if spec[0] in cls.PACKED_TABLE_TYPES:
                    names[name] = None
        shapes = text_shapes(cls)
        found: dict[Path, None] = {}
        for name in names:
            value = inputs.get(name)
            items = list(value) if isinstance(value, (list, tuple)) else [value]
            for item in items + (paths_in(value, shapes[name]) if name in shapes else []):
                if os.path.isfile(str(item or "")) and _packing(Path(str(item))) in cls.PACKINGS:
                    found[Path(str(item))] = None
        return list(found)

    @classmethod
    def CHECK_FILES(cls, inputs: dict[str, Any]) -> None:
        super().CHECK_FILES(inputs)
        for path in cls.packed_tables(inputs):
            require_whole(path, cls.REQUIRED_EXECUTABLES[0], cls.PACKINGS)

    @classmethod
    def IS_CHANGED(cls, inputs: dict[str, Any]) -> Any:
        """Nothing for a step without a packed table: its result was right before these were checked."""
        return "packed tables are read to their end" if cls.packed_tables(inputs) else None
