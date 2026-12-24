"""Focused owner for ``crossmap_gff``."""

from bionodulo.nodes.builtin._alignment_taxonomy_alignment_adapter import _CrossMapGffContract


class CrossMapGffNode(_CrossMapGffContract):
    NODE_ID = "crossmap_gff"
    CACHE_VERSION = "0.7.3-lifted"
    UPSTREAM_SYMBOL = "CrossMapGffNode"
