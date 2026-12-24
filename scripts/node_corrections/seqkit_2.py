"""Corrections for the SeqKit nodes restart to watch. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

_ONE_SEED = ("only_one", "non_deterministic", "rand_seed")
_TWO_PASS_ONLY = (("needs", "keep_temp", "two_pass"), ("needs", "update_faidx", "two_pass"))
_NUMBER = {"required": False, "default": 0, "description": "sample by number; 0 when proportion is given instead"}

CORRECTIONS: dict[str, dict[str, Any]] = {
    "seqkit_restart": {
        # cmd/restart.go looks whether --new-start was given, not at its value.
        "inputs": {"new_start": {"always": True}},
    },
    "seqkit_rmdup": {
        "rules": (("only_one", "by_name", "by_seq"), ("needs", "only_positive_strand", "by_seq")),
        "cache": "2.13.0-files",
    },
    "seqkit_sample": {
        "inputs": {"number": _NUMBER},
        "rules": (("any_of", "number", "proportion"), ("only_one", "number", "proportion"), _ONE_SEED),
        "cache": "2.13.0-proportion",
    },
    "seqkit_sample2": {
        "inputs": {"number": _NUMBER},
        "rules": (("any_of", "number", "proportion"), ("only_one", "number", "proportion"), _ONE_SEED),
    },
    "seqkit_seq": {
        "inputs": {"f_pattern_file": {"path": "file"}},
        "cache": "2.13.0-gaps",
    },
    "seqkit_shuffle": {
        # cmd/shuffle.go of 2.13.0, two-pass mode with an input that is not plain FASTA: it writes
        # <tmp-dir>/<input name>.fastx and its index without looking first and removes them when done.
        "scratch_files": ("{name}.fastx", "{name}.fastx.seqkit.fai"),
        "rules": (*_TWO_PASS_ONLY, _ONE_SEED),
    },
    "seqkit_split": {
        "output": {"type": "DIRECTORY", "from": "--out-dir"},
        "rules": _TWO_PASS_ONLY,
    },
    "seqkit_subseq": {
        "inputs": {"region": {"required": False}, "bed": {"path": "file"}, "gtf": {"path": "file"}},
        "rules": (
            ("any_of", "region", "bed", "gtf"), ("only_one", "region", "bed", "gtf"),
            ("only_one", "region", "up_stream"), ("only_one", "region", "down_stream"),
            ("only_one", "region", "only_flank"),
        ),
    },
    "seqkit_sum": {
        "cache": "2.13.0-gaps",
    },
    "seqkit_tab2fx": {
        "inputs": {"sequence": {"description": "Tab-separated file: name, sequence and, for FASTQ, quality"}},
        "cache": "2.13.0-comments",
    },
    "seqkit_watch": {
        # cmd/watch.go draws the histogram on stderr; its out file only gets the records of --pass.
        "output": {"from": "stderr"},
        "more_outputs": ({"name": "records", "file": "seqkit_watch.records.out", "from": "stdout"},),
        "fixed": ("--quiet",),
        "inputs": {
            "dump": {"description": "return the numbers of the histogram instead of a drawing"},
            "img": {"description": "save the histogram to this PDF or image file, returned as the output 'img'"},
            "list_fields": {"description": "only list the available fields, as the output 'records'"},
            "pass": {"description": "also return the input records, as the output 'records'"},
        },
        "cache": "2.13.0-histogram",
    },
}
