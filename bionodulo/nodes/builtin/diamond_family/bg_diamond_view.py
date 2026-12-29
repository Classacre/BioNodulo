"""Stable owner for ``bg_diamond_view``."""

from .adapter import _GalaxyDiamondViewContract


class GalaxyDiamondViewNode(_GalaxyDiamondViewContract):
    NODE_ID = "bg_diamond_view"
    OUTPUT_NAME_BY_BASENAME = {
        "blast_pairwise.txt": "blast_pairwise",
        "blast.xml": "blast_xml",
        "blast_tabular.tsv": "blast_tabular",
        "output.daa": "daa_output",
        "output.sam": "sam_output",
        "taxonomic_classification.tsv": "tax_output",
        "output.json": "json_output",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "GalaxyDiamondViewNode"
