"""The rows of a delimited text file, with the text they have in it.

The csv module gives the value of a cell and forgets how it was written.
Written anew, the attributes gene_id "A"; of a GTF file become
"gene_id ""A"";", which no GTF reader takes. So a step that hands on a row
hands on its text, and a step that puts a row together takes the text of each
cell. Only what goes into another table format is written anew.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import IO, NamedTuple

BYTE_ORDER_MARK = "\ufeff"


class Row(NamedTuple):
    """A row: the values of its cells, its text with the line end, and its place in the file from 1."""

    cells: list[str]
    text: str
    number: int


class Cell(str):
    """The value of a cell that has quotes in its file, and the text it has there between two *delimiter*."""

    __slots__ = ("delimiter", "text")
    delimiter: str
    text: str

    def __new__(cls, value: str, text: str, delimiter: str) -> Cell:
        cell = super().__new__(cls, value)
        cell.text = text
        cell.delimiter = delimiter
        return cell


def line_end(text: str) -> str:
    """The line end *text* has, or nothing."""
    return next((end for end in ("\r\n", "\n", "\r") if text.endswith(end)), "")


def take_mark(lines: IO[str]) -> str:
    """Read past the byte order mark a file may begin with, and return it: it is no part of the first cell."""
    mark = lines.read(1)
    if mark == BYTE_ORDER_MARK:
        return mark
    lines.seek(0)
    return ""


def table_mark(path: str | Path) -> str:
    """The byte order mark *path* begins with, or nothing."""
    with Path(path).open(newline="", encoding="utf-8") as lines:
        return take_mark(lines)


def read_rows(lines: Iterable[str], delimiter: str, *, open_quotes: bool = False) -> Iterator[Row]:
    """Each row of a table, from lines that were read with ``newline=""``.

    A cell that begins with a quote runs on to the next one, over any number
    of lines. Where that is no closing quote, the rows in between would be lost
    in the cell, so it is an error. *open_quotes* is for a caller that hands on
    every line anyway.
    """
    taken: list[str] = []
    usual_end = "\n"
    ended = False

    def each_line() -> Iterator[str]:
        nonlocal ended
        for line in lines:
            taken.append(line)
            yield line
        ended = True

    for number, cells in enumerate(csv.reader(each_line(), delimiter=delimiter), start=1):
        if not open_quotes and (ended or len(taken) > 1 and not _is_closed(taken, delimiter)):
            raise ValueError(
                f"Table row {number} has a cell that begins with a quote and is not closed by one, "
                "so the rows after it would become a part of that cell. Close the quote or take it out."
            )
        text = "".join(taken)
        taken.clear()
        if line_end(text):
            usual_end = line_end(text)
        else:  # The last line of the file, which need not stay the last one.
            text += usual_end
        yield Row(cells, text, number)


def _is_closed(lines: list[str], delimiter: str) -> bool:
    try:
        next(csv.reader(lines, delimiter=delimiter, strict=True))
    except csv.Error:
        return False
    return True


@lru_cache(maxsize=None)
def _cell_pattern(delimiter: str) -> re.Pattern[str]:
    """One cell the way the csv module reads it: in quotes, with what may follow them, or up to the delimiter."""
    other = f"[^{re.escape(delimiter)}]*+"
    return re.compile(f'"(?:[^"]++|"")*+"{other}|{other}')


def cell_texts(row: Row, delimiter: str) -> list[str]:
    """The cells of *row*, each with the text it has in the file."""
    if '"' not in row.text:
        return row.cells
    body = row.text.removesuffix(line_end(row.text))
    texts = body.split(delimiter)
    if len(texts) != len(row.cells):  # A cell in quotes holds the delimiter.
        texts = _split_quoted(body, delimiter)
    return [
        Cell(value, text, delimiter) if '"' in text else value for value, text in zip(row.cells, texts, strict=True)
    ]


def _split_quoted(body: str, delimiter: str) -> list[str]:
    pattern = _cell_pattern(delimiter)
    texts: list[str] = []
    place = 0
    while place <= len(body):
        found = pattern.match(body, place)
        assert found is not None  # The pattern matches nothing at all too.
        texts.append(found.group())
        place = found.end() + 1
    return texts


def _cell_text(value: str, delimiter: str) -> str:
    if isinstance(value, Cell) and value.delimiter == delimiter:
        return value.text
    if '"' in value or delimiter in value or "\n" in value or "\r" in value:
        return '"' + value.replace('"', '""') + '"'
    return value


def row_text(cells: Sequence[str], delimiter: str) -> str:
    """The line of a row that is put together from *cells*: the text of those that come from such a file, the others anew."""
    if not cells:
        return "\n"
    line = delimiter.join(cells)
    if Cell in map(type, cells) or '"' in line or "\n" in line or "\r" in line or line.count(delimiter) >= len(cells):
        line = delimiter.join([_cell_text(cell, delimiter) for cell in cells])
    return (line or '""') + "\n"  # A row with one empty cell would be a blank line, which is no row.


@dataclass(frozen=True)
class WholeTable:
    """A table whose rows are handed on whole."""

    delimiter: str
    # What stands above the first row: a byte order mark and lines of comment.
    top: str
    header: Row | None
    rows: list[Row]
    # The '###' lines of a GFF3 file, each of which closes the features above it.
    breaks: tuple[Row, ...] = ()

    @property
    def columns(self) -> list[str]:
        """The names in the header, or none where the table has no header."""
        return self.header.cells if self.header is not None else []

    def write(self, path: Path, rows: Iterable[Row], delimiter: str) -> None:
        """Write *rows* below the header: with the text they have, or anew where another *delimiter* divides the columns."""
        with path.open("w", newline="", encoding="utf-8") as handle:
            handle.write(self.top)
            if self.header is not None:
                handle.write(self._line(self.header, delimiter))
            handle.writelines(self._line(row, delimiter) for row in self._with_breaks(list(rows)))

    def _with_breaks(self, rows: list[Row]) -> list[Row]:
        """*rows* with the '###' lines that still close some of them: where they stood, or one below rows in a new order."""
        if not self.breaks or not rows:
            return rows
        if any(above.number > below.number for above, below in pairwise(rows)):
            return [*rows, self.breaks[-1]]
        places = {row.number for row in self.breaks}
        written: list[Row] = []
        # GFF3 has no header: what was taken for one is the first feature, which a break can close too.
        above = self.header.number if self.header is not None else None
        for row in sorted([*rows, *self.breaks], key=lambda row: row.number):
            if row.number in places and (above is None or above in places and above != row.number - 1):
                continue  # The rows it closed are not handed on.
            written.append(row)
            above = row.number
        return written

    def _line(self, row: Row, delimiter: str) -> str:
        return row.text if delimiter == self.delimiter else row_text(row.cells, delimiter)


def _looks_like_comment(row: Row) -> bool:
    """Whether *row* begins with '##', '#!' or '# ', or is one cell that begins with '#'."""
    return row.text.startswith(("##", "#!", "# ")) or len(row.cells) == 1 and row.text.startswith("#")


def comments_above(rows: Sequence[Row]) -> int:
    """How many of *rows*, the first ones of a table without its blank lines, are comments above it.

    Lines at the top that begin with '#' are comments as long as they have
    another number of cells than the first row that does not, and look like one
    (_looks_like_comment). '#chrom' can also be the name of a column: where the
    rows below such a header are longer, it stays the header, and the caller
    decides about the rows that do not fit it.
    """
    first = next((row for row in rows if not row.text.startswith("#")), rows[-1] if rows else None)
    comments = 0
    while first is not None and _looks_like_comment(rows[comments]) and len(rows[comments].cells) != len(first.cells):
        comments += 1
    return comments


def read_whole_table(path: Path, delimiter: str, *, has_header: bool = True) -> WholeTable:
    """The table in *path*, without its blank lines; see comments_above for what stands above it."""
    with path.open(newline="", encoding="utf-8") as lines:
        top = take_mark(lines)
        rows = [row for row in read_rows(lines, delimiter) if row.cells]
    comments = comments_above(rows)
    top += "".join(row.text for row in rows[:comments])
    rows = rows[comments:]
    several = bool(rows) and len(rows[0].cells) > 1
    breaks: list[Row] = []
    kept: list[Row] = []
    for row in rows:
        (breaks if several and [cell.strip() for cell in row.cells] == ["###"] else kept).append(row)
    header = kept.pop(0) if has_header and kept else None
    return WholeTable(delimiter, top, header, kept, tuple(breaks))
