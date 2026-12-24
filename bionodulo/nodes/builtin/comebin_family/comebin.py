"""Focused owner for ``comebin``."""

from .adapter import COMEBinNode as _NodeContract


class COMEBinNode(_NodeContract):
    NODE_ID = "comebin"
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "COMEBinNode"
