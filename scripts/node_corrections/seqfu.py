"""Corrections for the SeqFu nodes. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

_GC = "(a fraction from 0 to 1)"
_PAIRS = "only with R1 and R2"

CORRECTIONS: dict[str, dict[str, Any]] = {
    "seqfu_amplicheck": {
        "description": "Inspect paired-end amplicon FASTQ files and write QC recommendations",
        "arguments": ("read1", "read2"),
        "inputs": {
            "read1": {"type": "FILE", "description": "Input read1"},
            "read2": {"type": "FILE", "description": "Input read2"},
            "max_reads": {"min": 0},
            "min_overlap": {"min": 1},
            "threads": {"min": 1, "max": 1, "note": "seqfu 1.28.0 does one pair at a time, so only 1 works"},
        },
        "rules": (("only_one", "json", "no_json"), ("only_one", "only", "skip")),
        "check": """
            for name in ("subsample", "min_id"):
                value = inputs.get(name)
                if isinstance(value, (int, float)) and not 0 < value <= 1:
                    return f"Input '{name}' is {value}; use more than 0 and at most 1"
            amplicon = str(inputs.get("amplicon") or "auto")
            if amplicon.lower() not in ("auto", "16s", "its"):
                return f"Input 'amplicon' is {amplicon!r}; use auto, 16s or its"
            if inputs.get("no_json") and not (inputs.get("text") or inputs.get("plot")):
                return "Input 'no_json' leaves no report to write; set text or plot too, or leave no_json out"
            known = {"primers": "primers", "primer": "primers", "length": "length", "lengths": "length",
                     "quality": "quality", "qual": "quality", "merge": "merge", "overlap": "merge", "sweep": "sweep"}
            stages: dict[str, set[str]] = {}
            for name in ("only", "skip"):
                words = [word.strip() for word in str(inputs.get(name) or "").split(",") if word.strip()]
                for word in words:
                    if word.lower() not in known:
                        return f"Input '{name}' names the stage {word!r}; use primers, length, quality, merge or sweep"
                stages[name] = {known[word.lower()] for word in words}
            quality = "quality" in stages["only"] if inputs.get("only") else "quality" not in stages["skip"]
            if inputs.get("plot") and not quality:
                return "Input 'plot' needs the quality stage; do not leave quality out with only or skip"
            grids = all(str(inputs.get(name) or "").strip() for name in ("truncLen_grid", "maxEE_grid"))
            if (inputs.get("sweep") or "sweep" in stages["only"]) and not grids:
                return "The sweep needs both truncLen_grid and maxEE_grid"
        """,
        "output": {"type": "DIRECTORY", "from": "--outdir"},
    },
    "seqfu_bases": {
        "rules": (("only_one", "abspath", "basename"),),
    },
    "seqfu_cat": {
        "inputs": {
            "input": {"several": 1, "description": "Input sequence files, joined in this order"},
            "prefix": {"description": "Put before the sequence name. With strip_name the name becomes this prefix "
                                      "and a number"},
            "sep": {"no_effect": "seqfu cat 1.28.0 never puts it into a name"},
            "zero_pad": {"description": "Pad the number in the name with zeros to this many digits. A number is only "
                                        "written with strip_name or anvio"},
            "add_initial_len": {"description": "Add 'initial_len=LENGTH' to the comments"},
            "add_gc": {"description": f"Add 'gc=GC' {_GC} to the comments"},
            "add_initial_gc": {"description": f"Add 'initial_gc=GC' {_GC} to the comments"},
            "add_initial_ee": {"description": "Add 'initial_ee=EXPECTED_ERROR' to the comments"},
            "max_ns": {"description": "Discard sequences with more than INT Ns (capital N); -1 keeps them all"},
            "report": {"description": "Save a table with the new and the original name of each sequence to this file, "
                                      "returned as the output 'report'"},
        },
        # With --anvio and no --report the tool writes rename_report.txt into the folder it runs in.
        "prepare": """
            if inputs.get("anvio") and not inputs.get("report"):
                inputs["report"] = "seqfu_cat.report"
            max_ns = inputs.get("max_ns")
            if isinstance(max_ns, int) and max_ns >= 0:
                # The tool drops a sequence with this many Ns or more.
                inputs["max_ns"] = max_ns + 1
        """,
        "cache": "1.28.0-max-ns",
    },
    "seqfu_check": {
        "inputs": {
            "deep": {"description": "Check every record line by line; wrapped FASTQ is not supported. This mode "
                                    "reports 0 reads and 0 bases and does not compare the number of reads of a pair"},
        },
    },
    "seqfu_derep": {
        "description": "Dereplicate identical sequences and report cluster sizes",
        "inputs": {
            "json": {"description": "Save the dereplication metadata to this JSON file, returned as the output 'json'. "
                                    "The tool does not write it when min_size leaves clusters out"},
        },
        "cache": "1.28.0-json",
    },
    "seqfu_grep": {
        "inputs": {
            "word": {"description": "With name: the name must equal it, or, with comment, it must be a whole word of "
                                    "the comment. Not for regex: write \\b around the word in regex instead"},
            "ignore_case": {"description": "Ignore case when matching name; a regex ignores case already"},
            "max_mismatches": {"no_effect": "seqfu grep 1.28.0 only finds exact matches, where IUPAC codes count "
                                            "as matches"},
            "min_matches": {"description": "Minimum number of matching bases of the oligo; 0 means its whole length"},
        },
        # Without a name the tool upper-cases its own "no name" mark and then asks for names that hold it.
        "prepare": """
            if not inputs.get("name"):
                inputs["ignore_case"] = False
        """,
        "check": """
            if inputs.get("word") and inputs.get("regex") and not inputs.get("full"):
                return (
                    "Inputs word and regex cannot be used together, as seqfu grep would then only find a name or "
                    "comment that is the pattern as a whole; leave word out and write \\\\b around the word in regex"
                )
        """,
        "cache": "1.28.0-ignore-case",
    },
    "seqfu_head": {
        "inputs": {"num": {"whole": True, "min": 0}},
    },
    "seqfu_lanes": {
        "description": "Merge Illumina FASTQ lane files into uncompressed output files",
        "arguments": ("input_dir",),
        "inputs": {
            "input_dir": {"type": "DIRECTORY", "description": "Folder with the FASTQ lane files"},
            "extension": {"description": "Ending of the output files, which are not compressed"},
            "file_separator": {"description": "Separator between sample name and R1 or R2 in the output names; the "
                                              "input names are always split at '_'"},
        },
        "check": """
            extension = str(inputs.get("extension") or "")
            if extension.lower().endswith((".gz", ".bz2", ".xz", ".zst")):
                return (
                    f"Input 'extension' is {extension!r}, but seqfu lanes writes uncompressed files; "
                    "use an ending such as .fastq"
                )
        """,
        "output": {"type": "DIRECTORY", "from": "--outdir"},
    },
    "seqfu_metadata": {
        "description": "Prepare mapping files from a directory containing FASTQ files",
        "arguments": ("input_dir",),
        "inputs": {
            "input_dir": {"type": "DIRECTORY", "description": "Folder with the FASTQ files"},
            "rev_tag": {"description": "String found in filename of reverse reads"},
            "format": {
                "description": "Table to write",
                "options": ["manifest", "qiime1", "qiime2", "dadaist", "lotus", "irida", "metaphage", "ampliseq",
                            "rnaseq", "bactopia", "mag"],
            },
            "add_path": {"description": "Add a column with the read file names; only for format qiime1 and qiime2"},
            "counts": {"description": "Add a column with the number of reads; only for format qiime1, qiime2, dadaist "
                                      "and metaphage"},
            "ont": {"description": "Long reads (Oxford Nanopore); only for format bactopia"},
            "abs": {"no_effect": "the paths written are always absolute"},
            "basename": {"description": "Write file names without their folder; only for format mag"},
            "rand_meta": {"description": "Add a random metadata column with INT categories; only for format dadaist"},
        },
        "rules": (("only_one", "force_tsv", "force_csv"), ("only_one", "abs", "basename")),
    },
    "seqfu_orf": {
        # The tool reads either one file or a pair; its usage has no form that takes both.
        "inputs": {
            "input": {"required": False, "description": "One file of sequences; leave it empty when R1 is given"},
            "R1": {"path": "file", "description": "Forward reads file, given instead of input"},
            "R2": {"path": "file", "description": "Reverse reads file of the pair; needs R1"},
            "code": {"description": "NCBI genetic code: 1 to 6, 9 to 16 or 21 to 31"},
            "join": {"note": f"Works {_PAIRS}"},
            "min_overlap": {"note": f"Works {_PAIRS}"},
            "max_overlap": {"note": f"Works {_PAIRS}"},
            "min_identity": {"note": f"Works {_PAIRS}"},
            "codes": {"no_effect": "the tool prints the codes only when it is given no file"},
            "pool_size": {"min": 1},
        },
        "rules": (("any_of", "input", "R1"), ("only_one", "input", "R1"), ("needs", "R2", "R1")),
        "check": """
            code = inputs.get("code")
            if code not in (None, "") and code not in (*range(1, 7), *range(9, 17), *range(21, 32)):
                return f"Input 'code' is {code}; use 1 to 6, 9 to 16 or 21 to 31, for which seqfu 1.28.0 has a table"
        """,
        "cache": "1.28.0-orf",
    },
    "seqfu_rc": {
        "description": "Reverse complement the sequences of a FASTA or FASTQ file",
        "inputs": {"seq_name": {"no_effect": "it names only sequences given as text, and this node reads a file"}},
    },
    "seqfu_rotate": {
        "inputs": {
            "start_pos": {"passed": False, "description": "Restart from base POS, where 1 is the first base; not "
                                                          "together with motif"},
            "motif": {"description": "Make this string of bases the new start. Both strands are always searched: a "
                                     "sequence without exactly one match, or with matches on both strands, is left "
                                     "out, and a match on the reverse strand gives the reverse complement"},
            "skip_unmached": {"no_effect": "the tool never reads it; sequences without exactly one match are always "
                                           "left out"},
            "revcomp": {"no_effect": "seqfu rotate 1.28.0 always searches both strands"},
        },
        "rules": (("only_one", "start_pos", "motif"),),
        "extra": """
            if not inputs.get("motif"):
                # The command needs a position or a motif; without one the tool prints its usage and succeeds.
                command.extend(["--start-pos", str(inputs.get("start_pos") or "1")])
        """,
        "cache": "1.28.0-start",
    },
    "seqfu_shred": {
        "description": "Cut simulated paired-end reads from sequences, into an R1 and an R2 file",
        "inputs": {
            "length": {"description": "Length of each of the two reads"},
            "quality": {"min": 1, "description": "Quality score written for every base; the reads are always FASTQ"},
            "frag_len": {"description": "Length of the fragments, whose two ends become the reads; more than length. "
                                        "A sequence shorter than this gives no reads"},
        },
        "check": """
            length = 100 if inputs.get("length") in (None, "") else inputs["length"]
            fragment = 500 if inputs.get("frag_len") in (None, "") else inputs["frag_len"]
            if fragment <= length:
                return f"Input 'frag_len' is {fragment}; use more than the read length, {length}"
        """,
    },
    "seqfu_sort": {
        "description": "Sort distinct sequences by size; writes FASTA without comments or qualities",
        "inputs": {"strip_comments": {"no_effect": "seqfu sort never writes comments"}},
    },
    "seqfu_subtract": {
        "arguments": ("file1", "file2"),
        "inputs": {
            "file1": {"type": "FILE", "description": "Input file1"},
            "file2": {"type": "FILE", "description": "Input file2"},
        },
    },
    "seqfu_tab": {
        "inputs": {
            "input": {"description": "Input sequence file with two or more records, or a table to turn back; a file with "
                                     "one record is taken for a table"},
            "comment_sep": {"description": "Text between name and comment when a table is turned back into FASTA or "
                                           "FASTQ"},
            "field_sep": {"description": "Column separator of the table, in both directions"},
        },
        "cache": "1.28.0-tab",
    },
    "seqfu_tabcheck": {
        "description": "Inspect TSV and CSV files for valid columns",
        "inputs": {"input": {"description": "TSV or CSV table, may be gzipped"}},
    },
    "seqfu_tail": {
        "inputs": {
            "num": {"whole": True, "min": 0},
            "prefix": {"description": "Rename sequences to this prefix, the separator and their position in the input "
                                      "file; not used with basename"},
            "basename": {"description": "Name each sequence by file name, separator and original name; prefix is then "
                                        "not used"},
        },
    },
    "seqfu_tofasta": {
        "inputs": {
            "replace_iupac": {"description": "Replace every character other than A, C, G, T, N and '-' with N, also "
                                             "the ambiguity codes and U (RNA)"},
        },
    },
    "seqfu_trim": {
        "description": "Trim and quality-filter FASTQ reads",
        "inputs": {
            "input": {"required": False, "description": "Input FASTQ file of single-end reads; the records of a FASTA "
                                                        "file are all left out. Leave it empty when r1 is given"},
            "r1": {"path": "file", "description": "Forward reads of a pair, given instead of input"},
            "r2": {"path": "file", "description": "Reverse reads of the pair; when empty it is looked for beside r1"},
            "r1_suffix": {"description": "End of the name of the trimmed forward reads file of a pair"},
            "r2_suffix": {"description": "End of the name of the trimmed reverse reads file of a pair"},
            "compress": {"no_effect": "seqfu trim writes uncompressed files"},
            "cut_front": {"description": "Trim from the 5' end with a sliding window. It turns the 3' trimming off "
                                         "unless cut_tail is ticked too"},
            "cut_tail": {"description": "Trim from the 3' end with a sliding window. This is done even when not "
                                        "ticked, unless cut_front or cut_right is ticked"},
            "offset": {"description": "Quality offset of the sliding windows; the quality filters always read "
                                      "Phred+33"},
            "preset": {
                "options": ["", "strict", "lenient"],
                "description": "Preset that overrides other inputs. strict: cut_right instead of cut_tail, min_length "
                               "50, avg_qual 25. lenient: cut_tail instead of cut_right, min_length 30, no quality "
                               "filter",
            },
            "stats_json": {"description": "Write detailed statistics to this JSON file, returned as the output 'stats_json'"},
        },
        "rules": (("any_of", "input", "r1"), ("only_one", "input", "r1"), ("needs", "r2", "r1")),
        # The tool reads a value that is no number as its default, without a message.
        "check": """
            sizes = ("cut_front_window", "cut_tail_window", "cut_right_window", "threads", "batch_size")
            counts = ("trim_front", "trim_tail", "cut_front_qual", "cut_tail_qual", "cut_right_qual", "qualified_qual",
                      "avg_qual", "n_base_limit", "min_length", "max_length", "offset")
            for name in (*sizes, *counts):
                value = inputs.get(name)
                if value in (None, ""):
                    continue
                text, least = str(value), 1 if name in sizes else 0
                if not (text.isascii() and text.isdigit()) or int(text) < least:
                    return f"Input '{name}' is {text!r}; use a whole number of {least} or more"
            percent = str(inputs.get("unqualified_percent") or "40.0")
            if not (percent.isascii() and percent.replace(".", "", 1).isdigit()):
                return f"Input 'unqualified_percent' is {percent!r}; use a number of 0 or more, such as 40"
            preset = inputs.get("preset")
            filtering = preset == "strict" or int(inputs.get("avg_qual") or 0) > 0 or (
                preset != "lenient" and not inputs.get("disable_quality"))
            offset = int(inputs.get("offset") or 33)
            if offset != 33 and filtering:
                return (
                    f"Input 'offset' is {offset}, but the quality filters of seqfu trim 1.28.0 always read Phred+33; "
                    "set disable_quality and leave avg_qual at 0 and preset empty, or convert the reads to Phred+33"
                )
            if inputs.get("r1"):
                ends = {name: str(inputs.get(name) or default)
                        for name, default in (("r1_suffix", "_R1.fastq"), ("r2_suffix", "_R2.fastq"))}
                if ends["r1_suffix"] == ends["r2_suffix"]:
                    return "Inputs r1_suffix and r2_suffix must differ, or both reads go into one file"
                for name, end in ends.items():
                    if end.lower().endswith((".gz", ".bz2", ".xz", ".zst")):
                        return (f"Input '{name}' is {end!r}, but seqfu trim writes uncompressed files; "
                                "use an ending such as .fastq")
        """,
        "more_outputs": (
            {"name": "output_r1", "file": "seqfu_trim.output_r1", "type": "FASTQ"},
            {"name": "output_r2", "file": "seqfu_trim.output_r2", "type": "FASTQ"},
        ),
        "extra": """
            if inputs.get("r1"):
                command.extend(["--output", str(output_dir / "trimmed")])
        """,
        # A pair is returned as output_r1 and output_r2, a single file as output.
        "members": """
            @classmethod
            def OTHER_FILES_READ(cls, inputs: dict[str, Any]) -> list[str]:
                # Without r2 the tool takes the file beside r1 whose name holds the tag of the reverse reads.
                first = Path(str(inputs.get("r1") or "").strip())
                if not first.name or inputs.get("r2"):
                    return []
                tags = [(str(inputs.get("for_tag") or "auto"), str(inputs.get("rev_tag") or "auto"))]
                if "auto" in tags[0]:
                    tags = [("_R1_", "_R2_"), ("_R1.", "_R2."), ("_1.", "_2.")]
                return [str(first.with_name(first.name.replace(*pair))) for pair in tags]

            @classmethod
            def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
                planned = super().PLAN_OUTPUTS(inputs, output_dir)
                # The tool names the two files of a pair itself: the base it is given, then the suffix.
                base = planned[0].parent / "trimmed"
                planned[-2] = Path(f"{base}{inputs.get('r1_suffix') or '_R1.fastq'}")
                planned[-1] = Path(f"{base}{inputs.get('r2_suffix') or '_R2.fastq'}")
                return planned

            @classmethod
            def REQUIRED_OUTPUT_PATHS(cls, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
                named = dict(zip(cls.RETURN_NAMES, outputs, strict=True))
                return [named[name] for name in (("output_r1", "output_r2") if inputs.get("r1") else ("output",))]

            async def run(self, **kwargs: Any) -> dict[str, Any]:
                result = await super().run(**kwargs)
                made = {name: path for name, path in result["outputs"].items() if Path(path).exists()}
                # A paired run writes nothing to its standard output, which is captured as 'output'.
                if kwargs.get("r1") and "output" in made and not Path(made["output"]).stat().st_size:
                    del made["output"]
                return {"outputs": made}
        """,
        "cache": "1.28.0-stats",
    },
}
