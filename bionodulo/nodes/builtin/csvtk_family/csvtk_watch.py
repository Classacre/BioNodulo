"""``csvtk watch``: monitor the specified fields.

Generated from the tool's own --help output in the pinned csvtk v0.31.0 image.
Help page SHA-256: 3c3901fd0df34e6907245801363d987ffcde2bdd3cd0096140351cabcc904df6

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bionodulo.core.paths import step_path_refusal
from bionodulo.nodes.builtin._generated_inputs import ExtraFiles, input_refusal

from .adapter import CsvtkBase


class CsvtkWatchNode(ExtraFiles, CsvtkBase):
    """monitor the specified fields"""

    NODE_ID = 'csvtk_watch'
    DISPLAY_NAME = 'csvtk watch'
    SUBCOMMAND = 'watch'
    DESCRIPTION = 'monitor the specified fields'
    SEARCH_ALIASES = ['csvtk', 'watch']
    RETURN_TYPES = ("FILE", "FILE", "FILE")
    RETURN_NAMES = ("output", "image", "histogram")
    OUTPUT_FILENAMES = ('csvtk_watch.out', 'csvtk_watch.image', 'csvtk_watch.histogram.txt')
    STDERR_OUTPUT_INDEX = 2
    CACHE_VERSION = '0.31.0-rows'
    EXTRA_FILES = ('image',)
    DOCUMENTATION_URL = 'https://github.com/shenwei356/csvtk'
    REQUIRED_EXECUTABLES = ['csvtk']
    REQUIRED_CONDA_PACKAGES = ['csvtk']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'table': ("FILE", {"description": 'Input table file. Lines that start with \'#\' are skipped, a header too; see comment_char. csvtk writes the quotes of a table anew: every cell keeps its value, but "NA" becomes NA. It stops at a quote inside a cell, as in a GTF file, unless csvtk fix-quotes runs before it and csvtk del-quotes after it.'}),
                "field": ('STRING', {'description': 'field to watch', 'default': ''}),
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
                "bins": ('INT', {'description': 'number of histogram bins', 'default': -1}),
                "delay": ('INT', {'description': 'sleep this many seconds after plotting', 'default': 1}),
                "dump": ('BOOLEAN', {'description': "print histogram data to stderr instead of plotting. Without it the output 'histogram' starts with the terminal's clear-screen code.", 'default': False}),
                "image": ('STRING', {'description': "save the histogram to this PDF or image file, returned as the output 'image'", 'default': ''}),
                "log": ('BOOLEAN', {'description': 'log10(x+1) transform numeric values', 'default': False}),
                "pass": ('BOOLEAN', {'description': 'return the rows. Rows without a number in the watched field are left out. No effect: the rows are always returned.', 'default': False}),
                "print_freq": ('INT', {'description': 'print/report after this many records (-1 for print after EOF)', 'default': -1}),
                "reset": ('BOOLEAN', {'description': 'reset histogram after every report', 'default': False}),
                "comment_char": ('STRING', {'description': "character that marks a line to skip. Give one the table does not use, such as $, when its header starts with '#'", 'default': '#'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        # The help says csvtk writes a file or folder here: a name inside the step's
        # own folder, never the folder itself.
        for name in ('image',):
            value = inputs.get(name)
            if value in (None, ""):
                continue
            refusal = step_path_refusal(name, str(value))
            if refusal is not None:
                return refusal
        refusal = input_refusal(cls, inputs)
        if refusal is not None:
            return refusal
        if inputs.get("print_freq") in (0, "0"):
            return "Input 'print_freq' is 0; use -1 to report once at the end, or 1 or more"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        output_dir = Path(str(inputs.get("output", inputs.get("output_dir", "."))))
        command = ['csvtk', cls.SUBCOMMAND]
        mode = str(inputs.get("delimiter", "tab") or "tab")
        if mode == "tab":
            command.append("--tabs")
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('delimiter', 'table', 'image', 'pass'):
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
        command.extend(['--pass'])
        if inputs.get('image'):
            command.extend(['--image', str(output_dir / str(inputs['image']))])
        command.extend(['--out-file', str(output_dir / cls.OUTPUT_FILENAMES[0])])
        command.append(str(inputs.get('table', "")))
        return command
