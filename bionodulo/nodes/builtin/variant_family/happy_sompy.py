"""Focused owner for ``som.py``."""

from bionodulo.nodes.builtin._alignment_taxonomy_alignment_adapter import _HappySompyContract


class HappySompyNode(_HappySompyContract):
    NODE_ID = "som.py"
    OUTPUT_NAME_BY_BASENAME = {
        "results.tsv": "results",
        "output.metrics.json": "sompy_metrics",
        "output.metrics.json.gz": "happy_metrics",
        "output.stats.csv": "stats",
        "output.summary.csv": "summary",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "HappySompyNode"
