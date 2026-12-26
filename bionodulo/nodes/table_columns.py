"""Numbers that a step takes for a column of its table, compared with the table before a program reads it.

Some programs do not mind a number behind the last column: taxonkit reads the
last column instead, bedtools groups by nothing or writes an empty result, and
Krona puts every read under "No hits". All of them end well.
"""

from __future__ import annotations

import bz2
import gzip
import lzma
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import IO, Any

# How a packed file begins, and what opens it. Python reads no zstd before 3.14.
_PACKINGS: dict[str, tuple[bytes, Callable[..., Any] | None]] = {
    "gzip": (b"\x1f\x8b", gzip.open),
    "bzip2": (b"BZh", bz2.open),
    "xz": (b"\xfd7zXZ\x00", lzma.open),
    "zstd": (b"\x28\xb5\x2f\xfd", None),
}


def open_table(path: Path, program: str, reads: tuple[str, ...] = ()) -> IO[bytes] | None:
    """*path* as *program* reads it, unpacked when it is packed in one of the ways *reads* names.

    Raises ValueError for another packing, whose bytes the program would take
    for text. None for one that the program reads and Python does not.
    """
    with path.open("rb") as raw:
        start = raw.read(6)
    for packing, (magic, opener) in _PACKINGS.items():
        if start.startswith(magic):
            if packing not in reads:
                raise ValueError(f"{path.name} is packed with {packing}, which {program} does not read. Unpack it first")
            return opener(path, "rb") if opener else None
    return path.open("rb")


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
        lines = open_table(table, program, reads)
        if lines is None:
            return
        with lines:
            for number, there in table_rows(lines, not_rows):
                if there < last:
                    name, column = next(item for item in wanted.items() if item[1] > there)
                    raise ValueError(no_column(table.name, there, number, column, name) + besides)
    except (EOFError, OSError, zlib.error, lzma.LZMAError) as exc:
        raise ValueError(f"{table.name} could not be read to its end to count its columns: {exc}") from exc
