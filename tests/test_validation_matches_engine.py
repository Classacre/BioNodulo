"""Validation reads a workflow the way the engine runs it.

A value set under a node's ``inputs`` counts as set, flat or in the
``{"value": ...}`` wrapper, as the engine reads it; a type description or a
null there does not. A link into an input the node does not have is an
``unknown_port`` error on that node, since the engine would hand the value to
a name nothing reads. Two links into an input that takes one value give a
warning: the engine keeps one of them. The rules that keep the engine's own
forms valid (control nodes' result inputs, feedback links, list inputs, an
importer's own ``inputs`` names, muted and bypassed nodes) are pinned here
against the engine's constants.
"""
from __future__ import annotations

from typing import Any

import pytest

from bionodulo.execution.engine import control_flow as engine_control_flow
from bionodulo.execution.engine.inputs import list_input_ports
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.control_flow import LOOP_RESULT_INPUTS, PARALLEL_RESULT_INPUTS, TRY_CATCH_RESULT_INPUTS
from bionodulo.workflow.graph import WorkflowGraph
from bionodulo.workflow.validation import ValidationResult, validate_workflow


@pytest.fixture(scope="module")
def registry() -> NodeRegistry:
    return NodeRegistry.create_isolated()


def _link(source: str, output: str, target: str, input_name: str) -> dict[str, Any]:
    return {"from": {"node": source, "output": output}, "to": {"node": target, "input": input_name}}


def _fastq_into_fastqc(reads_node: dict[str, Any]) -> dict[str, Any]:
    return {
        "nodes": [{"id": "fq", "type": "input_fastq", **reads_node}, {"id": "qc", "type": "fastqc", "params": {}}],
        "edges": [_link("fq", "reads", "qc", "reads")],
    }


def _new_kind_findings(result: ValidationResult) -> list[str]:
    """The errors and warnings of the two rules about the input side of a link."""
    lines = [*result.errors, *result.warnings]
    return [line for line in lines if "Edge into node" in line or "takes one value" in line]


# --- Values set under a node's inputs --------------------------------------------------------------


def test_a_value_set_flat_under_inputs_counts_as_set(registry: NodeRegistry) -> None:
    workflow = {
        "nodes": {
            "fq": {"type": "input_fastq", "inputs": {"reads": "/data/a.fq"}},
            "qc": {"type": "fastqc", "inputs": {}},
        },
        "edges": [{"source": "fq", "source_output": "reads", "target": "qc", "target_input": "reads"}],
    }

    result = validate_workflow(workflow, registry)

    assert result.valid, result.errors


def test_a_value_in_the_value_wrapper_under_inputs_counts_as_set(registry: NodeRegistry) -> None:
    result = validate_workflow(_fastq_into_fastqc({"inputs": {"reads": {"value": "/data/a.fq"}}}), registry)

    assert result.valid, result.errors


@pytest.mark.parametrize("entry", [{"type": "FILE"}, {"value": None}, None], ids=["type spec", "null value", "null"])
def test_a_type_description_or_a_null_under_inputs_is_not_a_value(registry: NodeRegistry, entry: Any) -> None:
    result = validate_workflow(_fastq_into_fastqc({"inputs": {"reads": entry}}), registry)

    assert not result.valid
    assert result.node_errors["fq"] == [{
        "code": "missing_required_input",
        "message": "Node 'fq' (input_fastq) missing required input 'reads'",
        "input": "reads",
    }]


def test_literal_input_names_follow_the_engine_s_reading() -> None:
    graph = WorkflowGraph.read({"nodes": [{"id": "n", "type": "t", "inputs": {
        "flat": "x", "zero": 0, "empty_text": "", "listed": ["a"],
        "wrapped": {"value": "y"}, "wrapped_false": {"value": False},
        "spec": {"type": "FILE"}, "null": None, "wrapped_null": {"value": None},
    }}]})

    assert graph.literal_input_names("n") == {"flat", "zero", "empty_text", "listed", "wrapped", "wrapped_false"}


