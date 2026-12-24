"""Corrections for the TaxonKit nodes. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

_TAXONOMY = {
    "path": "folder",
    "description": "folder with nodes.dmp, names.dmp, merged.dmp and delnodes.dmp of the NCBI taxonomy. Needed unless the "
                   "machine has them in ~/.taxonkit or TAXONKIT_DB names their folder",
}

CORRECTIONS: dict[str, dict[str, Any]] = {
    "taxonkit_cami_filter": {
        "inputs": {"data_dir": _TAXONOMY},
        "cache": "0.20.0-ranks",
    },
    "taxonkit_filter": {
        "inputs": {
            "data_dir": _TAXONOMY,
            "list_order": {"description": "return a list of the user-defined rank order instead of TaxIds"},
            "list_ranks": {"description": "return a list of the ranks in the taxonomy database instead of TaxIds"},
        },
        # With one of the two lists cmd/filter.go prints to stdout and never opens the out file.
        "output": {"from": "stdout"},
    },
    "taxonkit_lca": {
        "inputs": {"data_dir": _TAXONOMY},
    },
    "taxonkit_lineage": {
        "inputs": {"data_dir": _TAXONOMY},
    },
    "taxonkit_list": {
        "inputs": {"data_dir": _TAXONOMY},
    },
    "taxonkit_reformat": {
        "inputs": {"data_dir": _TAXONOMY},
    },
    "taxonkit_reformat2": {
        "inputs": {"data_dir": _TAXONOMY},
        "cache": "0.20.0-ranks",
    },
}
