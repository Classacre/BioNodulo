"""Focused owner for ``ivar_variants``."""

from .adapter import IVarVariantsNode as _NodeContract


class IVarVariantsNode(_NodeContract):
    NODE_ID = "ivar_variants"
    OUTPUT_NAME_BY_BASENAME = {
        "variants.tsv": "variants_tsv",
        "variants.vcf": "variants_vcf",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "IVarVariantsNode"