def test_values_still_read_only_params_and_widgets() -> None:
    graph = WorkflowGraph.read({"nodes": [{"id": "n", "type": "t", "params": {"a": 1}, "widgets": {"a": 2, "b": 3},
                                           "inputs": {"c": 4}}]})

    assert graph.values("n") == {"a": 2, "b": 3}


# --- A number the run refuses to do without --------------------------------------------------------

_NEEDED_NUMBERS = {
    "csvtk_sample": ["proportion"],
    "seqkit_sliding": ["step", "window"],
    "vcflib_meltehh": ["position"],
    # These declare no default at all; the editor stores an empty text for them.
    "seqtk_sample": ["subsample_size"],
    "ucsc_maffrag": ["start", "end"],
}


def _missing_numbers(result: ValidationResult, node_id: str = "a") -> list[str]:
    numbers = {name for names in _NEEDED_NUMBERS.values() for name in names}
    return [
        entry["input"] for entry in result.node_errors.get(node_id, [])
        if entry["code"] == "missing_required_value" and entry.get("input") in numbers
    ]


@pytest.mark.parametrize("place", [None, "params", "widgets", "inputs"])
@pytest.mark.parametrize("node_type", _NEEDED_NUMBERS)
def test_a_required_number_that_is_unset_or_emptied_is_missing(
    registry: NodeRegistry, node_type: str, place: str | None
) -> None:
    names = _NEEDED_NUMBERS[node_type]
    node: dict[str, Any] = {"id": "a", "type": node_type}
    empty = node if place is None else {**node, place: dict.fromkeys(names, "")}

    result = validate_workflow({"nodes": [empty], "edges": []}, registry)

    assert _missing_numbers(result) == names
    assert f"Node 'a' ({node_type}) missing required input '{names[0]}'" in result.errors
    for number in (0, 5):
        given = {**node, place or "params": dict.fromkeys(names, number)}
        assert _missing_numbers(validate_workflow({"nodes": [given], "edges": []}, registry)) == []


def test_a_required_number_that_a_link_or_a_subgraph_port_hands_in_is_not_missing(registry: NodeRegistry) -> None:
    number = {"id": "n", "type": "float_primitive", "params": {"value": 0.1}}
    sample = {"id": "a", "type": "csvtk_sample", "params": {"proportion": ""}}
    linked = validate_workflow({"nodes": [number, sample], "edges": [_link("n", "value", "a", "proportion")]}, registry)
    assert _missing_numbers(linked) == []

    def in_a_subgraph(edges: list[dict[str, Any]], **node: Any) -> list[str]:
        ports = [{"name": "share", "innerNodeId": "a", "innerSlot": "proportion"}]
        params = {"workflow": {"nodes": [sample], "edges": []}, "input_ports": ports, "output_ports": []}
        subgraph = {"id": "sub", "type": "subgraph", "params": params, **node}
        errors = validate_workflow({"nodes": [number, subgraph], "edges": edges}, registry).errors
        return [error for error in errors if "'proportion'" in error]

    assert in_a_subgraph([_link("n", "value", "sub", "share")]) == []
    assert in_a_subgraph([], ui={"muted": True}) == []
    assert in_a_subgraph([]) == ["Subgraph 'sub': Node 'a' (csvtk_sample) missing required input 'proportion'"]


def test_a_required_number_with_a_default_is_not_missing_when_it_is_emptied(registry: NodeRegistry) -> None:
    """The run fills the default in, for a list of numbers too."""
    nodes = [
        {"id": "a", "type": "seqkit_sliding", "params": {"step": 1, "window": 2}},
        {"id": "b", "type": "minigraph", "params": {"threads": ""}},
        {"id": "c", "type": "aldex2", "params": {}},
        {"id": "d", "type": "seqkit_restart", "params": {"new_start": ""}},
    ]
    result = validate_workflow({"nodes": nodes, "edges": []}, registry)
    assert not [error for error in result.errors if any(f"'{name}'" in error for name in ("threads", "num_cols", "new_start"))]


