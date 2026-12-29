"""Stable owner for the ``list_operations`` node."""

from .adapter import _ListOperationsContract


class ListOperationsNode(_ListOperationsContract):
    NODE_ID = "list_operations"
    CACHE_VERSION = "1.0.0-slice"
    UPSTREAM_SYMBOL = "ListOperationsNode"
