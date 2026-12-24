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
}
