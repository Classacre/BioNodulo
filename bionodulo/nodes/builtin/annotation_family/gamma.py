"""Focused owner for ``gamma``."""

from .microbial_gene_tools_adapter import GAMMANode as _NodeContract


class GAMMANode(_NodeContract):
    NODE_ID = "gamma"
    OUTPUT_NAME_BY_BASENAME = {
        "gamma_out.gamma": "gamma_out",
        "gamma_out.gff": "gamma_gff",
        "gamma_out.fasta": "gamma_fasta",
    }
    CACHE_VERSION = "outputs-by-name"
