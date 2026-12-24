"""Focused owner for ``snippy_core``."""

from bionodulo.nodes.builtin._bacterial_assembly_adapter import _SnippyCoreContract


class SnippyCoreNode(_SnippyCoreContract):
    NODE_ID = "snippy_core"
    OUTPUT_NAME_BY_BASENAME = {
        "core.aln": "alignment_fasta",
        "core.full.aln": "full_alignment_fasta",
        "core.tab": "alignment_table",
        "core.txt": "alignment_summary",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "SnippyCoreNode"
