"""Stable owner for ``bmtagger``."""

from .adapter import _BMTaggerContract


class BMTaggerNode(_BMTaggerContract):
    NODE_ID = "bmtagger"
    # extract_fullseq keeps the format of the reads, so FASTA reads come out as FASTA.
    OUTPUT_NAME_BY_BASENAME = {
        "out_single.fastq": "out_single",
        "out_single.fastq.gz": "out_single",
        "out_single.fasta": "out_single",
        "out_single.fasta.gz": "out_single",
        "forward.fastq": "out_pair",
        "forward.fastq.gz": "out_pair",
        "forward.fasta": "out_pair",
        "forward.fasta.gz": "out_pair",
        "reverse.fastq": "out_pair",
        "reverse.fastq.gz": "out_pair",
        "reverse.fasta": "out_pair",
        "reverse.fasta.gz": "out_pair",
    }
    UPSTREAM_SYMBOL = "BMTaggerNode"
