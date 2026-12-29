"""The WGS variant pipeline: FreeBayes small variants and structural variants from one indexed BAM."""

from __future__ import annotations

from tests.support.templates import assert_graph, assert_output_rules, load_template, param_of

NAME = "wgs_variant_pipeline"

NODES = {
    "ref_sidecars_001": "samtools_faidx",
    "markdup_001": "samtools_markdup",
    "idx_001": "samtools_index",
    "snpeff_001": "snpeff",
    "prioritize_vcf_001": "filter_vcf",
    "vcf_stats_001": "vcf_stats_chart",
    "coverage_plot_001": "coverage_plot",
    "manta_sv_001": "manta_call",
    "delly_sv_001": "delly_call",
    "gate_prioritized_vcf_001": "gate",
    "render_gate_prioritized_vcf_tab_0": "vcf_stats_chart",
    "render_manta_sv_tab_0": "vcf_stats_chart",
    "render_delly_sv_tab_1": "vcf_stats_chart",
}
WIRING = [
    "reads_001.reads -> fastp_001.reads",
    "ref_001.reference -> ref_sidecars_001.reference",
    "ref_sidecars_001.reference -> bwa_idx_001.reference",
    "bwa_001.alignment -> view_001.alignment",
    "fixmate_001.fixmate_bam -> sort_001.alignment",
    "sort_001.sorted_bam -> markdup_001.bam",
    "markdup_001.marked_bam -> idx_001.bam",
    "idx_001.indexed_bam -> fb_001.bam",
    "idx_001.bai -> fb_001.bam_index",
    "ref_sidecars_001.reference -> fb_001.reference",
    "ref_sidecars_001.fai_index -> fb_001.reference_index",
    "reads_001.reads -> qc_001.reads",
    "view_001.bam -> collate_001.bam",
    "collate_001.name_collated_bam -> fixmate_001.bam",
    "filter_001.filtered_vcf -> snpeff_001.vcf",
    "ref_001.reference -> snpeff_build_001.reference",
    "snpeff_gff_001.file -> snpeff_build_001.annotation",
    "snpeff_build_001.predictor_database -> snpeff_001.database",
    "filter_001.filtered_vcf -> vcf_stats_001.vcf",
    "snpeff_001.annotated_vcf -> prioritize_vcf_001.vcf",
    "prioritize_vcf_001.filtered_vcf -> gate_prioritized_vcf_001.value",
    "idx_001.indexed_bam -> coverage_plot_001.alignment",
    "idx_001.bai -> coverage_plot_001.alignment_index",
    "idx_001.indexed_bam -> manta_sv_001.bam",
    "idx_001.bai -> manta_sv_001.bam_index",
    "ref_sidecars_001.reference -> manta_sv_001.reference",
    "ref_sidecars_001.fai_index -> manta_sv_001.reference_index",
    "idx_001.indexed_bam -> delly_sv_001.bam",
    "idx_001.bai -> delly_sv_001.bam_index",
    "ref_sidecars_001.reference -> delly_sv_001.reference",
    "ref_sidecars_001.fai_index -> delly_sv_001.reference_index",
    "gate_prioritized_vcf_001.output -> render_gate_prioritized_vcf_tab_0.vcf",
    "manta_sv_001.sv_vcf -> render_manta_sv_tab_0.vcf",
    "delly_sv_001.sv_vcf -> render_delly_sv_tab_1.vcf",
]
OUTPUTS = {
    "vcf": "prioritize_vcf_001",
    "variant_stats": "vcf_stats_001",
    "validated_reference": "ref_001",
    "validated_reads": "reads_001",
    "validated_multiqc_report": "mqc_001",
    "coverage_plot": "coverage_plot_001",
    "prioritized_vcf": "prioritize_vcf_001",
    "prioritized_vcf_quality_gate": "gate_prioritized_vcf_001",
    "manta_sv": "manta_sv_001",
    "delly_sv": "delly_sv_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "reads_001.reads": ("fastq", 1),
    "ref_001.reference": ("fasta", 1),
    "mqc_001.report": ("text", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_the_reads_carry_a_read_group() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "bwa_001", "read_group") == "@RG\\tID:wgs1\\tSM:wgs1\\tPL:ILLUMINA"
    assert param_of(workflow, "bwa_001", "mark_shorter_splits") is True


def test_manta_is_run_for_a_whole_genome() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "manta_sv_001", "exome") is False
    assert param_of(workflow, "manta_sv_001", "rna") is False


def test_delly_calls_variants_rather_than_genotyping_known_ones() -> None:
    assert param_of(load_template(NAME), "delly_sv_001", "mode") == "call"
