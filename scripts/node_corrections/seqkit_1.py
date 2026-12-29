"""Corrections for the SeqKit nodes amplicon to replace. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

# The input update_faidx of the commands that read through an index.
ALWAYS_A_NEW_INDEX = "the step always makes a new index in its own folder"

CORRECTIONS: dict[str, dict[str, Any]] = {
    "seqkit_amplicon": {
        "inputs": {"primer_file": {"path": "file"}},
        "rules": (("any_of", "forward", "reverse", "primer_file"),),
    },
    "seqkit_bam": {
        "description": "monitoring and online histograms of BAM record features; the result is what seqkit prints, "
                       "BAM with pass or tool, or a folder of BAM files with bundle",
        "inputs": {
            "sequence": {"description": "Input BAM file"},
            "grep_ids": {"path": "file"},
            "exclude_ids": {"path": "file"},
            "range_min": {"note": "0, the shown default, sets no limit"},
            "range_max": {"note": "0, the shown default, sets no limit"},
            "tool": {"note": "AlnContext reads its Ref file through the index <Ref>.seqkit.fai, which it leaves beside that "
                             "file and uses again: delete the index after the file has changed"},
        },
        # cmd/bam.go prints tables, histograms and statistics to stderr; its -o file only gets BAM records or
        # names the bundle folder, and the toolbox opens it only for reading.
        "extra": """
            path = command[-1]
            tool = "".join(character for character in str(inputs.get("tool") or "") if character not in " \\t\\n\\"'")
            if any(inputs.get(name) for name in ("idx_stat", "stat", "idx_count")):
                stream = "stderr"
            elif tool:
                # With Sink the toolbox writes no BAM, and help only lists the tools: both report on stderr.
                stream = "stderr" if tool == "help" or "sink:true" in tool.lower() else "stdout"
            elif inputs.get("bundle"):
                stream = "-o"
            elif inputs.get("list_fields"):
                stream = "stdout"
            else:
                stream = "-o" if inputs.get("pass") else "stderr"
            if stream == "stdout":
                command[-2:] = [">", path]
            elif stream == "stderr":
                # tee keeps the text in the step's log, so that a failure still says why.
                from shlex import quote

                command[-2:] = ["2>", f">(tee {quote(path)} >&2)"]
        """,
        "members": 'SHELL = True\nFILES_IN_TEXT = {"tool": "words"}',
        "cache": "2.13.0-results",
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
            "region_file": {"path": "file", "note": "Without it the result is the FASTA index"},
            "ignore_case": {"note": "Only used with region_file"},
            "use_regexp": {"note": "Only used with region_file"},
            "update_faidx": {"no_effect": ALWAYS_A_NEW_INDEX},
        },
        # cmd/faidx.go writes the index next to the file it reads, and with no region that is all it does.
        "extra": """
            if inputs.get("region_file"):
                command, inputs = cls.with_its_own_index(command, inputs)
            else:
                # The index is the result, so the link stands in the folder of the results.
                command, inputs = cls.with_its_own_index(command[:-2], inputs, output_dir)
        """,
        "members": """
            PACKED_TABLES = ("region_file",)

            @classmethod
            def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
                planned = super().PLAN_OUTPUTS(inputs, output_dir)
                if inputs.get("region_file"):
                    return planned
                # The result is then the index, named as faidx names it.
                suffix = ".seqkit.fai" if inputs.get("full_head") else ".fai"
                return [planned[0].with_name(f"{Path(str(inputs.get('sequence') or '')).name}{suffix}")]
        """,
        "cache": "2.13.0-new-index",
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
        "rules": (("only_one", "deletion", "insertion"),),
        "members": 'PACKED_TABLES = ("pattern_file",)',
    },
    "seqkit_pair": {
        "arguments": ("read1", "read2"),
        "inputs": {
            "read1": {"type": "FILE", "flag": "--read1", "description": "Input read1"},
            "read2": {"type": "FILE", "flag": "--read2", "description": "Input read2"},
        },
        "output": {"type": "DIRECTORY", "from": "--out-dir"},
        # cmd/pair.go writes each mate into the folder under its input's name.
        "check": """
            first, second = (str(inputs.get(name) or "") for name in ("read1", "read2"))
            if first != second and Path(first).name == Path(second).name:
                return (
                    f"Inputs read1 and read2 are both named {Path(first).name!r}, and seqkit pair writes each mate "
                    "under its own name; give the two files different names"
                )
        """,
    },
    "seqkit_rename": {
        "inputs": {
            # The node takes one file; with -m seqkit would write out_dir/<name> and never the result file.
            "multiple_outfiles": {"no_effect": "the node takes one file, so there is nothing to split"},
            "out_dir": {"note": "No effect: seqkit reads it only with multiple_outfiles"},
            "force": {"note": "No effect: seqkit reads it only with multiple_outfiles"},
        },
    },
    "seqkit_replace": {
        "inputs": {"pattern": {"blanks": True}, "f_pattern_file": {"path": "file"}, "kv_file": {"path": "file"}},
        "members": 'PACKED_TABLES = ("f_pattern_file", "kv_file")',
    },
}
