"""Focused owner for ``Extract genomic DNA 1``."""

from bionodulo.nodes.builtin._alignment_taxonomy_utilities_adapter import _ExtractGenomicDnaContract


class ExtractGenomicDnaNode(_ExtractGenomicDnaContract):
    NODE_ID = "Extract genomic DNA 1"
    OUTPUT_NAME_BY_BASENAME = {
        "output.fasta": "output_fasta",
        "output.interval": "output_interval",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "ExtractGenomicDnaNode"
