"""EMBOSS listor: Write a list file of two sets of sequences combined with OR, AND, XOR or NOT.

Generated from the suite's own ACD definition for listor in the pinned
emboss==6.6.0 image. ACD SHA-256: f5a9f7f60e98dfd215209d6d53039be8b80fab7e102e82036e163eda035f77bd

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossListorNode(EmbossBase):
    """Write a list file of two sets of sequences combined with OR, AND, XOR or NOT"""

    NODE_ID = 'emboss_listor'
    DISPLAY_NAME = 'EMBOSS listor'
    CATEGORY = "emboss"
    DESCRIPTION = 'Write a list file of two sets of sequences combined with OR, AND, XOR or NOT'
    SEARCH_ALIASES = ["emboss", 'listor']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('outfile',)
    OUTPUT_FILENAMES = ('outfile.out',)
    REQUIRED_EXECUTABLES = ['listor']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/listor.html"
    PATH_INPUTS = ('firstsequences', 'secondsequences')
    REQUIRED_PATH_INPUTS = ('firstsequences', 'secondsequences')
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/listor',
        "topics": [{'uri': 'http://edamontology.org/topic_0091', 'label': 'Data handling'}],
        "operations": [{'uri': 'http://edamontology.org/operation_2120', 'label': 'Listfile processing'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'firstsequences': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
                'secondsequences': ((("FASTA", "FILE")), {"description": 'Input file'}),
            },
            "optional": {
                "operator": ('STRING', {'options': ['OR', 'AND', 'XOR', 'NOT'], 'option_labels': {'OR': 'OR - merger of both sets', 'AND': 'AND - only those in both sets', 'XOR': 'XOR - only those not in both sets', 'NOT': 'NOT - those of the first set that are not in the second'}, 'default': 'OR', 'description': 'Enter the logical operator to combine the sequences. Values: OR = OR - merger of both sets, AND = AND - only those in both sets, XOR = XOR - only those not in both sets, NOT = NOT - those of the first set that are not in the second'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['listor']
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
        declared: list[str] = [] if False else list(['outfile'])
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
