"""Corrections for the TaxonKit nodes. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

_TAXONOMY = {
    "path": "folder",
    "description": "folder with nodes.dmp, names.dmp, merged.dmp and delnodes.dmp of the NCBI taxonomy. Needed unless the "
                   "machine has them in ~/.taxonkit or TAXONKIT_DB names their folder",
}

CORRECTIONS: dict[str, dict[str, Any]] = {
    "taxonkit_cami_filter": {
        # cmd/cami-filter.go reads the column of RANK from it; the help says taxid.
        "inputs": {"data_dir": _TAXONOMY, "field_rank": {"description": "column of RANK, counted from 1. Columns stand between tabs"},
                   "field_taxid": {"description": "column of the taxid, counted from 1. Columns stand between tabs"},
                   "field_taxpath": {"description": "column of TAXPATH, counted from 1. Columns stand between tabs"},
                   "field_taxpathsn": {"description": "column of TAXPATHSN, counted from 1. Columns stand between tabs"},
                   "field_percentage": {"description": "column of PERCENTAGE, counted from 1. Columns stand between tabs"}},
        "cache": "0.20.0-columns",
        "members": """
            FILES_IN_TEXT = {"taxids_file": "list"}
            COLUMN_INPUTS = ("field_taxid", "field_rank", "field_taxpath", "field_taxpathsn", "field_percentage")
            NOT_ROWS = (b"#", b"@")
            PACKED_TABLES = ("input", "taxids_file")
        """,
    },
    "taxonkit_create_taxdump": {
        "inputs": {
            "out_dir": {
                "description": "name of the folder the taxonomy is written to, inside the step's own folder. "
                               "Empty means taxdump",
                "passed": False,
            },
            "data_dir": {
                "no_effect": "create-taxdump does not read a data directory; name the previous taxonomy in old_taxdump_dir",
            },
        },
        # cmd/create-taxdump.go writes only into --out-dir and never reads --out-file.
        "output": {"file": "taxdump/nodes.dmp", "from": "--out-dir"},
        "more_outputs": ({"name": "taxdump", "file": "taxdump", "from": None, "type": "DIRECTORY"},),
        "extra": """
            command[-1] = str(output_dir / str(inputs.get("out_dir") or "taxdump"))
        """,
        "members": """
            @classmethod
            def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
                folder = Path(output_dir) / cls.NODE_ID / str(inputs.get("out_dir") or "taxdump")
                folder.parent.mkdir(parents=True, exist_ok=True)
                return [folder / "nodes.dmp", folder]
        """,
    },
    "taxonkit_filter": {
        "inputs": {
            "data_dir": _TAXONOMY,
            "taxid_field": {"description": "column of the taxid, counted from 1. Columns stand between tabs"},
            "list_order": {"description": "return a list of the user-defined rank order instead of TaxIds"},
            "list_ranks": {"description": "return a list of the ranks in the taxonomy database instead of TaxIds"},
            "black_list": {"description": "comma list of ranks to discard, e.g. no rank,clade"},
        },
        # The help shows options as the example; in this field they would be one value the tool cannot read.
        "check": """
            if str(inputs.get("black_list") or "").lstrip().startswith("-"):
                return "Input 'black_list' is a comma list of rank names, not options; write no rank,clade"
        """,
        # With one of the two lists cmd/filter.go prints to stdout and never opens the out file.
        "output": {"from": "stdout"},
        "cache": "0.20.0-columns",
        "members": """
            COLUMN_INPUTS = ("taxid_field",)
            READS_NO_ROWS = ("list_order", "list_ranks")
        """,
    },
    "taxonkit_lca": {
        "inputs": {"data_dir": _TAXONOMY, "taxids_field": {"description": "column of the taxids, counted from 1. Columns stand between tabs"}},
        "cache": "0.20.0-columns",
        "members": 'COLUMN_INPUTS = ("taxids_field",)',
    },
    "taxonkit_lineage": {
        "inputs": {"data_dir": _TAXONOMY, "taxid_field": {"description": "column of the taxid, counted from 1. Columns stand between tabs"}},
        "cache": "0.20.0-columns",
        "members": 'COLUMN_INPUTS = ("taxid_field",)',
    },
    "taxonkit_list": {
        "inputs": {
            "data_dir": _TAXONOMY,
            "indent": {
                "description": "indent of each level; empty means two spaces, none means no indent (a flat list)",
                "passed": False,
            },
        },
        # The editor gives an emptied field its default again, so no indent needs a word.
        "extra": """
            indent = str(inputs.get("indent") or "  ")
            if indent != "  ":
                command.extend(["--indent", "" if indent == "none" else indent])
        """,
        "cache": "0.20.0-none",
    },
    "taxonkit_reformat": {
        "inputs": {
            "data_dir": _TAXONOMY,
            "miss_rank_repl_prefix": {
                "description": "prefix for estimated taxon names; empty means 'unclassified ', none means no prefix",
                "passed": False,
            },
            "miss_rank_repl_suffix": {
                "description": "suffix for estimated taxon names; empty means rank, which adds the name of the rank. "
                               "none means no suffix",
                "passed": False,
            },
        },
        # The tool takes an empty value for none, but an emptied field means the default here.
        "extra": """
            for name, default in (("miss_rank_repl_prefix", "unclassified "), ("miss_rank_repl_suffix", "rank")):
                value = inputs.get(name)
                if value not in (None, "", default):
                    command.extend([f"--{name.replace('_', '-')}", "" if value == "none" else str(value)])
        """,
        "cache": "0.20.0-none",
    },
    "taxonkit_reformat2": {
        "inputs": {"data_dir": _TAXONOMY},
        "cache": "0.20.0-ranks",
    },
}
