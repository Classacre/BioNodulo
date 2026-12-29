"""``csvtk cat``: stream file to stdout and report progress on stderr.

Generated from the tool's own --help output in the pinned csvtk v0.31.0 image.
Help page SHA-256: c4ed0ffa31a50db8ac3e9a5c08528e74105d4798283755becaba2b2fc62f4668

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import CsvtkBase


class CsvtkCatNode(CsvtkBase):
    """stream file to stdout and report progress on stderr"""

    NODE_ID = 'csvtk_cat'
    DISPLAY_NAME = 'csvtk cat'
    SUBCOMMAND = 'cat'
    DESCRIPTION = 'stream file to stdout and report progress on stderr'
    SEARCH_ALIASES = ['csvtk', 'cat']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('csvtk_cat.out',)
    CACHE_VERSION = '0.31.0-lines'
    DOCUMENTATION_URL = 'https://github.com/shenwei356/csvtk'
    REQUIRED_EXECUTABLES = ['csvtk']
    REQUIRED_CONDA_PACKAGES = ['csvtk']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'table': ("FILE", {"description": 'Input table file'}),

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
                "buffsize": ('INT', {'description': 'buffer size', 'default': 8192, 'min': 1}),
                "lines": ('BOOLEAN', {'description': "count lines instead of bytes. No effect: it only makes the progress bar count lines, and csvtk 0.31.0 then stops without 'total' and loses a last line that has no newline.", 'default': False}),
                "print_freq": ('INT', {'description': 'print frequency (-1 for print after parsing)', 'default': 1}),
                "total": ('INT', {'description': 'expected total bytes, only for the progress bar', 'default': -1}),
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
        if inputs.get("print_freq") in (0, "0"):
            return "Input 'print_freq' is 0, which csvtk divides by; use -1 or a number above 0"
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
                if name in ('delimiter', 'table', 'lines'):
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
