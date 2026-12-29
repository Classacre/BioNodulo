"""Focused owner for ``cat_contigs``."""

from bionodulo.nodes.builtin._alignment_taxonomy_taxonomy_adapter import _CatContigsContract


class CatContigsNode(_CatContigsContract):
    NODE_ID = "cat_contigs"
    OUTPUT_NAME_BY_BASENAME = {
        "log.txt": "log",
        "predicted_proteins.faa": "predicted_proteins_faa",
        "predicted_proteins.gff": "predicted_proteins_gff",
        "alignment.diamond.tsv": "alignment_diamond",
        "ORF2LCA.tsv": "orf2lca",
        "contig2classification.tsv": "contig2classification",
        "ORF2LCA.names.tsv": "orf2lca_names",
        "classification_names.tsv": "classification_names",
        "classification_summary.tsv": "classification_summary",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "CatContigsNode"