# --- Links into an input the node does not have ----------------------------------------------------


def test_a_link_into_an_input_the_node_does_not_have_is_an_error_on_that_node(registry: NodeRegistry) -> None:
    workflow = {
        "nodes": [
            {"id": "fq", "type": "input_fastq", "params": {"reads": "/data/a.fq"}},
            {"id": "qc", "type": "fastqc", "params": {}},
            {"id": "mq", "type": "multiqc", "params": {}},
        ],
        "edges": [
            _link("fq", "reads", "qc", "reads"),
            _link("qc", "report_dir", "mq", "reports_renamed"),
            _link("qc", "old_output", "mq", "reports"),
        ],
    }

    result = validate_workflow(workflow, registry)

    assert not result.valid
    assert {
        "code": "unknown_port",
        "message": "Edge into node 'mq' (multiqc) references unknown input port 'reports_renamed'",
        "input": "reports_renamed",
    } in result.node_errors["mq"]
    assert result.node_errors["qc"] == [{
        "code": "unknown_port",
        "message": "Edge from node 'qc' (fastqc) references unknown output port 'old_output'",
    }]


def test_two_links_into_the_same_unknown_input_are_one_error(registry: NodeRegistry) -> None:
    workflow = {
        "nodes": [
            {"id": "a", "type": "string_primitive", "params": {"value": "A"}},
            {"id": "b", "type": "string_primitive", "params": {"value": "B"}},
            {"id": "d", "type": "debug", "params": {}},
        ],
        "edges": [
            _link("a", "value", "d", "value"), _link("a", "value", "d", "gone"), _link("b", "value", "d", "gone"),
        ],
    }

    result = validate_workflow(workflow, registry)

    assert [entry["input"] for entry in result.node_errors["d"]] == ["gone"]


def test_a_link_into_a_name_of_the_node_s_own_inputs_is_accepted(registry: NodeRegistry) -> None:
    workflow = {
        "nodes": [
            {"id": "a", "type": "string_primitive", "params": {"value": "A"}},
            {"id": "d", "type": "debug", "params": {}, "inputs": {"value": "x", "imported_port": {"type": "FILE"}}},
        ],
        "edges": [_link("a", "value", "d", "imported_port")],
    }

    result = validate_workflow(workflow, registry)

    assert result.valid, result.errors


@pytest.mark.parametrize(
    "flag", [{"bypassed": True}, {"muted": True}, {"ui": {"muted": True}}, {"ui": {"bypassed": True}}],
)
def test_a_link_into_a_muted_or_bypassed_node_raises_nothing_new(registry: NodeRegistry, flag: dict[str, Any]) -> None:
    workflow = {
        "nodes": [
            {"id": "a", "type": "string_primitive", "params": {"value": "A"}},
            {"id": "b", "type": "string_primitive", "params": {"value": "B"}},
            {"id": "d", "type": "debug", "params": {}, **flag},
        ],
        "edges": [
            _link("a", "value", "d", "no_such_input"),
            _link("a", "value", "d", "value"),
            _link("b", "value", "d", "value"),
        ],
    }

    result = validate_workflow(workflow, registry)

    assert result.valid, result.errors
    assert _new_kind_findings(result) == []


def test_a_node_whose_class_is_unknown_gets_only_its_own_error(registry: NodeRegistry) -> None:
    workflow = {
        "nodes": [
            {"id": "a", "type": "string_primitive", "params": {"value": "A"}},
            {"id": "x", "type": "no_such_type_xyz", "params": {}},
        ],
        "edges": [_link("a", "value", "x", "anything"), _link("a", "value", "x", "anything")],
    }

    result = validate_workflow(workflow, registry)

    assert result.errors == ["Node 'x' uses unregistered type 'no_such_type_xyz'"]
    assert _new_kind_findings(result) == []


