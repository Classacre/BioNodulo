"""Stable owner for ``mmseqs2_easy_linclust_clustering``."""

from .adapter import _MMseqs2EasyLinclustContract


class MMseqs2EasyLinclustNode(_MMseqs2EasyLinclustContract):
    NODE_ID = "mmseqs2_easy_linclust_clustering"
    OUTPUT_NAME_BY_BASENAME = {
        "result_rep_seq.fasta": "representative_sequences",
        "result_all_seqs.fasta": "clustered_sequences",
        "result_cluster.tsv": "cluster_tsv",
    }
    CACHE_VERSION = "17-b804f-tooldefaults-outputs-by-name"
    UPSTREAM_SYMBOL = "MMseqs2EasyLinclustNode"
