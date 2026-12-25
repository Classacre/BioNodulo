"""Focused owner for ``freyja_aggregate_plot``."""

from .adapter import FreyjaAggregatePlotNode as _NodeContract


class FreyjaAggregatePlotNode(_NodeContract):
    NODE_ID = "freyja_aggregate_plot"
    OUTPUT_NAME_BY_BASENAME = {
        "aggregated.tsv": "aggregated",
        "abundances_dashboard.html": "abundances_dashboard",
        "abundances_plot.pdf": "abundances_plot",
    }
    CACHE_VERSION = "distinct-sample-names"
    UPSTREAM_SYMBOL = "FreyjaAggregatePlotNode"
