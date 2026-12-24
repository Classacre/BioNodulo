"""The assembly pipeline: one assembler chosen by a switch, its contigs checked, then annotated."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry
from tests.support.templates import assert_graph, assert_output_rules, load_template, param_of

NAME = "assembly_pipeline"

NODES = {
    "spades_001": "spades",
    "switch_assembler_001": "switch",
    "spades_retry_001": "retry",
    "megahit_001": "megahit",
    "select_assembly_001": "merge",
    "validate_assembly_001": "data_validator",
    "gate_assembly_001": "gate",
    "assembly_stats_001": "bp_seq_stats",
    "assembly_stats_chart_001": "bar_chart",
    "assembly_contig_summary_001": "aggregate",
    "render_prokka_tab_0": "table_preview",
    "render_assembly_stats_tab_1": "table_preview",
    "render_assembly_contig_summary_tab_2": "table_preview",
}
WIRING = [
    "reads_001.reads -> fastp_001.reads",
    "fastp_001.trimmed_reads -> switch_assembler_001.passthrough_data",
    "switch_assembler_001.output_1 -> spades_retry_001.input",
    "spades_retry_001.passthrough -> spades_001.reads",
    "switch_assembler_001.output_2 -> megahit_001.reads",
    "spades_001.assembly -> select_assembly_001.input_0",
    "megahit_001.contigs -> select_assembly_001.input_1",
    "select_assembly_001.merged -> validate_assembly_001.input",
    "validate_assembly_001.passthrough -> gate_assembly_001.value",
    "gate_assembly_001.output -> quast_001.assembly",
    "gate_assembly_001.output -> prokka_001.assembly",
    "gate_assembly_001.output -> assembly_stats_001.input_file",
    "assembly_stats_001.stats_tsv -> assembly_stats_chart_001.table",
    "assembly_stats_001.stats_tsv -> assembly_contig_summary_001.table",
    "ref_001.reference -> quast_001.reference",
    "prokka_001.gff -> render_prokka_tab_0.file",
    "assembly_stats_001.stats_tsv -> render_assembly_stats_tab_1.file",
    "assembly_contig_summary_001.aggregated_table -> render_assembly_contig_summary_tab_2.file",
]
OUTPUTS = {
    "validated_assembly": "validate_assembly_001",
    "assembler_switch": "switch_assembler_001",
    "megahit_assembly": "megahit_001",
    "assembly": "select_assembly_001",
    "selected_assembly": "select_assembly_001",
    "assembly_quality_gate": "gate_assembly_001",
    "validated_reads": "reads_001",
    "validated_reference": "ref_001",
    "validated_quast_report": "quast_001",
    "assembly_stats": "assembly_stats_001",
    "assembly_stats_chart": "assembly_stats_chart_001",
    "validated_prokka_annotation": "prokka_001",
    "assembly_contig_summary": "assembly_contig_summary_001",
    "spades_retry_policy": "spades_retry_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "reads_001.reads": ("fastq", 1),
    "ref_001.reference": ("fasta", 1),
    "quast_001.report": ("text", None),
    "prokka_001.gff": ("text", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_the_contig_statistics_are_charted_and_summarised_by_the_columns_they_have() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "assembly_stats_chart_001", "x_column") == "id"
    assert param_of(workflow, "assembly_stats_chart_001", "y_column") == "length"
    assert param_of(workflow, "assembly_contig_summary_001", "group_columns") == "id"
    assert param_of(workflow, "assembly_contig_summary_001", "agg_column") == "length"
    assert param_of(workflow, "assembly_contig_summary_001", "agg_column_2") == "gc_content"
    # Total assembly length and mean GC.
    assert param_of(workflow, "assembly_contig_summary_001", "agg_function") == "sum"
    assert param_of(workflow, "assembly_contig_summary_001", "agg_function_2") == "mean"


def test_the_assembly_must_be_a_fasta_with_at_least_one_contig() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "validate_assembly_001", "expected_format") == "fasta"
    assert param_of(workflow, "validate_assembly_001", "min_records") >= 1
    assert param_of(workflow, "validate_assembly_001", "min_size_bytes") > 0


def test_the_assembler_switch_defaults_to_spades_and_its_cases_line_up_with_its_outputs() -> None:
    workflow = load_template(NAME)

    # output_1 leads to SPAdes and output_2 to MEGAHIT, in the order of the cases.
    assert param_of(workflow, "switch_assembler_001", "cases") == "spades,megahit"
    assert param_of(workflow, "switch_assembler_001", "value") == "spades"
    assert param_of(workflow, "switch_assembler_001", "num_branches") == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("selection", "expected_node", "inactive_node", "expected_name"),
    [
        ("spades", "spades_001", "megahit_001", "spades.fasta"),
        ("megahit", "megahit_001", "spades_001", "megahit.fasta"),
    ],
)
async def test_assembly_selector_runtime_uses_only_the_active_branch(
    tmp_path: Path,
    selection: str,
    expected_node: str,
    inactive_node: str,
    expected_name: str,
) -> None:
    template = load_template(NAME)
    template_nodes = {node["id"]: node for node in template["nodes"]}
    branch_ids = {
        "switch_assembler_001",
        "spades_retry_001",
        "spades_001",
        "megahit_001",
        "select_assembly_001",
        "validate_assembly_001",
    }
    nodes = [deepcopy(template_nodes[node_id]) for node_id in branch_ids]
    switch = next(node for node in nodes if node["id"] == "switch_assembler_001")
    switch["params"]["value"] = selection
    nodes.append({"id": "reads_source", "type": "test_reads", "params": {}})

    wanted_edges = {"e2", "e2a", "e2a_retry", "e2b", "e3", "e3a", "e3_selected"}
    edges = [deepcopy(edge) for edge in template["edges"] if edge.get("id") in wanted_edges]
    edge_to_switch = next(edge for edge in edges if edge["id"] == "e2")
    edge_to_switch["from"] = {"node": "reads_source", "output": "reads"}

    spades_path = tmp_path / "spades.fasta"
    megahit_path = tmp_path / "megahit.fasta"
    spades_path.write_text(">spades\nACGT\n", encoding="utf-8")
    megahit_path.write_text(">megahit\nTGCA\n", encoding="utf-8")

    class ReadsNode:
        NODE_ID = "test_reads"
        RETURN_NAMES = ("reads",)
        RETURN_TYPES = ("FASTQ_LIST",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {}, "hidden": {}}

        async def run(self, **kwargs: Any) -> dict[str, Any]:
            return {"outputs": {"reads": ["reads_R1.fastq", "reads_R2.fastq"]}}

    class SpadesNode:
        NODE_ID = "spades"
        RETURN_NAMES = ("assembly",)
        RETURN_TYPES = ("ASSEMBLY",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"reads": ("FASTQ_LIST", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, **kwargs: Any) -> dict[str, Any]:
            self.calls.append(context.node_id)
            return {"outputs": {"assembly": str(spades_path)}}

    class MegahitNode:
        NODE_ID = "megahit"
        RETURN_NAMES = ("contigs",)
        RETURN_TYPES = ("CONTIGS",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"reads": ("FASTQ_LIST", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, **kwargs: Any) -> dict[str, Any]:
            self.calls.append(context.node_id)
            return {"outputs": {"contigs": str(megahit_path)}}

    live_registry = NodeRegistry.create_isolated()
    node_classes = {
        "test_reads": ReadsNode,
        "spades": SpadesNode,
        "megahit": MegahitNode,
        "switch": live_registry.get("switch"),
        "retry": live_registry.get("retry"),
        "merge": live_registry.get("merge"),
        "data_validator": live_registry.get("data_validator"),
    }

    class Registry:
        def get(self, node_type: str) -> type | None:
            return node_classes.get(node_type)

    executor = WorkflowExecutor(
        workspace_dir=tmp_path / "workspace",
        cache_dir=tmp_path / "cache",
        registry=Registry(),
    )
    result = await executor.execute(
        f"assembly-{selection}",
        {"nodes": nodes, "edges": edges},
        force=True,
    )

    selected_path = str(tmp_path / expected_name)
    assert result["status"] == "completed"
    assert result["node_results"][expected_node]["status"] == "completed"
    assert result["node_results"][inactive_node]["status"] == "skipped"
    assert result["node_results"][inactive_node]["reason"] == "inactive_branch"
    assert SpadesNode.calls == (["spades_001"] if selection == "spades" else [])
    assert MegahitNode.calls == (["megahit_001"] if selection == "megahit" else [])
    assert result["outputs"]["select_assembly_001"] == {
        "merged": selected_path,
        "received_count": 1,
    }
    assert result["outputs"]["validate_assembly_001"]["passthrough"] == selected_path
