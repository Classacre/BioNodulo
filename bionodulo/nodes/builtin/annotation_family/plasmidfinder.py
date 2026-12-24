"""Focused owner for ``plasmidfinder``."""

from bionodulo.nodes.builtin._bacterial_typing_adapter import _PlasmidFinderContract


class PlasmidFinderNode(_PlasmidFinderContract):
    NODE_ID = "plasmidfinder"
    OUTPUT_NAME_BY_BASENAME = {
        "data.json": "json_file",
        "Hit_in_genome_seq.fsa": "hit_file",
        "Plasmid_seqs.fsa": "plasmid_file",
        "results_tab.tsv": "result_file",
        "results.txt": "raw_file",
        "log.txt": "log_file",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "PlasmidFinderNode"
