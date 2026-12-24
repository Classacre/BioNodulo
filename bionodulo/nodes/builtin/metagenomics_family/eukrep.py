"""Focused owner for ``eukrep``."""

from bionodulo.nodes.builtin.annotation_family.microbial_gene_tools_adapter import (
    EukRepNode as _NodeContract,
)


class EukRepNode(_NodeContract):
    NODE_ID = "eukrep"
    OUTPUT_NAME_BY_BASENAME = {
        "output.fa": "eukaryote_sequences",
        "output_prokarya.fa": "prokaryote_sequences",
        "eukaryote_names.txt": "eukaryote_names",
        "prokaryote_names.txt": "prokaryote_names",
    }
    CACHE_VERSION = "outputs-by-name"
