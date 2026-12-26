"""``csvtk fix-quotes``: fix malformed CSV/TSV caused by double-quotes.

Generated from the tool's own --help output in the pinned csvtk v0.31.0 image.
Help page SHA-256: 0671867bd98aab636801205812a1f68adc5ab58516dc702010192a80cf967167

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import CsvtkBase


class CsvtkFixQuotesNode(CsvtkBase):
    """fix malformed CSV/TSV caused by double-quotes"""

    NODE_ID = 'csvtk_fix_quotes'
    DISPLAY_NAME = 'csvtk fix-quotes'
    SUBCOMMAND = 'fix-quotes'
    DESCRIPTION = 'fix malformed CSV/TSV caused by double-quotes'
    SEARCH_ALIASES = ['csvtk', 'fix-quotes']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('csvtk_fix_quotes.out',)
    DOCUMENTATION_URL = 'https://github.com/shenwei356/csvtk'
    REQUIRED_EXECUTABLES = ['csvtk']
    REQUIRED_CONDA_PACKAGES = ['csvtk']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'table': ("FILE", {"description": "Input table file. Lines that start with '#' are copied as they are; see comment_char. Every quote is taken for text: a cell whose quotes are doubled already gets them doubled again and has another value then. Use it only for a table in which they are not, such as a GTF file."}),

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
                "buffer_size": ('STRING', {'description': 'size of buffer, supported unit: K, M, G. You need increase the value when "bufio.Scanner: token too long" error reported', 'default': '1G'}),
                "comment_char": ('STRING', {'description': 'character that marks a line to copy as it is, without fixing', 'default': '#'}),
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
        from ._rewritten_cells import quotes_doubled_again

        return quotes_doubled_again(table, delimiter, comment)
