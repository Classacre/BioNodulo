"""An input that gathers the values of all its links: which one does, and what it receives inside a subgraph.

``tests/fixtures/gathering_inputs.json`` is read by the editor's tests too
(web/src/test/inputLinks.test.ts), so the editor draws several links exactly
where the engine takes them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.inputs import list_input_ports
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.workflow.graph import WorkflowGraph
from bionodulo.workflow.validation import validate_workflow
from tests.support.builtin_registry import shared_builtin_registry
from tests.test_subgraph_execution import ConstantNode, _HybridRegistry

CASES = json.loads((Path(__file__).parent / "fixtures" / "gathering_inputs.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("section", ["required", "optional"])
@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_run_and_the_check_agree_on_which_inputs_gather(case: dict[str, Any], section: str) -> None:
    class Step:
        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {section: {"it": tuple(case["spec"])}, "hidden": {}}

    registry = _HybridRegistry({"step": Step})
    node = {"id": "n", "type": "step", "params": {}}

    expected = {"it"} if case["gathers"] else set()
    assert list_input_ports(registry, node) == expected
    assert WorkflowGraph.read({"nodes": [node], "edges": []}, registry).list_input_names("n") == expected


def _workflow_with_links(target: dict[str, Any], names: tuple[str, ...], count: int) -> dict[str, Any]:
    nodes, edges = [target], []
    for name in names:
        for index in range(count):
            source = f"{name}_{index}"
            nodes.append({"id": source, "type": "cwl_file_input", "params": {"path": f"{source}.tsv"}})
            edges.append({
                "id": source, "from": {"node": source, "output": "file"}, "to": {"node": target["id"], "input": name},
            })
    return {"nodes": nodes, "edges": edges}


def _one_value_warnings(workflow: dict[str, Any]) -> list[str]:
    return [warning for warning in validate_workflow(workflow, shared_builtin_registry()).warnings if "takes one value" in warning]


def test_the_check_is_silent_about_several_links_into_a_report() -> None:
    report = {"id": "report", "type": "html_report", "params": {"title": "T"}}

    assert _one_value_warnings(_workflow_with_links(report, ("images", "tables"), 3)) == []


def test_the_check_still_warns_about_two_links_into_an_input_for_one_value() -> None:
    check = {"id": "check", "type": "data_validator", "params": {}}

    warnings = _one_value_warnings(_workflow_with_links(check, ("input",), 2))

    assert len(warnings) == 1
    assert "'input' takes one value but 2 links go into it" in warnings[0]


# Inside a subgraph


class _Taker:
    """Remembers what its inputs received: ``items`` gathers, ``single`` takes one value."""

    NODE_ID = "taker"
    RETURN_NAMES = ("value",)
    RETURN_TYPES = ("ANY",)
    received: list[dict[str, Any]] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {},
            "optional": {"items": ("FILE", {"multiple": True}), "single": ("FILE", {})},
            "hidden": {},
        }

    async def run(self, context: Any, **inputs: Any) -> dict[str, Any]:
        type(self).received.append({name: inputs[name] for name in ("items", "single") if name in inputs})
        return {"outputs": {"value": "taken"}}


class _Silent:
    """A step that runs and hands on nothing."""

    NODE_ID = "silent"
    RETURN_NAMES = ("value",)
    RETURN_TYPES = ("ANY",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any) -> dict[str, Any]:
        return {"outputs": {}}


def _constant(node_id: str, value: Any) -> dict[str, Any]:
    return {"id": node_id, "type": "constant", "params": {"value": value}}


def _link(source: str, target: str, port: str) -> dict[str, Any]:
    return {"id": f"{source}-{target}-{port}", "from": {"node": source, "output": "value"}, "to": {"node": target, "input": port}}


TAKER = {"id": "taker", "type": "taker", "params": {}}


def _subgraph(
    ports: list[tuple[str, str]], nodes: Any = None, edges: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """A subgraph node round the taker; *ports* are (port name, the taker's input)."""
    return {
        "id": "sub",
        "type": "subgraph",
        "params": {
            "workflow": {"nodes": [TAKER] if nodes is None else nodes, "edges": edges or []},
            "input_ports": [{"name": name, "innerNodeId": "taker", "innerSlot": slot} for name, slot in ports],
            "output_ports": [],
        },
    }


REGISTRY = _HybridRegistry({"constant": ConstantNode, "taker": _Taker, "silent": _Silent})


def _executor(tmp_path: Path) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=REGISTRY)


async def _received(tmp_path: Path, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, Any]:
    """What the one taker of the workflow received."""
    _Taker.received.clear()
    result = await _executor(tmp_path).execute(run_id="r", workflow={"nodes": nodes, "edges": edges})
    assert result["status"] == "completed", result
    assert len(_Taker.received) == 1
    return _Taker.received[0]


@pytest.mark.asyncio
async def test_every_port_into_a_gathering_input_counts_in_the_order_of_the_ports(tmp_path: Path) -> None:
    received = await _received(
        tmp_path,
        [_constant("a", "A"), _constant("b", "B"), _constant("c", "C"),
         _subgraph([("second", "items"), ("first", "items"), ("third", "items")])],
        # The ports count in their own order, whatever the order of the links into them.
        [_link("a", "sub", "first"), _link("b", "sub", "second"), _link("c", "sub", "third")],
    )

    assert received["items"] == ["B", "A", "C"]


