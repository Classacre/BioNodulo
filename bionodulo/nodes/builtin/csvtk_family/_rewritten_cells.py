"""Which cells of a table csvtk 0.31.0 writes otherwise than they stand there, in a sentence for the log of the step.

csvtk reads the value of each cell and writes it anew the way of Go's
encoding/csv: in quotes where it holds the delimiter, a quote or a line break
or begins with a blank, and without them otherwise. So "NA" comes out as NA.
The value is the same, but not for a program that takes quotes for text.
tests/nodes/csvtk_family/fixtures/csvtk_cells.json holds what the program wrote.
"""

from __future__ import annotations

import csv
import re
import sys
from collections.abc import Callable, Container
from functools import lru_cache
from pathlib import Path

from bionodulo.nodes.builtin.data_transform_family.table_rows import cell_texts, read_rows

from ._round_cells import open_table, table_lines

# What Go takes for a blank (unicode.IsSpace).
_BLANK = "\t\n\v\f\r \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000"
_BEGINS_WITH_BLANK = re.compile(f"[{_BLANK}]")
_WHOLE_QUOTED = r'"(?:[^"]++|"")*+"'
# What csv2json does not write as text, in any letter case.
_JSON_WORDS = r"na|n/a|none|null|\.|true|false"
_IS_JSON_WORD = re.compile(_JSON_WORDS, re.IGNORECASE)
_CONTROL_CHARACTER = re.compile(rb"[\x00-\x09\x0b-\x1f]")
_LONGEST_SHOWN = 60


def as_csvtk_writes(value: str, delimiter: str) -> str:
    """The text of a cell with this *value* in a table csvtk wrote."""
    if value == r"\." or any(sign in value for sign in (delimiter, '"', "\r", "\n")) or _BEGINS_WITH_BLANK.match(value):
        return '"' + value.replace('"', '""') + '"'
    return value


@lru_cache(maxsize=None)
def _cell(content: str, delimiter: str) -> re.Pattern[str]:
    """A cell that fits *content*, anywhere in a text. A piece of a cell in quotes can fit too: see _row_with."""
    return re.compile(rf"(?:^\ufeff?|{delimiter})({content})(?=[{delimiter}\r\n]|\Z)", re.MULTILINE)


@lru_cache(maxsize=None)
def _row_with(content: str, delimiter: str) -> re.Pattern[str]:
    """The text of a row up to its first cell that fits *content*."""
    return re.compile(
        rf'(?:(?:{_WHOLE_QUOTED}|(?!")[^{delimiter}\r\n]*+){delimiter})*?(?:{content})(?=[{delimiter}\r\n]|\Z)'
    )


def _first_cell(
    path: Path,
    delimiter: str,
    comment: str,
    content: str,
    sought: Callable[[str, str], bool],
    columns: Container[str] | None = None,
    first_row: int = 1,
    over_lines: bool = False,
) -> tuple[str, str, str] | None:
    """Text, value and place of the first cell for which *sought* holds, or None.

    Only a row with a cell that fits *content* is looked at cell by cell, and
    a table without one is not read row by row.
    *columns* are the names of the only columns to look at, and *first_row* is
    2 where the header does not count. A cell that fits stands on one line,
    unless it is sought *over_lines*.
    """
    anywhere = re.compile('"') if over_lines else _cell(content, delimiter)
    in_row = _row_with(content, delimiter)
    with open_table(path, "utf-8", "surrogateescape") as handle:
        while lines := handle.readlines(1 << 20):
            if anywhere.search("".join(lines)):
                break
        else:
            return None
    # A cell may be longer than the reader takes by default (a sequence).
    csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
    names: list[str] = []
    with open_table(path, "utf-8", "surrogateescape") as handle:
        for row in read_rows(table_lines(handle, comment), delimiter):
            names = names or row.cells
            if row.number < first_row or not in_row.match(row.text):
                continue
            for number, (value, cell) in enumerate(zip(row.cells, cell_texts(row, delimiter), strict=True)):
                name = names[number] if number < len(names) else ""
                text = str(getattr(cell, "text", cell))
                if (columns is None or name in columns) and sought(text, value):
                    return _shown(text), value, f"row {row.number}, column {_shown(name or str(number + 1))!r}"
    return None


