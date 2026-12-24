"""Stable owner for ``mmseqs2_taxonomy_assignment``."""

from .adapter import _MMseqs2TaxonomyAssignmentContract


class MMseqs2TaxonomyAssignmentNode(_MMseqs2TaxonomyAssignmentContract):
    NODE_ID = "mmseqs2_taxonomy_assignment"
    OUTPUT_NAME_BY_BASENAME = {
        "taxo_result.tsv": "taxonomy_tsv",
        "taxo_result.txt": "kraken_report",
        "taxo_result.html": "krona_report",
    }
    CACHE_VERSION = "17-b804f-tooldefaults-outputs-by-name"
    UPSTREAM_SYMBOL = "MMseqs2TaxonomyAssignmentNode"
