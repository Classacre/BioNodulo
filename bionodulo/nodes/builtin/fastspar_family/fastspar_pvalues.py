"""Focused owner for ``fastspar_pvalues``."""

from .adapter import FastSparPvaluesNode as _NodeContract


class FastSparPvaluesNode(_NodeContract):
    NODE_ID = "fastspar_pvalues"
    OUTPUT_NAME_BY_BASENAME = {
        "median_correlation.tsv": "correlation",
        "median_covariance.tsv": "covariance",
        "pvalues.tsv": "pvalues",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "FastSparPvaluesNode"