def test_the_result_inputs_of_each_kind_of_control_node_are_the_engine_s() -> None:
    def names(groups: tuple[tuple[str, ...], ...]) -> set[str]:
        return {name for group in groups for name in group}

    assert names(engine_control_flow.LOOP_RESULT_PORTS) == LOOP_RESULT_INPUTS
    assert names(engine_control_flow.PARALLEL_RESULT_PORTS) == PARALLEL_RESULT_INPUTS
    # A branch hands its result back on "_<branch>_result" (run_try_catch_branch).
    assert {"_try_result", "_catch_result"} == TRY_CATCH_RESULT_INPUTS


@pytest.mark.parametrize("port", ["body_result", "_body_result", "_parallel_results"])
def test_a_body_s_link_into_a_result_input_of_its_parallel_node_is_accepted(registry: NodeRegistry, port: str) -> None:
    # parallel_for declares only _parallel_results; the engine also reads body_result and _body_result there.
    workflow = {
        "nodes": [
            {"id": "s", "type": "string_primitive", "params": {"value": "a,b"}},
            {"id": "pf", "type": "parallel_for", "params": {}},
            {"id": "b1", "type": "debug", "params": {}},
            {"id": "out", "type": "debug", "params": {}},
        ],
        "edges": [
            _link("s", "value", "pf", "items"),
            _link("pf", "iteration", "b1", "value"),
            _link("b1", "value", "pf", port),
            _link("pf", "results", "out", "value"),
        ],
    }

    result = validate_workflow(workflow, registry)

    assert _new_kind_findings(result) == []
    assert result.valid, result.errors


def _loop_handing_back_on(loop_type: str, port: str) -> dict[str, Any]:
    return {
        "nodes": [
            {"id": "s", "type": "string_primitive", "params": {"value": "a,b"}},
            {"id": "loop", "type": loop_type, "params": {}},
            {"id": "b1", "type": "debug", "params": {}},
            {"id": "out", "type": "debug", "params": {}},
        ],
        "edges": [
            _link("s", "value", "loop", "value" if loop_type == "while_loop" else "items"),
            _link("loop", "iteration", "b1", "value"),
            _link("b1", "value", "loop", port),
            _link("loop", "results", "out", "value"),
        ],
    }


@pytest.mark.parametrize("loop_type", ["foreach", "while_loop"])
@pytest.mark.parametrize("port", ["body_result", "_body_result"])
def test_a_body_s_link_into_a_result_input_of_its_loop_is_accepted(
    registry: NodeRegistry, loop_type: str, port: str
) -> None:
    # foreach declares only body_result and while_loop only _body_result; the engine reads both on either.
    result = validate_workflow(_loop_handing_back_on(loop_type, port), registry)

    assert _new_kind_findings(result) == []
    assert result.valid, result.errors


@pytest.mark.parametrize(
    "loop_type, port",
    [
        ("foreach", "_parallel_results"),
        ("while_loop", "_parallel_results"),
        ("foreach", "_try_result"),
        ("parallel_for", "_catch_result"),
    ],
)
def test_a_result_input_of_another_kind_of_control_node_is_no_input_of_a_loop(
    registry: NodeRegistry, loop_type: str, port: str
) -> None:
    # The engine reads _parallel_results on a parallel loop only, and a branch result on a try/catch node only.
    result = validate_workflow(_loop_handing_back_on(loop_type, port), registry)

    assert [(entry["code"], entry["input"]) for entry in result.node_errors["loop"]] == [("unknown_port", port)]


def test_a_result_input_name_is_no_input_of_a_node_that_runs_no_body(registry: NodeRegistry) -> None:
    workflow = {
        "nodes": [
            {"id": "a", "type": "string_primitive", "params": {"value": "A"}},
            {"id": "d", "type": "debug", "params": {}},
        ],
        "edges": [_link("a", "value", "d", "value"), _link("a", "value", "d", "body_result")],
    }

    result = validate_workflow(workflow, registry)

    assert [entry["input"] for entry in result.node_errors["d"]] == ["body_result"]


