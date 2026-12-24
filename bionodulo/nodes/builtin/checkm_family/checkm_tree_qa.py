"""Focused owner for ``checkm_tree_qa``."""

from .adapter import _CheckMTreeQAContract


class CheckMTreeQANode(_CheckMTreeQAContract):
    NODE_ID = "checkm_tree_qa"
    OUTPUT_NAME_BY_BASENAME = {
        "output_f1.tsv": "output_f1",
        "output_f2.tsv": "output_f2",
        "output_f3.nwk": "output_f3",
        "output_f4.nwk": "output_f4",
        "output_f5.aln.fasta": "output_f5",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "CheckMTreeQANode"
