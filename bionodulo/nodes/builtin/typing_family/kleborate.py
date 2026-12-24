"""Focused owner for ``kleborate``."""

from bionodulo.nodes.builtin._bacterial_typing_adapter import _KleborateContract


class KleborateNode(_KleborateContract):
    NODE_ID = "kleborate"
    OUTPUT_NAME_BY_BASENAME = {
        "kleborate_concise_results.tsv": "concise",
        "kleborate_results.tsv": "full",
        "kleborate_kaptive_k_results.tsv": "kaptive_k",
        "kleborate_kaptive_o_results.tsv": "kaptive_o",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "KleborateNode"
