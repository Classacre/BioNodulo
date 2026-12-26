"""EMBOSS showalign: Display a multiple sequence alignment in pretty format.

Generated from the suite's own ACD definition for showalign in the pinned
emboss==6.6.0 image. ACD SHA-256: 503ecad94cc07958f4be84cef9032a1062bd7f37d3f17a14b47d0085c913b3a8

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossShowalignNode(EmbossBase):
    """Display a multiple sequence alignment in pretty format"""

    NODE_ID = 'emboss_showalign'
    DISPLAY_NAME = 'EMBOSS showalign'
    CATEGORY = "emboss"
    DESCRIPTION = 'Display a multiple sequence alignment in pretty format'
    SEARCH_ALIASES = ["emboss", 'showalign']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('outfile',)
    OUTPUT_FILENAMES = ('outfile.out',)
    REQUIRED_EXECUTABLES = ['showalign']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-limits'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/showalign.html"
    PATH_INPUTS = ('sequence', 'matrix')
    REQUIRED_PATH_INPUTS = ('sequence',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/showalign',
        "topics": [{'uri': 'http://edamontology.org/topic_0182', 'label': 'Sequence alignment'}, {'uri': 'http://edamontology.org/topic_0090', 'label': 'Data search and retrieval'}],
        "operations": [{'uri': 'http://edamontology.org/operation_2422', 'label': 'Data retrieval'}, {'uri': 'http://edamontology.org/operation_0564', 'label': 'Sequence rendering'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "refseq": ('STRING', {'default': '0', 'description': 'The number or the name of the reference sequence'}),
                "bottom": ('BOOLEAN', {'default': True, 'description': 'Display the reference sequence at the bottom'}),
                "show": ('STRING', {'options': ['A', 'I', 'N', 'S', 'D'], 'option_labels': {'A': 'All of the sequences', 'I': 'Identities between the sequences', 'N': 'Non-identities between the sequences', 'S': 'Similarities between the sequences', 'D': 'Dissimilarities between the sequences'}, 'default': 'N', 'description': 'What to show. Values: A = All of the sequences, I = Identities between the sequences, N = Non-identities between the sequences, S = Similarities between the sequences, D = Dissimilarities between the sequences. Except with A, a dot stands for a letter that is not shown; it is no gap'}),
                "order": ('STRING', {'options': ['I', 'A', 'S'], 'option_labels': {'I': 'Input order - no change', 'A': 'Alphabetical order of the names', 'S': 'Similarity to the reference sequence'}, 'default': 'I', 'description': 'Output order of the sequences. Values: I = Input order - no change, A = Alphabetical order of the names, S = Similarity to the reference sequence'}),
                "similarcase": ('BOOLEAN', {'default': True, 'description': 'Show similar residues in lower-case'}),
                "consensus": ('BOOLEAN', {'default': True, 'description': 'Display the consensus line'}),
                "uppercase": ('STRING', {'description': 'Regions to put in uppercase (eg: 4-57,78-94)'}),
                "number": ('BOOLEAN', {'default': True, 'description': 'Number the sequences'}),
                "ruler": ('BOOLEAN', {'default': True, 'description': 'Display ruler'}),
                "width": ('INT', {'min': 1, 'default': 60, 'description': 'Width of sequence to display'}),
                "margin": ('INT', {'min': -1, 'default': -1, 'description': 'Length of margin for sequence names'}),
                "html": ('BOOLEAN', {'default': False, 'description': 'Use HTML formatting'}),
                "highlight": ('STRING', {'description': 'Regions to colour in HTML (eg: 4-57 red 78-94 green)'}),
                "plurality": ('FLOAT', {'min': 0.0, 'max': 100.0, 'default': 50.0, 'description': 'Plurality check % for consensus'}),
                "setcase": ('FLOAT', {'description': 'Threshold above which the consensus is given in uppercase'}),
                "identity": ('FLOAT', {'min': 0.0, 'max': 100.0, 'default': 0.0, 'description': 'Required % of identities at a position for consensus'}),
                "gaps": ('BOOLEAN', {'default': True, 'description': 'Use gap characters in consensus'}),
                'matrix': ("FILE", {"description": 'Similarity scoring Matrix file'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['showalign']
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
