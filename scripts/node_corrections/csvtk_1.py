"""Corrections for the csvtk nodes add_header to mutate2. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

_COLUMN_PLACE = ("only_one", "after", "before", "at")
_DOT_IS_ZERO = (
    "In csvtk 0.31.0 a cell that holds only '.' counts as 0, and so does a number smaller than about 5e-17: "
    "take out rows with '.' first"
)

CORRECTIONS: dict[str, dict[str, Any]] = {
    "csvtk_cat": {
        "delimited": False,
    },
    "csvtk_comb": {
        "inputs": {
            "number": {"description": "number of items in a combination; 0 gives one combination with all items of the row"},
        },
    },
    "csvtk_concat": {
        "inputs": {"table": {"several": 1, "description": "Input table files, joined in this order"}},
    },
    "csvtk_corr": {
        # cmd/corr.go prints the correlations to stderr; its out file only gets the rows of --pass.
        "output": {"from": "stderr"},
        "more_outputs": ({"name": "rows", "file": "csvtk_corr.rows.out", "from": "stdout"},),
        "fixed": ("--quiet",),
        "inputs": {
            "log": {"description": "compute the correlations on log10(x + 1)"},
            "pass": {"description": "also return the rows of the input, as the output 'rows'"},
        },
        "cache": "0.31.0-table",
    },
    "csvtk_dim": {
        "inputs": {
            "no_files": {"description": "do not print the file names; with tabular only together with cols or rows"},
        },
        "rules": (("only_one", "cols", "rows"),),
        # cmd/dim.go keeps the heading "file" over the numbers of columns.
        "check": """
            if inputs.get("no_files") and inputs.get("tabular") and not (inputs.get("cols") or inputs.get("rows")):
                return "Input 'no_files' shifts the columns of the table that 'tabular' asks for; leave one of them out"
        """,
        "cache": "0.31.0-columns",
    },
    "csvtk_filter2": {
        "inputs": {"filter": {"note": _DOT_IS_ZERO}},
    },
    "csvtk_fold": {
        "inputs": {"ignore_case": {"no_effect": "csvtk 0.31.0 takes the option but never reads it"}},
    },
    "csvtk_freq": {
        "inputs": {"ignore_case": {"no_effect": "csvtk 0.31.0 takes the option but never reads it"}},
    },
    "csvtk_gather": {
        "inputs": {"fields": {"required": True}, "key": {"required": True}, "value": {"required": True}},
    },
    "csvtk_grep": {
        "inputs": {"pattern_file": {"path": "file"}},
        "rules": (("any_of", "pattern", "pattern_file"),),
    },
    "csvtk_inter": {
        "inputs": {"table": {"several": 2, "description": "Input table files, two or more"}},
        "cache": "0.31.0-files",
    },
    "csvtk_join": {
        "inputs": {"table": {"several": 2, "description": "Input table files, two or more; the first is the left one"}},
        "rules": (("only_one", "left_join", "outer_join"), ("only_one", "prefix_filename", "suffix")),
    },
    "csvtk_mutate": {
        "rules": (_COLUMN_PLACE,),
    },
    "csvtk_mutate2": {
        "inputs": {
            "expression": {"required": True, "note": _DOT_IS_ZERO},
            "name": {"required": True},
        },
        "rules": (_COLUMN_PLACE,),
    },
}
