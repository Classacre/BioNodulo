"""Focused owner for ``chewbbaca_extractcgmlst``."""

from .adapter import _ChewBBACAExtractCgMLSTContract


class ChewBBACAExtractCgMLSTNode(_ChewBBACAExtractCgMLSTContract):
    NODE_ID = "chewbbaca_extractcgmlst"
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "ChewBBACAExtractCgMLSTNode"
