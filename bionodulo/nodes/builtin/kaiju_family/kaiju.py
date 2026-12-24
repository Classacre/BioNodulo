"""Stable owner for ``kaiju``."""

from .adapter import _KaijuContract


class KaijuNode(_KaijuContract):
    NODE_ID = "kaiju"
    OUTPUT_NAME_BY_BASENAME = {
        "kaiju_taxonomy.tsv": "taxonomic_classification",
        "kaiju_best_sequences.tsv": "best_matching_sequences",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "KaijuNode"
