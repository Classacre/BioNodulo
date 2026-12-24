"""Stable owner for ``bmtagger``."""

from .adapter import _BMTaggerContract


class BMTaggerNode(_BMTaggerContract):
    NODE_ID = "bmtagger"
    OUTPUT_NAME_BY_BASENAME = {
        "out_single.fastq": "out_single",
        "out_single.fastq.gz": "out_single",
        "forward.fastq": "out_pair",
        "forward.fastq.gz": "out_pair",
        "reverse.fastq": "out_pair",
        "reverse.fastq.gz": "out_pair",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "BMTaggerNode"
