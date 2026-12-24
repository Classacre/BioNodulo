"""The metagenomics pipeline: taxonomic and functional profiling of trimmed reads, with its charts."""

from __future__ import annotations

from pathlib import Path

import pytest

from bionodulo.nodes.builtin.visualization_family.adapter import _read_bar_rows
from tests.support.templates import assert_graph, assert_output_rules, load_template, param_of

NAME = "metagenomics_pipeline"

NODES = {
    "humann_reads_001": "input_file",
    "gate_trimmed_reads_001": "gate",
    "kraken2_001": "kraken2",
    "kraken2_retry_001": "retry",
    "bracken_bar_001": "bar_chart",
    "metaphlan_001": "metaphlan",
    "metaphlan_bar_001": "bar_chart",
    "humann_001": "humann",
    "humann_retry_001": "retry",
    "humann_pathcoverage_bar_001": "bar_chart",
    "qc_dashboard_001": "qc_dashboard",
    "qc_dashboard_preview_001": "html_preview",
    "render_bracken_tab_0": "table_preview",
    "render_humann_tab_0": "table_preview",
    "render_humann_tab_1": "table_preview",
    "render_humann_tab_2": "table_preview",
    "krona_001": "krona",
    "humann_profile_001": "input_file",
}
WIRING = [
    "reads_001.reads -> fastp_001.reads",
    "fastp_001.trimmed_reads -> gate_trimmed_reads_001.value",
    "gate_trimmed_reads_001.output -> kraken2_retry_001.input",
    "kraken2_retry_001.passthrough -> kraken2_001.reads",
    "db_001.directory -> bracken_001.db",
    "gate_trimmed_reads_001.output -> metaphlan_001.reads",
    "metaphlan_001.profile -> metaphlan_bar_001.table",
    "humann_reads_001.file -> humann_retry_001.input",
    "humann_retry_001.passthrough -> humann_001.input",
    "humann_001.pathcoverage -> humann_pathcoverage_bar_001.table",
    "reads_001.reads -> qc_001.reads",
    "bracken_001.abundance -> bracken_bar_001.table",
    "db_001.directory -> kraken2_001.db",
    "metaphlan_db_001.directory -> metaphlan_build_index_001.database",
    "metaphlan_build_index_001.database -> metaphlan_001.database",
    "humann_nucleotide_db_001.directory -> humann_001.nucleotide_database",
    "humann_protein_db_001.directory -> humann_001.protein_database",
    "krona_taxdump_001.file -> krona_build_taxonomy_001.taxdump",
    "krona_build_taxonomy_001.taxonomy -> krona_001.taxonomy",
    "qc_001.report_dir -> qc_dashboard_001.fastqc_dir",
    "qc_dashboard_001.qc_dashboard -> qc_dashboard_preview_001.file",
    "bracken_001.report -> render_bracken_tab_0.file",
    "humann_001.pathabundance -> render_humann_tab_0.file",
    "humann_001.pathcoverage -> render_humann_tab_1.file",
    "humann_001.genefamilies -> render_humann_tab_2.file",
    "kraken2_001.classification -> krona_001.classification",
    "humann_profile_001.file -> humann_001.taxonomic_profile",
]
OUTPUTS = {
    "taxonomy_chart": "bracken_bar_001",
    "validated_reads": "reads_001",
    "trimmed_reads_quality_gate": "gate_trimmed_reads_001",
    "validated_db": "db_001",
    "validated_bracken_report": "bracken_001",
    "validated_metaphlan_profile": "metaphlan_001",
    "validated_humann_pathcoverage": "humann_001",
    "functional_pathcoverage_chart": "humann_pathcoverage_bar_001",
    "validated_multiqc_report": "mqc_001",
    "metaphlan_chart": "metaphlan_bar_001",
    "kraken2_retry_policy": "kraken2_retry_001",
    "humann_retry_policy": "humann_retry_001",
    "qc_dashboard": "qc_dashboard_001",
    "qc_dashboard_preview": "qc_dashboard_preview_001",
    "validated_humann_pathways": "humann_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "reads_001.reads": ("fastq", 1),
    "db_001.directory": ("directory", None),
    "bracken_001.report": ("text", None),
    "metaphlan_001.profile": ("tsv", None),
    "humann_001.pathabundance": ("tsv", None),
    "humann_001.pathcoverage": ("tsv", None),
    "mqc_001.report": ("text", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


# HUMAnN's taxonomic profile deliberately does not come from metaphlan_001: HUMAnN
# 3.9 accepts only a profile made with the MetaPhlAn database v3 or vJun23, and the
# MetaPhlAn branch here runs the vJan21 toy database (the real vJun23 index is about
# 20 GB). The wiring table above holds HUMAnN to its own v3-era profile.
def test_the_charts_read_the_columns_their_tables_have() -> None:
    workflow = load_template(NAME)

    for node_id, category, value in (
        ("bracken_bar_001", "name", "fraction_total_reads"),
        ("metaphlan_bar_001", "clade_name", "relative_abundance"),
        ("humann_pathcoverage_bar_001", "# Pathway", "humann_Coverage"),
    ):
        assert param_of(workflow, node_id, "x_column") == category, node_id
        assert param_of(workflow, node_id, "y_column") == value, node_id


def test_bar_parser_skips_only_leading_metaphlan_metadata(tmp_path: Path) -> None:
    profile = tmp_path / "sample.metaphlan.tsv"
    profile.write_text(
        "#mpa_vJun23_CHOCOPhlAnSGB_202403\n"
        "#MetaPhlAn version 4.2.4\n"
        "#clade_name\tNCBI_tax_id\trelative_abundance\n"
        "k__Bacteria\t2\t97.5\n"
        "k__Archaea\t2157\t2.5\n",
        encoding="utf-8",
    )

    rows = _read_bar_rows(
        profile,
        delimiter="auto",
        x_column="clade_name",
        y_column="relative_abundance",
        group_column="",
    )

    assert [(row.category, row.value) for row in rows] == [
        ("k__Bacteria", 97.5),
        ("k__Archaea", 2.5),
    ]


def test_metaphlan_bar_parser_fails_closed_without_exact_header(tmp_path: Path) -> None:
    profile = tmp_path / "sample.metaphlan.tsv"
    profile.write_text(
        "#mpa_vJun23_CHOCOPhlAnSGB_202403\n"
        "#clade_name_extra\tNCBI_tax_id\trelative_abundance\n"
        "k__Bacteria\t2\t97.5\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="#clade_name"):
        _read_bar_rows(
            profile,
            delimiter="auto",
            x_column="clade_name",
            y_column="relative_abundance",
            group_column="",
        )


def test_generic_tsv_header_is_not_normalized(tmp_path: Path) -> None:
    table = tmp_path / "ordinary.tsv"
    table.write_text("#clade_name\trelative_abundance\nk__Bacteria\t97.5\n", encoding="utf-8")

    rows = _read_bar_rows(
        table,
        delimiter="auto",
        x_column="#clade_name",
        y_column="relative_abundance",
        group_column="",
    )

    assert rows[0].category == "k__Bacteria"
