"""EMBOSS polydot: Draw dotplots for all-against-all comparison of a sequence set.

Generated from the suite's own ACD definition for polydot in the pinned
emboss==6.6.0 image. ACD SHA-256: 9c59c699d2306b99cb3827954aaddef6107153fc4387925236124443ab5648e3

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossPolydotNode(EmbossBase):
    """Draw dotplots for all-against-all comparison of a sequence set"""

    NODE_ID = 'emboss_polydot'
    DISPLAY_NAME = 'EMBOSS polydot'
    CATEGORY = "emboss"
    DESCRIPTION = 'Draw dotplots for all-against-all comparison of a sequence set'
    SEARCH_ALIASES = ["emboss", 'polydot']
    RETURN_TYPES = ('FILE', 'FILE')
    RETURN_NAMES = ('outfeat', 'graph')
    OUTPUT_FILENAMES = ('outfeat.out', 'graph.1.png')
    REQUIRED_EXECUTABLES = ['polydot']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-graph'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/polydot.html"
    PATH_INPUTS = ('sequences',)
    REQUIRED_PATH_INPUTS = ('sequences',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/polydot',
        "topics": [{'uri': 'http://edamontology.org/topic_0159', 'label': 'Sequence comparison'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0490', 'label': 'Dotplot plotting'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequences': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "wordsize": ('INT', {'min': 2, 'default': 6, 'description': 'Word size'}),
                "gap": ('INT', {'min': 0, 'default': 10, 'description': 'Gap (in residues) between dotplots'}),
                "boxit": ('BOOLEAN', {'default': True, 'description': 'Draw a box around each dotplot'}),
                "dumpfeat": ('STRING', {'options': ['Y', 'N'], 'default': 'N', 'description': 'Dump all matches as feature files. The feature file stays empty unless this is Y'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def REQUIRED_OUTPUT_PATHS(cls, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
        """The files that must be there. One the settings may leave out, such as a plot, is not."""
        return [path for path in outputs if path.name not in ('graph.1.png',)]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['polydot']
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
        declared: list[str] = [] if False else list(['outfeat', 'graph'])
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
