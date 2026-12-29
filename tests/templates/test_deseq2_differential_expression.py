"""The DESeq2 pipeline: differential expression with plots, significant genes and enrichment."""

from __future__ import annotations

import importlib
from pathlib import Path

from bionodulo.nodes.registry import NodeRegistry
from tests.support.templates import assert_graph, assert_output_rules, load_template, output_rule, param_of

NAME = "deseq2_differential_expression"

NODES = {
    "volcano_001": "volcano_plot",
    "ma_plot_001": "ma_plot",
    "pca_plot_001": "scatter_plot",
    "significant_genes_001": "filter_rows",
    "pathway_gene_sets_001": "input_file",
    "normalized_counts_transpose_001": "transpose_table",
    "pathway_enrichment_001": "intersect_genes",
    "string_enrichment_001": "string_db",
    "render_deseq2_tab_0": "table_preview",
    "render_deseq2_tab_1": "table_preview",
    "render_normalized_counts_transpose_tab_2": "table_preview",
    "render_significant_genes_tab_3": "table_preview",
    "render_pathway_enrichment_tab_4": "table_preview",
    "render_string_enrichment_tab_5": "table_preview",
}
WIRING = [
    "counts_001.file -> deseq2_001.count_matrix",
    "samples_001.file -> deseq2_001.sample_info",
    "deseq2_001.results_csv -> volcano_001.results_table",
    "deseq2_001.results_csv -> ma_plot_001.results_table",
    "deseq2_001.pca_scores_csv -> pca_plot_001.table",
    "deseq2_001.normalized_counts_csv -> normalized_counts_transpose_001.table",
    "deseq2_001.results_csv -> significant_genes_001.table",
    "significant_genes_001.filtered_table -> pathway_enrichment_001.input_genes",
    "pathway_gene_sets_001.file -> pathway_enrichment_001.database",
    "significant_genes_001.filtered_table -> string_enrichment_001.protein_table",
    "deseq2_001.results_csv -> render_deseq2_tab_0.file",
    "deseq2_001.normalized_counts_csv -> render_deseq2_tab_1.file",
    "normalized_counts_transpose_001.transposed_table -> render_normalized_counts_transpose_tab_2.file",
    "significant_genes_001.filtered_table -> render_significant_genes_tab_3.file",
    "pathway_enrichment_001.overlap -> render_pathway_enrichment_tab_4.file",
    "string_enrichment_001.interaction_network -> render_string_enrichment_tab_5.file",
]
OUTPUTS = {
    "volcano_plot": "volcano_001",
    "ma_plot": "ma_plot_001",
    "significant_genes": "significant_genes_001",
    "normalized_counts_transposed": "normalized_counts_transpose_001",
    "validated_counts": "counts_001",
    "validated_sample_info": "samples_001",
    "normalized_counts": "deseq2_001",
    "pca_plot": "pca_plot_001",
    "pathway_overlaps": "pathway_enrichment_001",
    "pathway_enrichment": "pathway_enrichment_001",
    "string_enrichment": "string_enrichment_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "counts_001.file": ("csv", 1),
    "samples_001.file": ("csv", 2),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_the_sample_table_names_each_sample_and_its_condition() -> None:
    assert output_rule(load_template(NAME), "samples_001.file")["required_fields"] == "sample,condition"


def test_every_step_reads_columns_the_deseq2_tables_have() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "pca_plot_001", "x_column") == "PC1"
    assert param_of(workflow, "pca_plot_001", "y_column") == "PC2"
    assert param_of(workflow, "pca_plot_001", "color_column") == "condition"
    assert param_of(workflow, "normalized_counts_transpose_001", "id_column") == "gene"
    assert param_of(workflow, "pathway_enrichment_001", "input_column") == "gene"
    assert param_of(workflow, "string_enrichment_001", "id_column") == "gene"
    database = param_of(workflow, "pathway_gene_sets_001", "file")
    assert database.endswith("." + param_of(workflow, "pathway_enrichment_001", "database_format"))


def test_significant_genes_are_those_under_five_percent_fdr_with_a_fold_change() -> None:
    workflow = load_template(NAME)

    params = {
        name: param_of(workflow, "significant_genes_001", name)
        for name in ("column", "operator", "value", "column_2", "operator_2", "logical_op", "output_type")
    }
    assert params == {
        "column": "padj",
        "operator": "less_or_equal",
        "value": "0.05",
        "column_2": "log2FoldChange",
        "operator_2": "is_not_empty",
        "logical_op": "AND",
        "output_type": "CSV",
    }


def test_string_is_asked_about_the_wired_human_genes() -> None:
    workflow = load_template(NAME)

    # Identifiers typed here would be asked about instead of the significant genes.
    assert param_of(workflow, "string_enrichment_001", "protein_ids") == ""
    # The airway data is human; asking about yeast (4932) made STRING answer 404.
    assert param_of(workflow, "string_enrichment_001", "species") == 9606
    assert param_of(workflow, "string_enrichment_001", "query_type") == "enrichment"


def test_deseq2_string_edge_supplies_runtime_identifiers(tmp_path: Path, builtin_registry: NodeRegistry) -> None:
    deseq2_node = builtin_registry.get("deseq2")
    string_node = builtin_registry.get("string_db")
    assert deseq2_node is not None
    assert string_node is not None

    results_type = deseq2_node.RETURN_TYPES[deseq2_node.RETURN_NAMES.index("results_csv")]
    table_type = string_node.INPUT_TYPES()["optional"]["protein_table"][0]
    assert results_type == "CSV"
    assert table_type == "FILE"

    results = tmp_path / "deseq2_results.csv"
    results.write_text(
        "gene,baseMean,log2FoldChange,padj\nYAL001C,120.0,2.1,0.001\nYBR160W,85.0,-1.4,0.02\n",
        encoding="utf-8",
    )
    string_module = importlib.import_module(string_node.__module__)
    assert string_module._read_identifier_table(results, "gene") == ["YAL001C", "YBR160W"]
