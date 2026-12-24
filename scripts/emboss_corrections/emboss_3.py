"""Corrections for the EMBOSS nodes oddcomp to showfeat (portion emboss-3).

The entries are listed in the docstring of ``scripts/emboss_corrections``.
"""

from __future__ import annotations

CORRECTIONS: dict[str, dict] = {
    "emboss_pepdigest": {
        "inputs": {
            # The ACD counts 1 to 4 as a number of selections; the fourth value is
            # "N- or C-terminus", so the four are one choice, not a list.
            "termini": {
                "options": ["1", "2", "3", "4"],
                "description": "Which terminal residues may be ragged. Values: 1 = none, 2 = N-terminus, 3 = C-terminus, 4 = N- or C-terminus",
            },
        },
    },
    "emboss_preg": {
        "inputs": {
            "pattern": {
                "description": "File holding the regular expression to search for; the expression is read from the file, not typed in this field",
            },
        },
    },
}
