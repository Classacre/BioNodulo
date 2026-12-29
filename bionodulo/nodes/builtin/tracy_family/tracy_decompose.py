"""Stable owner for ``tracy_decompose``."""

from .adapter import _TracyDecomposeContract


class TracyDecomposeNode(_TracyDecomposeContract):
    NODE_ID = "tracy_decompose"
    OUTPUT_NAME_BY_BASENAME = {
        "out.align1": "allele1",
        "out.align2": "allele2",
        "out.align3": "both_alleles",
        "out.json": "json",
        "out.abif": "stats",
        "out.bcf": "variants",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "TracyDecomposeNode"
