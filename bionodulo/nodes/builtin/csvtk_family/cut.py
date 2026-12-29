"""csvtk cut node: select and reorder columns by name."""

from __future__ import annotations

import csv
import re
from typing import Any

from .adapter import (
    COMMENT_CHAR_INPUT,
    CSVTK_OPERATION_FEATURE_SELECTION,
    QUOTES_DESCRIPTION,
    TABLE_DESCRIPTION,
    CsvtkStdoutNode,
)


class CsvtkCutNode(CsvtkStdoutNode):
    """Select and arrange columns with csvtk ``cut``."""

    NODE_ID = "csvtk_cut"
    DISPLAY_NAME = "csvtk Cut"
    DESCRIPTION = "Select and reorder columns of a CSV/TSV table by name, in the requested order"
    SEARCH_ALIASES = ["csvtk", "cut", "select columns", "reorder columns", "subset columns"]
    RETURN_TYPES = ("TSV",)
    RETURN_NAMES = ("selected",)
    OUTPUT_FILENAMES = ("selected.tsv",)
    HANDS_ON_NAMED_COLUMNS = True
    CACHE_VERSION = "0.31.0-tsv"
    DOCUMENTATION_URL = "https://bioinf.shenwei.me/csvtk/usage/#cut"
    KNOWLEDGE = {
        **CsvtkStdoutNode.KNOWLEDGE,
        "operations": [CSVTK_OPERATION_FEATURE_SELECTION],
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "table": (
                    ("CSV", "TSV", "FILE"),
                    {"description": f"{TABLE_DESCRIPTION}. {QUOTES_DESCRIPTION}"},
                ),
                "columns": (
                    "STRING",
                    {
                        "default": "",
                        "description": "Comma-separated column names, in the desired output order. With one column an "
                        "empty cell becomes an empty line, which other programs skip",
                    },
                ),
            },
            "optional": {
                "allow_missing_col": (
                    "BOOLEAN",
                    {"default": False, "description": "Do not error on missing columns"},
                ),
                "ignore_case": (
                    "BOOLEAN",
                    {"default": False, "description": (
                        "Lower-case the names given in columns before looking for them. csvtk 0.31.0 does not "
                        "lower-case the header, so a column is found only when its header is all lower case"
                    )},
                ),
                "delimiter": (
                    "STRING",
                    {"default": "tab", "options": ["tab", "comma"]},
                ),
                "comment_char": COMMENT_CHAR_INPUT,
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        base_validation = super().VALIDATE_INPUTS(inputs)
        if base_validation is not True:
            return base_validation
        if not cls.split_fields(inputs.get("columns")):
            return "Input 'columns' must name at least one column"
        if inputs.get("ignore_case", False):
            missed = cls.missed_by_ignore_case(inputs)
            if missed is not None:
                return (
                    f"Input 'ignore_case' cannot find the column '{missed}' in csvtk 0.31.0, which lower-cases "
                    "only the names you type; turn ignore_case off and write the names as the header has them"
                )
        return True

    @classmethod
    def missed_by_ignore_case(cls, inputs: dict[str, Any]) -> str | None:
        """A column that -i loses because csvtk 0.31.0 looks up a lower-case name in the header as written."""
        line = cls.header_line(inputs)
        names = cls.split_fields(inputs.get("columns"))
        # Column numbers are not names.
        if line is None or re.fullmatch(r"[-+\d]+|[-\d]+?-[-\d]*", names[0]):
            return None
        header = next(csv.reader([line], delimiter=cls.delimiter(inputs)), [])
        if names[0].startswith("-"):
            # Columns left out by name: every other column with a capital in its header is lost too.
            left_out = {name[1:].lower() for name in names}
            return next((name for name in header if name != name.lower() and name.lower() not in left_out), None)
        lowered = {name.lower() for name in header}
        return next((name for name in names if name.lower() not in header and name.lower() in lowered), None)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ["csvtk", "cut", *cls.delimiter_flags(inputs)]
        # The output is a TSV port, so comma input is written with tabs too.
        if inputs.get("delimiter") == "comma":
            command.append("-T")
        if inputs.get("allow_missing_col", False):
            command.append("-m")
        if inputs.get("ignore_case", False):
            command.append("-i")
        command.extend(cls.comment_flags(inputs))
        command.extend(["-f", ",".join(cls.split_fields(inputs.get("columns"))), str(inputs.get("table", ""))])
        return command
