"""Corrections for the EMBOSS nodes aaindexextract to eprimer3 (portion emboss-1).

The entries are listed in the docstring of ``scripts/emboss_corrections``.
"""

from __future__ import annotations

CORRECTIONS: dict[str, dict] = {
    "emboss_cai": {
        "inputs": {
            "cfile": {
                "description": "Reference codon usage table; left empty, yeast (Eyeast_cai.cut) is used",
            },
        },
    },
    "emboss_compseq": {
        "inputs": {
            "word": {
                "max": 6,
                "note": "At most 6 for nucleotide and 4 for protein sequences; a larger size is cut back by the tool",
            },
        },
    },
    "emboss_digest": {
        "inputs": {
            # The ACD counts 1 to 4 as a number of selections; the fourth value is
            # "N- or C-terminus", so the four are one choice, not a list.
            "termini": {
                "options": ["1", "2", "3", "4"],
                "description": "Which terminal residues may be ragged. Values: 1 = none, 2 = N-terminus, 3 = C-terminus, 4 = N- or C-terminus",
            },
        },
    },
    "emboss_dreg": {
        "inputs": {
            "pattern": {
                "description": "File holding the regular expression to search for; the expression is read from the file, not typed in this field",
            },
        },
    },
}
