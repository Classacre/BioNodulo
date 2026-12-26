"""Shared strict CSV/TSV/JSON helpers for product-native transform nodes."""

from __future__ import annotations

import json
import math
import os
import re
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, ClassVar

from bionodulo.nodes.base import BaseNode

from .table_rows import Row, WholeTable, cell_texts, read_rows, read_whole_table, row_text, take_mark


PYTHON_VERSION = "3.12.13"
CPYTHON_GIT_URL = "https://github.com/python/cpython.git"
CPYTHON_GIT_COMMIT = "3bb231a6a5dc02b95658877318bf61501a7209e9"
PRODUCT_BASE_COMMIT = "a32a426c03ce4c925bf7dcdbd2cf08fbdedd55e9"
PRODUCT_ORIGIN_COMMIT = "3e6970cfcdac1ac2c452aa94f5190ba61ba3ce6d"
TABLE_FORMATS = ("csv", "tsv", "json", "jsonl")
DELIMITER_MODES = ("auto", "csv", "tsv")
OUTPUT_TYPES = ("AUTO", "CSV", "TSV")


class PythonDataTransformNode(BaseNode):
    """Metadata shared by deterministic Python 3.12 data transforms."""

    NODE_ID = ""
    CATEGORY = "data_transform"
    REQUIRES_EXTERNAL_TOOLS = False
    REQUIRED_EXECUTABLES: ClassVar[list[str]] = []
    REQUIRED_CONDA_PACKAGES: ClassVar[list[str]] = []
    VERSION = "2.0.0"
    GIT_URL = CPYTHON_GIT_URL
    GIT_COMMIT = CPYTHON_GIT_COMMIT
    RUNTIME_VERSION = PYTHON_VERSION
    PRODUCT_SOURCE_COMMIT = PRODUCT_BASE_COMMIT
    ENVIRONMENT = {"python": PYTHON_VERSION, "stdlib_only": True}


class PythonPrimitiveNode(PythonDataTransformNode):
    """Python-backed scalar primitive rather than a file transform."""

    CATEGORY = "primitive"


def path_value(value: Any) -> str:
    try:
        path = os.fsdecode(os.fspath(value))
    except TypeError:
        return ""
    return path.strip()


def require_file(value: Any, key: str) -> Path:
    path = path_value(value)
    if not path:
        raise ValueError(f"Input '{key}' must be a non-empty path-like value")
    resolved = Path(path).expanduser()
    if not resolved.is_file():
        raise ValueError(f"Input file does not exist: {resolved}")
    return resolved


def node_output_dir(node: BaseNode, context: Any) -> Path:
    base = Path(getattr(context, "node_dir", ".") if context else ".")
    output_dir = base / node.NODE_ID
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def validate_choice(value: Any, key: str, choices: Iterable[str], *, casefold: bool = False) -> bool | str:
    allowed = tuple(choices)
    candidate = str(value)
    if casefold:
        lookup = {item.casefold() for item in allowed}
        valid = candidate.casefold() in lookup
    else:
        valid = candidate in allowed
    if not valid:
        return f"Input '{key}' must be one of: {', '.join(allowed)}"
    return True


