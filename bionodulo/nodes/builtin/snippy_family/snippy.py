"""Focused owner for ``snippy``."""

from bionodulo.nodes.builtin._bacterial_assembly_adapter import _SnippyContract


class SnippyNode(_SnippyContract):
    NODE_ID = "snippy"
    OUTPUT_NAME_BY_BASENAME = {
        "snps.vcf": "snpvcf",
        "snps.gff": "snpgff",
        "snps.tab": "snptab",
        "snps.txt": "snpsum",
        "snps.log": "snplog",
        "snps.aligned.fa": "snpalign",
        "snps.consensus.fa": "snpconsensus",
        "snps.bam": "snpsbam",
        "out.tgz": "outdir",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "SnippyNode"
