"""``csvtk del-quotes``: remove extra double quotes added by 'fix-quotes'.

Generated from the tool's own --help output in the pinned csvtk v0.31.0 image.
Help page SHA-256: 80a144fa1fd3e94dfba3a479c82db1751f721e8df8e10742f0b9fcda2a68dfd5

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import CsvtkBase


class CsvtkDelQuotesNode(CsvtkBase):
    """remove extra double quotes added by 'fix-quotes'"""

    NODE_ID = 'csvtk_del_quotes'
    DISPLAY_NAME = 'csvtk del-quotes'
    SUBCOMMAND = 'del-quotes'
    DESCRIPTION = "remove extra double quotes added by 'fix-quotes'"
    SEARCH_ALIASES = ['csvtk', 'del-quotes']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('csvtk_del_quotes.out',)
    CACHE_VERSION = '0.31.0-whole-rows'
    DOCUMENTATION_URL = 'https://github.com/shenwei356/csvtk'
    REQUIRED_EXECUTABLES = ['csvtk']
    REQUIRED_CONDA_PACKAGES = ['csvtk']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'table': ("FILE", {"description": "Input table file. Lines that start with '#' are skipped, a header too; see comment_char. The quotes around a cell go also where the cell holds quotes itself: that is for a program that takes quotes for text, such as a reader of GTF files. A cell with the delimiter in it keeps them. The step stops at a cell that could not be read back: one with a line break, or with quotes and the delimiter."}),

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

    @classmethod
    def changed_cells(cls, table: Path, delimiter: str, comment: str, result: Any) -> str | None:
        from ._rewritten_cells import refuse_a_cell_that_needs_its_quotes

        refuse_a_cell_that_needs_its_quotes(table, delimiter, comment)
        return None
