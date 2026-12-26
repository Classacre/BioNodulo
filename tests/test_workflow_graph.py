"""The one reading of a workflow graph: link shapes, ordering, control bodies and the shared view."""

from __future__ import annotations

import json
import random
from collections import deque
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.control_flow import control_bodies
from bionodulo.workflow.graph import (
    EdgeRef,
    WorkflowGraph,
    cycle_nodes,
    edge_ref,
    edge_source,
    edge_source_port,
    edge_target,
    edge_target_port,
    topological_order,
    topological_sort,
)
from bionodulo.workflow.semantic_checks import check_workflow_semantics
from bionodulo.workflow.validation import validate_workflow

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = sorted((REPO_ROOT / "templates").glob("*.json"))

EVERY_SHAPE = {
    "editor": {"from": {"node": "a", "output": "out"}, "to": {"node": "b", "input": "in"}},
    "source/target": {"source": "a", "source_output": "out", "target": "b", "target_input": "in"},
    "from_node/to_node": {"from_node": "a", "from_output": "out", "to_node": "b", "to_input": "in"},
    "source_node/target_node": {"source_node": "a", "output": "out", "target_node": "b", "input": "in"},
    "camelCase": {"fromNode": "a", "fromOutput": "out", "toNode": "b", "toInput": "in"},
    "source_port/target_port": {"source": "a", "source_port": "out", "target": "b", "target_port": "in"},
}


@pytest.mark.parametrize("shape", sorted(EVERY_SHAPE))
def test_edge_ref_reads_every_shape_a_workflow_writes(shape: str) -> None:
    edge = EVERY_SHAPE[shape]

    assert edge_ref(edge) == EdgeRef("a", "out", "b", "in")
    assert (edge_source(edge), edge_source_port(edge), edge_target(edge), edge_target_port(edge)) == (
        "a", "out", "b", "in",
    )


def test_a_link_without_ports_has_none_and_the_string_readers_keep_their_default() -> None:
    edge = {"from": {"node": "a"}, "to": {"node": "b"}}

    assert edge_ref(edge) == EdgeRef("a", None, "b", None)
    assert edge_source_port(edge) == "default"
    assert edge_target_port(edge, "") == ""


@pytest.mark.parametrize("edge", [{}, {"source": "a"}, {"to": {"node": "b"}}, {"source": "", "target": "b"}, "a->b"])
def test_a_link_that_does_not_name_both_ends_is_not_read(edge: Any) -> None:
    assert edge_ref(edge) is None


def _old_converter_order(nodes: list[str], edges: list[tuple[str, str]]) -> list[str]:
    """The order the Nextflow and Galaxy exporters computed before they shared topological_order."""
    incoming: dict[str, list[tuple[str, str]]] = {node: [] for node in nodes}
    for source, target in edges:
        incoming[target].append((source, target))
    in_degree = {node: len(incoming[node]) for node in nodes}
    queue = deque(node for node, degree in in_degree.items() if degree == 0)
    order: list[str] = []
    while queue:
        node = queue.popleft()
        order.append(node)
        for other in nodes:
            for source, _ in incoming[other]:
                if source == node:
                    in_degree[other] -= 1
                    if in_degree[other] == 0:
                        queue.append(other)
    return order if len(order) == len(nodes) else list(nodes)


def _template_graphs() -> list[tuple[list[str], list[tuple[str, str]]]]:
    graphs = []
    for path in TEMPLATES:
        workflow = json.loads(path.read_text(encoding="utf-8"))
        nodes = [str(node["id"]) for node in workflow["nodes"]]
        edges = [
            (ref.source, ref.target)
            for ref in map(edge_ref, workflow.get("edges", []))
            if ref is not None and ref.source in nodes and ref.target in nodes
        ]
        graphs.append((nodes, edges))
    return graphs


def _random_dags(count: int) -> list[tuple[list[str], list[tuple[str, str]]]]:
    rng = random.Random(8)
    graphs = []
    for _ in range(count):
        nodes = [f"n{index}" for index in range(rng.randint(1, 14))]
        rank = nodes[:]
        rng.shuffle(rank)
        edges = [
            (rank[i], rank[j])
            for i in range(len(rank))
            for j in range(i + 1, len(rank))
            for _ in range(rng.choice((0, 0, 0, 1, 2)))
        ]
        rng.shuffle(edges)
        graphs.append((nodes, edges))
    return graphs


def test_topological_order_matches_the_exporters_order_on_templates_and_random_graphs() -> None:
    for nodes, edges in _template_graphs() + _random_dags(200):
        refs = [EdgeRef(source, None, target, None) for source, target in edges]
        assert topological_order(nodes, refs) == _old_converter_order(nodes, edges)


def test_topological_order_ignores_the_order_links_are_listed_in() -> None:
    nodes = ["a", "c", "b"]
    edges = [{"source": "a", "target": "b"}, {"source": "a", "target": "c"}]

    assert topological_order(nodes, edges) == topological_order(nodes, list(reversed(edges))) == ["a", "c", "b"]


def test_a_cycle_holds_its_nodes_back_and_topological_sort_names_them() -> None:
    edges = [{"source": "a", "target": "b"}, {"source": "b", "target": "a"}, {"source": "b", "target": "c"}]

    assert topological_order(["c", "a", "b", "d"], edges) == ["d", "c", "a", "b"]
    assert cycle_nodes(["c", "a", "b", "d"], edges) == ["c", "a", "b"]
    with pytest.raises(ValueError, match=r"Remaining nodes: \{'a', 'b', 'c'\}"):
        topological_sort({"nodes": [{"id": "c"}, {"id": "a"}, {"id": "b"}], "edges": edges})


