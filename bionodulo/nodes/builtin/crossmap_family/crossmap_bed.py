"""Focused owner for ``crossmap_bed``."""

from bionodulo.nodes.builtin._alignment_taxonomy_alignment_adapter import _CrossMapBedContract


class CrossMapBedNode(_CrossMapBedContract):
    NODE_ID = "crossmap_bed"
    OUTPUT_NAME_BY_BASENAME = {
        "output": "output_valid",
        "output.unmap": "output_failed",
        "output_combined.bed": "output_combined",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "CrossMapBedNode"
