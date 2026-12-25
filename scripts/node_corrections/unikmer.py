"""Corrections for the UniKmer nodes. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

_KMERS = {"description": "Input k-mer file (.unik)"}
_CANONICAL = {"description": "Input k-mer file (.unik) made with 'canonical' on"}
_TAXONOMY = {
    "type": "DIRECTORY",
    "description": "Folder with nodes.dmp and merged.dmp of the NCBI taxonomy, for k-mers with TaxIds. Without it the tool "
                   "looks in ~/.unikmer or the folder UNIKMER_DB names",
}


def _kmer_file(command: str) -> dict[str, Any]:
    """The main output of a command that writes k-mers: unikmer only reads such a file when its name ends in .unik."""
    return {"output": {"file": f"unikmer_{command}.unik"}, "cache": "0.20.0-unik"}


# --genome takes several files with commas between them.
_GENOMES = 'FILES_IN_TEXT = {"genome": "list"}'

CORRECTIONS: dict[str, dict[str, Any]] = {
    "unikmer_common": {
        **_kmer_file("common"),
        "inputs": {
            "input": {"several": 2, "description": "Input k-mer files (.unik), two or more, all sorted"},
            "proportion": {"max": 1},
            "data_dir": _TAXONOMY,
        },
    },
    "unikmer_concat": {
        **_kmer_file("concat"),
        "inputs": {"input": {"several": 1, "description": "Input k-mer files (.unik), joined in this order"}},
    },
    "unikmer_count": {
        **_kmer_file("count"),
        "inputs": {
            "input": {"description": "Input FASTA/FASTQ file"},
            "kmer_len": {"required": True, "min": 1, "max": 64},
            "unique": {"note": "Ignored with linear"},
            "repeated": {"note": "Ignored with linear"},
            "parse_taxid": {"note": "Needs parse_taxid_regexp and, unless linear is on, the taxonomy of data_dir"},
            "parse_taxid_regexp": {"note": r"The TaxId stands in round brackets, such as taxid=(\d+)"},
            "data_dir": _TAXONOMY,
        },
        "rules": (
            ("only_one", "unique", "repeated"),
            ("only_one", "linear", "sort"),
            ("only_one", "taxid", "parse_taxid"),
            ("only_one", "minimizer_w", "syncmer_s"),
            ("needs", "parse_taxid", "parse_taxid_regexp"),
        ),
        "check": """
            if inputs.get("parse_taxid") and ")" not in str(inputs["parse_taxid_regexp"]).partition("(")[2][1:]:
                return (
                    f"Input 'parse_taxid_regexp' is {inputs['parse_taxid_regexp']}; put the part that matches the TaxId "
                    "in round brackets"
                )
        """,
    },
    "unikmer_decode": {
        "inputs": {
            "input": {"description": "Text file with one encoded k-mer (a whole number) per line"},
            "kmer_len": {"required": True, "min": 1, "max": 32},
        },
    },
    "unikmer_diff": {
        **_kmer_file("diff"),
        "arguments": ("input", "subtract"),
        "inputs": {
            "input": {"description": "K-mer file (.unik) to subtract from, sorted"},
            "subtract": {
                "type": "FILE", "several": 1, "description": "K-mer files (.unik) whose k-mers are taken out of the input",
            },
            "data_dir": _TAXONOMY,
        },
    },
    "unikmer_dump": {
        **_kmer_file("dump"),
        "inputs": {
            "input": {"description": "Text file with one k-mer per line, or k-mer and TaxId separated by a tab"},
            "hashed": {"note": "Needs kmer_len"},
            "kmer_len": {"note": "Only used with hashed"},
        },
        "rules": (("only_one", "canonical_only", "hash"), ("needs", "hashed", "kmer_len")),
    },
    "unikmer_encode": {
        "inputs": {"input": {"description": "Text file with one k-mer per line"}},
    },
    "unikmer_filter": {
        **_kmer_file("filter"),
        "inputs": {"input": _KMERS},
    },
    "unikmer_grep": {
        "inputs": {"input": _KMERS, "query": {"required": False}},
        "rules": (("any_of", "query", "query_file", "query_unik_file"),),
        # The default --out-prefix is "-", which streams to stdout even when a folder is given.
        "not_offered": ("out-prefix",),
        "extra": 'command.extend(["--out-prefix", str(output_dir / "output")])',
    },
    "unikmer_head": {
        **_kmer_file("head"),
        "inputs": {"input": _KMERS},
    },
    "unikmer_info": {
        "inputs": {"input": _KMERS},
    },
    "unikmer_inter": {
        **_kmer_file("inter"),
        "inputs": {
            "input": {"several": 2, "description": "Input k-mer files (.unik), two or more, all sorted"},
            "data_dir": _TAXONOMY,
        },
    },
    "unikmer_locate": {
        "inputs": {"input": _CANONICAL, "genome": {"required": True, "path": "file"}},
        "members": _GENOMES,
    },
    "unikmer_map": {
        "members": _GENOMES,
        "inputs": {
            "input": _CANONICAL,
            "genome": {"path": "file"},
            "max_gap_size": {"note": "Needs max_gap_num"},
            "max_gap_num": {"note": "Only used with max_gap_size"},
        },
        "rules": (
            ("only_one", "allow_multiple_mapped_kmers", "seqs_in_a_file_as_one_genome"),
            ("needs", "max_gap_size", "max_gap_num"),
        ),
    },
    "unikmer_merge": {
        **_kmer_file("merge"),
        "inputs": {
            "input": {"several": 1, "description": "Sorted k-mer files (.unik), or with is_dir the folder that holds them"},
            "data_dir": _TAXONOMY,
        },
    },
    "unikmer_num": {
        "inputs": {"input": _KMERS},
    },
    "unikmer_rfilter": {
        **_kmer_file("rfilter"),
        "inputs": {
            "input": {"description": "Input k-mer file (.unik) with TaxIds"},
            "data_dir": {**_TAXONOMY, "description": f"{_TAXONOMY['description']}. Not needed for list_order"},
            "list_order": {"note": "The result is then text, not a k-mer file"},
            "list_ranks": {"note": "The result is then text, not a k-mer file"},
        },
    },
    "unikmer_sample": {
        **_kmer_file("sample"),
        "inputs": {"input": _KMERS},
    },
    "unikmer_sort": {
        **_kmer_file("sort"),
        "inputs": {"input": _KMERS, "data_dir": _TAXONOMY},
        "rules": (("only_one", "unique", "repeated"),),
    },
    "unikmer_split": {
        "inputs": {"input": _KMERS, "data_dir": _TAXONOMY},
    },
    "unikmer_tsplit": {
        "inputs": {"input": {"description": "Input k-mer file (.unik) with TaxIds"}},
    },
    "unikmer_union": {
        **_kmer_file("union"),
        "inputs": {
            "input": {"several": 2, "description": "Input k-mer files (.unik), two or more"},
            "data_dir": _TAXONOMY,
        },
    },
    "unikmer_view": {
        "members": _GENOMES,
        "inputs": {"input": _KMERS},
    },
}
