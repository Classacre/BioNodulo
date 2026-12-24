"""A step inside a loop that reads the results of that same loop is refused before the run.

The outputs of a loop other than ``iteration`` exist only after its last
pass. A step of its body that reads one would run in every pass on the value
it holds itself, and the run would end "completed". Validate, the plan, the
run and the dry run refuse such a link with one sentence; everything that
only looks like it still runs, on the same values as before.
"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.plan import PlanError, build_execution_plan
from bionodulo.workflow.graph import WorkflowGraph
from bionodulo.workflow.validation import validate_workflow
from tests.execution.test_loop_values import (
    CALLS,
    FLAKY_CALLS,
    Registry,
    _calls,
    _dry,
    _edge,
    _listed,
    _node,
    _outputs,
    _run,
)

LOOPS: dict[str, tuple[dict[str, Any], str]] = {
    "foreach": ({"items": ["a", "b"]}, "body_result"),
    "while_loop": ({"value": 1, "max_iterations": 2}, "body_result"),
    "parallel_for": ({"items": ["a", "b"]}, "_parallel_results"),
}


@pytest.fixture(autouse=True)
def _fresh_records() -> None:
    CALLS.clear()
    FLAKY_CALLS["count"] = 0


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry()


def _sentence(reader: str, loop: str, output: str) -> str:
    return (
        f"Node '{reader}' is inside the loop '{loop}' and reads its output '{output}', which exists only after the "
        f"last pass: use output 'iteration' of '{loop}', the item or value of the current pass, or move '{reader}' "
        "behind the loop"
    )


def _workflow(nodes: list[dict[str, Any]], *edges: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": nodes, "edges": list(edges)}


def own_results(loop_type: str = "foreach", output: str = "results") -> dict[str, Any]:
    """``x`` is the step of the loop ``O`` and reads *output* of ``O`` on its second input."""
    params, result_input = LOOPS[loop_type]
    return _workflow(
        [_node("O", loop_type, **params), _node("x", "step")],
        _edge("O", "iteration", "x"),
        _edge("O", output, "x", "ref"),
        _edge("x", "out", "O", result_input),
    )


def nested(*edges: dict[str, Any], inner: str = "foreach", nodes: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    """The loop ``L`` with its step ``w`` inside the loop ``O``, and *edges* on top."""
    params = {"items": ["c"]} if inner == "foreach" else {"max_iterations": 2}
    return _workflow(
        [_node("O", "foreach", items=["a", "b"]), _node("L", inner, **params), _node("w", "step"), *nodes],
        _edge("O", "iteration", "L", "collect_mode" if inner == "foreach" else "condition"),
        _edge("L", "iteration", "w"),
        _edge("w", "out", "L", "body_result"),
        _edge("L", "results", "O", "body_result"),
        *edges,
    )


def inner_step_reads_the_outer_results() -> dict[str, Any]:
    return nested(_edge("O", "results", "w", "ref"))


def inner_loop_takes_the_outer_results_as_items() -> dict[str, Any]:
    workflow = nested(_edge("O", "results", "L", "items"))
    del workflow["nodes"][1]["params"]["items"]
    return workflow


def step_reads_the_inner_and_the_outer_results() -> dict[str, Any]:
    return nested(_edge("L", "results", "x", "ref"), _edge("O", "results", "x"), nodes=(_node("x", "step"),))


def pulled_in_reader_reads_the_outer_results() -> dict[str, Any]:
    return nested(
        _edge("O", "results", "pick", "data"), _edge("pick", "value", "w", "ref"), nodes=(_node("pick", "reader"),)
    )


def try_step_reads_the_results_of_the_loop_around() -> dict[str, Any]:
    return _workflow(
        [
            _node("O", "foreach", items=["a", "b"]),
            _node("guard", "try_catch", retry_delay=0, max_retries=0),
            _node("t", "step"),
        ],
        _edge("O", "iteration", "guard", "try_input"),
        _edge("guard", "try", "t"),
        _edge("O", "results", "t", "ref"),
        _edge("t", "out", "guard", "_try_result"),
        _edge("guard", "output", "O", "body_result"),
    )


def inner_loop_starts_on_the_outer_results(inner: str, port: str) -> dict[str, Any]:
    """The step ``w`` hands its value back into the very input ``L`` starts from."""
    workflow = nested(_edge("O", "results", "L", port), _edge("w", "out", "L", port), inner=inner)
    workflow["nodes"][1]["params"].pop("items", None)
    return workflow


REFUSED: dict[str, tuple[dict[str, Any], tuple[str, str, str]]] = {
    **{f"{loop_type}": (own_results(loop_type), ("x", "O", "results")) for loop_type in LOOPS},
    "count": (own_results(output="count"), ("x", "O", "count")),
    "inner step": (inner_step_reads_the_outer_results(), ("w", "O", "results")),
    "inner loop's items": (inner_loop_takes_the_outer_results_as_items(), ("L", "O", "results")),
    "inner and outer results": (step_reads_the_inner_and_the_outer_results(), ("x", "O", "results")),
    "pulled-in reader": (pulled_in_reader_reads_the_outer_results(), ("pick", "O", "results")),
    "try step": (try_step_reads_the_results_of_the_loop_around(), ("t", "O", "results")),
    "inner while, handed back": (inner_loop_starts_on_the_outer_results("while_loop", "value"), ("L", "O", "results")),
    "inner foreach, handed back": (inner_loop_starts_on_the_outer_results("foreach", "items"), ("L", "O", "results")),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", REFUSED)
async def test_validate_the_plan_the_run_and_the_dry_run_refuse_it_with_one_sentence(
    tmp_path: Path, registry: Registry, shape: str
) -> None:
    workflow, read = REFUSED[shape]
    sentence = _sentence(*read)

    checked = validate_workflow(workflow, registry)
    assert not checked.valid
    assert checked.node_errors == {read[0]: [{"code": "cycle", "message": sentence}]}
    assert checked.graph_errors == []

    with pytest.raises(PlanError) as refusal:
        build_execution_plan(workflow, {}, registry)
    assert str(refusal.value) == refusal.value.announce == sentence

    result, _events = await _run(tmp_path / "run", workflow)
    plan = await _dry(tmp_path / "plan", workflow)
    assert (result["status"], result["error"]) == ("failed", sentence)
    assert (plan["status"], plan["error"]) == ("failed", sentence)
    assert CALLS == []


@pytest.mark.asyncio
async def test_inside_a_subgraph_it_is_reported_on_the_subgraph_and_fails_there(
    tmp_path: Path, registry: Registry
) -> None:
    """The plan of the outer level and the dry run do not look into a subgraph, for this error as for any other."""
    workflow = _inside_a_subgraph(own_results())
    sentence = _sentence("x", "O", "results")

    checked = validate_workflow(workflow, registry)
    assert checked.node_errors == {"sub": [{"code": "cycle", "message": f"Subgraph 'sub': {sentence}"}]}

    build_execution_plan(workflow, {}, registry)
    result, _events = await _run(tmp_path / "run", workflow)
    plan = await _dry(tmp_path / "plan", workflow)
    assert result["status"] == "failed"
    assert sentence in str(result["node_results"]["sub"]["error"])
    assert plan["status"] == "dry_run"
    assert CALLS == []


def _inside_a_subgraph(inner: dict[str, Any]) -> dict[str, Any]:
    return _workflow([_node("sub", "subgraph", workflow=inner, input_ports=[], output_ports=[])])


def test_every_link_is_named_once_whatever_the_order_of_the_lists(registry: Registry) -> None:
    workflow = inner_step_reads_the_outer_results()
    workflow["edges"] += [
        _edge("O", "count", "w", "extra"),
        _edge("O", "count", "w", "ref"),
        {"id": "no port", "from": {"node": "O"}, "to": {"node": "w", "input": "extra"}},
    ]
    expected = [("w", "O", "count"), ("w", "O", "default"), ("w", "O", "results")]
    message = "; ".join(_sentence(*read) for read in expected)

    for order in itertools.permutations(("O", "L", "w")):
        for step in (1, -1):
            listed = {**_listed(workflow, *order), "edges": workflow["edges"][::step]}
            assert WorkflowGraph.read(listed, registry).control.own_results == expected
            with pytest.raises(PlanError) as refusal:
                build_execution_plan(listed, {}, registry)
            assert str(refusal.value) == message


def test_a_run_of_selected_nodes_is_refused_only_for_the_part_it_runs(registry: Registry) -> None:
    workflow = own_results()
    workflow["nodes"].append(_node("beside", "step", value="v"))

    build_execution_plan(workflow, {"target_nodes": ["beside"]}, registry)
    with pytest.raises(PlanError, match="reads its output 'results'"):
        build_execution_plan(workflow, {"target_nodes": ["O"]}, registry)


def test_loops_in_each_other_s_body_are_refused_for_that_first(registry: Registry) -> None:
    workflow = _workflow(
        [_node("A", "foreach"), _node("B", "foreach"), _node("x", "step")],
        _edge("A", "iteration", "B", "items"),
        _edge("B", "iteration", "A", "items"),
        _edge("A", "iteration", "x"),
        _edge("A", "results", "x", "ref"),
    )

    control = WorkflowGraph.read(workflow, registry).control

    assert control.circled == {"A", "B"}
    assert control.own_results == []


# ---------------------------------------------------------------------------
# What only looks like it
# ---------------------------------------------------------------------------


async def _runs(tmp_path: Path, registry: Registry, workflow: dict[str, Any]) -> dict[str, Any]:
    """Validate accepts *workflow* and it runs to its end."""
    checked = validate_workflow(workflow, registry)
    assert checked.valid, checked.errors
    result, _events = await _run(tmp_path, workflow)
    assert result["status"] == "completed", result.get("error")
    return result


@pytest.mark.asyncio
async def test_a_step_may_read_the_results_of_the_loop_nested_in_its_own_body(
    tmp_path: Path, registry: Registry
) -> None:
    workflow = nested(_edge("L", "results", "x", "ref"), _edge("O", "iteration", "x"), nodes=(_node("x", "step"),))

    await _runs(tmp_path, registry, workflow)

    assert _calls("x") == [("x", "a", ["w<c|->"]), ("x", "b", ["w<c|->"])]


@pytest.mark.asyncio
async def test_a_step_behind_the_loop_reads_its_results(tmp_path: Path, registry: Registry) -> None:
    workflow = own_results()
    workflow["nodes"].append(_node("after", "step"))
    workflow["edges"][1] = _edge("O", "results", "after")

    await _runs(tmp_path, registry, workflow)

    assert _calls("after") == [("after", ["x<a|->", "x<b|->"], "-")]


@pytest.mark.asyncio
@pytest.mark.parametrize("section", ["ui", "meta"])
@pytest.mark.parametrize("flag", ["muted", "bypassed"])
async def test_a_step_that_does_not_run_reads_nothing_on_an_empty_input(
    tmp_path: Path, registry: Registry, flag: str, section: str
) -> None:
    workflow = own_results()
    workflow["nodes"][1][section] = {flag: True}

    await _runs(tmp_path, registry, workflow)

    assert CALLS == []


@pytest.mark.asyncio
@pytest.mark.parametrize("flagged", ["L", "O"])
async def test_a_step_of_a_loop_that_does_not_run_reads_nothing_either(
    tmp_path: Path, registry: Registry, flagged: str
) -> None:
    """Also where the mark is on the loop around the loop around the step."""
    workflow = inner_step_reads_the_outer_results()
    next(node for node in workflow["nodes"] if node["id"] == flagged)["ui"] = {"muted": True}

    await _runs(tmp_path, registry, workflow)

    assert CALLS == []


def test_a_mark_the_engine_does_not_read_lets_nothing_through(registry: Registry) -> None:
    """The engine reads the marks under ``ui`` and ``meta``: with one on the node itself the step runs."""
    workflow = own_results()
    workflow["nodes"][1]["muted"] = True

    assert not validate_workflow(workflow, registry).valid
    with pytest.raises(PlanError):
        build_execution_plan(workflow, {}, registry)


@pytest.mark.asyncio
@pytest.mark.parametrize("results_first", [True, False])
async def test_an_input_the_pass_fills_as_well_gets_the_value_of_the_pass(
    tmp_path: Path, registry: Registry, results_first: bool
) -> None:
    workflow = own_results()
    workflow["edges"][1] = _edge("O", "results", "x")
    if results_first:
        workflow["edges"][:2] = workflow["edges"][1::-1]

    result = await _runs(tmp_path, registry, workflow)

    assert CALLS == [("x", "a", "-"), ("x", "b", "-")]
    assert _outputs(result, "O")["results"] == ["x<a|->", "x<b|->"]


def test_a_link_from_a_node_that_is_not_there_fills_nothing(registry: Registry) -> None:
    workflow = own_results()
    workflow["edges"].append(_edge("gone", "out", "x", "ref"))

    with pytest.raises(PlanError, match="reads its output 'results'"):
        build_execution_plan(workflow, {}, registry)


@pytest.mark.asyncio
async def test_a_step_of_one_loop_reads_the_results_of_the_loop_beside_it(tmp_path: Path, registry: Registry) -> None:
    workflow = _workflow(
        [
            _node("A", "foreach", items=["a", "b"]),
            _node("B", "foreach", items=["c", "d"]),
            _node("x", "step"),
            _node("y", "step"),
        ],
        _edge("B", "iteration", "y"),
        _edge("y", "out", "B", "body_result"),
        _edge("A", "iteration", "x"),
        _edge("B", "results", "x", "ref"),
        _edge("x", "out", "A", "body_result"),
    )

    await _runs(tmp_path, registry, workflow)

    assert _calls("x") == [("x", "a", ["y<c|->", "y<d|->"]), ("x", "b", ["y<c|->", "y<d|->"])]


@pytest.mark.asyncio
async def test_inside_a_muted_subgraph_nothing_is_refused(tmp_path: Path, registry: Registry) -> None:
    workflow = _inside_a_subgraph(own_results())
    workflow["nodes"][0]["ui"] = {"muted": True}

    await _runs(tmp_path, registry, workflow)

    assert CALLS == []


@pytest.mark.asyncio
@pytest.mark.parametrize("handed_back", [True, False])
async def test_the_outer_results_on_the_result_input_of_an_inner_loop_change_nothing(
    tmp_path: Path, registry: Registry, handed_back: bool
) -> None:
    """The engine takes a body's result from the body only, so the inner loop starts and collects without them."""
    workflow = nested(_edge("O", "results", "L", "body_result"))
    if not handed_back:
        workflow["edges"].remove(_edge("w", "out", "L", "body_result"))
    without = {**workflow, "edges": workflow["edges"][:-1]}

    result = await _runs(tmp_path / "with", registry, workflow)
    calls = list(CALLS)
    CALLS.clear()
    expected = await _runs(tmp_path / "without", registry, without)

    assert calls == CALLS == [("w", "c", "-"), ("w", "c", "-")]
    assert _outputs(result, "O")["results"] == _outputs(expected, "O")["results"]


@pytest.mark.asyncio
async def test_a_catch_step_may_still_read_the_error_info_of_its_own_try_catch_node(
    tmp_path: Path, registry: Registry
) -> None:
    """The rule is about loops; the handler gets nothing on that input and does its work."""
    workflow = _workflow(
        [
            _node("guard", "try_catch", try_input="t", retry_delay=0, max_retries=0),
            _node("bad", "flaky"),
            _node("c", "step"),
        ],
        _edge("guard", "try", "bad"),
        _edge("bad", "out", "guard", "_try_result"),
        _edge("guard", "catch", "c"),
        _edge("guard", "error_info", "c", "ref"),
        _edge("c", "out", "guard", "_catch_result"),
    )

    await _runs(tmp_path, registry, workflow)

    ((_name, value, ref),) = _calls("c")
    assert "temporary failure" in str(value)
    assert ref == "-"
