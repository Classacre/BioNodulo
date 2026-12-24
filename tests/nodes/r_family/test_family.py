from __future__ import annotations

import csv
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from bionodulo.environments.constants import (
    PACKAGE_MIN_VERSIONS,
    R_PACKAGE_TO_CONDA_PACKAGE,
)
from bionodulo.nodes.builtin.r_family.biostrings_stats import BiostringsStatsNode
from bionodulo.nodes.builtin.r_family.dataframe_builder import DataFrameBuilderNode
from bionodulo.nodes.builtin.r_family.deseq2 import DESeq2AliasNode, DESeq2Node
from bionodulo.nodes.builtin.r_family.pheatmap import PheatmapNode
from bionodulo.nodes.builtin.r_family.plot import RPlotNode
from bionodulo.nodes.builtin.r_family.script import RScriptNode
ROOT = Path(__file__).resolve().parents[3]


def test_deseq2_alias_preserves_class_identity() -> None:
    assert issubclass(DESeq2AliasNode, DESeq2Node)


def test_r_family_declares_one_solvable_exact_package_stack() -> None:
    assert PACKAGE_MIN_VERSIONS["r-base"] == "4.5.3"
    assert PACKAGE_MIN_VERSIONS["bioconductor-deseq2"] == "1.50.2"
    assert PACKAGE_MIN_VERSIONS["bioconductor-biostrings"] == "2.78.0"
    assert PACKAGE_MIN_VERSIONS["r-ggplot2"] == "4.0.3"
    assert PACKAGE_MIN_VERSIONS["r-pheatmap"] == "1.0.13"
    assert PACKAGE_MIN_VERSIONS["r-ashr"] == "2.2_63"
    assert R_PACKAGE_TO_CONDA_PACKAGE["ashr"] == "r-ashr"
    assert DESeq2Node.CONDA_PACKAGE_CONSTRAINTS == {
        "r-base": "4.5.3",
        "bioconductor-deseq2": "1.50.2",
        "r-ggplot2": "4.0.3",
        "r-ashr": "2.2_63",
    }
    assert DESeq2Node.PACKAGE_CONSTRAINTS == (
        "r-base=4.5.3",
        "bioconductor-deseq2=1.50.2",
        "r-ggplot2=4.0.3",
        "r-ashr=2.2_63",
    )
    assert DESeq2Node.AUDIT_STATUS == "contract-checked-no-external-execution"
    assert DESeq2Node.SOURCE_AUTHORITIES == {
        "DESeq2": ("1.50.2", "d90821a3153a27b2a6b727df7188ea7a5b8929fd"),
        "ggplot2": ("4.0.3", "cc1444c10edb87650fbe0cb31d56f0da1a255634"),
        "ashr": ("2.2-63", "cba7ded0d9ca0d7843dfe7ca3eecabde1202aa20"),
    }
    assert BiostringsStatsNode.CONDA_PACKAGE_CONSTRAINTS == {
        "r-base": "4.5.3",
        "bioconductor-biostrings": "2.78.0",
    }
    assert PheatmapNode.CONDA_PACKAGE_CONSTRAINTS == {"r-base": "4.5.3", "r-pheatmap": "1.0.13"}
    assert RPlotNode.CONDA_PACKAGE_CONSTRAINTS == {"r-base": "4.5.3", "r-ggplot2": "4.0.3"}
    assert RScriptNode.CONDA_PACKAGE_CONSTRAINTS == {"r-base": "4.5.3"}
    assert BiostringsStatsNode.GIT_COMMIT == "eda5d667ad05a73336d8c83a71f670198433232f"
    assert PheatmapNode.GIT_COMMIT == "ffd0f8c4b5a3dc2628a3dfd9b5fd4321c2aa1569"
    assert RPlotNode.GIT_COMMIT == "cc1444c10edb87650fbe0cb31d56f0da1a255634"
    assert RScriptNode.GIT_COMMIT == "c5ddd2fcc67d751f51085e5a29f8158410fc0eaf"


