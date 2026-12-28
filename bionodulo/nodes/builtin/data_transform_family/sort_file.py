"""Stable Python sorting for rectangular delimited files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import (
    COMMENT_LINES,
    OUTPUT_TYPES,
    PythonDataTransformNode,
    as_number,
    node_output_dir,
    output_delimiter_and_extension,
    path_value,
    split_fields,
    validate_choice,
)
from .table_rows import Row, WholeTable, read_whole_table


SORT_TYPES = ("auto", "string", "numeric")
SEPARATORS = ("auto", "comma", "tab", "space")


class SortFileNode(PythonDataTransformNode):
    """Stably sort a rectangular delimited file by names or zero-based indices."""

    NODE_ID = "sort_file"
    DISPLAY_NAME = "Sort File"
    DESCRIPTION = "Stably sort a rectangular delimited file by named columns or zero-based indices."
    SEARCH_ALIASES = ["sort", "order", "reorder", "ascending", "descending", "numeric sort"]
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("sorted_file",)
    DOCUMENTATION_URL = "https://docs.python.org/3.12/library/functions.html#sorted"
    CACHE_VERSION = "2.0.0-every-digit"
    UPSTREAM_SOURCE = "built-in sorted stability; Lib/csv.py"
    PRODUCT_ORIGIN_COMMIT = "3e6970cfcdac1ac2c452aa94f5190ba61ba3ce6d"
    EXIT_SEMANTICS = (
        "Missing files, malformed or ragged rows, absent columns, invalid indices, separators, sort types, "
        "and non-numeric cells in numeric mode are fatal; equal keys preserve input order."
    )

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "file": (
                    "FILE",
                    {
                        "description": f"Delimited text file. {COMMENT_LINES}. The ### lines between the rows of a "
                        "GFF3 file become one below the rows when these change their order"
                    },
                ),
                "sort_column": (
                    "STRING",
                    {"default": "", "may_be_empty": True, "description": "Column name or zero-based index; comma-separated"},
                ),
            },
            "optional": {
                "sort_type": (list(SORT_TYPES), {"default": "auto"}),
                "ascending": ("BOOLEAN", {"default": True}),
                "has_header": (
                    "BOOLEAN",
                    {"default": True, "description": "Switch it off for a file without column names, such as GTF, GFF or BED"},
                ),
                "separator": (list(SEPARATORS), {"default": "auto"}),
                "output_type": (list(OUTPUT_TYPES), {"default": "AUTO"}),
            },
            "hidden": {},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        if not path_value(inputs.get("file")):
            return "Input 'file' must be a non-empty path-like value"
        validation = validate_choice(inputs.get("sort_type", "auto"), "sort_type", SORT_TYPES)
        if validation is not True:
            return validation
        validation = validate_choice(inputs.get("separator", "auto"), "separator", SEPARATORS)
        if validation is not True:
            return validation
        return validate_choice(inputs.get("output_type", "AUTO"), "output_type", OUTPUT_TYPES)

    async def run(self, **kwargs: Any) -> tuple[str]:
        context = kwargs.pop("context", None)
        validation = self.VALIDATE_INPUTS(kwargs)
        if validation is not True:
            raise ValueError(str(validation))
        input_path = Path(path_value(kwargs["file"])).expanduser()
        separator = self.separator(str(kwargs.get("separator", "auto")), input_path)
        table = self.read_rows(input_path, separator, has_header=bool(kwargs.get("has_header", True)))
        header = table.header.cells if table.header is not None else None
        width = len(header if header is not None else table.rows[0].cells)
        indexes = self.sort_indexes(str(kwargs.get("sort_column", "")), header, width)
        sort_type = str(kwargs.get("sort_type", "auto"))
        sorted_rows = sorted(
            table.rows,
            key=lambda row: self.sort_key(row.cells, indexes, sort_type),
            reverse=not bool(kwargs.get("ascending", True)),
        )
        output_separator, extension = output_delimiter_and_extension(kwargs.get("output_type", "AUTO"), input_path)
        output_path = node_output_dir(self, context) / f"{input_path.stem}.sorted{extension}"
        table.write(output_path, sorted_rows, output_separator)
        return (str(output_path),)

    @staticmethod
    def separator(mode: str, path: Path) -> str:
        normalized = mode.lower()
        if normalized == "comma":
            return ","
        if normalized == "tab":
            return "\t"
        if normalized == "space":
            return " "
        return "," if path.suffix.lower() == ".csv" else "\t"

    @staticmethod
    def read_rows(path: Path, separator: str, *, has_header: bool) -> WholeTable:
        table = read_whole_table(path, separator, has_header=has_header)
        rows: list[Row] = ([table.header] if table.header is not None else []) + table.rows
        if not rows:
            raise ValueError(f"Delimited file is empty: {path}")
        width = len(rows[0].cells)
        for row in rows:
            if len(row.cells) != width:
                raise ValueError(f"Delimited row {row.number} has {len(row.cells)} fields; expected {width}")
        return table

    @staticmethod
    def sort_indexes(expression: str, header: list[str] | None, width: int) -> list[int]:
        if not expression.strip():
            return list(range(width))
        indexes: list[int] = []
        for item in split_fields(expression):
            if header is not None and not item.isdecimal():
                if item not in header:
                    raise ValueError(f"Sort column {item!r} not found")
                index = header.index(item)
            else:
                try:
                    index = int(item)
                except ValueError as exc:
                    raise ValueError(f"Sort column index must be an integer: {item}") from exc
            if not 0 <= index < width:
                raise ValueError(f"Sort column index out of range: {index}")
            indexes.append(index)
        if len(indexes) != len(set(indexes)):
            raise ValueError("Sort columns must be unique")
        return indexes

    @classmethod
    def sort_key(cls, row: list[str], indexes: list[int], sort_type: str) -> tuple[Any, ...]:
        return tuple(cls.sort_value(row[index], sort_type) for index in indexes)

    @staticmethod
    def sort_value(value: str, sort_type: str) -> Any:
        if sort_type == "string":
            return value
        if sort_type == "numeric":
            return as_number(value)
        try:
            return 0, as_number(value)
        except ValueError:
            return 1, value
