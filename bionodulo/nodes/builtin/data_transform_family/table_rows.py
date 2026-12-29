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
import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import chain, pairwise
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


class ProgramTable(NamedTuple):
    """The file a program is given for a table, the character between its columns, and what to say about a copy."""

    path: Path
    delimiter: str
    note: str = ""


def table_for_program(
    path: Path, delimiter: str, copy: Path, *, program: str, takes: str = "\t", header_rows: int = 1
) -> ProgramTable:
    """*path* for a *program* that takes every line for a row and every delimiter for the end of a cell.

    Such a program knows neither quotes nor comments. A table that it reads
    right gets there as it is, if its *delimiter* is one the program *takes*.
    Otherwise *copy* is written: the same values with a tab between the
    columns, and without what the program would take for a part of a cell. What
    no copy can put right is an error with the line and the reason.
    *header_rows* is the number of lines the program takes for the header.
    """
    if delimiter in takes and _reads_as_it_stands(path, delimiter):
        return ProgramTable(path, delimiter)
    # A cell may be longer than the reader takes by default (a sequence).
    csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
    table = _TableForProgram(path, delimiter, program, header_rows)
    needed = False
    copy.parent.mkdir(parents=True, exist_ok=True)
    try:
        with copy.open("w", newline="", encoding="utf-8", errors="surrogateescape") as handle:
            handle.writelines(table.lines())
        if delimiter in takes and not table.left_out and not table.divided:
            return ProgramTable(path, delimiter)
        if table.tab:
            raise ValueError(table.tab)
        needed = True
    except ValueError as exc:
        raise ValueError(f"{path.name}: {exc}") from exc
    finally:
        if not needed:
            copy.unlink(missing_ok=True)
    left_out = [*table.left_out, *(["commas between the columns"] if delimiter == "," else [])]
    return ProgramTable(
        copy,
        "\t",
        f"{program} takes every line for a row and knows no quotes, so it was given a copy of {path.name} without "
        f"{' and '.join([', '.join(left_out[:-1]), left_out[-1]] if left_out[1:] else left_out)}. "
        "The values of the cells are the same",
    )


def _reads_as_it_stands(path: Path, delimiter: str) -> bool:
    """Whether the bytes alone show that a program reads *path* right.

    It is no table for one if a cell begins with a quote, a line has another
    number of cells than the first, or a cell holds the tab that divides the
    columns of the result.
    """
    divider = delimiter.encode()
    width = None
    with path.open("rb") as lines:
        for line in lines:
            if width is None:
                if line.startswith(BYTE_ORDER_MARK.encode()):
                    return False
                width = line.count(divider)
            if (
                line.count(divider) != width
                or divider + b'"' in line
                or line.startswith((b'"', b"\n"))
                or b"\r" in line
                or divider != b"\t" and b"\t" in line
            ):
                return False
    return True


class _TableForProgram:
    """A table on its way to a program, and what was found in it."""

    def __init__(self, path: Path, delimiter: str, program: str, header_rows: int) -> None:
        self.path = path
        self.delimiter = delimiter
        self.program = program
        self.header_rows = header_rows
        # What a copy is without, in the order it was met.
        self.left_out: dict[str, None] = {}
        # Whether the program would divide a cell of the file as it is.
        self.divided = False
        # What to say about the first cell that holds a tab.
        self.tab = ""
        # A quote with something on both sides, which does not stand around a whole cell.
        self._quote_inside = re.compile(f'[^{delimiter}\r\n]"[^{delimiter}\r\n]')

    def lines(self) -> Iterator[str]:
        """The lines of a copy."""
        # Bytes that are no UTF-8 stay as they are: the program does not read them as letters.
        with self.path.open(newline="", encoding="utf-8", errors="surrogateescape") as lines:
            if take_mark(lines):
                self.left_out["a byte order mark"] = None
            rows = read_rows(lines, self.delimiter)
            above: list[Row] = []
            for row in rows:
                above.append(row)
                if row.cells and not row.text.startswith("#"):
                    break
            filled = [row for row in above if row.cells]
            if comments_above(filled):
                raise ValueError(
                    f"line {filled[0].number} is a comment above the table, `{_shown(filled[0].text)}`, and "
                    f"{self.program} takes every line for a row. Take such lines out first; csvtk Convert to tab leaves "
                    "out all that begin with #"
                )
            for row in chain(above, rows) if filled else ():
                if self._is_row(row, filled[0]):
                    yield f"{self._line(row)}\n"

    def _is_row(self, row: Row, first: Row) -> bool:
        """Whether *row* is one with as many cells as the *first*, and not a blank line that can go."""
        if len(row.cells) == len(first.cells):
            return True
        among_the_header = 1 < self.header_rows >= row.number
        if row.cells or len(first.cells) == 1 or among_the_header:
            raise ValueError(
                f"line {row.number} has {len(row.cells)} cell{'' if len(row.cells) == 1 else 's'} and line "
                f"{first.number} has {len(first.cells)}, so {self.program} could put cells into other columns. Give "
                "every row the same number of cells first"
            )
        self.left_out["blank lines"] = None
        return False

    def _line(self, row: Row) -> str:
        if not row.text.endswith("\n") or row.text.endswith("\r\n"):
            self.left_out["Windows line ends"] = None
        line = "\t".join(row.cells)
        if '"' not in row.text and (self.delimiter == "\t" or "\t" not in row.text):
            return line
        # Most tables with quotes have them around whole cells, with nothing in these that is difficult.
        simple = '"' not in line and "\n" not in line and "\r" not in line and line.count("\t") == len(row.cells) - 1
        if simple and line and not self._quote_inside.search(row.text):
            self.left_out["quotes"] = None
            self.divided = self.divided or self.delimiter in "".join(row.cells)
            return line
        texts = cell_texts(row, self.delimiter)
        return "\t".join([self._cell(row, number, cell) for number, cell in enumerate(texts, start=1)])

    def _cell(self, row: Row, column: int, cell: str) -> str:
        text = str(getattr(cell, "text", cell))
        if "\n" in cell or "\r" in cell:
            raise ValueError(self._held(row, column, cell, f"a line break, and {self.program} takes every line for a row"))
        if "\t" in cell and not self.tab:
            self.tab = self._held(row, column, cell, f"a tab, which is the end of a cell for {self.program}")
        in_quotes = text == '"' + cell.replace('"', '""') + '"'
        if self.delimiter in cell or "\t" in cell and not in_quotes:
            self.divided = True
        # A cell needs its quotes when it begins with one or holds a tab, and when it is all there is on its line.
        if in_quotes and not cell.startswith('"') and "\t" not in cell and (cell or len(row.cells) > 1):
            self.left_out["quotes"] = None
            return str(cell)
        return text

    def _held(self, row: Row, column: int, cell: str, what: str) -> str:
        return (
            f"line {row.number}, column {column}: the cell `{_shown(cell)}` holds {what}. Put another character there "
            "first (csvtk replace)"
        )


def _shown(text: str) -> str:
    """The beginning of *text*, for a sentence."""
    text = text.rstrip("\r\n").encode("utf-8", "replace").decode()
    for sign, name in (("\t", "\\t"), ("\n", "\\n"), ("\r", "\\r")):
        text = text.replace(sign, name)
    return text if len(text) <= 60 else f"{text[:60]}..."
