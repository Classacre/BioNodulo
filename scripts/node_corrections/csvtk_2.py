"""Corrections for the csvtk nodes mutate3 to xlsx2csv. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

from .csvtk_1 import NO_CELLS, say_what_happens_to_quotes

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
    "csvtk_ncol": {"members": NO_CELLS},
    "csvtk_nrow": {"members": NO_CELLS},
    "csvtk_plot": {
        # plot by itself has no Run function: it prints its help and writes nothing.
        "description": "plot a histogram, box plot or line plot of table columns",
        "inputs": {
            "plot_type": {
                "type": "STRING",
                "default": "hist",
                "options": ["hist", "box", "line"],
                "description": "hist: histogram of data_field. box: box plot of data_field, a box for each value of "
                               "group_field. line: data_field_y against data_field_x, a line for each value of "
                               "group_field",
                "passed": False,
            },
            "data_field": {"description": "column index or column name of data, for hist and box", "passed": False},
            "group_field": {"description": "column index or column name of group, for box and line", "passed": False},
            "data_field_x": {
                "type": "STRING",
                "description": "column index or column name of the x values, needed for a line plot",
                "passed": False,
            },
            "data_field_y": {
                "type": "STRING",
                "description": "column index or column name of the y values, needed for a line plot",
                "passed": False,
            },
            "format": {
                "description": "image format of the output",
                "options": ["png", "pdf", "svg", "jpg", "jpeg", "tif", "tiff", "eps"],
                "passed": False,
            },
        },
        "output": {"file": "csvtk_plot.png"},
        "check": """
            if inputs.get("plot_type") == "line":
                for name in ("data_field_x", "data_field_y"):
                    if not str(inputs.get(name) or "").strip():
                        return f"Input '{name}' is needed for a line plot: name the column of that axis"
        """,
        # The image format comes from the ending of the out file, and each plot knows its own options only.
        "extra": """
            kind = str(inputs.get("plot_type") or "hist")
            command.insert(2, kind)
            command[-1] = str(output_dir / cls.plot_file(inputs))
            if kind == "line":
                command.extend(["--data-field-x", str(inputs.get("data_field_x"))])
                command.extend(["--data-field-y", str(inputs.get("data_field_y"))])
            elif str(inputs.get("data_field") or "1") != "1":
                command.extend(["--data-field", str(inputs["data_field"])])
            if kind != "hist" and inputs.get("group_field"):
                command.extend(["--group-field", str(inputs["group_field"])])
        """,
        "members": """
            HANDS_ON_CELLS = False

            @classmethod
            def plot_file(cls, inputs: dict[str, Any]) -> str:
                return f"csvtk_plot.{inputs.get('format') or 'png'}"

            @classmethod
            def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
                return [super().PLAN_OUTPUTS(inputs, output_dir)[0].parent / cls.plot_file(inputs)]
        """,
    },
    "csvtk_pretty": {
        "members": NO_CELLS,
        # The flag's own help says "right"; the long help and cmd/pretty.go centre these columns.
        "inputs": {
            "align_center": {
                "description": 'align center for selected columns (field index/range or column name, type '
                               '"csvtk pretty -h" for examples)',
            },
        },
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
    "csvtk_round": {
        "description": "round float to n decimal places; stops at a cell it would turn into 0",
        # cmd/round.go drops the parse error of such a cell and writes 0.00.
        "inputs": {
            "fields": {
                "note": "csvtk 0.31.0 writes 0 for an empty cell, '.', '-' or a number with commas such as 1,234: the "
                        "step stops when a field to round holds one. To find such a cell it reads the table and the "
                        "result again after the run, which takes as long again as the rounding itself on a large table",
            },
        },
        "cache": "0.31.0-missing",
        "members": """
            async def run(self, **kwargs: Any) -> Any:
                import asyncio

                from ._round_cells import refuse_zeroed_cells

                result = await super().run(**kwargs)
                if isinstance(result, tuple) and result:
                    # Both tables are read whole: off the event loop, which serves the app meanwhile.
                    await asyncio.to_thread(refuse_zeroed_cells, kwargs, Path(result[0]))
                return result
        """,
    },
    "csvtk_sep": {
        "inputs": {
            "sep": {"required": True, "blanks": True},
            "names": {"required": True},
            "ignore_case": {"note": "Only used with use_regexp"},
        },
        "rules": (("only_one", "drop", "merge"),),
    },
    "csvtk_sort": {
        "inputs": {"levels": {"note": "Give the full path of each level file"}},
        "members": 'FILES_IN_TEXT = {"levels": "name:path"}',
    },
    "csvtk_space2tab": {
        "delimited": False,
        "members": NO_CELLS,
        "inputs": {
            "table": {
                "note": "Lines that start with '#' are skipped, a header too; see comment_char. Quotes are taken for "
                        "text, so a blank between two of them divides the columns too",
            },
            "delimiter": {"no_effect": "every line is split at spaces and tabs, and the output has tabs"},
            "comment_char": {
                "description": "character that marks a line to skip. Give one no line starts with, such as $, to keep "
                               "the lines that start with '#'",
            },
        },
    },
    "csvtk_split": {
        "inputs": {
            "out_prefix": {
                "description": "start of each file name; empty means the name of the input file without its extension, "
                               "then '-'",
            },
        },
        # -o is a folder. The same folder is also an output of the type that stands for one.
        "more_outputs": ({"name": "folder", "file": "csvtk_split.out", "type": "DIRECTORY"},),
        "extra": """
            if not inputs.get("out_prefix"):
                # Without --out-prefix the tool repeats the folders of the input's path under the output folder.
                name = Path(str(inputs.get("table", ""))).name
                if name.endswith((".gz", ".GZ")):
                    name = name[:-3]
                command.extend(["--out-prefix", f"{name.rsplit('.', 1)[0]}-"])
        """,
        "cache": "0.31.0-flat",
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
            HANDS_ON_CELLS = False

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
            "dump": {"note": "Without it the output 'histogram' starts with the terminal's clear-screen code"},
            "image": {"description": "save the histogram to this PDF or image file, returned as the output 'image'"},
            "pass": {
                "description": "return the rows. Rows without a number in the watched field are left out",
                "no_effect": "the rows are always returned",
            },
        },
        "fixed": ("--pass",),
        # cmd/watch.go divides by this number after the last row.
        "check": """
            if inputs.get("print_freq") in (0, "0"):
                return "Input 'print_freq' is 0; use -1 to report once at the end, or 1 or more"
        """,
        "more_outputs": ({"name": "histogram", "file": "csvtk_watch.histogram.txt", "from": "stderr"},),
        "cache": "0.31.0-rows",
    },
    "csvtk_xlsx2csv": {
        "delimited": False,
        "members": NO_CELLS,
        "inputs": {
            "table": {
                "description": "Input XLSX workbook",
                "note": "Cells come as the workbook stores them, not as Excel shows them: every digit of a number, but "
                        "45000 for the date 2023-03-15 and 1 for TRUE",
            },
            "delimiter": {"description": "Delimiter of the output: tab, or comma for a CSV file"},
            "list_sheets": {"description": "return a list of the sheets instead of a table"},
        },
        # With list_sheets cmd/xlsx2csv.go prints to stdout and leaves the out file empty.
        "output": {"from": "stdout"},
        "cache": "0.31.0-sheets",
    },
}

say_what_happens_to_quotes(CORRECTIONS, (
    "mutate3", "rename", "rename2", "replace", "round", "sample", "sep", "sort", "split", "spread", "transpose", "unfold",
    "uniq", "watch",
))
