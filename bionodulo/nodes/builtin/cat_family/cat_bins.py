"""Focused owner for ``cat_bins``."""

from bionodulo.nodes.builtin._alignment_taxonomy_taxonomy_adapter import _CatBinsContract


class CatBinsNode(_CatBinsContract):
    NODE_ID = "cat_bins"
    OUTPUT_NAME_BY_BASENAME = {
        "log.txt": "log",
        "predicted_proteins.faa": "predicted_proteins_faa",
        "predicted_proteins.gff": "predicted_proteins_gff",
        "alignment.diamond.tsv": "alignment_diamond",
        "ORF2LCA.tsv": "orf2lca",
        "bin2classification.tsv": "bin2classification",
        "ORF2LCA.names.tsv": "orf2lca_names",
        "classification_names.tsv": "classification_names",
        "classification_summary.tsv": "classification_summary",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "CatBinsNode"
