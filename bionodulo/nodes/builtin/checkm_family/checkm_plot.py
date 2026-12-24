"""Focused owner for ``checkm_plot``."""

from .adapter import _CheckMPlotContract


class CheckMPlotNode(_CheckMPlotContract):
    NODE_ID = "checkm_plot"
    OUTPUT_NAME_BY_BASENAME = {
        "gc_plot": "gc_plot",
        "coding_plot": "coding_plot",
        "tetra_plot": "tetra_plot",
        "dist_plot": "dist_plot",
        "nx_plot": "nx_plot",
        "len_hist": "len_hist",
        "marker_plot": "marker_plot",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "CheckMPlotNode"
