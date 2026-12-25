"""EMBOSS pepnet: Draw a helical net for a protein sequence.

Generated from the suite's own ACD definition for pepnet in the pinned
emboss==6.6.0 image. ACD SHA-256: 72a432bc91a88d40da8314732032f705461238760b802efaea4bf39a42e65334

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossPepnetNode(EmbossBase):
    """Draw a helical net for a protein sequence"""

    NODE_ID = 'emboss_pepnet'
    DISPLAY_NAME = 'EMBOSS pepnet'
    CATEGORY = "emboss"
    DESCRIPTION = 'Draw a helical net for a protein sequence'
    SEARCH_ALIASES = ["emboss", 'pepnet']
    RETURN_TYPES = ('FILE', 'DIRECTORY')
    RETURN_NAMES = ('graph', 'pages')
    OUTPUT_FILENAMES = ('pages/graph.1.png', 'pages')
    REQUIRED_EXECUTABLES = ['pepnet']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-pages'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/pepnet.html"
    PATH_INPUTS = ('sequence',)
    REQUIRED_PATH_INPUTS = ('sequence',)
    OUTPUT_FOLDERS = ('pages',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/pepnet',
        "topics": [{'uri': 'http://edamontology.org/topic_0137', 'label': 'Protein hydropathy'}, {'uri': 'http://edamontology.org/topic_0092', 'label': 'Data visualisation'}, {'uri': 'http://edamontology.org/topic_0694', 'label': 'Protein secondary structure'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0569', 'label': 'Protein secondary structure rendering'}, {'uri': 'http://edamontology.org/operation_0401', 'label': 'Protein hydropathy calculation (from sequence)'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "amphipathic": ('STRING', {'options': ['Y', 'N'], 'description': 'Mark the amphipathic residues. Y replaces the squares, diamonds and octagons below by the amphipathic set'}),
                "squares": ('STRING', {'default': 'ILVM', 'description': 'Mark as squares'}),
                "diamonds": ('STRING', {'default': 'DENQST', 'description': 'Mark as diamonds'}),
                "octags": ('STRING', {'default': 'HKR', 'description': 'Mark as octagons'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Put a prepared data file where the program looks, and make the folder it writes into."""
        folder = cls.output_dir(inputs)
        for name in cls.OUTPUT_FOLDERS:
            (folder / name).mkdir(parents=True, exist_ok=True)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['pepnet']
        for name in cls.PATH_INPUTS:
            value = inputs.get(name)
            if value in (None, ""):
                continue
            text = str(value)
            command.extend([f"-{name}", text])
        output_dir = cls.output_dir(inputs)
        graph_flag = 'graph'
        graph_base = 'pages/graph'
        # A stdout-only program has no output qualifier at all; its planned file
        # is filled by the executor's stdout capture instead.
        declared: list[str] = [] if False else list(['graph'])
        for index, flag in enumerate(declared):
            if flag == graph_flag:
                command.extend([f"-{flag}", "png", "-goutfile", str(output_dir / graph_base)])
            else:
                command.extend([f"-{flag}", str(output_dir / cls.OUTPUT_FILENAMES[index])])
        # Request the plot even when it is not a required output, so EMBOSS does
        # not fall back to an interactive device and hang.
        if graph_flag and graph_flag not in declared:
            command.extend([f"-{graph_flag}", "png", "-goutfile", str(output_dir / graph_base)])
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
