"""Focused owner for ``bbtools_bbnorm``."""

from pathlib import Path
from typing import Any

from .adapter import BBToolsBBNormNode as _NodeContract


class BBToolsBBNormNode(_NodeContract):
    NODE_ID = "bbtools_bbnorm"
    CACHE_VERSION = "pair-output"

    @classmethod
    def MAP_PLANNED_OUTPUTS(cls, planned_paths: list[Path]) -> dict[str, Any]:
        """Each file under its own output, and the two files of a pair together under ``normalised_pair``."""
        names = {
            "normalised_R1.fastq": "normalised_R1",
            "normalised_R2.fastq": "normalised_R2",
            "discarded.fastq": "discarded_reads",
            "kmer_hist_input.tabular": "kmer_hist_input",
            "kmer_hist_output.tabular": "kmer_hist_output",
        }
        mapped: dict[str, Any] = {names[path.name]: path for path in planned_paths}
        if "normalised_R2" in mapped:
            mapped["normalised_pair"] = [mapped["normalised_R1"], mapped["normalised_R2"]]
        return mapped
