"""Texts that nodes of several portions share."""

from __future__ import annotations

GENETIC_CODE = {
    "note": "NCBI Taxonomy names the code of every organism (11 for most bacteria); a wrong one gives a wrong "
            "translation without an error",
}
# The ACD counts 1 to 4 as a number of selections; the fourth value is "N- or
# C-terminus", so the four are one choice, not a list.
RAGGED_ENDS = {
    "options": ["1", "2", "3", "4"],
    "option_labels": {"1": "Neither", "2": "N-terminus", "3": "C-terminus", "4": "N- or C-terminus"},
    "description": "Which ends of a peptide may be ragged, that is cut somewhere else than the enzyme cuts. Leave 1 "
                   "to get only peptides that the enzyme makes",
}
