"""The Biopython pipeline: sequences fetched from NCBI, analysed, and every result shown."""

from __future__ import annotations

from tests.support.templates import assert_graph, assert_output_rules, load_template, output_rule, param_of

NAME = "biopython_analysis_pipeline"

NODES = {
    "ncbi_efetch_001": "ncbi_efetch",
    "table_preview_001": "table_preview",
    "seq_length_chart_001": "r_plot",
    "view_blast_hits_001": "text_preview",
    "view_protein_001": "text_preview",
    "view_orf_table_001": "table_preview",
    "view_genbank_001": "text_preview",
}
WIRING = [
    "ncbi_efetch_001.records -> seqio_read_001.input_file",
    "ncbi_efetch_001.records -> seq_stats_001.input_file",
    "ncbi_efetch_001.records -> blast_001.query",
    "ncbi_efetch_001.records -> blast_001.subject",
    "coding_001.reference -> translate_001.input_file",
    "coding_001.reference -> biostrings_001.input_fasta",
    "seq_stats_001.stats_tsv -> table_preview_001.file",
    "seq_stats_001.stats_csv -> seq_length_chart_001.data_csv",
    "blast_001.blast_xml -> view_blast_hits_001.file",
    "translate_001.protein_fasta -> view_protein_001.file",
    "biostrings_001.orf_table_csv -> view_orf_table_001.file",
    "seqio_write_001.output_file -> view_genbank_001.file",
]
OUTPUTS = {
    "fetched_fasta": "ncbi_efetch_001",
    "validated_sequences": "ncbi_efetch_001",
    "validated_coding_sequences": "coding_001",
    "sequence_length_chart": "seq_length_chart_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "ncbi_efetch_001.records": ("fasta", 2),
    "coding_001.reference": ("fasta", 1),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_ncbi_is_asked_for_as_many_fasta_records_as_the_check_requires() -> None:
    workflow = load_template(NAME)
    fewest = output_rule(workflow, "ncbi_efetch_001.records")["min_records"]

    assert param_of(workflow, "ncbi_efetch_001", "database") == "nuccore"
    assert param_of(workflow, "ncbi_efetch_001", "rettype") == "fasta"
    assert param_of(workflow, "ncbi_efetch_001", "retmode") == "text"
    assert len(param_of(workflow, "ncbi_efetch_001", "accessions").split(",")) >= fewest


def test_the_length_chart_reads_columns_of_the_statistics_table() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "seq_length_chart_001", "x_axis") == "id"
    assert param_of(workflow, "seq_length_chart_001", "y_axis") == "length"
