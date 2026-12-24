"""Focused owner for ``art_solid``."""

from pathlib import Path

from .adapter import ARTSOLiDNode as _NodeContract


class ARTSOLiDNode(_NodeContract):
    NODE_ID = "art_solid"
    CACHE_VERSION = "outputs-by-name"

    @classmethod
    def MAP_PLANNED_OUTPUTS(cls, planned_paths: list[Path]) -> dict[str, Path]:
        """ART calls the first read of a pair output_F3.fq in both paired modes; only mate pairs have output_R3.fq."""
        mates = any(path.name == "output_R3.fq" for path in planned_paths)
        names = {
            "output.fq": "output_fq1_single",
            "output_F3.fq": "output_fq1_mate" if mates else "output_fq1_paired",
            "output_F5.fq": "output_fq2_paired",
            "output_R3.fq": "output_fq2_mate",
            "output.sam": "output_sam",
        }
        return {names[path.name]: path for path in planned_paths}
