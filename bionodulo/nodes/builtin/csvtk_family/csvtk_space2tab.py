"""``csvtk space2tab``: convert space delimited format to TSV.

Generated from the tool's own --help output in the pinned csvtk v0.31.0 image.
Help page SHA-256: 1d44a63ab86439fbf2869c0f874b927579ae6c23d227ed646f707b4672f80148

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import CsvtkBase


class CsvtkSpace2tabNode(CsvtkBase):
    """convert space delimited format to TSV"""

    NODE_ID = 'csvtk_space2tab'
    DISPLAY_NAME = 'csvtk space2tab'
    SUBCOMMAND = 'space2tab'
    DESCRIPTION = 'convert space delimited format to TSV'
    SEARCH_ALIASES = ['csvtk', 'space2tab']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('csvtk_space2tab.out',)
    DOCUMENTATION_URL = 'https://github.com/shenwei356/csvtk'
    REQUIRED_EXECUTABLES = ['csvtk']
    REQUIRED_CONDA_PACKAGES = ['csvtk']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'table': ("FILE", {"description": "Input table file. Lines that start with '#' are skipped, a header too; see comment_char. Quotes are taken for text, so a blank between two of them divides the columns too."}),

            },
            "optional": {
                "delimiter": (
                    "STRING",
                    {
                        "default": "tab",
                        "options": ["tab", "comma"],
                        "description": "Input delimiter. No effect: every line is split at spaces and tabs, and the output has tabs.",
                    },
                ),
                "buffer_size": ('STRING', {'description': 'size of buffer, supported unit: K, M, G. You need increase the value when "bufio.Scanner: token too long" error reported', 'default': '1G'}),
                "comment_char": ('STRING', {'description': "character that marks a line to skip. Give one no line starts with, such as $, to keep the lines that start with '#'", 'default': '#'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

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
        command.extend(['--out-file', str(output_dir / cls.OUTPUT_FILENAMES[0])])
        command.append(str(inputs.get('table', "")))
        return command

    HANDS_ON_CELLS = False
