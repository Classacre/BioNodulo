"""Stable owner for ``bg_diamond``."""

from .adapter import _GalaxyDiamondContract


class GalaxyDiamondNode(_GalaxyDiamondContract):
    NODE_ID = "bg_diamond"
    OUTPUT_NAME_BY_BASENAME = {
        "blast_pairwise.txt": "blast_pairwise",
        "blast.xml": "blast_xml",
        "blast_tabular.tsv": "blast_tabular",
        "output.daa": "daa_output",
        "output.sam": "sam_output",
        "taxonomic_classification.tsv": "tax_output",
        "output.json": "json_output",
        "unaligned_queries.fasta": "unaligned_queries",
        "unaligned_queries.fastq": "unaligned_queries",
        "aligned_queries.fasta": "aligned_queries",
        "aligned_queries.fastq": "aligned_queries",
        "diamond.log": "log_file",
    }
    CACHE_VERSION = "2.2.2-alltargets"
    UPSTREAM_SYMBOL = "GalaxyDiamondNode"
