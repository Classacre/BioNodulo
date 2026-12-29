"""The CRISPR pipeline: guide design, off-target search, amplicon editing analysis and a screen."""

from __future__ import annotations

from bionodulo.nodes.registry import NodeRegistry
from tests.support.templates import assert_graph, assert_output_rules, load_template, output_rule, param_of

NAME = "crispr_editing_pipeline"

NODES = {
    "genome_001": "input_fasta",
    "guide_design_001": "guide_rna_design",
    "cas_offinder_001": "cas_offinder",
    "crispresso2_001": "crispresso2",
    "mageck_count_001": "mageck_count",
    "mageck_test_001": "mageck_test",
    "amplicon_r1_001": "input_fastq",
    "amplicon_r2_001": "input_fastq",
    "screen_reads_001": "input_fastq",
    "library_001": "input_file",
    "gate_crispresso_report_001": "gate",
    "render_guide_design_tab_0": "table_preview",
    "render_guide_design_tab_1": "table_preview",
    "render_cas_offinder_tab_2": "table_preview",
    "render_gate_crispresso_report_tab_3": "html_preview",
    "render_mageck_test_tab_4": "table_preview",
}
WIRING = [
    "genome_001.reference -> guide_design_001.genome",
    "genome_001.reference -> cas_offinder_001.genome_fasta",
    "amplicon_r1_001.read1 -> crispresso2_001.r1",
    "amplicon_r2_001.read1 -> crispresso2_001.r2",
    "crispresso2_001.report -> gate_crispresso_report_001.value",
    "screen_reads_001.reads -> mageck_count_001.fastq_files",
    "library_001.file -> mageck_count_001.library_file",
    "mageck_count_001.count_table -> mageck_test_001.count_table",
    "guide_design_001.guides -> render_guide_design_tab_0.file",
    "guide_design_001.off_targets -> render_guide_design_tab_1.file",
    "cas_offinder_001.offtarget_sites -> render_cas_offinder_tab_2.file",
    "gate_crispresso_report_001.output -> render_gate_crispresso_report_tab_3.file",
    "mageck_test_001.gene_summary -> render_mageck_test_tab_4.file",
]
OUTPUTS = {
    "validated_genome": "genome_001",
    "designed_guides": "guide_design_001",
    "cas_offinder_sites": "cas_offinder_001",
    "crispresso_report_gate": "gate_crispresso_report_001",
    "mageck_counts": "mageck_count_001",
    "mageck_gene_summary": "mageck_test_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "genome_001.reference": ("fasta", 1),
    "amplicon_r1_001.read1": ("fastq", None),
    "amplicon_r2_001.read1": ("fastq", None),
    "screen_reads_001.reads": ("fastq", None),
    "library_001.file": ("tsv", None),
    "guide_design_001.guides": ("tsv", None),
    "mageck_count_001.count_table": ("tsv", None),
    "mageck_test_001.gene_summary": ("tsv", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_an_empty_off_target_list_and_a_headerless_library_are_valid() -> None:
    workflow = load_template(NAME)
    off_targets = output_rule(workflow, "cas_offinder_001.offtarget_sites")

    assert off_targets["expected_format"] == "text"
    assert off_targets["fail_on_error"] is True
    # A guide without off-target sites leaves the file empty.
    assert "min_size_bytes" not in off_targets
    # The MAGeCK demo library has no header row to require fields of.
    assert "required_fields" not in output_rule(workflow, "library_001.file")


def test_the_amplicon_reads_come_from_the_edit_the_amplicon_is_of() -> None:
    workflow = load_template(NAME)

    # CRISPResso2 aligns them against a human TRAC amplicon; unrelated reads never match.
    for node_id, mate in (("amplicon_r1_001", "R1"), ("amplicon_r2_001", "R2")):
        (source,) = param_of(workflow, node_id, "reads")
        assert source.endswith(f"/testdata-edition/hCas9-TRAC-a_{mate}.fastq.gz"), source


def test_mageck_compares_samples_that_were_counted() -> None:
    workflow = load_template(NAME)
    counted = param_of(workflow, "mageck_count_001", "sample_labels").split(",")

    assert param_of(workflow, "mageck_test_001", "treatment_labels") in counted
    assert param_of(workflow, "mageck_test_001", "control_labels") in counted


def test_crispr_fastq_edges_match_backend_and_editor_port_types(builtin_registry: NodeRegistry) -> None:
    provider = builtin_registry.get("input_fastq")
    crispresso = builtin_registry.get("crispresso2")
    assert provider is not None
    assert crispresso is not None
    source_type = provider.RETURN_TYPES[provider.RETURN_NAMES.index("read1")]
    assert source_type == crispresso.INPUT_TYPES()["required"]["r1"][0] == "FASTQ"
    assert source_type == crispresso.INPUT_TYPES()["optional"]["r2"][0] == "FASTQ"

    editor_info = builtin_registry.object_info()
    provider_info = editor_info["input_fastq"]
    editor_source_type = provider_info["output"][provider_info["output_name"].index("read1")]
    assert editor_source_type == editor_info["crispresso2"]["input"]["required"]["r1"][0] == "FASTQ"
    assert editor_source_type == editor_info["crispresso2"]["input"]["optional"]["r2"][0] == "FASTQ"
    assert editor_info["mageck_count"]["input"]["required"]["fastq_files"][0] == "FILE"
