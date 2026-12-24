"""Focused owner for ``bbtools_callvariants``."""

from .adapter import BBToolsCallVariantsNode as _NodeContract


class BBToolsCallVariantsNode(_NodeContract):
    NODE_ID = "bbtools_callvariants"
    OUTPUT_NAME_BY_BASENAME = {
        "variants.vcf": "variants",
        "variants.gff": "variants",
        "variants.txt": "variants",
        "score_histogram.tsv": "score_histogram",
        "zygosity_histogram.tsv": "zygosity_histogram",
        "quality_histogram.tsv": "quality_histogram",
    }
    CACHE_VERSION = "outputs-by-name"