def test_deseq2_prepares_native_outputs_and_documented_operations(tmp_path) -> None:
    count_matrix = tmp_path / "counts.csv"
    sample_info = tmp_path / "samples.csv"
    count_matrix.write_text("gene,s1,s2\ng1,10,20\ng2,5,7\n", encoding="utf-8")
    sample_info.write_text(
        "sample,condition\ns1,control\ns2,treated\n",
        encoding="utf-8",
    )
    inputs = {
        "count_matrix": str(count_matrix),
        "sample_info": str(sample_info),
        "design_formula": "~ batch + condition",
        "contrast": "condition,treated,control",
        "min_counts": 10,
        "lfc_threshold": 0.5,
        "padj_threshold": 0.05,
        "output": str(tmp_path / "deseq2_analysis"),
    }
    outputs = DESeq2Node.PLAN_OUTPUTS(inputs, tmp_path)
    DESeq2Node.PREPARE_EXECUTION(inputs, outputs)

    assert [path.name for path in outputs] == [
        "deseq2_results.csv",
        "MA_plot.png",
        "normalized_counts.csv",
        "pca_scores.csv",
    ]
    assert DESeq2Node.render_command(inputs) == [
        "Rscript",
        "--vanilla",
        str(tmp_path / "deseq2_analysis" / "deseq2.R"),
    ]
    script = (tmp_path / "deseq2_analysis" / "deseq2.R").read_text(encoding="utf-8")
    for needle in (
        "DESeqDataSetFromMatrix",
        'as.formula("~ batch + condition")',
        'contrast_parts <- c("condition", "treated", "control")',
        "dds <- DESeq(dds, quiet = TRUE)",
        'type = "ashr"',
        "varianceStabilizingTransformation",
        "counts(dds, normalized = TRUE)",
        "ggplot2::ggsave",
    ):
        assert needle in script
    assert "readr" not in script
    assert "must exactly match count-matrix columns in the same order" in script


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"design_formula": "condition"}, "beginning with '~'"),
        ({"contrast": "condition,treated"}, "variable,numerator,denominator"),
        ({"padj_threshold": 1.5}, "at most 1"),
    ],
)
def test_deseq2_rejects_invalid_contract_values(updates, message) -> None:
    inputs = {
        "count_matrix": "counts.csv",
        "sample_info": "samples.csv",
        "design_formula": "~ condition",
        "contrast": "condition,treated,control",
        **updates,
    }
    assert message in str(DESeq2Node.VALIDATE_INPUTS(inputs))


def test_deseq2_accepts_source_supported_unbounded_thresholds_and_requires_files(tmp_path) -> None:
    count_matrix = tmp_path / "counts.csv"
    sample_info = tmp_path / "samples.csv"
    count_matrix.write_text("gene,s1,s2\ng1,10,20\n", encoding="utf-8")
    sample_info.write_text("sample,condition\ns1,a\ns2,b\n", encoding="utf-8")
    inputs = {
        "count_matrix": count_matrix,
        "sample_info": sample_info,
        "design_formula": "~ condition",
        "contrast": "condition,b,a",
        "min_counts": 1_000_001,
        "lfc_threshold": 101.0,
        "padj_threshold": 0.05,
    }
    assert DESeq2Node.VALIDATE_INPUTS(inputs) is True

    missing = tmp_path / "missing.csv"
    assert DESeq2Node.VALIDATE_INPUTS({**inputs, "count_matrix": missing}) == (
        f"Input 'count_matrix' is not a materialized file: {missing}"
    )


def test_pheatmap_uses_native_filename_output_and_explicit_annotation(tmp_path) -> None:
    inputs = {
        "data_csv": "/data/matrix.csv",
        "annotation_csv": "/data/annotation.csv",
        "scale": "row",
        "cluster_rows": True,
        "cluster_cols": True,
        "show_rownames": False,
        "show_colnames": True,
        "fontsize": 10,
        "width": 900,
        "height": 700,
        "output": str(tmp_path / "r_pheatmap"),
    }
    outputs = PheatmapNode.PLAN_OUTPUTS(inputs, tmp_path)
    PheatmapNode.PREPARE_EXECUTION(inputs, outputs)
    script = (tmp_path / "r_pheatmap" / "pheatmap.R").read_text(encoding="utf-8")

    assert PheatmapNode.render_command(inputs)[0:2] == ["Rscript", "--vanilla"]
    assert 'annotation_data <- read.csv(' in script
    assert 'annotation_col = annotation_data' in script
    # An R string writes a backslash the way JSON does.
    assert f"filename = {json.dumps(str(outputs[0]))}" in script
    assert "width = 9.0" in script
    assert "height = 7.0" in script
    assert "readr" not in script
    assert "RColorBrewer" not in script


def test_biostrings_contract_translates_all_six_frames_without_false_start_codons(tmp_path) -> None:
    inputs = {
        "input_fasta": "/data/coding.fasta",
        "min_orf_length": 90,
        "genetic_code": "Bacterial",
        "output": str(tmp_path / "r_biostrings_stats"),
    }
    outputs = BiostringsStatsNode.PLAN_OUTPUTS(inputs, tmp_path)
    BiostringsStatsNode.PREPARE_EXECUTION(inputs, outputs)
    script = (tmp_path / "r_biostrings_stats" / "biostrings.R").read_text(encoding="utf-8")

    assert [path.name for path in outputs] == [
        "orf_table.csv",
        "reverse_complement.fasta",
        "six_frame_translation.fasta",
    ]
    assert 'getGeneticCode("11")' in script
    assert 'strand_sequences <- list("+" = forward_sequence, "-" = reverseComplement(forward_sequence))' in script
    assert "for (frame_offset in 0:2)" in script
    assert "no.init.codon = TRUE" in script
    assert 'strsplit(amino_text, "*", fixed = TRUE)' in script
    assert "readr" not in script

    # dna[[i]] yields a single DNAString (an XString). width() is defined only
    # for XStringSet/Views, so calling it here aborted every run with
    # "unable to find an inherited method for function 'width' for signature
    # 'x = \"DNAString\"'". length() is the XString accessor.
    assert "length(strand_sequence)" in script
    assert "width(strand_sequence)" not in script


