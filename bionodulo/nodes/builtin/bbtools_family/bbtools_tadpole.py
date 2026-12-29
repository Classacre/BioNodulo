"""Focused owner for ``bbtools_tadpole``."""

from .adapter import BBToolsTadpoleNode as _NodeContract


class BBToolsTadpoleNode(_NodeContract):
    NODE_ID = "bbtools_tadpole"
    # The file names depend on the mode, so MAP_PLANNED_OUTPUTS in the adapter names them.
    CACHE_VERSION = "39.08+galaxy4-outputs-by-name-contigs-fasta"
