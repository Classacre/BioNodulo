"""Focused owner for ``staramr_search``."""

from bionodulo.nodes.builtin._bacterial_typing_adapter import _StaramrSearchContract


class StaramrSearchNode(_StaramrSearchContract):
    NODE_ID = "staramr_search"
    OUTPUT_NAME_BY_BASENAME = {
        "mlst.tsv": "mlst",
        "summary.tsv": "summary",
        "detailed_summary.tsv": "detailed_summary",
        "resfinder.tsv": "resfinder",
        "plasmidfinder.tsv": "plasmidfinder",
        "pointfinder.tsv": "pointfinder",
        "settings.txt": "settings",
        "results.xlsx": "excel",
        "staramr_hits": "blast_hits",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "StaramrSearchNode"
