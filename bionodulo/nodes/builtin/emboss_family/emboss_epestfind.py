"""EMBOSS epestfind: Find PEST motifs as potential proteolytic cleavage sites.

Generated from the suite's own ACD definition for epestfind in the pinned
emboss==6.6.0 image. ACD SHA-256: eb1a5d908546a372c1171e2ad571d9f2c5fe1551bb641b8ab30a5ebbad1ffb1b

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossEpestfindNode(EmbossBase):
    """Find PEST motifs as potential proteolytic cleavage sites"""

    NODE_ID = 'emboss_epestfind'
    DISPLAY_NAME = 'EMBOSS epestfind'
    CATEGORY = "emboss"
    DESCRIPTION = 'Find PEST motifs as potential proteolytic cleavage sites'
    SEARCH_ALIASES = ["emboss", 'epestfind']
    RETURN_TYPES = ('FILE', 'FILE')
    RETURN_NAMES = ('outfile', 'graph')
    OUTPUT_FILENAMES = ('outfile.out', 'graph.1.png')
    REQUIRED_EXECUTABLES = ['epestfind']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-limits-graph'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/epestfind.html"
    PATH_INPUTS = ('sequence', 'mwdata')
    REQUIRED_PATH_INPUTS = ('sequence',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/epestfind',
        "topics": [{'uri': 'http://edamontology.org/topic_0158', 'label': 'Sequence motifs'}, {'uri': 'http://edamontology.org/topic_0767', 'label': 'Protein and peptide identification'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0422', 'label': 'Protein cleavage site prediction'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "window": ('INT', {'min': 2, 'default': 10, 'description': 'Window length'}),
                "order": ('STRING', {'options': ['length', 'position', 'score'], 'default': 'score', 'description': 'Sort order of results'}),
                "threshold": ('FLOAT', {'min': -55.0, 'max': 55.0, 'default': 5.0, 'description': 'Threshold score'}),
                "mono": ('BOOLEAN', {'default': False, 'description': 'Use monoisotopic weights'}),
                "potential": ('BOOLEAN', {'default': True, 'description': 'Display potential PEST motifs'}),
                "poor": ('BOOLEAN', {'default': True, 'description': 'Display poor PEST motifs'}),
                "invalid": ('BOOLEAN', {'default': False, 'description': 'Display invalid PEST motifs'}),
                "map": ('BOOLEAN', {'default': True, 'description': 'Display PEST motifs map'}),
                'mwdata': ("FILE", {"description": 'Molecular weights data file'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def REQUIRED_OUTPUT_PATHS(cls, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
        """The files that must be there. One the settings may leave out, such as a plot, is not."""
        return [path for path in outputs if path.name not in ('graph.1.png',)]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['epestfind']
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
