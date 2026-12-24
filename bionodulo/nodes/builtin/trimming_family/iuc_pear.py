"""Focused owner for ``iuc_pear``."""

from .read_merging_adapter import PEARNode as _NodeContract


class PEARNode(_NodeContract):
    NODE_ID = "iuc_pear"
    OUTPUT_NAME_BY_BASENAME = {
        "pear.assembled.fastq": "assembled_reads",
        "pear.unassembled.forward.fastq": "unassembled_forward_reads",
        "pear.unassembled.reverse.fastq": "unassembled_reverse_reads",
        "pear.discarded.fastq": "discarded_reads",
    }
    CACHE_VERSION = "outputs-by-name"
