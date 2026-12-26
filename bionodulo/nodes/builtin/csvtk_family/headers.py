"""csvtk headers node: print the column names of a delimited table."""

from __future__ import annotations

from typing import Any

from .adapter import COMMENT_CHAR_INPUT, TABLE_DESCRIPTION, CsvtkStdoutNode


class CsvtkHeadersNode(CsvtkStdoutNode):
    """Print one column name per line from csvtk ``headers``."""

    NODE_ID = "csvtk_headers"
    DISPLAY_NAME = "csvtk Headers"
    DESCRIPTION = "Print the column names of a CSV/TSV table, one name per line"
    SEARCH_ALIASES = ["csvtk", "headers", "header", "column names", "fields"]
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("headers",)
    OUTPUT_FILENAMES = ("headers.txt",)
    HANDS_ON_CELLS = False
    CACHE_VERSION = "0.31.0-delimiter"
    DOCUMENTATION_URL = "https://bioinf.shenwei.me/csvtk/usage/#headers"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "table": (
                    ("CSV", "TSV", "FILE"),
                    {"description": TABLE_DESCRIPTION},
                ),
            },
            "optional": {
                "verbose": ("BOOLEAN", {"default": False, "description": "Print verbose information"}),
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
        if cls.commas_read_as_tabs(inputs):
            return "Input 'delimiter' is tab, but the table is separated by commas; set delimiter to comma"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ["csvtk", "headers", *cls.delimiter_flags(inputs)]
        if inputs.get("verbose", False):
            command.append("-v")
        command.extend(cls.comment_flags(inputs))
        command.append(str(inputs.get("table", "")))
        return command
