"""Focused owner for ``shovill``."""

from bionodulo.nodes.builtin._bacterial_assembly_adapter import _ShovillContract


class ShovillNode(_ShovillContract):
    NODE_ID = "shovill"
    OUTPUT_NAME_BY_BASENAME = {
        "shovill.log": "shovill_std_log",
        "contigs.fa": "contigs",
        "spades.gfa": "contigs_graph",
        "shovill.bam": "bamfiles",
        "skesa.gfa": "skesa_gfa",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "ShovillNode"
