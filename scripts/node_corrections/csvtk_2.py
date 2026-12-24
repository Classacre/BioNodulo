"""Corrections for the csvtk nodes mutate3 to xlsx2csv. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

CORRECTIONS: dict[str, dict[str, Any]] = {
    "csvtk_mutate3": {
        "inputs": {
            "expression": {
                "note": "In csvtk 0.31.0 a cell that holds only '.' counts as 0, and so does a number smaller than about "
                        "5e-17: take out rows with '.' first",
            },
        },
        "rules": (("only_one", "after", "before", "at"),),
    },
    "csvtk_plot": {
        "delimited": False,
    },
    "csvtk_rename": {
        "inputs": {"names": {"required": True}},
    },
    "csvtk_rename2": {
        "inputs": {"pattern": {"blanks": True}, "kv_file": {"path": "file"}},
    },
    "csvtk_replace": {
        "inputs": {"pattern": {"blanks": True}, "kv_file": {"path": "file"}},
    },
    "csvtk_sep": {
        "inputs": {"sep": {"required": True, "blanks": True}, "names": {"required": True}},
    },
    "csvtk_space2tab": {
        "delimited": False,
        "inputs": {
            "table": {"note": "Lines that start with '#' are skipped, a header too; see comment_char"},
            "delimiter": {"no_effect": "every line is split at spaces and tabs, and the output has tabs"},
            "comment_char": {
                "description": "character that marks a line to skip. Give one no line starts with, such as $, to keep "
                               "the lines that start with '#'",
            },
        },
    },
    "csvtk_splitxlsx": {
        "delimited": False,
        "inputs": {
            "table": {"description": "Input XLSX workbook"},
            "delimiter": {"no_effect": "input and output are workbooks"},
            "list_sheets": {"description": "only list the sheets, as the output 'sheets'; no workbook is written"},
        },
        # The workbook library refuses any other file ending.
        "output": {"file": "csvtk_splitxlsx.xlsx"},
        "more_outputs": ({"name": "sheets", "file": "csvtk_splitxlsx.sheets.tsv", "from": "stdout"},),
        "members": """
            @classmethod
            def REQUIRED_OUTPUT_PATHS(cls, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
                return outputs[1:] if inputs.get("list_sheets") else outputs
        """,
    },
    "csvtk_spread": {
        "inputs": {"key": {"required": True}, "value": {"required": True}},
    },
    "csvtk_watch": {
        "inputs": {
            "field": {"required": True},
            "image": {"description": "save the histogram to this PDF or image file, returned as the output 'image'"},
            "pass": {
                "description": "return the rows. Rows without a number in the watched field are left out",
                "no_effect": "the rows are always returned",
            },
        },
        "fixed": ("--pass",),
        "more_outputs": ({"name": "histogram", "file": "csvtk_watch.histogram.txt", "from": "stderr"},),
        "cache": "0.31.0-rows",
    },
    "csvtk_xlsx2csv": {
        "delimited": False,
        "inputs": {
            "table": {"description": "Input XLSX workbook"},
            "delimiter": {"description": "Delimiter of the output: tab, or comma for a CSV file"},
            "list_sheets": {"description": "return a list of the sheets instead of a table"},
        },
        # With list_sheets cmd/xlsx2csv.go prints to stdout and leaves the out file empty.
        "output": {"from": "stdout"},
        "cache": "0.31.0-sheets",
    },
}
