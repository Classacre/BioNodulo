"""``csvtk round``: round float to n decimal places; stops at a cell it would turn into 0.

Generated from the tool's own --help output in the pinned csvtk v0.31.0 image.
Help page SHA-256: fb3fe2453881a89d5c549ea88c8699af1bf860af47fa75fc386c8cfbd244f960

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import CsvtkBase


class CsvtkRoundNode(CsvtkBase):
    """round float to n decimal places; stops at a cell it would turn into 0"""

    NODE_ID = 'csvtk_round'
    DISPLAY_NAME = 'csvtk round'
    SUBCOMMAND = 'round'
    DESCRIPTION = 'round float to n decimal places; stops at a cell it would turn into 0'
    SEARCH_ALIASES = ['csvtk', 'round']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('csvtk_round.out',)
    CACHE_VERSION = '0.31.0-missing'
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
                "all_fields": ('BOOLEAN', {'description': 'all fields, overides -f/--fields', 'default': False}),
                "decimal_width": ('INT', {'description': 'limit floats to N decimal points', 'default': 2}),
                "fields": ('STRING', {'description': "select only these fields. e.g -f 1,2 or -f columnA,columnB. csvtk 0.31.0 writes 0 for an empty cell, '.', '-' or a number with commas such as 1,234: the step stops when a field to round holds one. To find such a cell it reads the table and the result again after the run, which takes as long again as the rounding itself on a large table.", 'default': '1'}),
                "fuzzy_fields": ('BOOLEAN', {'description': 'using fuzzy fields, e.g., -F -f "*name" or -F -f "id123*"', 'default': False}),
                "comment_char": ('STRING', {'description': "character that marks a line to skip. Give one the table does not use, such as $, when its header starts with '#'", 'default': '#'}),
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

    async def run(self, **kwargs: Any) -> Any:
        import asyncio

        from ._round_cells import refuse_zeroed_cells

        result = await super().run(**kwargs)
        if isinstance(result, tuple) and result:
            # Both tables are read whole: off the event loop, which serves the app meanwhile.
            await asyncio.to_thread(refuse_zeroed_cells, kwargs, Path(result[0]))
        return result
