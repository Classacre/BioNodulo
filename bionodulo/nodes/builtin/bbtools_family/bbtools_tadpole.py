"""Focused owner for ``bbtools_tadpole``."""

from .adapter import BBToolsTadpoleNode as _NodeContract


class BBToolsTadpoleNode(_NodeContract):
    NODE_ID = "bbtools_tadpole"
    OUTPUT_NAME_BY_BASENAME = {
        "output.fastq": "output",
        "reverse_output.fastq": "reverse_output",
        "fastadump.fasta": "fastadump",
    }
    CACHE_VERSION = "outputs-by-name"
