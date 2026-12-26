"""EMBOSS emowse: Search protein sequences by digest fragment molecular weight.

Generated from the suite's own ACD definition for emowse in the pinned
emboss==6.6.0 image. ACD SHA-256: 27d1f8e32dc05b46830d85b7ecce1f1d0595ed7340348ef033db3464d72734e5

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossEmowseNode(EmbossBase):
    """Search protein sequences by digest fragment molecular weight"""

    NODE_ID = 'emboss_emowse'
    DISPLAY_NAME = 'EMBOSS emowse'
    CATEGORY = "emboss"
    DESCRIPTION = 'Search protein sequences by digest fragment molecular weight'
    SEARCH_ALIASES = ["emboss", 'emowse']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('outfile',)
    OUTPUT_FILENAMES = ('outfile.out',)
    REQUIRED_EXECUTABLES = ['emowse']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-limits'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/emowse.html"
    PATH_INPUTS = ('sequence', 'infile', 'mwdata', 'frequencies')
    REQUIRED_PATH_INPUTS = ('sequence', 'infile')
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/emowse',
        "topics": [{'uri': 'http://edamontology.org/topic_0157', 'label': 'Sequence composition analysis'}, {'uri': 'http://edamontology.org/topic_0767', 'label': 'Protein and peptide identification'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0355', 'label': 'Sequence database search (by molecular weight)'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
                'infile': ("FILE", {"description": 'Peptide molecular weight values file'}),
            },
            "optional": {
                "weight": ('INT', {'default': 0, 'description': 'Whole sequence molwt'}),
                "mono": ('BOOLEAN', {'default': False, 'description': 'Use monoisotopic weights'}),
                "enzyme": ('STRING', {'options': ['1', '2', '3', '4', '5', '6', '7', '8'], 'option_labels': {'1': 'Trypsin', '2': 'Lys-C', '3': 'Arg-C', '4': 'Asp-N', '5': 'V8-bicarb', '6': 'V8-phosph', '7': 'Chymotrypsin', '8': 'CNBr'}, 'default': '1', 'description': 'Enzyme or reagent. Values: 1 = Trypsin, 2 = Lys-C, 3 = Arg-C, 4 = Asp-N, 5 = V8-bicarb, 6 = V8-phosph, 7 = Chymotrypsin, 8 = CNBr. Take the one the protein was cut with: with another the masses do not fit'}),
                "pcrange": ('INT', {'min': 0, 'max': 75, 'default': 25, 'description': 'Allowed whole sequence weight variability'}),
                "tolerance": ('FLOAT', {'min': 0.1, 'max': 1.0, 'default': 0.1, 'description': 'Tolerance'}),
                "partials": ('FLOAT', {'min': 0.1, 'max': 1.0, 'default': 0.4, 'description': 'Partials factor'}),
                'mwdata': ("FILE", {"description": 'Molecular weights data file'}),
                'frequencies': ("FILE", {"description": 'Amino acid frequencies data file'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['emowse']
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