def _shown(text: str) -> str:
    text = text.encode("utf-8", "replace").decode()  # A byte that is no UTF-8 has no place in a log.
    return text if len(text) <= _LONGEST_SHOWN else f"{text[:_LONGEST_SHOWN]}..."


def quotes_written_anew(path: Path, delimiter: str, comment: str, columns: Container[str] | None = None) -> str | None:
    """What to say about a table with a cell whose quotes csvtk leaves out, or to which it adds some."""
    blank = "".join(sign for sign in _BLANK if sign not in f"{delimiter}\r\n")
    content = rf'"[^"{delimiter}\r\n]*"|\\\.|[{blank}][^{delimiter}\r\n]*'
    found = _first_cell(
        path, delimiter, comment, content, lambda text, value: text != as_csvtk_writes(value, delimiter), columns
    )
    if found is None:
        return None
    text, value, place = found
    return (
        "csvtk puts quotes only around a cell that needs them or begins with a blank. This table has cells written "
        f"otherwise: `{text}` in {place} becomes `{_shown(as_csvtk_writes(value, delimiter))}` where it is handed on, "
        "and others like it change in the same way. Their values stay the same"
    )


def quotes_doubled_again(path: Path, delimiter: str, comment: str) -> str | None:
    """What to say about a table with a cell that csvtk fix-quotes mends although nothing is wrong with it."""
    quoted = _cell(_WHOLE_QUOTED, delimiter)
    with open_table(path, "utf-8", "surrogateescape") as handle:
        for number, line in enumerate(handle, start=1):
            if '""' not in line or line.startswith(comment):
                continue
            for found in quoted.finditer(line):
                text = found.group(1)
                if '""' in text[1:-1]:
                    return (
                        f"csvtk fix-quotes takes every quote for text. The quotes in `{_shown(text)}` in line {number} "
                        "were doubled already and are now doubled once more, so the cell has another value, and so have "
                        "others like it. Leave this step out for a table that is written the usual way"
                    )
    return None


def refuse_a_cell_that_needs_its_quotes(path: Path, delimiter: str, comment: str) -> None:
    """Raise for a cell that nobody can read back from what csvtk del-quotes made of it.

    It writes a cell without quotes around it, unless the delimiter is in it.
    The quotes inside the cell are written once in both cases.
    """

    def is_lost(_text: str, value: str) -> bool:
        return '"' in value if delimiter in value else "\n" in value

    may_be_lost = rf'"(?:[^"{delimiter}\n]++|"")*+[{delimiter}\n](?:[^"]++|"")*+"'
    found = _first_cell(path, delimiter, comment, may_be_lost, is_lost, over_lines=True)
    if found is None:
        return
    text, value, place = found
    if delimiter in value:
        sign = "tab" if delimiter == "\t" else "comma"
        why = f"holds quotes and a {sign}, and csvtk del-quotes writes it so that it cannot be read as one cell"
    else:
        why = "holds a line break, and without the quotes that csvtk del-quotes takes away its row is two rows"
    raise RuntimeError(f"The cell `{text}` in {place} {why}. Replace that character first (csvtk replace)")


def refuse_json_nobody_can_read(path: Path) -> None:
    """Raise where csvtk csv2json put a control character into a text as it is. Between the texts it writes none but line ends."""
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            if _CONTROL_CHARACTER.search(block):
                raise RuntimeError(
                    "A cell of the table holds a tab or another control character. csvtk 0.31.0 writes it into the JSON "
                    "as it is, which JSON does not allow, so nobody can read the file. Take it out first (csvtk replace), "
                    "or use CSV to JSON"
                )


def words_that_json_has_another_way(path: Path, delimiter: str, comment: str) -> str | None:
    """What to say about a table with a cell that csvtk csv2json does not write as text."""
    content = f'(?i:"?(?:{_JSON_WORDS})"?)'
    found = _first_cell(
        path, delimiter, comment, content, lambda _text, value: bool(_IS_JSON_WORD.fullmatch(value)), first_row=2
    )
    if found is None:
        return None
    text, value, place = found
    became = value.lower() if value.lower() in ("true", "false") else "null"
    return (
        f"In the JSON `{text}` in {place} is {became} and no text: csvtk writes null for an empty cell, NA, N/A, none, "
        "null and '.', and true and false as switches. CSV to JSON and Format Converter keep the text of every cell"
    )
