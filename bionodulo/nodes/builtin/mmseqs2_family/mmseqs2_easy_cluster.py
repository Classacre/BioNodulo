"""Stable owner for ``mmseqs2_easy_cluster``."""

from .adapter import _MMseqs2EasyClusterContract


class MMseqs2EasyClusterNode(_MMseqs2EasyClusterContract):
    NODE_ID = "mmseqs2_easy_cluster"
    OUTPUT_NAME_BY_BASENAME = {
        "result_rep_seq.fasta": "representative_sequences",
        "result_all_seqs.fasta": "clustered_sequences",
        "result_cluster.tsv": "cluster_tsv",
    }
    CACHE_VERSION = "17-b804f-tooldefaults-outputs-by-name"
    UPSTREAM_SYMBOL = "MMseqs2EasyClusterNode"