def _try_catch(result_port: str) -> dict[str, Any]:
    return {
        "nodes": [
            {"id": "s", "type": "string_primitive", "params": {"value": "x"}},
            {"id": "tc", "type": "try_catch", "params": {}},
            {"id": "t1", "type": "debug", "params": {}},
            {"id": "c1", "type": "debug", "params": {}},
            {"id": "o", "type": "debug", "params": {}},
        ],
        "edges": [
            _link("s", "value", "tc", "try_input"),
            _link("tc", "try", "t1", "value"),
            _link("tc", "catch", "c1", "value"),
            _link("t1", "value", "tc", result_port),
            _link("c1", "value", "tc", "_catch_result"),
            _link("tc", "output", "o", "value"),
        ],
    }


def test_a_try_branch_handing_its_result_back_is_accepted(registry: NodeRegistry) -> None:
    result = validate_workflow(_try_catch("_try_result"), registry)

    assert result.valid, result.errors
    assert _new_kind_findings(result) == []


def test_a_try_branch_linked_into_a_result_name_the_engine_does_not_read_is_an_error(registry: NodeRegistry) -> None:
    # The engine reads a try branch's result from _try_result only.
    result = validate_workflow(_try_catch("try_result"), registry)

    assert [entry["input"] for entry in result.node_errors["tc"]] == ["try_result"]


@pytest.mark.parametrize("port", ["body_result", "_body_result", "_parallel_results"])
def test_a_try_branch_linked_into_a_loop_s_result_input_is_an_error(registry: NodeRegistry, port: str) -> None:
    # A try/catch node reads _try_result and _catch_result; the result inputs of loops are read by nothing there.
    result = validate_workflow(_try_catch(port), registry)

    assert [(entry["code"], entry["input"]) for entry in result.node_errors["tc"]] == [("unknown_port", port)]


# --- Two links into an input that takes one value --------------------------------------------------


def test_two_links_into_an_input_that_takes_one_value_give_one_warning(registry: NodeRegistry) -> None:
    workflow = {
        "nodes": [
            {"id": "a", "type": "string_primitive", "params": {"value": "A"}},
            {"id": "b", "type": "string_primitive", "params": {"value": "B"}},
            {"id": "d", "type": "debug", "params": {}},
        ],
        "edges": [_link("a", "value", "d", "value"), _link("b", "value", "d", "value")],
    }

    result = validate_workflow(workflow, registry)

    assert result.valid, result.errors
    assert _new_kind_findings(result) == [
        "Node 'd' (debug) input 'value' takes one value but 2 links go into it: "
        "the run uses only the last of them that has a value"
    ]


def test_two_links_into_a_list_input_give_no_warning(registry: NodeRegistry) -> None:
    workflow = {
        "nodes": [
            {"id": "fq", "type": "input_fastq", "params": {"reads": "/data/a.fq"}},
            {"id": "qc1", "type": "fastqc", "params": {}},
            {"id": "qc2", "type": "fastqc", "params": {}},
            {"id": "mq", "type": "multiqc", "params": {}},
        ],
        "edges": [
            _link("fq", "reads", "qc1", "reads"),
            _link("fq", "reads", "qc2", "reads"),
            _link("qc1", "report_dir", "mq", "reports"),
            _link("qc2", "report_dir", "mq", "reports"),
        ],
    }

    result = validate_workflow(workflow, registry)

    assert result.valid, result.errors
    assert _new_kind_findings(result) == []


