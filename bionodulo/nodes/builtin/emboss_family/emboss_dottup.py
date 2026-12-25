"""EMBOSS dottup: Display a wordmatch dotplot of two sequences.

Generated from the suite's own ACD definition for dottup in the pinned
emboss==6.6.0 image. ACD SHA-256: 105956f3eb340f338fb02ddd7f9f9fb5cc7fbd31d403439e123f820f7731365f

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossDottupNode(EmbossBase):
    """Display a wordmatch dotplot of two sequences"""

    NODE_ID = 'emboss_dottup'
    DISPLAY_NAME = 'EMBOSS dottup'
    CATEGORY = "emboss"
    DESCRIPTION = 'Display a wordmatch dotplot of two sequences'
    SEARCH_ALIASES = ["emboss", 'dottup']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('graph',)
    OUTPUT_FILENAMES = ('graph.1.png',)
    REQUIRED_EXECUTABLES = ['dottup']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/dottup.html"
    PATH_INPUTS = ('asequence', 'bsequence')
    REQUIRED_PATH_INPUTS = ('asequence', 'bsequence')
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/dottup',
        "topics": [{'uri': 'http://edamontology.org/topic_0159', 'label': 'Sequence comparison'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0288', 'label': 'Sequence word comparison'}, {'uri': 'http://edamontology.org/operation_0490', 'label': 'Dotplot plotting'}],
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
                "wordsize": ('INT', {'min': 2, 'default': 10, 'description': 'Word size'}),
                "stretch": ('STRING', {'options': ['Y', 'N'], 'default': 'N', 'description': 'Y draws the plot stretched to fill the page instead of keeping the proportions of the sequences'}),
                "boxit": ('BOOLEAN', {'default': True, 'description': 'Draw a box around dotplot. Not used with stretch'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['dottup']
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
        declared: list[str] = [] if False else list(['graph'])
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
        if inputs.get("stretch") == "Y":
            command[command.index("-graph")] = "-xygraph"
        return command
