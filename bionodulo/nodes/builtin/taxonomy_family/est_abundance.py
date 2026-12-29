"""Stable owner for ``est_abundance``."""

from .adapter import _BrackenEstAbundanceContract


class BrackenEstAbundanceNode(_BrackenEstAbundanceContract):
    NODE_ID = "est_abundance"
    OUTPUT_NAME_BY_BASENAME = {
        "report.tsv": "report",
        "kraken_report.tsv": "kraken_report",
        "logfile.txt": "logfile",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "BrackenEstAbundanceNode"
