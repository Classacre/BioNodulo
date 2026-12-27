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
from bionodulo.nodes.packed_files import CANNOT_BE_CHECKED, Finding, made_by_bgzip, not_whole, packing_of, require_whole

# What opens a packed file. Python reads no zstd before 3.14.
_OPENERS: dict[str, Callable[..., Any]] = {"gzip": gzip.open, "bzip2": bz2.open, "xz": lzma.open}
_UNREADABLE = (EOFError, OSError, zlib.error, lzma.LZMAError)


def not_read(path: Path, packing: str, program: str) -> str:
    """The sentence that refuses *path*, whose packed bytes *program* would take for text."""
    return f"{path.name} is packed with {packing}, which {program} does not read. Unpack it first"


def _refuse_other_packing(path: Path, packing: str, program: str, reads: tuple[str, ...]) -> None:
    if packing not in reads:
        raise ValueError(not_read(path, packing, program))
    if packing in CANNOT_BE_CHECKED:
        raise ValueError(
            f"{path.name} is packed with {packing}. {program} goes on without a word where such a file breaks off, and "
            "whether this one is whole cannot be checked here. Unpack it first, or pack it with gzip"
        )


def open_table(path: Path, program: str, reads: tuple[str, ...] = ()) -> IO[bytes]:
    """*path* as *program* reads it, unpacked when it is packed in one of the ways *reads* names.

    Raises ValueError for another packing, whose bytes the program would take
    for text, and for one that only the program can unpack.
    """
    packing = packing_of(path)
    if packing is None:
        return path.open("rb")
    _refuse_other_packing(path, packing, program, reads)
    unpacked: IO[bytes] = _OPENERS[packing](path, "rb")
    return unpacked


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
        raise not_whole(table, Finding(str(exc), unreadable=getattr(exc, "errno", None) is not None)) from exc


class UnpacksTablesNode(CommandNode):
    """A step whose program unpacks a table by itself and ends well where the file breaks off.

    The engine reads what a person brings into the workflow. Such a step also
    reads a table that a step before it made, and refuses a packing that its
    program takes for text or that cannot be checked. Results from tables that
    are not packed stay stored: only a packed one makes another key.
    """

    # The inputs that hold such tables: by name, and every one of these types. A name can have a list of files.
    PACKED_TABLES: ClassVar[tuple[str, ...]] = ()
    PACKED_TABLE_TYPES: ClassVar[tuple[str, ...]] = ()
    # The packings the program reads.
    PACKINGS: ClassVar[tuple[str, ...]] = ("gzip",)
    # The inputs of which it takes a packed file for text, whatever it reads elsewhere.
    ONLY_UNPACKED: ClassVar[tuple[str, ...]] = ()
    # Those of which it reads what bgzip packed, and takes any other packed file for text.
    ONLY_BGZIP: ClassVar[tuple[str, ...]] = ()
    # The program that reads these files, where it is not the first of REQUIRED_EXECUTABLES:
    # a step whose command hands the file to another program names that one in its refusal.
    READER: ClassVar[str] = ""

    @classmethod
    def takes_for_text(cls, name: str, inputs: dict[str, Any]) -> bool:
        """Whether the program does so with *name*, an input of ONLY_UNPACKED or ONLY_BGZIP, under these settings."""
        return True

    @classmethod
    def refused_files(cls, inputs: dict[str, Any]) -> dict[Path, str]:
        """The packed files that the program would take for text, each with the sentence that refuses it."""
        program = cls.READER or cls.REQUIRED_EXECUTABLES[0]
        refused: dict[Path, str] = {}
        for name in (*cls.ONLY_UNPACKED, *cls.ONLY_BGZIP):
            if not cls.takes_for_text(name, inputs):
                continue
            for path, packing in cls._packed_in(inputs, [name]).items():
                if packing != "gzip" or name in cls.ONLY_UNPACKED:
                    refused[path] = not_read(path, packing, program)
                elif not made_by_bgzip(path):
                    refused[path] = (
                        f"{path.name} is packed with gzip, and {program} reads only what bgzip packed. "
                        "Unpack it first, or pack it again with bgzip"
                    )
        return refused

    @classmethod
    def packed_tables(cls, inputs: Mapping[str, Any]) -> dict[Path, str]:
        """The packed files in these inputs, each with how it is packed."""
        names = dict.fromkeys(cls.PACKED_TABLES)
        if cls.PACKED_TABLE_TYPES:
            declared = cls.INPUT_TYPES()
            for name, spec in {**declared.get("required", {}), **declared.get("optional", {})}.items():
                if spec[0] in cls.PACKED_TABLE_TYPES:
                    names[name] = None
        return cls._packed_in(inputs, names)

    @classmethod
    def _packed_in(cls, inputs: Mapping[str, Any], names: Iterable[str]) -> dict[Path, str]:
        shapes = text_shapes(cls)
        found: dict[Path, str] = {}
        for name in names:
            value = inputs.get(name)
            items = list(value) if isinstance(value, (list, tuple)) else [value]
            for item in items + (paths_in(value, shapes[name]) if name in shapes else []):
                if os.path.isfile(str(item or "")) and (packing := packing_of(Path(str(item)))) is not None:
                    found[Path(str(item))] = packing
        return found

    @classmethod
    def CHECK_FILES(cls, inputs: dict[str, Any]) -> None:
        super().CHECK_FILES(inputs)
        for sentence in cls.refused_files(inputs).values():
            raise ValueError(sentence)
        program = cls.READER or cls.REQUIRED_EXECUTABLES[0]
        tables = cls.packed_tables(inputs)
        for path, packing in tables.items():
            _refuse_other_packing(path, packing, program, cls.PACKINGS)
        require_whole(list(tables), nothing_behind=True)

    @classmethod
    def IS_CHANGED(cls, inputs: dict[str, Any]) -> Any:
        """Nothing for a step without such a file: its result was right before these were checked."""
        packed = cls.packed_tables(inputs) or cls.refused_files(inputs)
        return "packed tables are read to their end" if packed else None