def test_a_while_loop_s_feedback_link_is_not_a_second_link(registry: NodeRegistry) -> None:
    workflow = {
        "nodes": [
            {"id": "start", "type": "string_primitive", "params": {"value": "0"}},
            {"id": "wl", "type": "while_loop", "params": {"condition_mode": "counter", "max_iterations": 3}},
            {"id": "b1", "type": "debug", "params": {}},
            {"id": "out", "type": "debug", "params": {}},
        ],
        "edges": [
            _link("start", "value", "wl", "value"),
            _link("wl", "iteration", "b1", "value"),
            _link("b1", "value", "wl", "value"),
            _link("b1", "value", "wl", "_body_result"),
            _link("wl", "results", "out", "value"),
        ],
    }

    result = validate_workflow(workflow, registry)

    assert result.valid, result.errors
    assert _new_kind_findings(result) == []


def test_the_list_input_rule_is_the_engine_s_for_every_node_class(builtin_registry: NodeRegistry) -> None:
    node_types = sorted(builtin_registry.all())
    graph = WorkflowGraph.read({"nodes": {node_type: {"type": node_type} for node_type in node_types}}, builtin_registry)

    differing = [
        node_type for node_type in node_types
        if graph.list_input_names(node_type) != list_input_ports(builtin_registry, {"type": node_type})
    ]

    assert len(node_types) > 1000
    assert any(graph.list_input_names(node_type) for node_type in node_types)
    assert differing == []


# --- Shapes the review used: what did not concern the input side of a link is as before ---------------


