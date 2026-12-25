"""EMBOSS wordfinder: Match large sequences against one or more other sequences.

Generated from the suite's own ACD definition for wordfinder in the pinned
emboss==6.6.0 image. ACD SHA-256: 2d71f90d0c0b3040d9684743d5ff17857c38ebc214b187a17905f6ffdce0695f

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossWordfinderNode(EmbossBase):
    """Match large sequences against one or more other sequences"""

    NODE_ID = 'emboss_wordfinder'
    DISPLAY_NAME = 'EMBOSS wordfinder'
    CATEGORY = "emboss"
    DESCRIPTION = 'Match large sequences against one or more other sequences'
    SEARCH_ALIASES = ["emboss", 'wordfinder']
    RETURN_TYPES = ('FILE', 'FILE')
    RETURN_NAMES = ('outfile', 'errfile')
    OUTPUT_FILENAMES = ('outfile.out', 'errfile.out')
    REQUIRED_EXECUTABLES = ['wordfinder']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-limits'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/wordfinder.html"
    PATH_INPUTS = ('asequence', 'bsequence', 'datafile')
    REQUIRED_PATH_INPUTS = ('asequence', 'bsequence')
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/wordfinder',
        "topics": [{'uri': 'http://edamontology.org/topic_0182', 'label': 'Sequence alignment'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0288', 'label': 'Sequence word comparison'}, {'uri': 'http://edamontology.org/operation_0493', 'label': 'Pairwise sequence alignment construction (local)'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'asequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
                'bsequence': ((("FASTA", "FILE")), {"description": 'Input file'}),
            },
            "optional": {
                "gapopen": ('FLOAT', {'min': 0.0, 'max': 1000.0, 'description': 'Gap opening penalty'}),
                "gapextend": ('FLOAT', {'min': 0.0, 'max': 10.0, 'description': 'Gap extension penalty'}),
                "width": ('INT', {'min': 1, 'default': 16, 'description': 'Alignment width'}),
                "wordlen": ('INT', {'min': 3, 'default': 6, 'description': 'Word length for initial matching'}),
                "limitmatch": ('INT', {'min': 0, 'default': 0, 'description': 'Maximum match score (zero for no limit)'}),
                "limitalign": ('INT', {'min': 0, 'default': 0, 'description': 'Maximum alignment length (zero for no limit)'}),
                "lowmatch": ('INT', {'min': 0, 'default': 0, 'description': 'Minimum match score (zero for no limit)'}),
                "lowalign": ('INT', {'min': 0, 'default': 0, 'description': 'Minimum alignment length (zero for no limit)'}),
                'datafile': ("FILE", {"description": 'Matrix file'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['wordfinder']
        for name in cls.PATH_INPUTS:
            value = inputs.get(name)
            if value in (None, ""):
                continue
            text = str(value)
            command.extend([f"-{name}", text])
        output_dir = cls.output_dir(inputs)
        graph_flag = None
        # A stdout-only program has no output qualifier at all; its planned file
        # is filled by the executor's stdout capture instead.
        declared: list[str] = [] if False else list(['outfile', 'errfile'])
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
