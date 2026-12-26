"""``csvtk plot``: plot a histogram, box plot or line plot of table columns.

Generated from the tool's own --help output in the pinned csvtk v0.31.0 image.
Help page SHA-256: 690e9b77c7c19ffbfd2ccc3ad8d487ddff695b56153c69d0f5a66d8bce3a63b8

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import CsvtkBase


class CsvtkPlotNode(CsvtkBase):
    """plot a histogram, box plot or line plot of table columns"""

    NODE_ID = 'csvtk_plot'
    DISPLAY_NAME = 'csvtk plot'
    SUBCOMMAND = 'plot'
    DESCRIPTION = 'plot a histogram, box plot or line plot of table columns'
    SEARCH_ALIASES = ['csvtk', 'plot']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('csvtk_plot.png',)
    DOCUMENTATION_URL = 'https://github.com/shenwei356/csvtk'
    REQUIRED_EXECUTABLES = ['csvtk']
    REQUIRED_CONDA_PACKAGES = ['csvtk']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'table': ("FILE", {"description": "Input table file. Lines that start with '#' are skipped, a header too; see comment_char."}),

            },
            "optional": {
                "delimiter": (
                    "STRING",
                    {
                        "default": "tab",
                        "options": ["tab", "comma"],
                        "description": "Input delimiter",
                    },
                ),
                "axis_width": ('FLOAT', {'description': 'axis width', 'default': 1.5}),
                "data_field": ('STRING', {'description': 'column index or column name of data, for hist and box', 'default': '1'}),
                "format": ('STRING', {'description': 'image format of the output', 'default': 'png', 'options': ['png', 'pdf', 'svg', 'jpg', 'jpeg', 'tif', 'tiff', 'eps']}),
                "group_field": ('STRING', {'description': 'column index or column name of group, for box and line', 'default': ''}),
                "height": ('FLOAT', {'description': 'Figure height', 'default': 4.5}),
                "label_size": ('INT', {'description': 'label font size', 'default': 14}),
                "na_values": ('STRING', {'description': 'NA values, case ignored', 'default': ',NA,N/A'}),
                "scale": ('FLOAT', {'description': 'scale the image width/height, tick, axes, line/point and font sizes proportionally', 'default': 1.0}),
                "skip_na": ('BOOLEAN', {'description': 'skip NA values in --na-values', 'default': False}),
                "tick_label_size": ('INT', {'description': 'tick label font size', 'default': 12}),
                "tick_width": ('FLOAT', {'description': 'axis tick width', 'default': 1.5}),
                "title": ('STRING', {'description': 'Figure title', 'default': ''}),
                "title_size": ('INT', {'description': 'title font size', 'default': 16}),
                "width": ('FLOAT', {'description': 'Figure width', 'default': 6.0}),
                "x_max": ('STRING', {'description': 'maximum value of X axis', 'default': ''}),
                "x_min": ('STRING', {'description': 'minimum value of X axis', 'default': ''}),
                "xlab": ('STRING', {'description': 'x label text', 'default': ''}),
                "y_max": ('STRING', {'description': 'maximum value of Y axis', 'default': ''}),
                "y_min": ('STRING', {'description': 'minimum value of Y axis', 'default': ''}),
                "ylab": ('STRING', {'description': 'y label text', 'default': ''}),
                "comment_char": ('STRING', {'description': "character that marks a line to skip. Give one the table does not use, such as $, when its header starts with '#'", 'default': '#'}),
                "plot_type": ('STRING', {'description': 'hist: histogram of data_field. box: box plot of data_field, a box for each value of group_field. line: data_field_y against data_field_x, a line for each value of group_field', 'default': 'hist', 'options': ['hist', 'box', 'line']}),
                "data_field_x": ('STRING', {'description': 'column index or column name of the x values, needed for a line plot', 'default': ''}),
                "data_field_y": ('STRING', {'description': 'column index or column name of the y values, needed for a line plot', 'default': ''}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        refusal = input_refusal(cls, inputs)
        if refusal is not None:
            return refusal
        if inputs.get("plot_type") == "line":
            for name in ("data_field_x", "data_field_y"):
                if not str(inputs.get(name) or "").strip():
                    return f"Input '{name}' is needed for a line plot: name the column of that axis"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        output_dir = Path(str(inputs.get("output", inputs.get("output_dir", "."))))
        inputs = dict(inputs)
        # The page prints a list in brackets, which are not part of the value.
        listed = str(inputs.get('na_values') or "")
        if listed.startswith("[") and listed.endswith("]"):
            inputs['na_values'] = listed[1:-1]
        command = ['csvtk', cls.SUBCOMMAND]
        mode = str(inputs.get("delimiter", "tab") or "tab")
        if mode == "tab":
            command.append("--tabs")
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('delimiter', 'table', 'data_field', 'format', 'group_field', 'plot_type', 'data_field_x', 'data_field_y'):
                    continue
                value = inputs.get(name)
                if value in (None, ""):
                    continue
                declared = spec[0] if isinstance(spec, (list, tuple)) else spec
                default = spec[1].get("default") if isinstance(spec, tuple) and len(spec) > 1 else None
                token = getattr(cls, "FLAG_TOKENS", {}).get(name) or f"--{name.replace('_', '-')}"
                if declared == "BOOLEAN":
                    if bool(value):
                        command.append(token)
                    continue
                if value == default:
                    continue
                command.extend([token, str(value)])
        command.extend(['--out-file', str(output_dir / cls.OUTPUT_FILENAMES[0])])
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
        command.append(str(inputs.get('table', "")))
        return command

    HANDS_ON_CELLS = False

    @classmethod
    def plot_file(cls, inputs: dict[str, Any]) -> str:
        return f"csvtk_plot.{inputs.get('format') or 'png'}"

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        return [super().PLAN_OUTPUTS(inputs, output_dir)[0].parent / cls.plot_file(inputs)]
