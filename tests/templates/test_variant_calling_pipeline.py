"""The variant calling pipeline: GATK small variants and structural variants from one indexed BAM."""

from __future__ import annotations

from pathlib import Path

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry
from tests.support.templates import assert_graph, assert_output_rules, load_template, param_of

NAME = "variant_calling_pipeline"

NODES = {
    "ref_sidecars_001": "samtools_faidx",
    "markdup_001": "samtools_markdup",
    "index_001": "samtools_index",
    "gatk_001": "gatk_haplotype_caller",
    "gatk_genotype_001": "gatk_genotype_gvcfs",
    "gatk_retry_001": "retry",
    "snpeff_001": "snpeff",
    "prioritize_vcf_001": "filter_vcf",
    "vcf_stats_001": "vcf_stats_chart",
    "coverage_plot_001": "coverage_plot",
    "manta_sv_001": "manta_call",
    "delly_sv_001": "delly_call",
    "gate_prioritized_vcf_001": "gate",
    "render_gate_prioritized_vcf_tab_0": "vcf_stats_chart",
}
WIRING = [
    "reads_001.reads -> bwa_001.reads",
    "ref_001.reference -> ref_sidecars_001.reference",
    "ref_sidecars_001.reference -> bwa_idx_001.reference",
    "bwa_001.alignment -> view_001.alignment",
    "fixmate_001.fixmate_bam -> sort_001.alignment",
    "sort_001.sorted_bam -> markdup_001.bam",
    "markdup_001.marked_bam -> index_001.bam",
    "index_001.indexed_bam -> gatk_retry_001.input",
    "gatk_retry_001.passthrough -> gatk_001.bam",
    "index_001.bai -> gatk_001.bam_index",
    "ref_sidecars_001.reference -> gatk_001.reference",
    "ref_sidecars_001.fai_index -> gatk_001.reference_index",
    "ref_sidecars_001.sequence_dictionary -> gatk_001.sequence_dictionary",
    "gatk_001.vcf -> gatk_genotype_001.gvcf",
    "gatk_001.vcf_index -> gatk_genotype_001.gvcf_index",
    "ref_sidecars_001.reference -> gatk_genotype_001.reference",
    "ref_sidecars_001.fai_index -> gatk_genotype_001.reference_index",
    "ref_sidecars_001.sequence_dictionary -> gatk_genotype_001.sequence_dictionary",
    "gatk_genotype_001.vcf -> filter_001.input_file",
    "markdup_001.marked_bam -> flagstat_001.bam",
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
    "index_001.indexed_bam -> coverage_plot_001.alignment",
    "index_001.bai -> coverage_plot_001.alignment_index",
    "index_001.indexed_bam -> manta_sv_001.bam",
    "index_001.bai -> manta_sv_001.bam_index",
    "ref_sidecars_001.reference -> manta_sv_001.reference",
    "ref_sidecars_001.fai_index -> manta_sv_001.reference_index",
    "index_001.indexed_bam -> delly_sv_001.bam",
    "index_001.bai -> delly_sv_001.bam_index",
    "ref_sidecars_001.reference -> delly_sv_001.reference",
    "ref_sidecars_001.fai_index -> delly_sv_001.reference_index",
    "gate_prioritized_vcf_001.output -> render_gate_prioritized_vcf_tab_0.vcf",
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
    "gatk_retry_policy": "gatk_retry_001",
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


def test_the_haplotype_caller_writes_the_gvcf_the_genotyper_reads() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "gatk_001", "emit_ref_confidence") == "GVCF"
    # The sample is a haploid bacterium.
    assert param_of(workflow, "gatk_001", "sample_ploidy") == 1


def test_delly_calls_variants_rather_than_genotyping_known_ones() -> None:
    assert param_of(load_template(NAME), "delly_sv_001", "mode") == "call"


def test_the_reads_carry_the_read_group_gatk_requires() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "bwa_001", "read_group") == "@RG\\tID:sample1\\tSM:sample1\\tPL:ILLUMINA"
    assert param_of(workflow, "bwa_001", "mark_shorter_splits") is True


@pytest.mark.asyncio
async def test_variant_template_dry_run_preserves_retry_bam_sidecar_pair(tmp_path: Path, builtin_registry: NodeRegistry) -> None:
    """The retry policy must not invent a new BAM basename in the plan.

    GATK receives the BAM through ``retry.passthrough`` while its BAI is wired
    directly from ``samtools_index``.  The retry node returns its input
    unchanged at runtime, so a dry run must model that same identity or GATK's
    explicit colocated-index validation rejects an otherwise valid template.
    """
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=builtin_registry,
    )

    preview = await executor.dry_run(
        "variant-template",
        load_template(NAME),
        options={
            "parameters": {
                "snpeff_genome": "stub",
                "snpeff_database": "/inputs/snpEffectPredictor.bin",
            }
        },
    )

    assert preview["status"] == "dry_run"
    plans = {node["node_id"]: node for node in preview["nodes"]}
    retry = plans["gatk_retry_001"]
    gatk = plans["gatk_001"]

    assert retry["planned_outputs"]["passthrough"] == retry["inputs"]["input"]
    bam = Path(gatk["inputs"]["bam"])
    bam_index = Path(gatk["inputs"]["bam_index"])
    assert bam_index == Path(f"{bam}.bai")
