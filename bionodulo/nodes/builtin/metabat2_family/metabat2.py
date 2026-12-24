"""Focused owner for ``metabat2``."""

from .adapter import MetaBAT2Node as _NodeContract


class MetaBAT2Node(_NodeContract):
    NODE_ID = "metabat2"
    OUTPUT_NAME_BY_BASENAME = {
        "bins": "bins",
        "bin.MemberMatrix.txt": "bin_saveCls",
        "bin_onlyLabel": "bin_onlyLabel",
        "bin.lowDepth.fa": "lowDepth",
        "bin.tooShort.fa": "tooShort",
        "bin.unbinned.fa": "unbinned",
        "process_log.txt": "process_log",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "MetaBAT2Node"
