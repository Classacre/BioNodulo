"""EMBOSS msbar: Mutate a sequence.

Generated from the suite's own ACD definition for msbar in the pinned
emboss==6.6.0 image. ACD SHA-256: a7d0b0aea98ded9e628f178bb6b44f1b8edf493ab9cbf83432f253eb8be5ae3c

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossMsbarNode(EmbossBase):
    """Mutate a sequence"""

    NODE_ID = 'emboss_msbar'
    DISPLAY_NAME = 'EMBOSS msbar'
    CATEGORY = "emboss"
    DESCRIPTION = 'Mutate a sequence'
    SEARCH_ALIASES = ["emboss", 'msbar']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('outseq',)
    OUTPUT_FILENAMES = ('outseq.out',)
    REQUIRED_EXECUTABLES = ['msbar']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/msbar.html"
    PATH_INPUTS = ('sequence', 'othersequence')
    REQUIRED_PATH_INPUTS = ('sequence',)
    VALUE_LISTS = {'point': ('0', '1', '2', '3', '4', '5', '6'), 'block': ('0', '1', '2', '3', '4', '5', '6'), 'codon': ('0', '1', '2', '3', '4', '5', '6')}
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/msbar',
        "topics": [{'uri': 'http://edamontology.org/topic_0091', 'label': 'Data handling'}, {'uri': 'http://edamontology.org/topic_0199', 'label': 'Genetic variation'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0367', 'label': 'Sequence mutation and randomization'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "count": ('INT', {'min': 0, 'default': 1, 'description': 'Number of times to perform the mutation operations'}),
                "point": ('STRING', {'default': '0', 'description': 'Types of point mutations to perform. Values: 0 = None, 1 = Any of the following, 2 = Insertions, 3 = Deletions, 4 = Changes, 5 = Duplications, 6 = Moves; up to 4, comma separated'}),
                "block": ('STRING', {'default': '0', 'description': 'Types of block mutations to perform. Values: 0 = None, 1 = Any of the following, 2 = Insertions, 3 = Deletions, 4 = Changes, 5 = Duplications, 6 = Moves; up to 4, comma separated'}),
                "codon": ('STRING', {'default': '0', 'description': 'Types of codon mutations to perform. Values: 0 = None, 1 = Any of the following, 2 = Insertions, 3 = Deletions, 4 = Changes, 5 = Duplications, 6 = Moves; up to 4, comma separated'}),
                "inframe": ('BOOLEAN', {'default': False, 'description': "Do 'codon' and 'block' operations in frame"}),
                "minimum": ('INT', {'min': 0, 'default': 1, 'description': 'Minimum size for a block mutation'}),
                "maximum": ('INT', {'default': 10, 'description': 'Maximum size for a block mutation'}),
                'othersequence': ((("FASTA", "FILE")), {"description": 'Other sequences that the mutated result should not match'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        for name, choices in cls.VALUE_LISTS.items():
            given = inputs.get(name)
            if given in (None, ""):
                continue
            for part in str(given).split(","):
                part = part.strip()
                if part and part not in choices:
                    return f"{name}: '{part}' is not one of: " + ", ".join(choices)
        return super().VALIDATE_INPUTS(inputs)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['msbar']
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
        declared: list[str] = [] if False else list(['outseq'])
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