_UNCHANGED_SHAPES: dict[str, tuple[dict[str, Any], list[str]]] = {
    "reroute_chain": ({
        "nodes": [
            {"id": "fq", "type": "input_fastq", "params": {"reads": "/data/a.fq"}},
            {"id": "r1", "type": "reroute", "params": {}},
            {"id": "r2", "type": "reroute", "params": {}},
            {"id": "qc", "type": "fastqc", "params": {}},
        ],
        "edges": [
            _link("fq", "reads", "r1", "input"),
            _link("r1", "output", "r2", "input"),
            _link("r2", "output", "qc", "reads"),
        ],
    }, []),
    "bypass_mute": ({
        "nodes": [
            {"id": "fq", "type": "input_fastq", "params": {"reads": "/data/a.fq"}},
            {"id": "qc", "type": "fastqc", "params": {}, "bypassed": True},
            {"id": "qc2", "type": "fastqc", "params": {}, "ui": {"muted": True}},
            {"id": "mq", "type": "multiqc", "params": {}},
        ],
        "edges": [_link("fq", "reads", "qc", "reads"), _link("qc", "report_dir", "mq", "reports")],
    }, []),
    "subgraph_two_levels": ({
        "nodes": [
            {"id": "fq", "type": "input_fastq", "params": {"reads": "/data/a.fq"}},
            {"id": "S1", "type": "subgraph", "params": {
                "input_ports": [{"name": "in_reads", "type": "FASTQ_LIST", "innerNodeId": "S2", "innerSlot": "in2"}],
                "output_ports": [{"name": "out", "type": "ANY", "innerNodeId": "S2", "innerSlot": "out2"}],
                "workflow": {"nodes": [{"id": "S2", "type": "subgraph", "params": {
                    "input_ports": [{"name": "in2", "type": "FASTQ_LIST", "innerNodeId": "qc", "innerSlot": "reads"}],
                    "output_ports": [{"name": "out2", "type": "ANY", "innerNodeId": "qc", "innerSlot": "report_dir"}],
                    "workflow": {"nodes": [{"id": "qc", "type": "fastqc", "params": {"reads": ""}}], "edges": []},
                }}], "edges": []},
            }},
            {"id": "mq", "type": "multiqc", "params": {}},
        ],
        "edges": [_link("fq", "reads", "S1", "in_reads"), _link("S1", "out", "mq", "reports")],
    }, []),
    "subgraph_port_fed_no_param": ({
        "nodes": [
            {"id": "fq", "type": "input_fastq", "params": {"reads": "/data/a.fq"}},
            {"id": "S1", "type": "subgraph", "params": {
                "input_ports": [{"name": "in_reads", "type": "FASTQ_LIST", "innerNodeId": "qc", "innerSlot": "reads"}],
                "output_ports": [],
                "workflow": {"nodes": [{"id": "qc", "type": "fastqc", "params": {}}], "edges": []},
            }},
        ],
        "edges": [_link("fq", "reads", "S1", "in_reads")],
    }, ["Subgraph 'S1': Node 'qc' (fastqc) missing required input 'reads'"]),
    "foreach_body": ({
        "nodes": [
            {"id": "s", "type": "string_primitive", "params": {"value": "a,b"}},
            {"id": "fe", "type": "foreach", "params": {}},
            {"id": "b1", "type": "debug", "params": {}},
            {"id": "b2", "type": "string_operations", "params": {"operation": "upper"}},
            {"id": "out", "type": "debug", "params": {}},
        ],
        "edges": [
            _link("s", "value", "fe", "items"),
            _link("fe", "iteration", "b1", "value"),
            _link("b1", "value", "b2", "string"),
            _link("b2", "result", "fe", "body_result"),
            _link("fe", "results", "out", "value"),
        ],
    }, []),
    "while_body": ({
        "nodes": [
            {"id": "wl", "type": "while_loop", "params": {"condition_mode": "counter", "max_iterations": 3}},
            {"id": "b1", "type": "debug", "params": {}},
            {"id": "out", "type": "debug", "params": {}},
        ],
        "edges": [
            _link("wl", "iteration", "b1", "value"),
            _link("b1", "value", "wl", "value"),
            _link("wl", "results", "out", "value"),
        ],
    }, []),
    "edge_without_input_name": ({
        "nodes": [
            {"id": "fq", "type": "input_fastq", "params": {"reads": "/data/a.fq"}},
            {"id": "qc", "type": "fastqc", "params": {}},
        ],
        "edges": [{"from": {"node": "fq", "output": "reads"}, "to": {"node": "qc"}}],
    }, ["Node 'qc' (fastqc) missing required input 'reads'"]),
    "note_and_frame": ({
        "nodes": [
            {"id": "n", "type": "note", "params": {"text": "hi"}},
            {"id": "g", "type": "group", "params": {}},
            {"id": "a", "type": "string_primitive", "params": {"value": "A"}},
        ],
        "edges": [],
    }, []),
    "camel_edges": ({
        "nodes": [
            {"id": "a", "type": "string_primitive", "params": {"value": "A"}},
            {"id": "d", "type": "debug", "params": {}},
        ],
        "edges": [{"fromNode": "a", "fromOutput": "value", "toNode": "d", "toInput": "value"}],
    }, []),
    "edge_port_keys": ({
        "nodes": [
            {"id": "fq", "type": "input_fastq", "params": {"reads": "/data/a.fq"}},
            {"id": "qc", "type": "fastqc", "params": {}},
        ],
        "edges": [{"source": "fq", "target": "qc", "source_port": "read1", "target_port": "reads"}],
    }, []),
    "widgets_only": ({
        "nodes": [
            {"id": "fq", "type": "input_fastq", "widgets": {"reads": "/data/a.fq"}},
            {"id": "qc", "type": "fastqc", "params": {}},
        ],
        "edges": [_link("fq", "reads", "qc", "reads")],
    }, []),
    "dangling_edge": ({
        "nodes": [{"id": "a", "type": "string_primitive", "params": {"value": "A"}}],
        "edges": [_link("a", "value", "gone", "value")],
    }, ["Edge references unknown target node 'gone'"]),
}


@pytest.mark.parametrize("name", sorted(_UNCHANGED_SHAPES))
def test_shapes_without_a_link_into_a_missing_or_shared_input_validate_as_before(
    registry: NodeRegistry, name: str,
) -> None:
    workflow, errors = _UNCHANGED_SHAPES[name]

    result = validate_workflow(workflow, registry)

    assert result.errors == errors
    assert result.valid is (errors == [])
    assert _new_kind_findings(result) == []
