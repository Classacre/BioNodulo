"""The cells that ``csvtk round`` 0.31.0 turns into 0.

cmd/round.go takes a cell of digits, signs, points and commas for a number,
drops the error when it is none, and writes 0.00 in its place: an empty cell,
'.', '-' and '1,234' all become zero. The table the tool wrote is held against
the one it read, so that such a step fails instead of passing wrong values on.
"""

from __future__ import annotations

import bz2
import csv
import gzip
import lzma
import re
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import IO, Any

# cmd/round.go, reDigitalsCapt.
_NUMBER = re.compile(r"([-+0-9.,]*)([eE][-+0-9]+)?\Z")
_PACKED = ((b"\x1f\x8b", gzip.open), (b"BZh", bz2.open), (b"\xfd7zXZ\x00", lzma.open))


def _zeroed(before: str, after: str) -> bool:
    """Whether the tool wrote another value for a cell that holds no number."""
    found = _NUMBER.match(before) if before != after else None
    if found is None:
        return False
    try:
        float(found.group(1))
    except ValueError:
        return True
    return False


class PackedTableError(RuntimeError):
    """A table is packed in a way that cannot be read here."""


def open_table(path: Path, encoding: str = "latin-1", errors: str = "strict") -> IO[str]:
    """The text of a table, packed or not. latin-1 keeps every byte as it is."""
    with path.open("rb") as handle:
        start = handle.read(6)
    if start.startswith(b"\x28\xb5\x2f\xfd"):
        raise PackedTableError(
            "This table is zstd-compressed, which csvtk round cannot be checked on for cells it turns into 0; "
            "unpack it first"
        )
    opener: Any = next((opener for magic, opener in _PACKED if start.startswith(magic)), open)
    return opener(path, "rt", encoding=encoding, errors=errors, newline="")


def table_lines(handle: IO[str], comment: str) -> Iterator[str]:
    """The lines csvtk reads: no empty line and no comment line between two records."""
    quoted = False
    for number, line in enumerate(handle):
        if number == 0:
            line = line.removeprefix("\xef\xbb\xbf").removeprefix("\ufeff")
        if not quoted and (not line.rstrip("\r\n") or comment and line.startswith(comment)):
            continue
        quoted ^= line.count('"') % 2 == 1
        yield line


def refuse_zeroed_cells(inputs: Mapping[str, Any], output: Path) -> None:
    """Raise when a cell of the table without a number in it came out changed."""
    delimiter = "," if inputs.get("delimiter") == "comma" else "\t"
    comment = str(inputs.get("comment_char") or "#")
    # A cell may be longer than the reader takes by default (a sequence).
    csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
    with open_table(Path(str(inputs.get("table", "")))) as table, open_table(output) as written:
        names: list[str] = []
        rows = zip(csv.reader(table_lines(table, comment), delimiter=delimiter),
                   csv.reader(written, delimiter=delimiter), strict=False)
        for row, (before, after) in enumerate(rows, start=1):
            names = names or before
            for column, (old, new) in enumerate(zip(before, after, strict=False)):
                if _zeroed(old, new):
                    name = names[column] if column < len(names) else str(column + 1)
                    raise RuntimeError(
                        f"csvtk 0.31.0 writes 0 for a cell that holds no number, and row {row}, column {name!r} holds "
                        f"{old!r}. Write NA there first (csvtk replace), take commas out of numbers, "
                        "or round other fields."
                    )
