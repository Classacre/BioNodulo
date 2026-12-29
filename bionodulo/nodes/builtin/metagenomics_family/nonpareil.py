"""Focused owner for ``nonpareil``."""

from bionodulo.nodes.builtin.annotation_family.microbial_gene_tools_adapter import (
    NonpareilNode as _NodeContract,
)


class NonpareilNode(_NodeContract):
    NODE_ID = "nonpareil"
    OUTPUT_NAME_BY_BASENAME = {
        "summary.tsv": "summary",
        "all_data_output.tsv": "all_data_output",
        "nonpareil.log": "log",
        "curves.json": "json_output",
        "mating_vector_output.tsv": "mating_vector_output",
    }
    CACHE_VERSION = "outputs-by-name"
