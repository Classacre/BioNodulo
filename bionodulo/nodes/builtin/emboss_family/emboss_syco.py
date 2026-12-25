"""EMBOSS syco: Draw synonymous codon usage statistic plot for a nucleotide sequence.

Generated from the suite's own ACD definition for syco in the pinned
emboss==6.6.0 image. ACD SHA-256: 9dbb5855496f52fcac008475d7ee069a49d4b5d50a825fd4f259d290eef683c4

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossSycoNode(EmbossBase):
    """Draw synonymous codon usage statistic plot for a nucleotide sequence"""

    NODE_ID = 'emboss_syco'
    DISPLAY_NAME = 'EMBOSS syco'
    CATEGORY = "emboss"
    DESCRIPTION = 'Draw synonymous codon usage statistic plot for a nucleotide sequence'
    SEARCH_ALIASES = ["emboss", 'syco']
    RETURN_TYPES = ('FILE', 'FILE')
    RETURN_NAMES = ('outfile', 'graph')
    OUTPUT_FILENAMES = ('outfile.out', 'graph.1.png')
    REQUIRED_EXECUTABLES = ['syco']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-limits-graph'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/syco.html"
    PATH_INPUTS = ('sequence', 'cfile')
    REQUIRED_PATH_INPUTS = ('sequence', 'cfile')
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/syco',
        "topics": [{'uri': 'http://edamontology.org/topic_0107', 'label': 'Codon usage analysis'}, {'uri': 'http://edamontology.org/topic_0109', 'label': 'Gene finding'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0436', 'label': 'Coding region prediction'}, {'uri': 'http://edamontology.org/operation_0286', 'label': 'Codon usage analysis'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
                'cfile': ("FILE", {"description": 'Codon usage table, for example Ehum.cut; a table that comes with EMBOSS can be given by its name alone'}),
            },
            "optional": {
                "window": ('INT', {'default': 30, 'description': 'Averaging window'}),
                "uncommon": ('BOOLEAN', {'default': False, 'description': 'Mark uncommon codons in the plot: those whose fraction is at or below minimum'}),
                "minimum": ('FLOAT', {'min': 0.0, 'max': 0.99, 'default': 0.15, 'description': 'Minimum value for a common codon. Only the marks in the plot use it; the table does not change'}),
                "plot": ('STRING', {'options': ['Y', 'N'], 'default': 'Y', 'description': 'Produce plot'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def REQUIRED_OUTPUT_PATHS(cls, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
        """The files that must be there. One the settings may leave out, such as a plot, is not."""
        return [path for path in outputs if path.name not in ('graph.1.png',)]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['syco']
        for name in cls.PATH_INPUTS:
            value = inputs.get(name)
            if value in (None, ""):
                continue
            text = str(value)
            command.extend([f"-{name}", text])
        output_dir = cls.output_dir(inputs)
        graph_flag = 'graph'
        # A stdout-only program has no output qualifier at all; its planned file
        # is filled by the executor's stdout capture instead.
        declared: list[str] = [] if False else list(['outfile', 'graph'])
        for index, flag in enumerate(declared):
            if flag == graph_flag:
                command.extend([f"-{flag}", "png", "-goutfile", str(output_dir / flag)])
            else:
                command.extend([f"-{flag}", str(output_dir / cls.OUTPUT_FILENAMES[index])])
        # Request the plot even when it is not a required output, so EMBOSS does
        # not fall back to an interactive device and hang.
        if graph_flag and graph_flag not in declared:
            command.extend([f"-{graph_flag}", "png", "-goutfile", str(output_dir / graph_flag)])
        # Required scalar parameters must be rendered too. Emitting only the
        # optional ones silently dropped inputs like fuzznuc's ``-pattern`` and
        # made the tool fail with "Bad value for '-pattern'".
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in cls.PATH_INPUTS:
                    continue
                value = inputs.get(name)
                if value in (None, ""):
                    continue
                declared = spec[0] if isinstance(spec, (list, tuple)) else spec
                if declared == "FILE":
                    continue
                default = spec[1].get("default") if isinstance(spec, tuple) and len(spec) > 1 else None
                if declared == "BOOLEAN":
                    command.extend([f"-{name}", "Y" if value else "N"])
                    continue
                if value == default:
                    continue
                command.extend([f"-{name}", str(value)])
        # EMBOSS prompts for confirmation on some programs; -auto makes it
        # non-interactive, which is required in a batch runner.
        command.append("-auto")
        return command
