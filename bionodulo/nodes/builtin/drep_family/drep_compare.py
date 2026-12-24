"""Focused owner for ``drep_compare``."""

from .adapter import DrepCompareNode as _NodeContract


class DrepCompareNode(_NodeContract):
    NODE_ID = "drep_compare"
    OUTPUT_NAME_BY_BASENAME = {
        "log.txt": "log",
        "warnings.txt": "warnings",
        "Primary_clustering_dendrogram.pdf": "primary_clustering_dendrogram",
        "Secondary_clustering_dendrograms.pdf": "secondary_clustering_dendrograms",
        "Secondary_clustering_MDS.pdf": "secondary_clustering_mds",
        "Clustering_scatterplots.pdf": "clustering_scatterplots",
        "Bdb.csv": "bdb",
        "Cdb.csv": "cdb",
        "Mdb.csv": "mdb",
        "Ndb.csv": "ndb",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "DrepCompareNode"
