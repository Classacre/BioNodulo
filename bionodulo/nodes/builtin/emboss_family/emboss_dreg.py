"""EMBOSS dreg: Regular expression search of nucleotide sequence(s).

Generated from the suite's own ACD definition for dreg in the pinned
emboss==6.6.0 image. ACD SHA-256: c0abe6b3da978af8e291289f5ec073cd2703cea679aac6d98e64866e00088d50

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossDregNode(EmbossBase):
    """Regular expression search of nucleotide sequence(s)"""

    NODE_ID = 'emboss_dreg'
    DISPLAY_NAME = 'EMBOSS dreg'
    CATEGORY = "emboss"
    DESCRIPTION = 'Regular expression search of nucleotide sequence(s)'
    SEARCH_ALIASES = ["emboss", 'dreg']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('outfile',)
    OUTPUT_FILENAMES = ('outfile.txt',)
    REQUIRED_EXECUTABLES = ['dreg']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-pattern'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/dreg.html"
    PATH_INPUTS = ('sequence', 'pattern')
    REQUIRED_PATH_INPUTS = ('sequence', 'pattern')
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/dreg',
        "topics": [{'uri': 'http://edamontology.org/topic_0158', 'label': 'Sequence motifs'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0415', 'label': 'Nucleic acid feature prediction'}, {'uri': 'http://edamontology.org/operation_0347', 'label': 'Sequence database search (by motif or pattern)'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
                'pattern': ("FILE", {"description": 'File holding the regular expression to search for; the expression is read from the file, not typed in this field'}),
            },
            "optional": {

            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['dreg']
        for name in cls.PATH_INPUTS:
            value = inputs.get(name)
            if value in (None, ""):
                continue
            text = str(value)
            if name in ('pattern',) and not text.startswith("@"):
                text = "@" + text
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