def validate_int(
    value: Any,
    key: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> bool | str:
    if isinstance(value, bool) or not isinstance(value, int):
        return f"Input '{key}' must be an integer"
    if minimum is not None and value < minimum:
        return f"Input '{key}' must be at least {minimum}"
    if maximum is not None and value > maximum:
        return f"Input '{key}' must be at most {maximum}"
    return True


def delimiter_for(mode: Any, path: str | Path) -> str:
    requested = str(mode or "auto").strip().lower()
    if requested == "csv":
        return ","
    if requested == "tsv":
        return "\t"
    if requested != "auto":
        raise ValueError(f"Unsupported delimiter: {mode}")
    return "," if Path(str(path)).suffix.lower() == ".csv" else "\t"


def output_delimiter_and_extension(output_type: Any, *input_paths: str | Path) -> tuple[str, str]:
    requested = str(output_type or "AUTO").strip().upper()
    if requested == "CSV":
        return ",", ".csv"
    if requested == "TSV":
        return "\t", ".tsv"
    if requested != "AUTO":
        raise ValueError(f"Unsupported output_type: {output_type}")
    all_csv = bool(input_paths) and all(Path(str(path)).suffix.lower() == ".csv" for path in input_paths)
    return (",", ".csv") if all_csv else ("\t", ".tsv")


def check_header(fieldnames: Sequence[str], path: Path) -> None:
    if not fieldnames or any(not name for name in fieldnames):
        raise ValueError(f"Table header contains an empty column name: {path}")
    check_unique(fieldnames, fieldnames)


def check_unique(fieldnames: Sequence[str], columns: Iterable[str]) -> None:
    """Raise when the header has one of *columns* twice, since a name then does not tell which of them is meant."""
    counts = Counter(fieldnames)
    duplicates = sorted({name for name in columns if counts[name] > 1})
    if duplicates:
        raise ValueError(f"Table header contains duplicate column(s): {', '.join(duplicates)}")


def data_rows(rows: Iterable[Row], width: int, *, fill: bool = False) -> Iterator[Row]:
    """The rows below a header of *width* cells, up to a provenance footer.

    With *fill* a row may lack cells at its end, which are empty then, and may
    have empty ones too many.
    """
    for row in rows:
        cells = row.cells
        if not cells:
            continue
        if cells[0].lstrip().startswith("<!--"):
            break  # provenance footer: everything from the marker on is metadata
        if len(cells) != width and not (fill and not any(cells[width:])):
            raise ValueError(f"Table row {row.number} has {len(cells)} fields; expected {width}")
        yield row


def read_table(path: str | Path, delimiter: str, *, fill: bool = False) -> tuple[list[str], list[dict[str, str]]]:
    """The header and the rows of a table, each cell with the text it has in the file (see table_rows.Cell).

    With *fill* the header may have an empty or a repeated name, for a step
    that checks the columns it uses with check_unique, and see data_rows.
    """
    input_path = Path(path)
    with input_path.open(newline="", encoding="utf-8") as handle:
        take_mark(handle)
        rows = read_rows(handle, delimiter)
        header = next(rows, None)
        if header is None:
            raise ValueError(f"Table is empty: {input_path}")
        fieldnames = cell_texts(header, delimiter)
        if not fill:
            check_header(fieldnames, input_path)
        records = []
        for row in data_rows(rows, len(fieldnames), fill=fill):
            cells = cell_texts(row, delimiter)
            cells = [*cells, *[""] * (len(fieldnames) - len(cells))]
            records.append(dict(zip(fieldnames, cells, strict=False)))
    return fieldnames, records


def read_checked_table(path: Path, delimiter: str) -> WholeTable:
    """A table to hand on rows of, with the checks of read_table."""
    table = read_whole_table(path, delimiter)
    if table.header is None:
        raise ValueError(f"Table is empty: {path}")
    check_header(table.header.cells, path)
    return replace(table, rows=list(data_rows(table.rows, len(table.header.cells))))


def write_table(
    path: Path,
    fieldnames: list[str],
    rows: Iterable[Mapping[str, Any]],
    delimiter: str,
    *,
    mark: str = "",
) -> None:
    """Write a table of new rows. A cell that came from a table with the same *delimiter* keeps the text it had there.

    *mark* is the byte order mark of the table the rows come from (table_mark).
    """
    if not fieldnames:
        raise ValueError("Output table must contain at least one column")
    if len(fieldnames) != len(set(fieldnames)):
        raise ValueError("Output table column names must be unique")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        handle.write(mark + row_text(fieldnames, delimiter))
        for row in rows:
            handle.write(row_text([format_scalar(row.get(name, "")) for name in fieldnames], delimiter))


def append_table_footer(path: Path, notes: Iterable[str]) -> None:
    """Append provenance-footer notes after a table's data rows.

    Every note line starts with the ``<!--`` marker, which both families'
    ``read_table`` treat as "metadata from here on" — so downstream nodes
    re-reading the table still see only the data rows.
    """
    notes_list = [note for note in notes if note]
    if not notes_list:
        return
    with path.open("a", newline="\n", encoding="utf-8") as handle:
        for note in notes_list:
            handle.write(f"<!-- {note} -->\n")


def split_fields(value: Any) -> list[str]:
    return [item.strip() for item in str(value or "").split(",") if item.strip()]


def parse_rename_map(value: Any) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for item in split_fields(value):
        if ":" not in item:
            raise ValueError(f"Rename entry must be old:new, got {item!r}")
        old, new = (part.strip() for part in item.split(":", 1))
        if not old or not new:
            raise ValueError(f"Rename entry must be old:new, got {item!r}")
        if old in mapping:
            raise ValueError(f"Rename source appears more than once: {old}")
        mapping[old] = new
    return mapping


class NumberAsWritten(float):
    """A number from JSON that goes into a table as it is written there: 1.10 is not made 1.1."""

    text: str

    def __new__(cls, text: str) -> NumberAsWritten:
        number = super().__new__(cls, text)
        number.text = text
        return number


def format_scalar(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, NumberAsWritten):
        return value.text
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def as_number(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("Boolean values are not numeric table values")
    number = float(str(value).strip())
    if not math.isfinite(number):
        raise ValueError(f"Numeric value must be finite: {value!r}")
    return number


def normalize_table_format(value: Any, path: str | Path | None = None) -> str:
    requested = str(value or "auto").strip().lower()
    if requested == "auto":
        suffix = Path(str(path)).suffix.lower() if path else ""
        if suffix == ".jsonl" or suffix == ".ndjson":
            return "jsonl"
        if suffix == ".json":
            return "json"
        if suffix == ".csv":
            return "csv"
        if suffix in {".tsv", ".tab"}:
            return "tsv"
        raise ValueError("input_format=auto requires a .csv, .tsv, .tab, .json, .jsonl, or .ndjson filename")
    if requested not in TABLE_FORMATS:
        raise ValueError(f"Unsupported table format: {value}")
    return requested


def fieldnames_from_records(records: list[dict[str, Any]]) -> list[str]:
    fieldnames: list[str] = []
    seen: set[str] = set()
    for record in records:
        for key in record:
            name = str(key)
            if not name:
                raise ValueError("JSON record field names must be non-empty")
            if name not in seen:
                seen.add(name)
                fieldnames.append(name)
    return fieldnames


def _load_json(text: str) -> Any:
    return json.loads(text, parse_float=NumberAsWritten, parse_constant=NumberAsWritten)


def read_records(path: str | Path, input_format: str) -> tuple[list[str], list[dict[str, Any]]]:
    if input_format in {"csv", "tsv"}:
        fieldnames, rows = read_table(path, "," if input_format == "csv" else "\t")
        return fieldnames, rows

    if input_format == "jsonl":
        records = []
        for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
            text = line.strip()
            if not text:
                continue
            try:
                item = _load_json(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"JSONL line {line_number} is not valid JSON: {exc}") from exc
            if not isinstance(item, dict):
                raise ValueError(f"JSONL line {line_number} must be a JSON object")
            records.append(dict(item))
        return fieldnames_from_records(records), records

    payload = _load_json(Path(path).read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("rows"), list):
        payload = payload["rows"]
    elif isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list) or not all(isinstance(item, dict) for item in payload):
        raise ValueError("JSON input must be an object, a list of objects, or an object with a rows list")
    records = [dict(item) for item in payload]
    return fieldnames_from_records(records), records


def write_records(
    path: Path,
    output_format: str,
    fieldnames: list[str],
    records: list[dict[str, Any]],
    *,
    mark: str = "",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if output_format == "json":
        path.write_text(json.dumps(records, indent=2, ensure_ascii=True) + "\n", encoding="utf-8", newline="\n")
        return
    if output_format == "jsonl":
        path.write_text(
            "".join(json.dumps(record, ensure_ascii=True) + "\n" for record in records),
            encoding="utf-8",
            newline="\n",
        )
        return
    if not fieldnames:
        raise ValueError("Cannot write headerless CSV/TSV from records with no fields")
    write_table(path, fieldnames, records, "," if output_format == "csv" else "\t", mark=mark)


def safe_output_stem(value: Any, *, fallback: str) -> str:
    raw = Path(str(value or "")).stem
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw).strip("._")
    return stem or fallback


def fasta_header(value: Any) -> str:
    header = re.sub(r"\s+", "_", str(value or "").strip())
    header = re.sub(r"[^A-Za-z0-9_.|:-]", "_", header)
    if not header:
        raise ValueError("FASTA record IDs must be non-empty")
    return header


def fasta_sequence(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).upper()


def wrap_sequence(sequence: str, line_width: int) -> list[str]:
    if line_width == 0:
        return [sequence]
    return [sequence[index : index + line_width] for index in range(0, len(sequence), line_width)]
