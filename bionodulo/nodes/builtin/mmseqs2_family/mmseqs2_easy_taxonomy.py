"""Stable owner for ``mmseqs2_easy_taxonomy``."""

from .adapter import _MMseqs2EasyTaxonomyContract


class MMseqs2EasyTaxonomyNode(_MMseqs2EasyTaxonomyContract):
    NODE_ID = "mmseqs2_easy_taxonomy"
    OUTPUT_NAME_BY_BASENAME = {
        "result_lca.tsv": "lca_results",
        "result_report": "kraken_report",
        "result_tophit_aln": "top_hit_alignments",
        "result_tophit_report": "top_hit_report",
    }
    CACHE_VERSION = "17-b804f-tooldefaults-outputs-by-name"
    UPSTREAM_SYMBOL = "MMseqs2EasyTaxonomyNode"
