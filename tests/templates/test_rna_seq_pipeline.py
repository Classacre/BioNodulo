"""The RNA-Seq pipeline: trimmed and gated reads aligned, counted, normalized and checked."""

from __future__ import annotations

from tests.support.templates import assert_graph, assert_output_rules, load_template, param_of

NAME = "rna_seq_pipeline"

NODES = {
    "gate_trimmed_reads_001": "gate",
    "normalize_counts_001": "normalize_data",
    "counts_heatmap_001": "r_pheatmap",
    "mqc_001": "multiqc",
    "qualimap_001": "qualimap",
    "flagstat_001": "samtools_flagstat",
    "qc_dashboard_001": "qc_dashboard",
    "qc_dashboard_preview_001": "html_preview",
    "render_counts_tab_0": "table_preview",
    "render_normalize_counts_tab_1": "table_preview",
    "render_flagstat_tab_1": "table_preview",
}
WIRING = [
    "reads_001.reads -> fastp_001.reads",
    "fastp_001.trimmed_reads -> gate_trimmed_reads_001.value",
    "gate_trimmed_reads_001.output -> hisat2_001.reads",
    "ref_001.reference -> hisat2_build_001.reference",
    "hisat2_001.alignment -> view_001.alignment",
    "sort_001.sorted_bam -> counts_001.alignment",
    "counts_001.counts -> normalize_counts_001.table",
    "normalize_counts_001.normalized_table -> counts_heatmap_001.data_csv",
    "reads_001.reads -> qc_001.reads",
    "qc_001.report_dir -> mqc_001.reports",
    "flagstat_001.stats -> mqc_001.reports",
    "view_001.bam -> sort_001.alignment",
    "sort_001.sorted_bam -> qualimap_001.bam",
    "annot_001.annotation -> qualimap_001.feature_file",
    "sort_001.sorted_bam -> flagstat_001.bam",
    "qc_001.report_dir -> qc_dashboard_001.fastqc_dir",
    "flagstat_001.stats -> qc_dashboard_001.alignment_stats",
    "qc_dashboard_001.qc_dashboard -> qc_dashboard_preview_001.file",
    "annot_001.annotation -> counts_001.reference_gene_sets",
    "counts_001.counts -> render_counts_tab_0.file",
    "normalize_counts_001.normalized_table -> render_normalize_counts_tab_1.file",
    "flagstat_001.stats -> render_flagstat_tab_1.file",
]
OUTPUTS = {
    "alignment_qc": "qualimap_001",
    "qc_dashboard": "qc_dashboard_001",
    "report": "qc_dashboard_001",
    "validated_multiqc_report": "mqc_001",
    "validated_reference": "ref_001",
    "validated_reads": "reads_001",
    "trimmed_reads_quality_gate": "gate_trimmed_reads_001",
    "validated_annotation": "annot_001",
    "normalized_counts": "normalize_counts_001",
    "counts_heatmap": "counts_heatmap_001",
    "qc_dashboard_preview": "qc_dashboard_preview_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "mqc_001.report": ("text", None),
    "ref_001.reference": ("fasta", 1),
    "reads_001.reads": ("fastq", 1),
    "annot_001.annotation": ("text", None),
    "qualimap_001.report": ("auto", None),
    "qualimap_001.report_dir": ("directory", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_nothing_reads_qualimaps_html_report_away_from_its_folder() -> None:
    workflow = load_template(NAME)

    # The report links its pictures relatively, so alone it would show broken.
    assert not [edge for edge in workflow["edges"] if edge["from"] == {"node": "qualimap_001", "output": "report"}]


def test_featurecounts_counts_paired_fragments_by_gene_for_the_heatmap() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "counts_001", "gff_feature_type") == "gene"
    assert param_of(workflow, "counts_001", "gff_feature_attribute") == "ID"
    assert param_of(workflow, "counts_001", "paired_end_status") == "PE_fragments"
    # featureCounts names its identifier column Geneid; pheatmap reads CSV.
    assert param_of(workflow, "normalize_counts_001", "id_columns") == "Geneid"
    assert param_of(workflow, "normalize_counts_001", "output_type") == "CSV"
