"""Stable owner for the ``string_operations`` node."""

from .adapter import _StringOperationsContract


class StringOperationsNode(_StringOperationsContract):
    NODE_ID = "string_operations"
    CACHE_VERSION = "1.0.0-search"
    UPSTREAM_SYMBOL = "StringOperationsNode"
