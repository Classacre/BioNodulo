"""Focused owner for ``seqkit_grep``."""

from bionodulo.nodes.builtin._annotation_sequence_adapter import _SeqKitGrepContract
from bionodulo.nodes.table_columns import UnpacksTablesNode

from .adapter import SEQKIT_PACKINGS


class SeqKitGrepNode(UnpacksTablesNode, _SeqKitGrepContract):
    NODE_ID = "seqkit_grep"
    CATEGORY = "seqkit"
    PACKED_TABLES = ("pattern_file",)
    PACKINGS = SEQKIT_PACKINGS
    OUTPUT_NAME_BY_BASENAME = {
        "grep.fasta": "fasta_output",
        "grep.fasta.gz": "fasta_output",
        "grep.fastq": "fastq_output",
        "grep.fastq.gz": "fastq_output",
        "count.txt": "count",
    }
