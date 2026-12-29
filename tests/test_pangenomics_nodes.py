"""Small compatibility checks shared by all pangenomics operation families."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

import pytest

from bionodulo.execution.engine.inputs import resolve_file_paths
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.nodes.scripts.pangenome_stats_summary import growth_table, summarize_table
from bionodulo.nodes.types import file_extension_for


def test_pangenome_graph_types_have_file_extensions() -> None:
    expected = {
        "GFA": ".gfa",
        "ODGI": ".odgi",
        "GBZ": ".gbz",
        "HAL": ".hal",
        "MAF": ".maf",
        "VG": ".vg",
        "TAR": ".tar",
    }
    for type_name, extension in expected.items():
        assert file_extension_for(type_name) == extension


def test_executor_resolves_pangenome_graph_paths(tmp_path: Path) -> None:
    class PangenomeInputNode:
        @classmethod
        def INPUT_TYPES(cls) -> dict[str, dict[str, object]]:
            return {"required": {"gfa_graph": ("GFA", {}), "odgi_graph": ("ODGI", {})}}

    graph_dir = tmp_path / "graphs"
    graph_dir.mkdir()
    (graph_dir / "pan.gfa").write_text("H\tVN:Z:1.0\n", encoding="utf-8")
    (graph_dir / "pan.odgi").write_text("graph\n", encoding="utf-8")

    assert resolve_file_paths(
        tmp_path,
        PangenomeInputNode,
        {"gfa_graph": "graphs/pan.gfa", "odgi_graph": "graphs/pan.odgi"},
    ) == {
        "gfa_graph": str(graph_dir / "pan.gfa"),
        "odgi_graph": str(graph_dir / "pan.odgi"),
    }


def test_all_nineteen_pangenomics_ids_remain_discoverable(builtin_registry: NodeRegistry) -> None:
    expected = {
        "cactus_cactus",
        "cactus_export",
        "minigraph",
        "minigraph_cactus",
        "odgi_build",
        "odgi_stats",
        "odgi_view",
        "odgi_visualize",
        "odgi_viz",
        "pangenome_gene",
        "pangenome_stats",
        "pangenome_sv",
        "pggb",
        "pggb_build",
        "vcf_decompose",
        "vg_call",
        "vg_construct",
        "vg_index",
        "vg_map",
    }
    assert all(builtin_registry.get(node_id) is not None for node_id in expected)


# As panacus 0.3.3 writes it (generate_table in src/analyses/growth.rs, write_table in src/io.rs).
PANACUS_TABLE = (
    "# panacus histgrowth graph.gfa --count node --hist\n"
    "panacus\thist\tgrowth\tgrowth\n"
    "count\tnode\tnode\tnode\n"
    "coverage\t\t1\t1\n"
    "quorum\t\t0\t1\n"
    "0\t7\tNaN\tNaN\n"
    "1\t400\t550\t550\n"
    "2\t100\t800\t300\n"
    "3\t200\t950\t240\n"
    "4\t250\t950\t250\n"
)


def test_pangenome_stats_summary_counts_from_the_histogram_of_panacus() -> None:
    summary = summarize_table(StringIO(PANACUS_TABLE), core_threshold=0.75, shell_threshold=0.5)
    counted = {"core_features": 450, "shell_features": 100, "cloud_features": 400, "features_on_no_path": 7}
    assert {name: summary[name] for name in counted} == counted
    assert summary["by_count"] == {"node": counted}
    assert summary["paths"] == 4
    assert summary["growth"] == [
        {"count": "node", "coverage": "1", "quorum": "0", "one_path": 550, "all_paths": 950},
        {"count": "node", "coverage": "1", "quorum": "1", "one_path": 550, "all_paths": 250},
    ]


def test_pangenome_stats_summary_keeps_two_counts_apart() -> None:
    table = (
        "# panacus\npanacus\thist\thist\tgrowth\tgrowth\ncount\tnode\tbp\tnode\tbp\n"
        "coverage\t\t\t1\t1\nquorum\t\t\t0\t0\n0\t0\t0\tNaN\tNaN\n1\t2\t30\t5\t50\n2\t3\t20\t5\t50\n"
    )
    summary = summarize_table(StringIO(table), core_threshold=0.9, shell_threshold=0.1)
    assert summary["by_count"]["node"]["core_features"] == 3
    assert summary["by_count"]["bp"]["core_features"] == 20
    assert "core_features" not in summary


def test_pangenome_growth_table_is_the_table_without_its_histogram() -> None:
    assert growth_table(StringIO(PANACUS_TABLE)).splitlines()[1:7] == [
        "panacus\tgrowth\tgrowth",
        "count\tnode\tnode",
        "coverage\t1\t1",
        "quorum\t0\t1",
        "0\tNaN\tNaN",
        "1\t550\t550",
    ]


@pytest.mark.parametrize("table", ["", "feature\t1\t2\ncore\t10\t10\n", PANACUS_TABLE.replace("hist\t", "growth\t", 1)])
def test_pangenome_stats_summary_refuses_a_table_it_cannot_read(table: str) -> None:
    with pytest.raises(ValueError, match="Panacus"):
        summarize_table(StringIO(table), core_threshold=0.9, shell_threshold=0.1)
