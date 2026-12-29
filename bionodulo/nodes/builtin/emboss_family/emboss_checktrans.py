"""EMBOSS checktrans: Report STOP codons and ORF statistics of a protein.

Generated from the suite's own ACD definition for checktrans in the pinned
emboss==6.6.0 image. ACD SHA-256: 9f409d5bf898586463dec74351eac1e00e05988af5ca6fe15f4200b8ebcfc89b

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossChecktransNode(EmbossBase):
    """Report STOP codons and ORF statistics of a protein"""

    NODE_ID = 'emboss_checktrans'
    DISPLAY_NAME = 'EMBOSS checktrans'
    CATEGORY = "emboss"
    DESCRIPTION = 'Report STOP codons and ORF statistics of a protein'
    SEARCH_ALIASES = ["emboss", 'checktrans']
    RETURN_TYPES = ('FILE', 'FILE', 'FILE')
    RETURN_NAMES = ('outfile', 'outseq', 'outfeat')
    OUTPUT_FILENAMES = ('outfile.out', 'outseq.out', 'outfeat.out')
    REQUIRED_EXECUTABLES = ['checktrans']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/checktrans.html"
    PATH_INPUTS = ('sequence',)
    REQUIRED_PATH_INPUTS = ('sequence',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/checktrans',
        "topics": [{'uri': 'http://edamontology.org/topic_0109', 'label': 'Gene finding'}, {'uri': 'http://edamontology.org/topic_0108', 'label': 'Translation'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0436', 'label': 'Coding region prediction'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "orfml": ('INT', {'min': 1, 'default': 100, 'description': 'Minimum ORF Length to report'}),
                "addlast": ('BOOLEAN', {'default': True, 'description': 'Force the sequence to end with an asterisk'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['checktrans']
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
        declared: list[str] = [] if False else list(['outfile', 'outseq', 'outfeat'])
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