class LoopNode(BaseNode):
    NODE_ID = "graph_test_loop"
    EXECUTES_LOOP_BODY = True
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("results",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {"items": ("ANY", {})}, "optional": {"result": ("ANY", {})}, "hidden": {}}

    async def run(self, **kwargs: Any) -> tuple[Any]:
        return (None,)


class TryNode(BaseNode):
    NODE_ID = "graph_test_try"
    EXECUTES_TRY_CATCH_BRANCHES = True
    RETURN_TYPES = ("ANY", "ANY")
    RETURN_NAMES = ("try", "catch")

    async def run(self, **kwargs: Any) -> tuple[Any, Any]:
        return (None, None)


class StepNode(BaseNode):
    NODE_ID = "graph_test_step"
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, **kwargs: Any) -> tuple[Any]:
        return (None,)


def _registry() -> NodeRegistry:
    registry = NodeRegistry.create_isolated()
    for node_class in (LoopNode, TryNode, StepNode):
        registry.register(node_class)
    return registry


def _link(source: str, output: str, target: str, input_: str) -> dict[str, Any]:
    return {"id": f"{source}-{target}-{input_}", "from": {"node": source, "output": output},
            "to": {"node": target, "input": input_}}


def _loop_workflow() -> dict[str, Any]:
    """src -> loop -iteration-> body -> loop (feedback) ; loop -> after"""
    return {
        "nodes": [
            {"id": "src", "type": "graph_test_step", "params": {"value": 1}},
            {"id": "loop", "type": "graph_test_loop", "params": {}},
            {"id": "body", "type": "graph_test_step", "params": {}},
            {"id": "after", "type": "graph_test_step", "params": {}},
        ],
        "edges": [
            _link("src", "out", "loop", "items"),
            _link("loop", "iteration", "body", "value"),
            _link("body", "out", "loop", "result"),
            _link("loop", "results", "after", "value"),
        ],
    }


def test_control_bodies_finds_loop_and_try_catch_bodies_and_leaves_a_nested_body_to_its_control_node() -> None:
    registry = _registry()
    workflow = {
        "nodes": [
            {"id": "loop", "type": "graph_test_loop"},
            {"id": "a", "type": "graph_test_step"},
            {"id": "inner", "type": "graph_test_try"},
            {"id": "b", "type": "graph_test_step"},
            {"id": "c", "type": "graph_test_step"},
        ],
        "edges": [
            _link("loop", "iteration", "a", "value"),
            _link("a", "out", "inner", "value"),
            _link("inner", "try", "b", "value"),
            _link("inner", "catch", "c", "value"),
            _link("a", "out", "loop", "result"),
        ],
    }
    graph = WorkflowGraph.read(workflow, registry)

    bodies = control_bodies(
        graph.nodes, (link.ref for link in graph.links), graph.node_class, graph.reads_loop_state, graph.list_input_names
    )

    assert bodies.loop_bodies == {"loop": {"a", "inner"}}
    assert bodies.try_catch_regions == {"inner": {"b", "c"}}
    assert [link.ref.source for link in graph.feedback_links] == ["a"]


def test_a_valid_loop_with_a_link_back_into_its_loop_node_gives_no_cycle_warning() -> None:
    registry = _registry()
    workflow = _loop_workflow()

    result = validate_workflow(workflow, registry)
    semantics = check_workflow_semantics(workflow, registry=registry)

    assert result.valid, result.errors
    assert not any("cycle" in warning for warning in result.warnings)
    assert not any("cycle" in warning for warning in semantics.warnings)
    assert result.sorted_node_order == ["src", "loop", "after", "body"]


def test_a_real_cycle_is_still_reported_by_validation_and_the_semantic_check() -> None:
    registry = _registry()
    workflow = {
        "nodes": [{"id": "a", "type": "graph_test_step"}, {"id": "b", "type": "graph_test_step"}],
        "edges": [_link("a", "out", "b", "value"), _link("b", "out", "a", "value")],
    }

    result = validate_workflow(workflow, registry)

    assert result.graph_errors == [
        {
            "code": "cycle",
            "message": "Cycle detected: Workflow contains a cycle. Remaining nodes: {'a', 'b'}",
            "node_ids": ["a", "b"],
        }
    ]
    assert any("graph contains a cycle through nodes a, b" in warning for warning in result.warnings)


def test_the_graph_view_indexes_links_and_reads_values_over_class_defaults() -> None:
    registry = _registry()
    workflow = _loop_workflow()
    workflow["nodes"][0]["widgets"] = {"value": 2}
    graph = WorkflowGraph.read(workflow, registry)

    assert [link.ref.source for link in graph.incoming["loop"]] == ["src", "body"]
    assert [link.ref.target for link in graph.outgoing["loop"]] == ["body", "after"]
    assert graph.node_class("loop") is LoopNode
    assert graph.values("src") == {"value": 2}
    assert [link.ref.source for link in graph.feedback_links] == ["body"]
    assert graph.cycle_nodes == []
    assert graph.order == ["src", "loop", "body", "after"]


def test_the_graph_view_reports_what_it_cannot_read_instead_of_raising() -> None:
    graph = WorkflowGraph.read({
        "nodes": [
            "not a node",
            {"type": "graph_test_step"},
            {"id": "n", "type": 7, "params": [["value", 1]]},
            {"id": "m", "type": "graph_test_step", "widgets": "{{everything}}"},
        ],
        "edges": {"e": {}},
    })

    assert [(problem.node_id, problem.code) for problem in graph.problems] == [
        (None, "invalid_node"),
        (None, "missing_node_id"),
        ("n", "invalid_type"),
        ("n", "invalid_node_values"),
        ("m", "invalid_node_values"),
        (None, "invalid_edges"),
    ]
    assert list(graph.nodes) == ["n", "m"]
    assert graph.node_type("n") == ""
