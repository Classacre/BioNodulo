"""Focused owner for ``checkm_taxonomy_wf``."""

from pathlib import Path

from .adapter import _CheckMTaxonomyWFContract


class CheckMTaxonomyWFNode(_CheckMTaxonomyWFContract):
    NODE_ID = "checkm_taxonomy_wf"
    # checkm taxonomy_wf names the marker set after the taxon, so that name is not fixed: a mapper, not a table.
    OUTPUT_NAME_BY_BASENAME_FIXED = {
        "results.tsv": "results",
        "hmmer_analyze": "hmmer_analyze",
        "bin_stats.analyze.tsv": "bin_stats_analyze",
        "checkm_hmm_info.pkl.gz": "checkm_hmm_info",
        "hmmer_analyze_ali": "hmmer_analyze_ali",
        "bin_stats_ext.tsv": "bin_stats_ext",
        "marker_gene_stats.tsv": "marker_gene_stats",
    }
    UPSTREAM_SYMBOL = "CheckMTaxonomyWFNode"

    @classmethod
    def MAP_PLANNED_OUTPUTS(cls, planned_paths: list[Path]) -> dict[str, Path]:
        mapped: dict[str, Path] = {}
        for position, planned in enumerate(planned_paths):
            path = Path(planned)
            name = "marker_file" if path.suffix == ".ms" else cls.OUTPUT_NAME_BY_BASENAME_FIXED.get(path.name)
            mapped[name or f"output_{position}"] = path
        return mapped
