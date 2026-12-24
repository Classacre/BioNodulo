"""Focused owner for ``metabat2_jgi_summarize_bam_contig_depths``."""

from .adapter import MetaBAT2JgiSummarizeBamContigDepthsNode as _NodeContract


class MetaBAT2JgiSummarizeBamContigDepthsNode(_NodeContract):
    NODE_ID = "metabat2_jgi_summarize_bam_contig_depths"
    OUTPUT_NAME_BY_BASENAME = {
        "outputDepth.tsv": "outputDepth",
        "outputPairedContigs.fa": "outputPairedContigs",
        "outputGC.tsv": "outputGC",
        "outputReadStats.tsv": "outputReadStats",
        "outputKmers.tsv": "outputKmers",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "MetaBAT2JgiSummarizeBamContigDepthsNode"