@pytest.mark.asyncio
async def test_a_port_does_not_hide_the_links_inside(tmp_path: Path) -> None:
    inner = [_constant("x", "X"), _constant("y", "Y"), TAKER]
    received = await _received(
        tmp_path,
        [_constant("a", "A"), _subgraph([("p", "items")], inner, [_link("x", "taker", "items"), _link("y", "taker", "items")])],
        [_link("a", "sub", "p")],
    )

    assert received["items"] == ["A", "X", "Y"]


@pytest.mark.asyncio
async def test_a_port_beside_one_link_inside_gives_both(tmp_path: Path) -> None:
    received = await _received(
        tmp_path,
        [_constant("a", "A"), _subgraph([("p", "items")], [_constant("x", "X"), TAKER], [_link("x", "taker", "items")])],
        [_link("a", "sub", "p")],
    )

    assert received["items"] == ["A", "X"]


@pytest.mark.asyncio
async def test_the_nodes_of_a_subgraph_may_be_stored_by_id(tmp_path: Path) -> None:
    received = await _received(
        tmp_path,
        [_constant("a", "A"), _constant("b", "B"),
         _subgraph([("p", "items"), ("q", "items")], {"taker": {"type": "taker", "params": {}}})],
        [_link("a", "sub", "p"), _link("b", "sub", "q")],
    )

    assert received["items"] == ["A", "B"]


@pytest.mark.asyncio
async def test_one_port_hands_over_the_plain_value(tmp_path: Path) -> None:
    received = await _received(tmp_path, [_constant("a", "A"), _subgraph([("p", "items")])], [_link("a", "sub", "p")])

    assert received["items"] == "A"


@pytest.mark.asyncio
async def test_a_list_on_a_port_is_flattened_as_on_a_link(tmp_path: Path) -> None:
    received = await _received(
        tmp_path,
        [_constant("a", ["A1", "A2"]), _constant("b", "B"), _subgraph([("p", "items"), ("q", "items")])],
        [_link("a", "sub", "p"), _link("b", "sub", "q")],
    )

    assert received["items"] == ["A1", "A2", "B"]


@pytest.mark.asyncio
async def test_a_port_without_a_value_adds_nothing(tmp_path: Path) -> None:
    received = await _received(
        tmp_path,
        [_constant("a", "A"), {"id": "s", "type": "silent", "params": {}}, _constant("b", "B"),
         _subgraph([("p", "items"), ("nothing", "items"), ("free", "items"), ("q", "items")])],
        [_link("a", "sub", "p"), _link("s", "sub", "nothing"), _link("b", "sub", "q")],
    )

    assert received["items"] == ["A", "B"]


@pytest.mark.asyncio
async def test_a_link_inside_without_a_value_leaves_the_plain_value_of_the_port(tmp_path: Path) -> None:
    received = await _received(
        tmp_path,
        [_constant("a", "A"),
         _subgraph([("p", "items")], [{"id": "s", "type": "silent", "params": {}}, TAKER], [_link("s", "taker", "items")])],
        [_link("a", "sub", "p")],
    )

    assert received["items"] == "A"


@pytest.mark.asyncio
async def test_an_input_for_one_value_keeps_the_last_port_and_the_port_over_the_link(tmp_path: Path) -> None:
    received = await _received(
        tmp_path,
        [_constant("a", "A"), _constant("b", "B"),
         _subgraph([("p", "single"), ("q", "single")], [_constant("x", "X"), TAKER], [_link("x", "taker", "single")])],
        [_link("a", "sub", "p"), _link("b", "sub", "q")],
    )

    assert received["single"] == "B"


@pytest.mark.asyncio
async def test_the_values_of_ports_reach_a_subgraph_inside_a_subgraph(tmp_path: Path) -> None:
    inner = _subgraph([("p", "items"), ("q", "items")])
    outer = {
        "id": "outer",
        "type": "subgraph",
        "params": {
            "workflow": {"nodes": [inner], "edges": []},
            "input_ports": [
                {"name": "one", "innerNodeId": "sub", "innerSlot": "p"},
                {"name": "two", "innerNodeId": "sub", "innerSlot": "q"},
            ],
            "output_ports": [],
        },
    }
    received = await _received(
        tmp_path, [_constant("a", "A"), _constant("b", "B"), outer], [_link("a", "outer", "one"), _link("b", "outer", "two")],
    )

    assert received["items"] == ["A", "B"]


@pytest.mark.asyncio
async def test_the_preview_plans_a_step_fed_by_several_ports(tmp_path: Path) -> None:
    _Taker.received.clear()
    preview = await _executor(tmp_path).dry_run("plan", {
        "nodes": [_constant("a", "A"), _constant("b", "B"), _subgraph([("p", "items"), ("q", "items")])],
        "edges": [_link("a", "sub", "p"), _link("b", "sub", "q")],
    })

    assert preview["status"] == "dry_run"
    assert {entry["node_id"] for entry in preview["nodes"]} == {"a", "b", "sub", "sub/taker"}
    assert _Taker.received == []


@pytest.mark.asyncio
async def test_a_bypassed_step_hands_its_gathered_values_on(tmp_path: Path) -> None:
    class Passing(_Taker):
        RETURN_TYPES = ("FILE",)

    registry = _HybridRegistry({"constant": ConstantNode, "passing": Passing, "taker": _Taker})
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry)
    _Taker.received.clear()

    result = await executor.execute(run_id="r", workflow={
        "nodes": [_constant("a", "A"), _constant("b", "B"),
                  {"id": "off", "type": "passing", "params": {}, "ui": {"bypassed": True}}, TAKER],
        "edges": [_link("a", "off", "items"), _link("b", "off", "items"), _link("off", "taker", "items")],
    })

    assert result["status"] == "completed", result
    assert _Taker.received == [{"items": ["A", "B"]}]
