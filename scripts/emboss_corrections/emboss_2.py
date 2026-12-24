"""Corrections for the EMBOSS nodes eprimer32 to mwfilter (portion emboss-2).

The entries are listed in the docstring of ``scripts/emboss_corrections``.
"""

from __future__ import annotations

CORRECTIONS: dict[str, dict] = {
    "emboss_inforesidue": {
        "inputs": {
            "aadata": {
                "required": False,
                "note": "Left empty, the table that comes with EMBOSS (Eamino.dat) is used",
            },
        },
    },
}
