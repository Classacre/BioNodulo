"""Corrections for the SeqKit nodes restart to watch. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

from bionodulo.nodes.builtin._choice_names import QUALITY_BASE
from scripts.node_corrections.seqkit_1 import ALWAYS_A_NEW_INDEX

_ONE_SEED = ("only_one", "non_deterministic", "rand_seed")
_TWO_PASS_ONLY = ("needs", "keep_temp", "two_pass")
# Only the second pass reads through an index, and without it the tool refuses --update-faidx.
_TWO_PASS_INDEX = """
    if inputs.get("two_pass"):
        command, inputs = cls.with_its_own_index(command, inputs)
"""
_SPLIT_BY = ("by_size", "by_part", "by_id", "by_region")
_WATCHING = "it is only used while a folder is watched, and this node reads the files that are there and ends"
_NUMBER = {"required": False, "default": 0, "description": "sample by number; 0 when proportion is given instead"}

CORRECTIONS: dict[str, dict[str, Any]] = {
    "seqkit_restart": {
        # cmd/restart.go looks whether --new-start was given, not at its value.
        "inputs": {
            "new_start": {"always": True},
            "start_with": {"note": "A record without it, or with it more than once, is left out. new_start is then not used"},
        },
        # It also goes on searching each record at the place where it stopped in the one before,
        # so with start_with every record is cut in a run of its own.
        "extra": """
            if inputs.get("start_with") and not inputs.get("max_mismatch"):
                *command, _, target = command
                return ["bash", "-c", cls.RECORD_BY_RECORD, "restart", str(inputs.get("sequence", "")), target, *command]
        """,
        "members": """
            RECORD_BY_RECORD = (
                'set -euo pipefail; input=$1; target=$2; shift 2; '
                'records=$(mktemp -d ./records.XXXXXX); trap "rm -rf $records" EXIT; '
                'seqkit split2 --quiet --by-size 1 --by-size-prefix r --out-dir "$records" < "$input"; '
                'n=1; while record=$(printf "%s/r%03d" "$records" "$n"); '
                '[ -e "$record.fasta" ] || [ -e "$record.fastq" ]; do '
                '"$@" "$record".fast[aq]; n=$((n + 1)); done > "$target"'
            )
        """,
        "cache": "2.13.0-records",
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
    "seqkit_sana": {"inputs": {"qual_ascii_base": {"description": QUALITY_BASE}}},
    "seqkit_scat": {
        "description": "concatenate the FASTA or FASTQ files of a folder and its subfolders",
        "arguments": ("folder",),
        "inputs": {
            "qual_ascii_base": {"description": QUALITY_BASE},
            "folder": {
                "type": "DIRECTORY",
                "description": "Folder with the files. Those that end in .fastq or .fq are read, or .fasta, .fa or .fas when "
                               "the input format is fasta, each also with .gz. Records of different files can come mixed",
            },
            "sequence": {
                "type": "FILE", "required": False, "description": "Input FASTA/FASTQ file",
                "no_effect": "seqkit scat reads a folder and refuses a file; use folder",
            },
            "find_only": {"no_effect": "it is always on, because without it the tool does not end by itself"},
            "delta": {"no_effect": _WATCHING},
            "drop_time": {"no_effect": _WATCHING},
            "time_limit": {"no_effect": _WATCHING},
            "wait_pid": {"no_effect": _WATCHING},
            "format": {"options": ["fastq", "fasta"]},
            "in_format": {"options": ["", "fastq", "fasta"]},
            "out_format": {"options": ["", "fastq", "fasta"]},
        },
        "fixed": ("--find-only",),
    },
    "seqkit_seq": {
        "inputs": {
            "f_pattern_file": {"path": "file"},
            "qual_ascii_base": {"description": QUALITY_BASE},
            "color": {"no_effect": "the tool colours only what it prints to a terminal, and this result is a file"},
        },
        "rules": (("only_one", "lower_case", "upper_case"),),
        "cache": "2.13.0-gaps",
    },
    "seqkit_shuffle": {
        # cmd/shuffle.go of 2.13.0, two-pass mode with an input that is not plain FASTA: it writes
        # <tmp-dir>/<input name>.fastx and its index without looking first and removes them when done.
        "scratch_files": ("{name}.fastx", "{name}.fastx.seqkit.fai"),
        "inputs": {"update_faidx": {"no_effect": ALWAYS_A_NEW_INDEX}},
        "rules": (_TWO_PASS_ONLY, _ONE_SEED),
        "extra": _TWO_PASS_INDEX,
        "cache": "2.13.0-new-index",
    },
    "seqkit_split": {
        "output": {"type": "DIRECTORY", "from": "--out-dir"},
        "inputs": {
            "dry_run": {"no_effect": "the files are the result of this node, so they are always made"},
            "update_faidx": {"no_effect": ALWAYS_A_NEW_INDEX},
        },
        # cmd/split.go looks for these four in this order and does only the first one it finds.
        "rules": (_TWO_PASS_ONLY, ("any_of", *_SPLIT_BY), ("only_one", *_SPLIT_BY)),
        "extra": _TWO_PASS_INDEX,
        "cache": "2.13.0-new-index",
    },
    "seqkit_subseq": {
        "inputs": {
            "region": {"required": False},
            "bed": {"path": "file"},
            "gtf": {"path": "file"},
            "only_flank": {"note": "A feature that starts at the first base has nothing on that side and is left out there"},
            "update_faidx": {"no_effect": ALWAYS_A_NEW_INDEX},
        },
        "rules": (
            ("any_of", "region", "bed", "gtf"), ("only_one", "region", "bed", "gtf"),
            ("only_one", "region", "up_stream"), ("only_one", "region", "down_stream"),
            ("only_one", "region", "only_flank"),
        ),
        # For such a feature cmd/subseq.go asks for bases 1 to 0, which it reads as the whole sequence.
        "prepare": """
            features = ""
            if inputs.get("only_flank"):
                kind = "gtf" if inputs.get("gtf") else "bed"
                features, inputs[kind] = inputs[kind], f"flank_features.{kind}"
        """,
        "extra": """
            if features:
                start, strand = ("$4 != 1", "$7") if kind == "gtf" else ("$2 != 0", "$6")
                keep = f'{start} || {strand} {"==" if inputs.get("up_stream") else "!="} "-"'
                # The first line keeps the file from being empty, which the tool refuses.
                # The tool cuts Windows line ends off as well; the strand can be the last column.
                program = f'BEGIN {{print "#"}} {{sub(/\\\\r+$/, "")}} {keep}'
                command[:0] = ["bash", "-c", cls.SELECT_FEATURES, "select", features, program, inputs[kind]]
            command, inputs = cls.with_its_own_index(command, inputs)
        """,
        "members": """
            PACKED_TABLES = ("bed", "gtf")
            SELECT_FEATURES = (
                'set -euo pipefail; gzip -cdf "$1" | awk -F "\\\\t" "$2" > "$3"; shift 3; "$@"'
            )
        """,
        "cache": "2.13.0-new-index",
    },
    "seqkit_sum": {
        "inputs": {
            "rna2dna": {"note": "The sequences are then read as DNA"},
            "circular": {"description": "the file contains a single circular genome sequence, DNA or RNA, of kmer_size bases "
                                        "or more"},
            "kmer_size": {"note": "The genome needs at least as many bases"},
        },
        # cmd/sum.go of 2.13.0 converts only what it does not take for RNA.
        "extra": """
            if inputs.get("rna2dna"):
                command.extend(["--seq-type", "dna"])
        """,
        # It leaves out a file it cannot use, says why on stderr and ends as if all were well.
        "members": """
            @classmethod
            def VERIFY_OUTPUTS(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
                super().VERIFY_OUTPUTS(inputs, outputs)
                if outputs[0].stat().st_size == 0:
                    raise RuntimeError(f"seqkit sum wrote no digest: {cls.last_complaint(outputs)}")
        """,
        "cache": "2.13.0-digest",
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
            "fields": {"description": "field to plot: ReadLen, MeanQual, GC or GCSkew. Of a list only the first is used"},
            "dump": {"description": "return the numbers of the histogram instead of a drawing"},
            "img": {"description": "save the histogram to this PDF or image file, returned as the output 'img'"},
            "list_fields": {"description": "only list the available fields, as the output 'records'"},
            "qual_ascii_base": {"description": QUALITY_BASE},
            "pass": {"description": "also return the input records, as the output 'records'"},
        },
        "check": """
            if inputs.get("print_freq") == 0:
                return "Input 'print_freq' is 0; use -1 for one report at the end, or 1 or more"
        """,
        "cache": "2.13.0-histogram",
    },
}
