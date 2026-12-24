"""Stable owner for ``taxpasta``."""

from .adapter import _TaxpastaContract


class TaxpastaNode(_TaxpastaContract):
    NODE_ID = "taxpasta"
    # merge with output_format BIOM writes the BIOM file and no table, so position would name it tabular_output.
    OUTPUT_NAME_BY_BASENAME = {
        "tabular_output.tsv": "tabular_output",
        "biom_output.biom": "biom_output",
    }
    CACHE_VERSION = "0.7.0-outputs"
    UPSTREAM_SYMBOL = "TaxpastaNode"
