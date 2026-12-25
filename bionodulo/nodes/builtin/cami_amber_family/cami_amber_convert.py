"""Focused owner for ``cami_amber_convert``."""

from .adapter import CamiAmberConvertNode as _NodeContract


class CamiAmberConvertNode(_NodeContract):
    NODE_ID = "cami_amber_convert"
    OUTPUT_NAME_BY_BASENAME = {
        "binning.tsv": "binning_file",
        "binning_collection": "binning_collection",
    }
    UPSTREAM_SYMBOL = "CamiAmberConvertNode"
