"""Tests for the domain gold-standard viz nodes (Krona, Scanpy)."""

from __future__ import annotations

from bionodulo.nodes.builtin.metagenomics_family.krona import KronaTaxonomyNode
from bionodulo.nodes.builtin.single_cell_spatial_family.scanpy_umap import ScanpyUmapNode
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.paths import posix

def test_krona_and_scanpy_nodes_registered_for_discovery() -> None:
    info = shared_builtin_registry().object_info()
    assert info["krona"]["category"] == "metagenomics"
    assert info["scanpy_umap"]["category"] == "single_cell"
    assert "ktImportTaxonomy" in KronaTaxonomyNode.REQUIRED_EXECUTABLES
    assert "scanpy" in ScanpyUmapNode.REQUIRED_CONDA_PACKAGES


def test_inline_preview_flag_marks_terminal_visual_nodes() -> None:
    info = shared_builtin_registry().object_info()
    # Terminal-visual producers render on the node (no separate preview sink).
    for nid in ("bar_chart", "volcano_plot", "heatmap", "r_plot", "r_pheatmap",
                "quast", "krona", "multiqc", "coverage_plot"):
        assert info[nid]["inline_preview"] is True, nid
    # Sinks, multi-figure, and non-visual tools are not inline-previewable.
    for nid in ("image_preview", "html_preview", "table_preview", "text_preview",
                "scanpy_umap", "bwa_mem", "samtools_sort"):
        assert info[nid]["inline_preview"] is False, nid


def test_krona_command_targets_kraken_columns() -> None:
    cmd = KronaTaxonomyNode.render_command({
        "classification": "reads.kraken",
        "taxonomy": "taxonomy",
        "query_column": 2,
        "taxid_column": 3,
        "output": "krona-output",
    })
    assert cmd[0] == "ktImportTaxonomy"
    assert "-q" in cmd and "2" in cmd and "-t" in cmd and "3" in cmd
    assert cmd[cmd.index("-tax") + 1] == "taxonomy"
    assert cmd[-1] == "reads.kraken"
    assert "krona-output/krona.html" in posix(cmd)


def test_scanpy_script_runs_standard_pipeline() -> None:
    script = ScanpyUmapNode._build_script(
        h5="m.h5", min_genes=200, min_cells=3, n_pcs=30, n_neighbors=15,
        resolution=1.0, umap_png="umap.png", violin_png="qc.png",
    )
    for needle in (
        "import scanpy as sc",
        "read_10x_h5",
        "sc.pp.pca",
        "sc.tl.umap",
        "sc.tl.leiden",
        'flavor="igraph"',
        "umap.png",
        "qc.png",
    ):
        assert needle in script
