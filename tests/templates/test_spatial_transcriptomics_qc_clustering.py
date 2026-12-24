"""The spatial transcriptomics pipeline: Squidpy reads a Visium folder, Scanpy clusters its H5AD."""

from __future__ import annotations

from bionodulo.manager.example_data import EXAMPLE_DATA_MANIFEST
from tests.support.templates import assert_graph, assert_output_rules, load_template, nodes_by_id, param_of

NAME = "spatial_transcriptomics_qc_clustering"

NODES = {
    "visium_outs_001": "input_directory",
    "squidpy_qc_001": "squidpy_qc",
    "spatial_plot_preview_001": "image_preview",
    "scanpy_spatial_001": "scanpy_spatial",
    "scanpy_umap_preview_001": "image_preview",
}
WIRING = [
    "visium_outs_001.directory -> squidpy_qc_001.visium_path",
    "squidpy_qc_001.spatial_plot -> spatial_plot_preview_001.file",
    "scanpy_spatial_001.umap -> scanpy_umap_preview_001.file",
    "squidpy_qc_001.adata -> scanpy_spatial_001.adata",
]
OUTPUTS = {
    "validated_visium_outs": "visium_outs_001",
    "squidpy_adata": "squidpy_qc_001",
    "spatial_plot_preview": "spatial_plot_preview_001",
    "scanpy_clusters": "scanpy_spatial_001",
    "scanpy_umap_preview": "scanpy_umap_preview_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "visium_outs_001.directory": ("directory", None),
    "squidpy_qc_001.adata": ("auto", None),
    "scanpy_spatial_001.clusters": ("csv", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_spatial_example_stages_complete_matching_visium_image_pair() -> None:
    note = nodes_by_id(load_template(NAME))["note_spatial_transcriptomics_pipeline"]["params"]["text"]
    spatial_files = {
        item.filename: item.url
        for item in EXAMPLE_DATA_MANIFEST
        if item.category == "spatial_transcriptomics"
    }

    image_names = {
        "visium_outs/spatial/tissue_hires_image.png",
        "visium_outs/spatial/tissue_lowres_image.png",
    }
    assert image_names <= spatial_files.keys()
    assert {
        str(spatial_files[name]).rsplit("/spatial/", 1)[0]
        for name in image_names
    } == {
        "https://raw.githubusercontent.com/nf-core/test-datasets/spatialvi/testdata/"
        "human-brain-cancer-11-mm-capture-area-ffpe-2-standard_v2_ffpe_cytassist/outs"
    }
    assert "both hires and lowres tissue images" in note


def test_spatial_template_thresholds_match_the_downsampled_visium_fixture() -> None:
    """The nf-core spatialvi fixture is tiny; QC thresholds must stay reachable.

    Measured against the staged matrix (raw_feature_bc_matrix.h5): 19023 genes
    x 11397 spots, 7089 non-empty, and the busiest spot carries only ~22
    counts. Production-style values (min_counts=500, min_genes=200) filter
    every spot away and squidpy_qc exits 1 with "Too few spots or genes after
    filtering". Keep these thresholds small or swap in a deeper dataset.
    """
    workflow = load_template(NAME)

    max_counts_per_spot = 22
    assert param_of(workflow, "squidpy_qc_001", "min_counts") <= max_counts_per_spot
    assert param_of(workflow, "scanpy_spatial_001", "min_genes") <= max_counts_per_spot


def test_spatial_manifest_stages_the_matrix_that_actually_has_counts() -> None:
    """filtered_feature_bc_matrix.h5 upstream is a 1-gene all-zero stub.

    The readers look for that filename, so the manifest deliberately stages
    the raw matrix under it. Reverting the URL silently empties the pipeline.
    """
    entry = next(
        item
        for item in EXAMPLE_DATA_MANIFEST
        if item.category == "spatial_transcriptomics"
        and item.filename.endswith("filtered_feature_bc_matrix.h5")
    )
    assert entry.url.endswith("raw_feature_bc_matrix.h5")
