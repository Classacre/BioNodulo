"""The single-cell pipeline quantifies with STARsolo and builds its own STAR index.

Cell Ranger cannot be used unattended: 10x distributes it under a click-through
licence, its download answers 403 to an automated fetch and no conda channel may
redistribute it. STARsolo is open and emits the same Matrix-Market triple Scanpy
reads. The index is built here because the public tiny reference ships star/Genome
and star/SAindex but no star/SA.
"""

from __future__ import annotations

from tests.support.templates import assert_graph, load_template, node_types, param_of

NAME = "single_cell_pipeline"

NODES = {
    "genome_fasta_001": "input_fasta",
    "genes_gtf_001": "input_gff",
    "star_index_001": "star_index",
    "r1_001": "input_fastq",
    "r2_001": "input_fastq",
    "starsolo_001": "starsolo_count",
    "qc_dashboard_001": "qc_dashboard",
    "qc_dashboard_preview_001": "html_preview",
    "scanpy_umap_001": "scanpy_umap",
    "render_umap_ima_1": "image_preview",
}
WIRING = [
    "genome_fasta_001.reference -> star_index_001.reference",
    "genes_gtf_001.annotation -> star_index_001.gtf",
    "star_index_001.index -> starsolo_001.genome_dir",
    "r2_001.read1 -> starsolo_001.cdna_fastq",
    "r1_001.read1 -> starsolo_001.barcode_fastq",
    "starsolo_001.filtered_matrix -> scanpy_umap_001.matrix_h5",
    "scanpy_umap_001.umap_png -> render_umap_ima_1.file",
    "scanpy_umap_001.qc_violin_png -> render_qc_violin_ima_2.file",
    "qc_dashboard_001.qc_dashboard -> qc_dashboard_preview_001.file",
]
OUTPUTS = {
    "genome_fasta": "genome_fasta_001",
    "gene_annotation": "genes_gtf_001",
    "starsolo_log": "starsolo_001",
    "qc_dashboard": "qc_dashboard_001",
    "qc_dashboard_preview": "qc_dashboard_preview_001",
    "filtered_matrix": "starsolo_001",
    "raw_matrix": "starsolo_001",
    "umap": "scanpy_umap_001",
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_the_template_needs_no_licensed_tool() -> None:
    assert "cellranger_count" not in node_types(load_template(NAME)).values()


def test_the_settings_fit_the_tiny_10x_v3_data() -> None:
    workflow = load_template(NAME)

    # A 48 Mb genome needs genomeSAindexNbases <= log2(length)/2 - 1 (about 11.7);
    # STAR's default of 14 sizes for a genome some 250 times larger and is killed.
    assert param_of(workflow, "star_index_001", "genome_sa_index_nbases") == 11
    # tinygex is 10x v3: read 1 is a 16 bp cell barcode and a 12 bp UMI.
    assert param_of(workflow, "starsolo_001", "cb_length") == 16
    assert param_of(workflow, "starsolo_001", "umi_length") == 12
    # The reference is chr21 only, 343 genes and a median of 16 per cell: Scanpy's
    # usual 200 leaves no cell.
    assert param_of(workflow, "scanpy_umap_001", "min_genes") <= 16
