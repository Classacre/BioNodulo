"""Corrections for the EMBOSS nodes eprimer32 to mwfilter (portion emboss-2).

The entries are listed in the docstring of ``scripts/emboss_corrections``.
"""

from __future__ import annotations

CORRECTIONS: dict[str, dict] = {
    "emboss_eprimer32": {
        "inputs": {
            # The ACD writes the range of the three formulas as minimum 0 and
            # maximum 2, which reads as a number of selections; only one formula
            # is applied.
            "scorrection": {
                "options": ["0", "1", "2"],
                "description": "Salt correction formula. Values: 0 = Schildkraut and Lifson, 1 = SantaLucia, 2 = Owczarzy et al",
            },
        },
    },
    "emboss_inforesidue": {
        "inputs": {
            "aadata": {
                "required": False,
                "note": "Left empty, the table that comes with EMBOSS (Eamino.dat) is used",
            },
        },
    },
}
