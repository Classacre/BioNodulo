"""Corrections for the csvtk nodes add_header to mutate2. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

from bionodulo.nodes.builtin.csvtk_family.adapter import QUOTES_DESCRIPTION

_COLUMN_PLACE = ("only_one", "after", "before", "at")
_DOT_IS_ZERO = (
    "In csvtk 0.31.0 a cell that holds only '.' counts as 0, and so does a number smaller than about 5e-17: "
    "take out rows with '.' first"
)

# A command that writes no cell of its table anew has nothing to say about quotes in its log.
NO_CELLS = "HANDS_ON_CELLS = False"
# Of these the log speaks only when the column with such a cell is in the result.
NAMED_COLUMNS = "HANDS_ON_NAMED_COLUMNS = True"


def say_what_happens_to_quotes(corrections: dict[str, dict[str, Any]], commands: tuple[str, ...]) -> None:
    """Add to the table of each of *commands*, which write its cells anew, what becomes of the quotes."""
    for command in commands:
        entry = corrections.setdefault(f"csvtk_{command}", {}).setdefault("inputs", {}).setdefault("table", {})
        entry["note"] = (
            f"Lines that start with '#' are skipped, a header too; see comment_char. {QUOTES_DESCRIPTION}"
        )


CORRECTIONS: dict[str, dict[str, Any]] = {
    "csvtk_cat": {
        "delimited": False,
        "members": NO_CELLS,
        "inputs": {
            "lines": {
                "no_effect": "it only makes the progress bar count lines, and csvtk 0.31.0 then stops without 'total' "
                             "and loses a last line that has no newline",
            },
            "buffsize": {"min": 1},
            "total": {"description": "expected total bytes, only for the progress bar"},
        },
        # cmd/cat.go divides the number of reads by print_freq.
        "check": """
            if inputs.get("print_freq") in (0, "0"):
                return "Input 'print_freq' is 0, which csvtk divides by; use -1 or a number above 0"
        """,
        "cache": "0.31.0-lines",
    },
    "csvtk_comb": {
        "inputs": {
            # cmd/comb.go cuts the table into lines itself.
            "table": {
                "note": "csvtk comb reads it line by line, the header like the rows: blanks at the end of a line are "
                        "lost, and it stops at a cell with a line break and at a line that starts with '#' and is not "
                        f"the first. {QUOTES_DESCRIPTION}",
            },
            "number": {
                "description": "number of items in a combination; 0 gives one combination with all items of the row. An "
                               "item that is there twice counts once, and an empty cell is none",
            },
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
    "csvtk_del_quotes": {
        "inputs": {
            "table": {
                "note": "Lines that start with '#' are skipped, a header too; see comment_char. The quotes around a cell "
                        "go also where the cell holds quotes itself: that is for a program that takes quotes for text, "
                        "such as a reader of GTF files. A cell with the delimiter in it keeps them. The step stops at a "
                        "cell that could not be read back: one with a line break, or with quotes and the delimiter",
            },
        },
        "cache": "0.31.0-whole-rows",
        "members": """
            @classmethod
            def changed_cells(cls, table: Path, delimiter: str, comment: str, result: Any) -> str | None:
                from ._rewritten_cells import refuse_a_cell_that_needs_its_quotes

                refuse_a_cell_that_needs_its_quotes(table, delimiter, comment)
                return None
        """,
    },
    "csvtk_dim": {
        "members": NO_CELLS,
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
    "csvtk_filter": {
        "inputs": {
            "any": {
                "note": "csvtk 0.31.0 drops a row when a selected cell that is not a number comes before the first "
                        "cell that meets the condition",
            },
        },
    },
    "csvtk_filter2": {
        "inputs": {"filter": {"note": _DOT_IS_ZERO}},
    },
    "csvtk_fix_quotes": {
        # cmd/fix-quotes.go writes a comment line through unchanged.
        "inputs": {
            "table": {
                "note": "Lines that start with '#' are copied as they are; see comment_char. Every quote is taken for "
                        "text: a cell whose quotes are doubled already gets them doubled again and has another value "
                        "then. Use it only for a table in which they are not, such as a GTF file",
            },
            "comment_char": {"description": "character that marks a line to copy as it is, without fixing"},
        },
        "members": """
            @classmethod
            def changed_cells(cls, table: Path, delimiter: str, comment: str, result: Any) -> str | None:
                from ._rewritten_cells import quotes_doubled_again

                return quotes_doubled_again(table, delimiter, comment)
        """,
    },
    "csvtk_fmtdate": {
        "inputs": {
            "keep_unparsed": {"description": "keep a value that cannot be read as a date; without this it is emptied"},
        },
    },
    "csvtk_fold": {
        "members": NAMED_COLUMNS,
        "inputs": {"ignore_case": {"no_effect": "csvtk 0.31.0 takes the option but never reads it"}},
    },
    "csvtk_freq": {
        "members": NAMED_COLUMNS,
        "inputs": {"ignore_case": {"no_effect": "csvtk 0.31.0 takes the option but never reads it"}},
    },
    "csvtk_gather": {
        "inputs": {"fields": {"required": True}, "key": {"required": True}, "value": {"required": True}},
    },
    "csvtk_grep": {
        "inputs": {
            "pattern_file": {"path": "file"},
            "no_highlight": {"no_effect": "csvtk highlights only on screen, and this node writes a file"},
        },
        "rules": (("any_of", "pattern", "pattern_file"),),
    },
    "csvtk_inter": {
        "inputs": {"table": {"several": 2, "description": "Input table files, two or more"}},
        "members": NAMED_COLUMNS,
        "cache": "0.31.0-files",
    },
    "csvtk_join": {
        "inputs": {"table": {"several": 2, "description": "Input table files, two or more; the first is the left one"}},
        "rules": (("only_one", "left_join", "outer_join"), ("only_one", "prefix_filename", "suffix")),
    },
    "csvtk_mutate": {
        "inputs": {
            "fields": {"description": "the one column to read, by name or number"},
            "remove": {
                "note": "With after or before, csvtk 0.31.0 puts the new column one place too far right when the "
                        "input column stands left of the named one, and stops if that place is past the end",
            },
        },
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

say_what_happens_to_quotes(CORRECTIONS, (
    "add_header", "concat", "corr", "del_header", "filter", "filter2", "fix", "fmtdate", "fold", "freq", "gather",
    "grep", "head", "inter", "join", "mutate", "mutate2",
))
