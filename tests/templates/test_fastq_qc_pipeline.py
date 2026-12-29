"""The FASTQ QC pipeline: trim, check, aggregate, and stop on an unusable report."""

from __future__ import annotations

from tests.support.templates import assert_graph, assert_output_rules, load_template, param_of

NAME = "fastq_qc_pipeline"

NODES = {
    "fastqc_001": "fastqc",
    "fastp_001": "fastp",
    "multiqc_001": "multiqc",
    "validate_multiqc_001": "data_validator",
    "gate_multiqc_001": "gate",
    "qc_dashboard_001": "qc_dashboard",
    "qc_dashboard_preview_001": "html_preview",
}
WIRING = [
    "input_fastq_001.reads -> fastp_001.reads",
    "fastp_001.trimmed_reads -> fastqc_001.reads",
    "fastqc_001.report_dir -> multiqc_001.reports",
    "fastp_001.json_report -> multiqc_001.reports",
    "multiqc_001.report -> validate_multiqc_001.input",
    "validate_multiqc_001.passed -> gate_multiqc_001.value",
    "fastqc_001.report_dir -> qc_dashboard_001.fastqc_dir",
    "qc_dashboard_001.qc_dashboard -> qc_dashboard_preview_001.file",
]
OUTPUTS = {
    "validated_report": "validate_multiqc_001",
    "qc_dashboard": "qc_dashboard_001",
    "trimmed_reads": "fastp_001",
    "validated_reads": "input_fastq_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "input_fastq_001.reads": ("fastq", 1),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_the_multiqc_report_must_exist_before_the_gate_passes() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "validate_multiqc_001", "expected_format") == "text"
    assert param_of(workflow, "validate_multiqc_001", "min_size_bytes") > 0