@pytest.mark.asyncio
async def test_dataframe_builder_writes_rectangular_csv_and_rejects_truncation(tmp_path) -> None:
    outputs = await DataFrameBuilderNode().run(
        x_column="sample",
        x_values='A,"B, replicate"',
        y_column="reads",
        y_values="10,20",
        group_column="lane",
        group_values="L1,L2",
        context=SimpleNamespace(node_dir=tmp_path),
    )
    with open(outputs[0], newline="", encoding="utf-8") as handle:
        assert list(csv.reader(handle)) == [
            ["sample", "reads", "lane"],
            ["A", "10", "L1"],
            ["B, replicate", "20", "L2"],
        ]
    invalid = DataFrameBuilderNode.VALIDATE_INPUTS({
        "x_column": "x",
        "x_values": "1,2,3",
        "y_column": "y",
        "y_values": "4,5",
    })
    assert "same number" in str(invalid)


@pytest.mark.asyncio
async def test_dataframe_builder_reads_a_column_pasted_one_value_per_line(tmp_path) -> None:
    outputs = await DataFrameBuilderNode().run(
        x_column="sample",
        x_values='A\r\n"B\nsecond line"\r\nC\r\n',
        y_column="reads",
        y_values="10,20\n30",
        context=SimpleNamespace(node_dir=tmp_path),
    )
    with open(outputs[0], newline="", encoding="utf-8") as handle:
        assert list(csv.reader(handle)) == [
            ["sample", "reads"],
            ["A", "10"],
            ["B\nsecond line", "20"],
            ["C", "30"],
        ]


def test_pheatmap_says_what_width_and_height_measure() -> None:
    optional = PheatmapNode.INPUT_TYPES()["optional"]
    for name, pixels in (("width", 2400), ("height", 1800)):
        description = optional[name][1]["description"]
        assert "300 dpi" in description and str(pixels) in description


def test_r_plot_heatmap_runs_with_a_value_column() -> None:
    inputs = {"data_csv": "stats.csv", "plot_type": "heatmap", "x_axis": "x", "y_axis": "y"}
    assert RPlotNode.VALIDATE_INPUTS({**inputs, "color_column": "value"}) is True
    assert RPlotNode.VALIDATE_INPUTS({**inputs, "custom_script": "png(BIONODULO_PLOT_PNG)"}) is True


def test_r_plot_uses_data_pronoun_and_pixel_dimensions(tmp_path) -> None:
    inputs = {
        "data_csv": "/data/stats.csv",
        "plot_type": "bar",
        "x_axis": "sample name",
        "y_axis": "read-count",
        "color_column": "lane",
        "title": 'Reads "by" sample',
        "width": 900,
        "height": 600,
        "output": str(tmp_path / "r_plot"),
    }
    outputs = RPlotNode.PLAN_OUTPUTS(inputs, tmp_path)
    RPlotNode.PREPARE_EXECUTION(inputs, outputs)
    script = (tmp_path / "r_plot" / "plot.R").read_text(encoding="utf-8")

    assert '.data[[x_name]]' in script
    assert '.data[[y_name]]' in script
    assert '.data[[color_name]]' in script
    assert "ggplot2::geom_col" in script
    assert 'units = "px"' in script
    assert "width = 900" in script
    assert "readr" not in script
    assert "custom_script" in str(RPlotNode.VALIDATE_INPUTS({
        "data_csv": "stats.csv",
        "plot_type": "custom",
        "x_axis": "x",
        "y_axis": "y",
    }))


def test_rscript_preserves_quoted_argument_boundaries() -> None:
    inputs = {
        "script": "/work/my analysis.R",
        "args": '--sample "tumor one" --threshold 0.05',
    }
    assert RScriptNode.render_command(inputs) == [
        "Rscript",
        "--vanilla",
        "/work/my analysis.R",
        "--sample",
        "tumor one",
        "--threshold",
        "0.05",
    ]
    assert "valid shell-style syntax" in str(RScriptNode.VALIDATE_INPUTS({
        "script": "analysis.R",
        "args": '"unterminated',
    }))


@pytest.mark.parametrize(
    ("template_name", "heatmap_id"),
    [
        ("deseq2_differential_expression.json", "heatmap_001"),
        ("r_visualization_pipeline.json", "pheatmap_001"),
    ],
)
def test_templates_stage_pheatmap_annotation_as_an_explicit_dependency(template_name, heatmap_id) -> None:
    workflow = json.loads((ROOT / "templates" / template_name).read_text(encoding="utf-8"))
    nodes = {node["id"]: node for node in workflow["nodes"]}

    assert nodes["heatmap_annotation_001"]["type"] == "input_file"
    assert "annotation_csv" not in nodes[heatmap_id]["params"]
    assert any(
        edge.get("from") == {"node": "heatmap_annotation_001", "output": "file"}
        and edge.get("to") == {"node": heatmap_id, "input": "annotation_csv"}
        for edge in workflow["edges"]
    )
