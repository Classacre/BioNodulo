"""EMBOSS digest: Report on protein cleavage sites. Runs pepdigest, the new name of EMBOSS digest.

Generated from the suite's own ACD definition for digest in the pinned
emboss==6.6.0 image. ACD SHA-256: 862260262337518749ed38badc99822a18d15371f4961e5058e4f0490fcfe2a6

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossDigestNode(EmbossBase):
    """Report on protein cleavage sites. Runs pepdigest, the new name of EMBOSS digest"""

    NODE_ID = 'emboss_digest'
    DISPLAY_NAME = 'EMBOSS digest'
    CATEGORY = "emboss"
    DESCRIPTION = 'Report on protein cleavage sites. Runs pepdigest, the new name of EMBOSS digest'
    SEARCH_ALIASES = ["emboss", 'digest']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('outfile',)
    OUTPUT_FILENAMES = ('outfile.txt',)
    REQUIRED_EXECUTABLES = ['pepdigest']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/pepdigest.html"
    PATH_INPUTS = ('seqall', 'mwdata')
    REQUIRED_PATH_INPUTS = ('seqall',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/digest',
        "topics": [{'uri': 'http://edamontology.org/topic_0141', 'label': 'Protein cleavage sites and proteolysis'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0422', 'label': 'Protein cleavage site prediction'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'seqall': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "menu": ('STRING', {'options': ['1', '2', '3', '4', '5', '6', '7', '8'], 'option_labels': {'1': 'Trypsin', '2': 'Lys-C', '3': 'Arg-C', '4': 'Asp-N', '5': 'V8-bicarb', '6': 'V8-phosph', '7': 'Chymotrypsin', '8': 'CNBr'}, 'default': '1', 'description': 'Select number. Values: 1 = Trypsin, 2 = Lys-C, 3 = Arg-C, 4 = Asp-N, 5 = V8-bicarb, 6 = V8-phosph, 7 = Chymotrypsin, 8 = CNBr. Take the enzyme you cut the protein with, or mean to'}),
                "mono": ('BOOLEAN', {'default': False, 'description': 'Use monoisotopic weights'}),
                "unfavoured": ('BOOLEAN', {'description': 'Allow unfavoured cuts'}),
                "ragging": ('BOOLEAN', {'description': 'Allow ragging'}),
                "termini": ('STRING', {'options': ['1', '2', '3', '4'], 'option_labels': {'1': 'Neither', '2': 'N-terminus', '3': 'C-terminus', '4': 'N- or C-terminus'}, 'default': '1', 'description': 'Which ends of a peptide may be ragged, that is cut somewhere else than the enzyme cuts. Leave 1 to get only peptides that the enzyme makes'}),
                "overlap": ('BOOLEAN', {'description': 'Show overlapping partials'}),
                "allpartials": ('BOOLEAN', {'description': 'Show all partials'}),
                'mwdata': ("FILE", {"description": 'Molecular weights data file'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['pepdigest']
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
