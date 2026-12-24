"""Corrections for the SeqFu nodes. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

CORRECTIONS: dict[str, dict[str, Any]] = {
    "seqfu_amplicheck": {
        "description": "Inspect paired-end amplicon FASTQ files and write QC recommendations",
        "arguments": ("read1", "read2"),
        "inputs": {
            "read1": {"type": "FILE", "description": "Input read1"},
            "read2": {"type": "FILE", "description": "Input read2"},
        },
        "output": {"type": "DIRECTORY", "from": "--outdir"},
    },
    "seqfu_cat": {
        "inputs": {
            "input": {"several": 1, "description": "Input sequence files, joined in this order"},
            "report": {"description": "Save a table with the new and the original name of each sequence to this file, "
                                      "returned as the output 'report'"},
        },
        # With --anvio and no --report the tool writes rename_report.txt into the folder it runs in.
        "prepare": """
            if inputs.get("anvio") and not inputs.get("report"):
                inputs["report"] = "seqfu_cat.report"
        """,
        "cache": "1.28.0-report",
    },
    "seqfu_derep": {
        "description": "Dereplicate identical sequences and report cluster sizes",
        "inputs": {
            "json": {"description": "Save the dereplication metadata to this JSON file, returned as the output 'json'. "
                                    "The tool does not write it when min_size leaves clusters out"},
        },
        "cache": "1.28.0-json",
    },
    "seqfu_head": {
        "inputs": {"num": {"whole": True, "min": 0}},
    },
    "seqfu_lanes": {
        "description": "Merge Illumina FASTQ lane files into uncompressed output files",
        "arguments": ("input_dir",),
        "inputs": {"input_dir": {"type": "DIRECTORY", "description": "Folder with the FASTQ lane files"}},
        "output": {"type": "DIRECTORY", "from": "--outdir"},
    },
    "seqfu_metadata": {
        "description": "Prepare mapping files from a directory containing FASTQ files",
        "arguments": ("input_dir",),
        "inputs": {"input_dir": {"type": "DIRECTORY", "description": "Folder with the FASTQ files"}},
    },
    "seqfu_orf": {
        "inputs": {"pool_size": {"min": 1}},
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
        },
        "cache": "1.28.0-tab",
    },
    "seqfu_tabcheck": {
        "description": "Inspect TSV and CSV files for valid columns",
        "inputs": {"input": {"description": "TSV or CSV table, may be gzipped"}},
    },
    "seqfu_tail": {
        "inputs": {"num": {"whole": True, "min": 0}},
    },
    "seqfu_trim": {
        "description": "Trim and quality-filter FASTQ reads",
        "inputs": {
            "input": {"description": "Input FASTQ file; the records of a FASTA file are all left out"},
            "stats_json": {"description": "Write detailed statistics to this JSON file, returned as the output 'stats_json'"},
        },
        "cache": "1.28.0-stats",
    },
}
