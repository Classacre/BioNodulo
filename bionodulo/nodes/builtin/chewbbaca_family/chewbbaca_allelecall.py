"""Focused owner for ``chewbbaca_allelecall``."""

from pathlib import Path
from typing import Any

from .adapter import _ChewBBACAAlleleCallContract


class ChewBBACAAlleleCallNode(_ChewBBACAAlleleCallContract):
    NODE_ID = "chewbbaca_allelecall"
    CACHE_VERSION = "3.3.10-files"
    UPSTREAM_SYMBOL = "ChewBBACAAlleleCallNode"

    @classmethod
    def MAP_PLANNED_OUTPUTS(cls, planned_paths: list[Path]) -> dict[str, Any]:
        """The table of allelic profiles is one of the result tables and an output of its own."""
        names = {
            "unclassified_sequences.fasta": "unclassified_fasta",
            "missing_classes.fasta": "missing_fasta",
            "novel_alleles.fasta": "novel_fasta",
        }
        profiles, log, *selected = planned_paths
        return {
            "allelecall_results": [profiles],
            "allelecall_log": [log],
            **{names[path.name]: path for path in selected},
            "allelic_profiles": profiles,
        }

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        """Return every table and every log of the result folder, and the novel alleles when there are some."""
        paths = [Path(path) for path in await super().run(**kwargs)]
        outputs = {
            name: str(path)
            for name, path in self.MAP_PLANNED_OUTPUTS(paths).items()
            if not isinstance(path, list) and path.exists()
        }
        folder = paths[0].parent
        return {
            "outputs": {
                "allelecall_results": [str(path) for path in sorted(folder.glob("*.tsv"))],
                "allelecall_log": [str(path) for path in sorted(folder.glob("*.txt"))],
                **outputs,
            }
        }
