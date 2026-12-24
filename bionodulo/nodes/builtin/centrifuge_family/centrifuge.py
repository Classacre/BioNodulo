"""Stable owner for ``centrifuge``."""

from bionodulo.nodes.builtin.kraken_family.adapter import _CentrifugeContract


class CentrifugeNode(_CentrifugeContract):
    NODE_ID = "centrifuge"
    OUTPUT_NAME_BY_BASENAME = {
        "centrifuge_output.tsv": "tabular_output",
        "centrifuge_output.sam": "sam_output",
        "centrifuge_report.tsv": "report",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "CentrifugeNode"
