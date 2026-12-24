"""Focused owner for ``checkm_lineage_wf``."""

from .adapter import _CheckMLineageWFContract


class CheckMLineageWFNode(_CheckMLineageWFContract):
    NODE_ID = "checkm_lineage_wf"
    OUTPUT_NAME_BY_BASENAME = {
        "results.tsv": "results",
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
        "lineage.ms": "marker_file",
        "hmmer_analyze": "hmmer_analyze",
        "bin_stats.analyze.tsv": "bin_stats_analyze",
        "checkm_hmm_info.pkl.gz": "checkm_hmm_info",
        "hmmer_analyze_ali": "hmmer_analyze_ali",
        "bin_stats_ext.tsv": "bin_stats_ext",
        "marker_gene_stats.tsv": "marker_gene_stats",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "CheckMLineageWFNode"
