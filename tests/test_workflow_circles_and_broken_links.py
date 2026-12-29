"""What validation says of a circle, of a link it cannot read, and of values under a step's inputs.

A circle is reported with the ids of one real circle beside the text, so the
editor can name the steps by their titles. A link that is no object or lacks
an end is an error, because the run would go on without it. A value under a
node's ``inputs`` is what the run uses, so the data contracts read it too.
"""

from __future__ import annotations

import json
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.graph import EdgeRef, WorkflowGraph, broken_link_text, cycle_nodes, cycle_path
from bionodulo.workflow.validation import (
    ValidationResult,
    preflight_facts,
    validate_for_run,
    validate_selection,
    validate_workflow,
)

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"


@pytest.fixture(scope="module")
def registry() -> NodeRegistry:
    return NodeRegistry.create_isolated()


def _step(node_id: str, node_type: str = "debug", **fields: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "params": {}, **fields}


def _link(source: str, target: str, output: str = "value", port: str = "value") -> dict[str, Any]:
    return {"from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


def _workflow(nodes: str, *links: Any) -> dict[str, Any]:
    """Debug steps named by the letters of *nodes*; a text of two letters is a link."""
    return {
        "nodes": [_step(node_id) for node_id in nodes],
        "edges": [_link(*link) if isinstance(link, str) and len(link) == 2 else link for link in links],
    }


def _subgraph(node_id: str, inner: dict[str, Any]) -> dict[str, Any]:
    return _step(node_id, "subgraph", params={"workflow": inner, "input_ports": [], "output_ports": []})


def _circles(result: ValidationResult) -> list[tuple[str | None, list[str] | None]]:
    """(node, node_ids) of every reported cycle, None for the whole graph."""
    entries = [(None, entry) for entry in result.graph_errors]
    entries += [(node_id, entry) for node_id, found in result.node_errors.items() for entry in found]
    return [(node_id, entry.get("node_ids")) for node_id, entry in entries if entry["code"] == "cycle"]


# --- One real circle -------------------------------------------------------------------------------


def test_a_circle_is_named_without_what_it_only_feeds(registry: NodeRegistry) -> None:
    result = validate_workflow(_workflow("abc", "ab", "ba", "bc"), registry)

    assert _circles(result) == [(None, ["a", "b"])]
    assert "'c'" in result.graph_errors[0]["message"]  # the text for older readers stays as it was


@pytest.mark.parametrize("nodes", ["abc", "cba", "bca"])
@pytest.mark.parametrize("links", [("ab", "bc", "ca"), ("ca", "bc", "ab")])
def test_a_ring_of_three_is_named_in_link_order_from_the_node_listed_first(
    registry: NodeRegistry, nodes: str, links: tuple[str, ...]
) -> None:
    turned = {"a": ["a", "b", "c"], "b": ["b", "c", "a"], "c": ["c", "a", "b"]}

    assert _circles(validate_workflow(_workflow(nodes, *links), registry)) == [(None, turned[nodes[0]])]


def test_a_link_from_a_node_to_itself_is_a_circle_of_one(registry: NodeRegistry) -> None:
    assert _circles(validate_workflow(_workflow("ab", "aa", "ab"), registry)) == [(None, ["a"])]


def test_one_of_two_separate_circles_is_named(registry: NodeRegistry) -> None:
    result = validate_workflow(_workflow("abcd", "ab", "ba", "cd", "dc"), registry)

    assert _circles(result) == [(None, ["a", "b"])]


def test_cycle_path_names_a_circle_exactly_when_there_is_one() -> None:
    chosen = random.Random(1)
    for _ in range(3000):
        ids = [f"n{index}" for index in range(chosen.randint(1, 7))]
        edges = [EdgeRef(chosen.choice(ids), None, chosen.choice(ids), None) for _ in range(chosen.randint(0, 10))]
        circle, joined = cycle_path(ids, edges), {(edge.source, edge.target) for edge in edges}

        assert bool(circle) == bool(cycle_nodes(ids, edges))
        assert len(set(circle)) == len(circle)
        assert all((source, target) in joined for source, target in zip(circle, circle[1:] + circle[:1]))
        assert not circle or circle[0] == min(circle, key=ids.index)


def test_a_circle_in_the_body_of_a_loop_is_named_on_the_loop(registry: NodeRegistry) -> None:
    workflow = _workflow("ab", _link("loop", "a", "iteration"), "ab", _link("b", "a", port="label"))
    workflow["nodes"].insert(0, _step("loop", "foreach", params={"items": "x"}))

    assert _circles(validate_workflow(workflow, registry)) == [("loop", ["a", "b"])]


@pytest.mark.parametrize("branch", ["try", "catch"])
def test_a_circle_in_a_branch_is_named_on_the_try_catch_node(registry: NodeRegistry, branch: str) -> None:
    other = "catch" if branch == "try" else "try"
    workflow = _workflow(
        "abc",
        _link("guard", "a", branch), "ab", _link("b", "a", port="label"),
        _link("b", "guard", port=f"_{branch}_result"),
        _link("guard", "c", other), _link("c", "guard", port=f"_{other}_result"),
    )
    workflow["nodes"].append(_step("guard", "try_catch"))

    assert _circles(validate_workflow(workflow, registry)) == [("guard", ["a", "b"])]


def _loops_in_each_other() -> dict[str, Any]:
    return {
        "nodes": [_step("outer", "while_loop"), _step("inner", "foreach"), _step("work")],
        "edges": [
            _link("outer", "inner", "iteration", "items"),
            _link("inner", "work", "iteration"),
            _link("work", "outer"),
        ],
    }


def test_two_loops_that_sit_in_each_other_s_body_are_named(registry: NodeRegistry) -> None:
    assert (None, ["outer", "inner"]) in _circles(validate_workflow(_loops_in_each_other(), registry))


def test_no_circle_is_named_where_the_bodies_do_not_show_one(registry: NodeRegistry) -> None:
    """``u`` ties the loop and the try/catch node together, but is no part of the branch as it ends up."""
    workflow = {
        "nodes": [_step("outer", "while_loop"), _step("guard", "try_catch"), _step("t"), _step("u")],
        "edges": [
            _link("outer", "guard", "iteration", "try_input"),
            _link("guard", "t", "try"), _link("t", "guard", port="_try_result"),
            _link("guard", "u", "try"), _link("u", "outer"),
        ],
    }
    assert WorkflowGraph.read(workflow, registry).control.circled == {"outer", "guard"}

    assert (None, None) in _circles(validate_workflow(workflow, registry))


def test_a_circle_in_a_subgraph_is_named_with_the_way_to_it(registry: NodeRegistry) -> None:
    ring = _workflow("xyz", "xy", "yx", "yz")
    one = {"nodes": [_subgraph("outer", ring)], "edges": []}
    two = {"nodes": [_subgraph("outer", {"nodes": [_subgraph("inner", ring)], "edges": []})], "edges": []}

    assert _circles(validate_workflow(one, registry)) == [("outer", ["outer/x", "outer/y"])]
    assert _circles(validate_workflow(two, registry)) == [("outer", ["outer/inner/x", "outer/inner/y"])]


@pytest.fixture()
def http(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    with TestClient(create_app()) as client:
        yield client


def test_the_validate_answer_carries_the_circle_and_only_then_the_key(http: TestClient) -> None:
    workflow = _workflow("abcd", "ab", "ba", _link("c", "d", "no_such_output"))

    report = http.post("/api/workflow/validate", json={"workflow": workflow}).json()

    assert [entry["node_ids"] for entry in report["graph_errors"]] == [["a", "b"]]
    assert [set(entry) for entry in report["node_errors"]["c"]] == [{"code", "message"}]


# --- A link that cannot be read --------------------------------------------------------------------

BROKEN = [
    ("junk", "Link 2 is not an object"),
    (None, "Link 2 is not an object"),
    ({"id": "e1", "source": "a"}, "Link 2 ('e1') from node 'a' does not say which node it goes to"),
    ({"id": "e1", "to": {"node": "b"}}, "Link 2 ('e1') into node 'b' does not say which node it comes from"),
    ({"id": "e1"}, "Link 2 ('e1') names neither of its nodes"),
    ({"id": 7, "from": {}}, "Link 2 names neither of its nodes"),
]


def _broken(entries: list[dict[str, Any]]) -> list[str]:
    return [entry["message"] for entry in entries if entry["code"] == "invalid_edge"]


@pytest.mark.parametrize(("edge", "text"), BROKEN)
def test_a_broken_link_is_an_error_that_says_which_and_what_is_missing(
    registry: NodeRegistry, edge: Any, text: str
) -> None:
    workflow = _workflow("ab", "ab", edge)

    result = validate_workflow(workflow, registry)
    refusal = validate_for_run(workflow, registry, check_semantics=None)

    assert broken_link_text(2, edge) == text
    assert result.valid is False
    assert result.graph_errors == [{"code": "invalid_edge", "message": text}]
    assert refusal is not None and refusal.reasons() == [text]


def test_the_end_a_broken_link_names_is_still_looked_up(registry: NodeRegistry) -> None:
    result = validate_workflow(_workflow("a", {"source": "gone"}), registry)

    assert [entry["code"] for entry in result.graph_errors] == ["invalid_edge", "unknown_node"]


def test_a_broken_link_inside_a_subgraph_is_reported_on_the_subgraph(registry: NodeRegistry) -> None:
    result = validate_workflow({"nodes": [_subgraph("sub", _workflow("xy", "xy", "junk"))], "edges": []}, registry)

    assert result.graph_errors == []
    assert _broken(result.node_errors["sub"]) == ["Subgraph 'sub': Link 2 is not an object"]


@pytest.mark.parametrize("edge", [
    {"from": {"node": "a", "output": "value"}, "to": {"node": "b", "input": "value"}},
    {"source": "a", "source_output": "value", "target": "b", "target_input": "value"},
    {"from_node": "a", "from_output": "value", "to_node": "b", "to_input": "value"},
    {"fromNode": "a", "fromOutput": "value", "toNode": "b", "toInput": "value"},
    {"from": "a", "to": "b"},
])
def test_every_form_of_link_the_engine_reads_stays_valid(registry: NodeRegistry, edge: dict[str, Any]) -> None:
    result = validate_workflow(_workflow("ab", edge), registry)

    assert result.valid, result.errors


@pytest.mark.parametrize(("edge", "refused"), [
    ("junk", True),
    ({"source": "a"}, True),
    ({"target": "b"}, True),
    ({"target": "a"}, True),
    ({"target": "c"}, False),
    ({"target": "gone"}, False),
])
def test_a_run_of_selected_nodes_is_refused_when_the_link_may_have_fed_one_of_them(
    registry: NodeRegistry, edge: Any, refused: bool
) -> None:
    """The run of ``b`` takes ``a`` along and leaves ``c`` out; the position is that in the whole workflow."""
    workflow = _workflow("abc", "bc", "ab", edge)
    expected = [broken_link_text(3, edge)] if refused else []

    result, _scope = validate_selection(workflow, registry, ["b"])
    refusal = validate_for_run(workflow, registry, check_semantics=None, options={"target_nodes": ["b"]})

    assert _broken(result.graph_errors) == expected
    assert result.valid is not refused
    assert (refusal.reasons() if refusal else []) == expected


@pytest.mark.parametrize("selected", [[], ["a"]], ids=["the whole workflow", "one step"])
@pytest.mark.parametrize("edges", [5, "ab", {"a": "b"}], ids=["a number", "a text", "an object"])
def test_links_that_are_no_list_are_refused_with_one_reason(
    registry: NodeRegistry, tmp_path: Path, edges: Any, selected: list[str]
) -> None:
    workflow = {**_workflow("ab"), "edges": edges}
    executor = WorkflowExecutor(workspace_dir=tmp_path, registry=registry)

    checked, _part = validate_selection(workflow, registry, selected)
    refusal = validate_for_run(
        workflow, registry, check_semantics=executor.check_semantics, options={"target_nodes": selected}
    )

    reason = "Invalid workflow: 'edges' must be a list"
    assert (checked.errors, checked.graph_errors) == ([reason], [{"code": "invalid_edges", "message": reason}])
    assert refusal is not None and refusal.reasons() == [reason]


@pytest.mark.asyncio
@pytest.mark.parametrize("selected", [[], ["a"]], ids=["the whole workflow", "one step"])
async def test_null_in_the_place_of_the_links_is_a_workflow_without_links(
    registry: NodeRegistry, tmp_path: Path, selected: list[str]
) -> None:
    workflow = {"nodes": [_step(node_id, params={"value": 1}) for node_id in "ab"], "edges": None}
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry)
    options = {"target_nodes": selected}

    checked, _part = validate_selection(workflow, registry, selected)
    assert checked.valid, checked.errors
    assert preflight_facts(workflow, registry, checked.sorted_node_order)["execution_node_ids"] == (selected or ["a", "b"])
    assert validate_for_run(workflow, registry, check_semantics=executor.check_semantics, options=options) is None

    planned = await executor.dry_run("plan", workflow, options=options)
    result = await executor.execute("run", workflow, options=options)
    assert (planned["status"], result["status"]) == ("dry_run", "completed"), result.get("error")
    assert sorted(result["node_results"]) == (selected or ["a", "b"])


def test_no_shipped_template_has_a_broken_link(registry: NodeRegistry) -> None:
    paths = [path for path in TEMPLATES.glob("*.json") if path.name != "index.json"]
    assert len(paths) > 20

    for path in paths:
        graph = WorkflowGraph.read(json.loads(path.read_text(encoding="utf-8")), registry)
        assert not [problem for problem in graph.problems if problem.code == "invalid_edge"], path.name


# --- Values under inputs in the data contracts -----------------------------------------------------


def _normalized_into_deseq2(**normalize: Any) -> dict[str, Any]:
    """DESeq2 takes raw counts and log2 values are refused by neither contract; cpm is a mismatch."""
    return {
        "nodes": [
            _step("table", "input_file", params={"file": "/data/counts.tsv"}),
            {"id": "norm", "type": "normalize_data", **normalize},
            _step("de", "deseq2"),
        ],
        "parameters": [{"name": "m", "type": "STRING", "default": "cpm"}],
        "edges": [
            _link("table", "norm", "file", "table"),
            _link("norm", "de", "normalized_table", "count_matrix"),
        ],
    }


def _semantic_errors(workflow: dict[str, Any], registry: NodeRegistry) -> int:
    found = validate_workflow(workflow, registry).node_errors.values()
    return sum(entry["code"] == "semantic_violation" for entries in found for entry in entries)


@pytest.mark.parametrize(("normalize", "observed"), [
    ({"params": {"method": "cpm"}}, ["cpm"]),
    ({"inputs": {"method": "cpm"}}, ["cpm"]),
    ({"inputs": {"method": {"value": "cpm"}}}, ["cpm"]),
    ({"params": {"method": "cpm"}, "inputs": {"method": "log2"}}, []),
    ({"params": {"method": "cpm"}, "inputs": {"method": {"value": "log2"}}}, []),
    # A bare type description and a null under ``inputs`` are what the RUN hands
    # the step, so the checks read them and judge nothing: the state the step
    # guarantees is unknown, which is a warning on the link, not a violation.
    ({"params": {"method": "cpm"}, "inputs": {"method": {"type": "STRING"}}}, []),
    ({"params": {"method": "cpm"}, "inputs": {"method": None}}, []),
])
def test_the_data_contracts_judge_the_value_under_inputs(
    registry: NodeRegistry, tmp_path: Path, normalize: dict[str, Any], observed: list[str]
) -> None:
    workflow = _normalized_into_deseq2(**normalize)
    executor = WorkflowExecutor(workspace_dir=tmp_path, registry=registry)

    assert _semantic_errors(workflow, registry) == len(observed)
    assert [violation.observed_value for violation in executor.check_semantics(workflow, {}).violations] == observed


@pytest.mark.parametrize("entry", [{"type": "STRING"}, None])
def test_a_step_handed_a_description_instead_of_a_value_is_said_so_and_refused_by_nothing(
    registry: NodeRegistry, entry: Any
) -> None:
    """What the run hands the step is no value of its field: the person is told, and nothing is refused for it."""
    result = validate_workflow(_normalized_into_deseq2(params={"method": "cpm"}, inputs={"method": entry}), registry)

    assert [warning for warning in result.warnings if "'method'" in warning and "holds" in warning] != []
    # The workflow has an unrelated error of its own (DESeq2 needs its sample sheet); none is about 'method'.
    assert [error for error in result.errors if "'method'" in error] == []


@pytest.mark.parametrize("entry", ["{{m}}", {"value": "{{ m }}"}])
def test_a_workflow_parameter_under_inputs_is_checked_with_its_value(
    registry: NodeRegistry, tmp_path: Path, entry: Any
) -> None:
    workflow = _normalized_into_deseq2(inputs={"method": entry})
    executor = WorkflowExecutor(workspace_dir=tmp_path, registry=registry)

    assert not executor.check_semantics(workflow, {}).ok
    assert executor.check_semantics(workflow, {"parameters": {"m": "log2"}}).ok


# --- What a step set to continue on failure hands on -----------------------------------------------


class Fails:
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        raise RuntimeError("no such sample")


class Reads(Fails):
    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        return {"outputs": {"out": f"read: {value}"}}


class Stubs:
    def get(self, node_type: str) -> type | None:
        return {"fails": Fails, "reads": Reads}.get(node_type)


def _reads_the_reason(port: str = "error_message", **failing: Any) -> dict[str, Any]:
    return {
        "nodes": [_step("risky", "fails", **failing), _step("report", "reads")],
        "edges": [_link("risky", "report", port)],
    }


@pytest.mark.parametrize(("workflow", "valid"), [
    (_reads_the_reason(continueOnFail=True), True),
    (_reads_the_reason("attempts", meta={"continue_on_fail": True}), True),
    (_reads_the_reason(continueOnFail=True, outputs={"out": {}, "error_message": {}}), True),
    (_reads_the_reason("out", continueOnFail=True), True),
    (_reads_the_reason(), False),
    (_reads_the_reason(continueOnFail=False), False),
    (_reads_the_reason(outputs={"error_message": {}}), False),
    (_reads_the_reason("reason", continueOnFail=True), False),
    (_reads_the_reason("traceback", continueOnFail=True, outputs={"out": {}, "error_message": {}}), False),
])
def test_an_error_output_can_be_linked_where_the_run_hands_it_on(workflow: dict[str, Any], valid: bool) -> None:
    result = validate_workflow(workflow, Stubs())

    assert result.valid is valid, result.errors
    assert [entry["code"] for entry in result.node_errors.get("risky", [])] == ([] if valid else ["unknown_port"])


@pytest.mark.parametrize("goes_on", [True, False])
def test_a_subgraph_that_continues_on_failure_hands_on_the_reason_too(goes_on: bool) -> None:
    risky = {**_subgraph("risky", {"nodes": [_step("inner", "fails")], "edges": []}), "continueOnFail": goes_on}
    workflow = {"nodes": [risky, _step("report", "reads")], "edges": [_link("risky", "report", "error_message")]}

    assert validate_workflow(workflow, Stubs()).valid is goes_on


@pytest.mark.asyncio
async def test_a_step_behind_a_failed_one_reads_the_reason(tmp_path: Path) -> None:
    executor = WorkflowExecutor(workspace_dir=tmp_path, registry=Stubs())

    result = await executor.execute("run", _reads_the_reason(continueOnFail=True))

    assert result["node_results"]["report"]["outputs"]["out"] == "read: no such sample"


# --- A step of a node map --------------------------------------------------------------------------


def test_a_linked_device_counts_for_a_basecaller_of_a_node_map(registry: NodeRegistry) -> None:
    basecaller = {"type": "dorado_basecaller", "params": {"device": "cpu"}}
    workflow = {"nodes": {"call": basecaller, "pick": {"type": "string_primitive"}}, "edges": []}

    assert preflight_facts(workflow, registry, [])["gpu_nodes"] == []

    workflow["edges"] = [{"source": "pick", "target": "call", "target_input": "device"}]
    facts = preflight_facts(workflow, registry, [])

    assert facts["gpu_nodes"] == [{"id": "call", "type": "dorado_basecaller"}]
    assert facts["requires_gpu"] is True
