"""Stable owner for ``hybpiper``."""

from .adapter import _HybPiperContract


class HybPiperNode(_HybPiperContract):
    NODE_ID = "hybpiper"
    OUTPUT_NAME_BY_BASENAME = {
        "target_file_fixed.fasta": "fixed_targetfile",
        "hybpiper.ctl": "targetfile_ctl_file",
        "fix_targetfile_report.tsv": "targetfile_report",
        "hybpiper_archive.tar": "hybpiper_archive",
        "hybpiper_stats": "hybpiper_stats",
        "hybpiper_heatmaps": "hybpiper_heatmaps",
        "dna_sequences": "dna_sequences",
        "aa_sequences": "aa_sequences",
        "intron_sequences": "intron_sequences",
        "supercontig_sequences": "supercontig_sequences",
        "namelist.txt": "dummy_output",
    }
    CACHE_VERSION = "outputs-by-name-namelist"
    UPSTREAM_SYMBOL = "HybPiperNode"
