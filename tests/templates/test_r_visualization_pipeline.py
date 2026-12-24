"""The R visualization pipeline: a heatmap and differential expression plots from small demo tables."""

from __future__ import annotations

from tests.support.templates import assert_graph, assert_output_rules, load_template, output_rule, param_of

NAME = "r_visualization_pipeline"

NODES = {
    "de_results_df_001": "r_dataframe_builder",
    "volcano_001": "volcano_plot",
    "ma_plot_001": "ma_plot",
}
WIRING = [
    "heatmap_data_001.file -> pheatmap_001.data_csv",
    "de_results_df_001.csv -> volcano_001.results_table",
    "de_results_df_001.csv -> ma_plot_001.results_table",
]
OUTPUTS = {
    "validated_heatmap_data": "heatmap_data_001",
    "volcano_plot": "volcano_001",
    "ma_plot": "ma_plot_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "heatmap_data_001.file": ("csv", 1),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_the_heatmap_table_has_the_gene_column() -> None:
    assert output_rule(load_template(NAME), "heatmap_data_001.file")["required_fields"] == "gene"


def test_the_de_plots_read_columns_the_data_frame_writes() -> None:
    workflow = load_template(NAME)
    written = {param_of(workflow, "de_results_df_001", name) for name in ("x_column", "y_column", "group_column")}

    assert written == {"baseMean", "log2FoldChange", "padj"}
    read = {
        param_of(workflow, "volcano_001", "logfc_column"),
        param_of(workflow, "volcano_001", "pvalue_column"),
        param_of(workflow, "ma_plot_001", "mean_column"),
        param_of(workflow, "ma_plot_001", "logfc_column"),
        param_of(workflow, "ma_plot_001", "pvalue_column"),
    }
    assert read <= written
