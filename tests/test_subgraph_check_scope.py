"""What the checks leave out inside a subgraph, because a run does not use it.

A parameter that a port of the subgraph fills is replaced by the run, so the
value left in its field says nothing. A subgraph in the body of a loop that is
muted does not run at all, so the values its ports would have filled are not
known and are not judged.
"""

from __future__ import annotations

from typing import Any

import pytest

from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.validation import validate_workflow


@pytest.fixture(scope="module")
def registry() -> NodeRegistry:
    return NodeRegistry.create_isolated()


def _link(source: str, output: str, target: str, input_name: str) -> dict[str, Any]:
    return {"from": {"node": source, "output": output}, "to": {"node": target, "input": input_name}}


def _inner_that_breaks_a_contract() -> dict[str, Any]:
    """normalize_data with method 'cpm' into deseq2, which assumes raw counts."""
    return {
        "nodes": [
            {"id": "norm", "type": "normalize_data", "params": {"method": "cpm"}},
            {"id": "de", "type": "deseq2", "params": {}},
        ],
        "edges": [_link("norm", "normalized_table", "de", "count_matrix")],
    }


def _violations(result: Any, node_id: str) -> list[str]:
    return [issue["code"] for issue in result.node_errors.get(node_id, []) if issue["code"] == "semantic_violation"]


def test_a_parameter_a_port_fills_is_not_judged_by_its_field(registry: NodeRegistry) -> None:
    port = {"name": "method", "type": "STRING", "innerNodeId": "norm", "innerSlot": "method"}
    workflow = {
        "nodes": [
            {"id": "pick", "type": "string_primitive", "params": {"value": "raw"}},
            {"id": "sub", "type": "subgraph",
             "params": {"workflow": _inner_that_breaks_a_contract(), "input_ports": [port], "output_ports": []}},
        ],
        "edges": [_link("pick", "value", "sub", "method")],
    }

    result = validate_workflow(workflow, registry)

    assert _violations(result, "sub") == [], result.node_errors.get("sub")


def test_the_same_parameter_is_judged_when_no_port_fills_it(registry: NodeRegistry) -> None:
    """The guard of the test above: without the port the violation is still reported."""
    workflow = {
        "nodes": [
            {"id": "sub", "type": "subgraph",
             "params": {"workflow": _inner_that_breaks_a_contract(), "input_ports": [], "output_ports": []}},
        ],
        "edges": [],
    }

    result = validate_workflow(workflow, registry)

    assert _violations(result, "sub") == ["semantic_violation"], result.node_errors.get("sub")


def _loop_with_a_subgraph_in_its_body(*, flag: str | None) -> dict[str, Any]:
    """A for-each loop whose body holds a subgraph with a masked inner field."""
    masked = {"id": "n", "type": "http_request", "params": {"url": "https://***@h.org"}}
    port = {"name": "address", "type": "STRING", "innerNodeId": "n", "innerSlot": "bearer_token"}
    loop: dict[str, Any] = {"id": "loop", "type": "foreach", "params": {}}
    if flag is not None:
        loop["ui"] = {flag: True}
    return {
        "nodes": [
            {"id": "items", "type": "string_primitive", "params": {"value": "a,b"}},
            loop,
            {"id": "sub", "type": "subgraph", "params": {
                "workflow": {"nodes": [masked], "edges": []}, "input_ports": [port], "output_ports": []}},
        ],
        "edges": [_link("items", "value", "loop", "items"), _link("loop", "iteration", "sub", "address")],
    }


def _masks(result: Any) -> list[str]:
    return [issue["message"] for issue in result.node_errors.get("sub", []) if "***" in issue["message"]]


@pytest.mark.parametrize("flag", ["muted", "bypassed"])
def test_a_subgraph_in_a_control_node_that_does_not_run_is_treated_as_not_running(
    registry: NodeRegistry, flag: str,
) -> None:
    result = validate_workflow(_loop_with_a_subgraph_in_its_body(flag=flag), registry)

    assert _masks(result) == [], result.node_errors.get("sub")


def test_the_same_subgraph_is_judged_when_its_loop_runs(registry: NodeRegistry) -> None:
    """The guard of the test above: a loop that runs leaves the inside checked, as before."""
    result = validate_workflow(_loop_with_a_subgraph_in_its_body(flag=None), registry)

    assert len(_masks(result)) == 1, result.node_errors.get("sub")
