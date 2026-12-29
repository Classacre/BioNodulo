"""Stable owner for ``tracy_align``."""

from .adapter import _TracyAlignContract


class TracyAlignNode(_TracyAlignContract):
    NODE_ID = "tracy_align"
    OUTPUT_NAME_BY_BASENAME = {
        "out.txt": "report",
        "out.align.fa": "alignment",
        "out.json": "json",
        "out.abif": "stats",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "TracyAlignNode"
