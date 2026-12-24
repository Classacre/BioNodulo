"""Stable owner for ``recentrifuge``."""

from .adapter import _RecentrifugeContract


class RecentrifugeNode(_RecentrifugeContract):
    NODE_ID = "recentrifuge"
    OUTPUT_NAME_BY_BASENAME = {
        "output.rcf.html": "html_report",
        "logfile.txt": "logfile",
        "output.rcf.data.csv": "data_table",
        "output.rcf.data.tsv": "data_table",
        "output.rcf.stat.csv": "stat_table",
        "output.rcf.stat.tsv": "stat_table",
        "output.rcf.xlsx": "xlsx_report",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "RecentrifugeNode"
