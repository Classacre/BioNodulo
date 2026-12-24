"""Focused owner for ``drep_dereplicate``."""

from .adapter import DrepDereplicateNode as _NodeContract
from .drep_compare import DrepCompareNode


class DrepDereplicateNode(_NodeContract, DrepCompareNode):
    NODE_ID = "drep_dereplicate"
    OUTPUT_NAME_BY_BASENAME = {
        "dereplicated_genomes": "dereplicated_genomes",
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
        "Cluster_scoring.pdf": "cluster_scoring",
        "Winning_genomes.pdf": "winning_genomes",
        "Widb.csv": "widb",
        "Chdb.tsv": "chdb",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "DrepDereplicateNode"
