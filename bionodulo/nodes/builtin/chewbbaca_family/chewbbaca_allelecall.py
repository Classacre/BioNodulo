"""Focused owner for ``chewbbaca_allelecall``."""

from pathlib import Path

from .adapter import _ChewBBACAAlleleCallContract


class ChewBBACAAlleleCallNode(_ChewBBACAAlleleCallContract):
    NODE_ID = "chewbbaca_allelecall"
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "ChewBBACAAlleleCallNode"

    @classmethod
    def MAP_PLANNED_OUTPUTS(cls, planned_paths: list[Path]) -> dict[str, Path]:
        """The tool writes its tables and its logs into one folder, so that folder is both of these outputs."""
        folder, _the_same_folder, *selected = planned_paths
        names = {
            "unclassified_sequences.fasta": "unclassified_fasta",
            "missing_classes.fasta": "missing_fasta",
            "novel_alleles.fasta": "novel_fasta",
        }
        return {
            "allelecall_results": folder,
            "allelecall_log": folder,
            **{names[path.name]: path for path in selected},
        }
