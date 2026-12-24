"""Focused owner for ``bioext_bealign``."""

from .adapter import BioExtBealignNode as _NodeContract


class BioExtBealignNode(_NodeContract):
    NODE_ID = "bioext_bealign"
    OUTPUT_NAME_BY_BASENAME = {
        "output.bam": "output",
        "background.bam": "background",
        "saved_reference.fasta": "saved_reference",
        "discarded_reads.fasta": "discarded_reads",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "BioExtBealignNode"
