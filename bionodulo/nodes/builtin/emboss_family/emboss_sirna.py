"""EMBOSS sirna: Find siRNA duplexes in mRNA.

Generated from the suite's own ACD definition for sirna in the pinned
emboss==6.6.0 image. ACD SHA-256: ef3397485b3a5685219ef1da8eecf5017fa3eaba839c4eeb5d288cfbd9a447f8

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossSirnaNode(EmbossBase):
    """Find siRNA duplexes in mRNA"""

    NODE_ID = 'emboss_sirna'
    DISPLAY_NAME = 'EMBOSS sirna'
    CATEGORY = "emboss"
    DESCRIPTION = 'Find siRNA duplexes in mRNA'
    SEARCH_ALIASES = ["emboss", 'sirna']
    RETURN_TYPES = ('FILE', 'FILE')
    RETURN_NAMES = ('outfile', 'outseq')
    OUTPUT_FILENAMES = ('outfile.txt', 'outseq.out')
    REQUIRED_EXECUTABLES = ['sirna']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-context'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/sirna.html"
    PATH_INPUTS = ('sequence',)
    REQUIRED_PATH_INPUTS = ('sequence',)
    OPTION_NAMES = {'show_context': 'context'}
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/sirna',
        "topics": [{'uri': 'http://edamontology.org/topic_0747', 'label': 'Nucleic acid sites and features'}, {'uri': 'http://edamontology.org/topic_3060', 'label': 'Regulatory RNA'}, {'uri': 'http://edamontology.org/topic_0097', 'label': 'Nucleic acid structure analysis'}],
        "operations": [{'uri': 'http://edamontology.org/operation_2008', 'label': 'siRNA duplex prediction'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'mRNA sequence to scan, one record per file: with more than one the program stops after the first'}),
            },
            "optional": {
                "poliii": ('BOOLEAN', {'default': False, 'description': 'Select probes for Pol III expression vectors'}),
                "aa": ('BOOLEAN', {'default': False, 'description': 'Select only regions that start with AA'}),
                "tt": ('BOOLEAN', {'default': False, 'description': 'Select only regions that end with TT'}),
                "polybase": ('BOOLEAN', {'default': True, 'description': 'Allow regions with 4 repeats of a base'}),
                "show_context": ('BOOLEAN', {'default': False, 'description': 'Show the two bases before the output 21 base probe. The program calls this option -context'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['sirna']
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
        declared: list[str] = [] if False else list(['outfile', 'outseq'])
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
                    command.extend([f"-{cls.OPTION_NAMES.get(name, name)}", "Y" if value else "N"])
                    continue
                if value == default:
                    continue
                command.extend([f"-{cls.OPTION_NAMES.get(name, name)}", str(value)])
        # EMBOSS prompts for confirmation on some programs; -auto makes it
        # non-interactive, which is required in a batch runner.
        command.append("-auto")
        return command
