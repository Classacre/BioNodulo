"""Focused owner for ``das_tool``."""

from .dastool_adapter import _DASToolContract


class DASToolNode(_DASToolContract):
    NODE_ID = "das_tool"
    OUTPUT_NAME_BY_BASENAME = {
        "outputs_DASTool_summary.tsv": "summary",
        "outputs_DASTool_contig2bin.tsv": "contigs2bin",
        "outputs_DASTool.log": "log",
        "outputs_allBins.eval": "eval",
        "outputs_DASTool_bins": "bins",
        "unbinned.fa": "unbinned_contigs",
        "outputs_proteins.faa": "proteins",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "DASToolNode"
