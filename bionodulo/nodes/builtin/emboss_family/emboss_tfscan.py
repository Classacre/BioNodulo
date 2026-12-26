"""EMBOSS tfscan: Identify transcription factor binding sites in DNA sequences.

Generated from the suite's own ACD definition for tfscan in the pinned
emboss==6.6.0 image. ACD SHA-256: d161f47b1c112d30d74368964525228cc4d22dff0626d2a538dd16d6f2b3e1d6

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossTfscanNode(EmbossBase):
    """Identify transcription factor binding sites in DNA sequences"""

    NODE_ID = 'emboss_tfscan'
    DISPLAY_NAME = 'EMBOSS tfscan'
    CATEGORY = "emboss"
    DESCRIPTION = 'Identify transcription factor binding sites in DNA sequences'
    SEARCH_ALIASES = ["emboss", 'tfscan']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('outfile',)
    OUTPUT_FILENAMES = ('outfile.txt',)
    REQUIRED_EXECUTABLES = ['tfscan']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/tfscan.html"
    PATH_INPUTS = ('sequence', 'custom')
    REQUIRED_PATH_INPUTS = ('sequence',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/tfscan',
        "topics": [{'uri': 'http://edamontology.org/topic_0110', 'label': 'Transcription'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0445', 'label': 'Transcription factor binding site prediction'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "menu": ('STRING', {'options': ['F', 'I', 'P', 'V', 'O', 'C'], 'option_labels': {'F': 'fungi', 'I': 'insect', 'P': 'plant', 'V': 'vertebrate', 'O': 'other', 'C': 'Custom'}, 'default': 'V', 'description': 'Select class. Values: F = fungi, I = insect, P = plant, V = vertebrate, O = other, C = Custom. Take the group your sequence comes from. Classes F, I, P, V and O read a table that EMBOSS tfextract must have written into the environment; C reads the file below'}),
                "mismatch": ('INT', {'min': 0, 'default': 0, 'description': 'Number of mismatches'}),
                "minlength": ('INT', {'min': 1, 'default': 1, 'description': 'Display matches equal to or above this length'}),
                'custom': ("FILE", {"description": 'Transfac database data file (optional). Read only when the class is C'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if str(inputs.get("menu") or "").strip().upper() == "C" and not inputs.get("custom"):
            return "Class C (Custom) needs a Transfac database data file; give one or choose another class."
        return super().VALIDATE_INPUTS(inputs)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['tfscan']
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
