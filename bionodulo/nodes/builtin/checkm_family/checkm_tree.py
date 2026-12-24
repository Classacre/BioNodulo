"""Focused owner for ``checkm_tree``."""

from .adapter import _CheckMTreeContract


class CheckMTreeNode(_CheckMTreeContract):
    NODE_ID = "checkm_tree"
    OUTPUT_NAME_BY_BASENAME = {
        "phylo_hmm_info.pkl.gz": "phylo_hmm_info",
        "bin_stats.tree.tsv": "bin_stats_tree",
        "hmmer_tree": "hmmer_tree",
        "concatenated.fasta": "concatenated_fasta",
        "concatenated.tre": "concatenated_tre",
        "hmmer_tree_ali": "hmmer_tree_ali",
        "concatenated.pplacer.json": "concatenated_pplacer_json",
        "genes_fna": "genes_fna",
        "genes_faa": "genes_faa",
        "genes_gff": "genes_gff",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "CheckMTreeNode"
