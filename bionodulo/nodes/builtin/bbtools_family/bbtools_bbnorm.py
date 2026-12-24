"""Focused owner for ``bbtools_bbnorm``."""

from .adapter import BBToolsBBNormNode as _NodeContract


class BBToolsBBNormNode(_NodeContract):
    NODE_ID = "bbtools_bbnorm"
    OUTPUT_NAME_BY_BASENAME = {
        "normalised_R1.fastq": "normalised_R1",
        "normalised_R2.fastq": "normalised_R2",
        "discarded.fastq": "discarded_reads",
        "kmer_hist_input.tabular": "kmer_hist_input",
        "kmer_hist_output.tabular": "kmer_hist_output",
    }
    CACHE_VERSION = "outputs-by-name"
