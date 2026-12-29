"""``csvtk corr``: calculate Pearson correlation between two columns.

Generated from the tool's own --help output in the pinned csvtk v0.31.0 image.
Help page SHA-256: 6a3138bffdd8aab1a8d931449b111fa7b6897d6a175f9046d1031277bce47797

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import CsvtkBase


class CsvtkCorrNode(CsvtkBase):
    """calculate Pearson correlation between two columns"""

    NODE_ID = 'csvtk_corr'
    DISPLAY_NAME = 'csvtk corr'
    SUBCOMMAND = 'corr'
    DESCRIPTION = 'calculate Pearson correlation between two columns'
    SEARCH_ALIASES = ['csvtk', 'corr']
    RETURN_TYPES = ("FILE", "FILE")
    RETURN_NAMES = ("output", "rows")
    OUTPUT_FILENAMES = ('csvtk_corr.out', 'csvtk_corr.rows.out')
    STDOUT_OUTPUT_INDEX = 1
    STDERR_OUTPUT_INDEX = 0
    CACHE_VERSION = '0.31.0-table'
    FLAG_TOKENS = {'ignore_nan': '--ignore_nan'}
    DOCUMENTATION_URL = 'https://github.com/shenwei356/csvtk'
    REQUIRED_EXECUTABLES = ['csvtk']
    REQUIRED_CONDA_PACKAGES = ['csvtk']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'table': ("FILE", {"description": 'Input table file. Lines that start with \'#\' are skipped, a header too; see comment_char. csvtk writes the quotes of a table anew: every cell keeps its value, but "NA" becomes NA. It stops at a quote inside a cell, as in a GTF file, unless csvtk fix-quotes runs before it and csvtk del-quotes after it.'}),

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
                "fields": ('STRING', {'description': 'comma separated fields', 'default': ''}),
                "ignore_nan": ('BOOLEAN', {'description': 'Ignore non-numeric fields to avoid returning NaN', 'default': False}),
                "log": ('BOOLEAN', {'description': 'compute the correlations on log10(x + 1)', 'default': False}),
                "pass": ('BOOLEAN', {'description': "also return the rows of the input, as the output 'rows'", 'default': False}),
                "comment_char": ('STRING', {'description': "character that marks a line to skip. Give one the table does not use, such as $, when its header starts with '#'", 'default': '#'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['csvtk', cls.SUBCOMMAND]
        mode = str(inputs.get("delimiter", "tab") or "tab")
        if mode == "tab":
            command.append("--tabs")
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('delimiter', 'table'):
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
        command.extend(['--quiet'])
        command.append(str(inputs.get('table', "")))
        return command
