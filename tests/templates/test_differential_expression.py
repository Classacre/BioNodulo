"""The transcript quantification pipeline: Salmon and kallisto side by side, then compared."""

from __future__ import annotations

from tests.support.templates import assert_graph, assert_output_rules, load_template, nodes_by_id, param_of

NAME = "differential_expression"

NODES = {
    "salmon_quant_columns_001": "extract_columns",
    "kallisto_quant_columns_001": "extract_columns",
    "quant_comparison_001": "join_tables",
    "mqc_001": "multiqc",
    "render_salmon_quant_tab_0": "table_preview",
    "render_kallisto_quant_tab_1": "table_preview",
    "render_quant_comparison_tab_2": "table_preview",
}
WIRING = [
    "tx_001.reference -> salmon_idx_001.transcripts",
    "reads_001.reads -> salmon_quant_001.reads",
    "tx_001.reference -> kallisto_idx_001.transcripts",
    "reads_001.reads -> kallisto_quant_001.reads",
    "salmon_quant_001.quant_dir -> mqc_001.reports",
    "kallisto_quant_001.report -> mqc_001.reports",
    "salmon_quant_001.counts -> salmon_quant_columns_001.table",
    "kallisto_quant_001.abundance -> kallisto_quant_columns_001.table",
    "salmon_quant_columns_001.extracted_table -> quant_comparison_001.table_a",
    "kallisto_quant_columns_001.extracted_table -> quant_comparison_001.table_b",
    "salmon_quant_001.counts -> render_salmon_quant_tab_0.file",
    "kallisto_quant_001.abundance -> render_kallisto_quant_tab_1.file",
    "quant_comparison_001.joined_table -> render_quant_comparison_tab_2.file",
]
OUTPUTS = {
    "validated_transcriptome": "tx_001",
    "validated_reads": "reads_001",
    "report": "mqc_001",
    "validated_multiqc_report": "mqc_001",
    "quantifier_comparison": "quant_comparison_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "tx_001.reference": ("fasta", 1),
    "reads_001.reads": ("fastq", 1),
    "mqc_001.report": ("text", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_differential_expression_template_is_labeled_as_transcript_quantification() -> None:
    workflow = load_template(NAME)
    note_text = nodes_by_id(workflow)["note_differential_expression"]["params"]["text"]

    # It runs no differential expression test, so it must not say that it does.
    assert workflow["name"] == "Transcript Quantification"
    assert "transcript quantification" in workflow["description"].lower()
    assert "differential expression" not in workflow["description"].lower()
    assert "Transcript quantification" in note_text
    assert "DESeq2/edgeR" not in note_text


def test_the_two_quantifiers_are_compared_on_a_column_both_keep() -> None:
    workflow = load_template(NAME)
    join_key = param_of(workflow, "quant_comparison_001", "join_keys")

    # The columns are the ones Salmon's quant.sf and kallisto's abundance.tsv have.
    for node_id, columns in (
        ("salmon_quant_columns_001", "Name,TPM,NumReads"),
        ("kallisto_quant_columns_001", "target_id,tpm,est_counts"),
    ):
        assert param_of(workflow, node_id, "columns") == columns
        renamed = param_of(workflow, node_id, "rename_to").split(",")
        assert len(renamed) == len(columns.split(","))
        assert join_key in renamed
        assert param_of(workflow, node_id, "output_type") == "TSV"
    assert param_of(workflow, "quant_comparison_001", "delimiter") == "tsv"
