"""Stable owner for ``bg_diamond``."""

from .adapter import _GalaxyDiamondContract


class GalaxyDiamondNode(_GalaxyDiamondContract):
    NODE_ID = "bg_diamond"
    CACHE_VERSION = "2.2.2-alltargets"
    UPSTREAM_SYMBOL = "GalaxyDiamondNode"
