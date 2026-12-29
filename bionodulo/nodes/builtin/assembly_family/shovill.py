"""Focused owner for ``shovill``."""

from bionodulo.nodes.builtin._bacterial_assembly_adapter import _ShovillContract


class ShovillNode(_ShovillContract):
    NODE_ID = "shovill"
    # The graph carries the assembler's name (GRAPH_BY_ASSEMBLER); skesa writes
    # none, so nothing can stand under the wrapper's ``skesa_gfa`` output.
    OUTPUT_NAME_BY_BASENAME = {
        "shovill.log": "shovill_std_log",
        "contigs.fa": "contigs",
        "spades.gfa": "contigs_graph",
        "megahit.fastg": "contigs_graph",
        "velvet.LastGraph": "contigs_graph",
        "shovill.bam": "bamfiles",
    }
    CACHE_VERSION = "outputs-by-name-graph-per-assembler"
    UPSTREAM_SYMBOL = "ShovillNode"
