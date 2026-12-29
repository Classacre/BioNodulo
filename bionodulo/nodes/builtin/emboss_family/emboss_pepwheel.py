"""EMBOSS pepwheel: Draw a helical wheel diagram for a protein sequence.

Generated from the suite's own ACD definition for pepwheel in the pinned
emboss==6.6.0 image. ACD SHA-256: 9e5b296277869eba575ad877edead38fd84ac35650426aea050eb0c2cfceb7cf

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossPepwheelNode(EmbossBase):
    """Draw a helical wheel diagram for a protein sequence"""

    NODE_ID = 'emboss_pepwheel'
    DISPLAY_NAME = 'EMBOSS pepwheel'
    CATEGORY = "emboss"
    DESCRIPTION = 'Draw a helical wheel diagram for a protein sequence'
    SEARCH_ALIASES = ["emboss", 'pepwheel']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('graph',)
    OUTPUT_FILENAMES = ('graph.1.png',)
    REQUIRED_EXECUTABLES = ['pepwheel']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/pepwheel.html"
    PATH_INPUTS = ('sequence',)
    REQUIRED_PATH_INPUTS = ('sequence',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/pepwheel',
        "topics": [{'uri': 'http://edamontology.org/topic_0092', 'label': 'Data visualisation'}, {'uri': 'http://edamontology.org/topic_0694', 'label': 'Protein secondary structure'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0569', 'label': 'Protein secondary structure rendering'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "wheel": ('BOOLEAN', {'default': True, 'description': 'Plot the wheel'}),
                "steps": ('INT', {'min': 2, 'max': 100, 'default': 18, 'description': 'Number of steps'}),
                "turns": ('INT', {'min': 1, 'max': 100, 'default': 5, 'description': 'Number of turns'}),
                "amphipathic": ('STRING', {'options': ['Y', 'N'], 'description': 'Mark the amphipathic residues. Y replaces the squares, diamonds and octagons below by the amphipathic set'}),
                "squares": ('STRING', {'default': 'ILVM', 'description': 'Mark as squares'}),
                "diamonds": ('STRING', {'default': 'DENQST', 'description': 'Mark as diamonds'}),
                "octags": ('STRING', {'default': 'HKR', 'description': 'Mark as octagons'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['pepwheel']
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
        return command
