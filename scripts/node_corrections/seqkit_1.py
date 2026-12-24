"""Corrections for the SeqKit nodes amplicon to replace. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

CORRECTIONS: dict[str, dict[str, Any]] = {
    "seqkit_amplicon": {
        "inputs": {"primer_file": {"path": "file"}},
        "rules": (("any_of", "forward", "reverse", "primer_file"),),
    },
    "seqkit_bam": {
        "inputs": {
            "sequence": {"description": "Input BAM file"},
            "grep_ids": {"path": "file"},
            "exclude_ids": {"path": "file"},
        },
        "cache": "2.13.0-files",
    },
    "seqkit_common": {
        "inputs": {"sequence": {"several": 2, "description": "Input FASTA/FASTQ files, two or more"}},
        "rules": (
            ("only_one", "by_name", "by_seq"),
            ("needs", "only_positive_strand", "by_seq"),
            ("needs", "check_embedded_seqs", "by_seq"),
        ),
    },
    "seqkit_concat": {
        "inputs": {"sequence": {"several": 2, "description": "Input FASTA/FASTQ files, two or more, joined in this order"}},
    },
    "seqkit_convert": {
        "inputs": {
            "sequence": {"description": "Input FASTQ file"},
            "from": {"description": "source quality encoding: sanger, solexa, illumina-1.3+, illumina-1.5+ or "
                                    "illumina-1.8+. if not given, we'll guess it"},
            "to": {"description": "target quality encoding: sanger, solexa, illumina-1.3+, illumina-1.5+ or illumina-1.8+"},
        },
    },
    "seqkit_fa2fq": {
        "inputs": {
            "sequence": {"description": "Input FASTQ file to take the records from"},
            "fasta_file": {"path": "file", "description": "FASTA file with the sequences to look for"},
        },
    },
    "seqkit_faidx": {
        "inputs": {
            "sequence": {"description": "Input FASTA file, not compressed"},
            "region_file": {"path": "file"},
        },
    },
    "seqkit_fish": {
        # cmd/fish.go prints the hits to stderr; its out file only gets the records of --pass.
        "output": {"from": "stderr"},
        "more_outputs": ({"name": "records", "file": "seqkit_fish.records.out", "from": "stdout"},),
        "fixed": ("--quiet",),
        "inputs": {
            "query_fastx": {"path": "file"},
            "out_bam": {"description": "save the alignments to this BAM file, returned as the output 'out_bam' (memory "
                                       "intensive)"},
            "pass": {"description": "also return the input records, as the output 'records'"},
        },
        "rules": (("any_of", "query_fastx", "query_sequences"),),
        "cache": "2.13.0-hits",
    },
    "seqkit_merge_slides": {
        "inputs": {
            "sequence": {"description": "Text file with one window name per line, such as chr1_sliding:1-100; the output "
                                        "is BED3"},
        },
        "cache": "2.13.0-comments",
    },
    "seqkit_mutate": {
        "inputs": {
            "sequence": {"description": "Input FASTA file"},
            "pattern": {"description": "[match seqs to mutate] search patterns, separated by commas. Put a pattern that "
                                       "holds a comma in double quotes, e.g. \"A{2,}\""},
            "pattern_file": {"path": "file"},
        },
    },
    "seqkit_pair": {
        "arguments": ("read1", "read2"),
        "inputs": {
            "read1": {"type": "FILE", "flag": "--read1", "description": "Input read1"},
            "read2": {"type": "FILE", "flag": "--read2", "description": "Input read2"},
        },
        "output": {"type": "DIRECTORY", "from": "--out-dir"},
    },
    "seqkit_replace": {
        "inputs": {"pattern": {"blanks": True}, "f_pattern_file": {"path": "file"}, "kv_file": {"path": "file"}},
    },
}
