"""A step that the passes of two separate loops feed is refused before the run.

Only one of two loops side by side can run such a step, so it would run without
the value of the other, and the run would end "completed". Validate, the plan,
the run and the dry run refuse the workflow with one sentence, whatever the
order of the node list and of the edge list. Loops inside each other, a step
that reads the results of a loop beside its own, and a step that does not run
are as before.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.plan import PlanError, build_execution_plan
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.graph import WorkflowGraph
from bionodulo.workflow.validation import validate_workflow
from tests.execution import test_loop_values as values
from tests.execution.test_loop_ownership import (
    corner_orders,
    orders,
    plan_signature,
    random_nested_workflow,
    two_loops_and_two_readers,
)
from tests.execution.test_loop_values import CALLS, Registry, _calls, _dry, _edge, _node, _run

TEMPLATES = Path(__file__).resolve().parents[2] / "templates"

LOOP_PARAMS: dict[str, dict[str, Any]] = {
    "foreach": {"items": ["s1", "s2"]},
    "parallel_for": {"items": ["s1", "s2"]},
    "while_loop": {"value": 1, "max_iterations": 2},
}


@pytest.fixture(autouse=True)
def _fresh_records() -> None:
    CALLS.clear()


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry()


def _workflow(nodes: list[dict[str, Any]], *edges: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": nodes, "edges": list(edges)}


def _sentence(step: str, loops: str) -> str:
    return (
        f"Node '{step}' gets values from the passes of the loops {loops}, which are not inside each other, so no pass "
        "has all of them: put one loop inside the other by connecting a value of the outer loop's pass to the inner "
        f"loop, or let '{step}' read output 'results' of one of the loops instead"
    )


def fed_by_two_loops(first: str = "foreach", second: str = "foreach", *more: dict[str, Any]) -> dict[str, Any]:
    """Each sample is prepared in one loop, and ``call`` runs over fixed regions in another; nothing joins the loops."""
    return _workflow(
        [
            _node("samples", first, **LOOP_PARAMS[first]),
            _node("prep", "step"),
            _node("regions", second, **LOOP_PARAMS[second]),
            _node("call", "step"),
        ],
        _edge("samples", "iteration", "prep"),
        _edge("prep", "out", "call", "ref"),
        _edge("regions", "iteration", "call"),
        *more,
    )


def _mark(workflow: dict[str, Any], node_id: str, flag: str, section: str = "ui") -> dict[str, Any]:
    next(node for node in workflow["nodes"] if node["id"] == node_id)[section] = {flag: True}
    return workflow


def _inside_a_subgraph(inner: dict[str, Any]) -> dict[str, Any]:
    return _workflow([_node("sub", "subgraph", workflow=inner, input_ports=[], output_ports=[])])


def with_steps_behind() -> dict[str, Any]:
    workflow = fed_by_two_loops("foreach", "foreach", _edge("call", "out", "sort"), _edge("sort", "out", "stats"))
    workflow["nodes"] += [_node("sort", "step"), _node("stats", "step")]
    return workflow


def fed_directly_by_both() -> dict[str, Any]:
    return _workflow(
        [_node("samples", "foreach", items=["a"]), _node("regions", "foreach", items=["b"]), _node("call", "step")],
        _edge("samples", "iteration", "call", "ref"),
        _edge("regions", "iteration", "call"),
    )


def in_the_loop_inside_another() -> dict[str, Any]:
    """``regions`` is inside ``samples``, and ``lanes`` beside both feeds the step of ``regions``."""
    return _workflow(
        [
            _node("samples", "foreach", items=["a"]),
            _node("regions", "foreach", items=["r"]),
            _node("lanes", "foreach", items=["l"]),
            _node("call", "step"),
        ],
        _edge("samples", "iteration", "regions", "collect_mode"),
        _edge("regions", "iteration", "call"),
        _edge("lanes", "iteration", "call", "ref"),
    )


def through_a_branch() -> dict[str, Any]:
    """The step is in the try branch of a node inside ``samples``."""
    return _workflow(
        [
            _node("samples", "foreach", items=["a"]),
            _node("regions", "foreach", items=["r"]),
            _node("guard", "try_catch", retry_delay=0, max_retries=0),
            _node("call", "step"),
        ],
        _edge("samples", "iteration", "guard", "try_input"),
        _edge("guard", "try", "call"),
        _edge("regions", "iteration", "call", "ref"),
    )


def behind_a_bypassed_step() -> dict[str, Any]:
    """The two values meet on a bypassed step, which hands one of them on to ``stats``."""
    workflow = fed_by_two_loops("foreach", "foreach", _edge("call", "out", "stats"))
    workflow["nodes"].append(_node("stats", "step"))
    return _mark(workflow, "call", "bypassed")


def the_shared_step_is_a_loop() -> dict[str, Any]:
    workflow = fed_directly_by_both()
    workflow["nodes"][2] = _node("call", "foreach")
    workflow["nodes"].append(_node("w", "step"))
    workflow["edges"][0] = _edge("samples", "iteration", "call", "items")
    workflow["edges"][1] = _edge("regions", "iteration", "call", "collect_mode")
    workflow["edges"].append(_edge("call", "iteration", "w"))
    return workflow


REFUSED: dict[str, tuple[dict[str, Any], str, str]] = {
    **{
        f"{first} and {second}": (fed_by_two_loops(first, second), "call", "'regions' and 'samples'")
        for first in LOOP_PARAMS
        for second in LOOP_PARAMS
    },
    "steps behind it are not named": (with_steps_behind(), "call", "'regions' and 'samples'"),
    "fed directly": (fed_directly_by_both(), "call", "'regions' and 'samples'"),
    "one loop is inside a third": (in_the_loop_inside_another(), "call", "'lanes' and 'regions'"),
    "through a try branch": (through_a_branch(), "call", "'regions' and 'samples'"),
    "behind a bypassed step": (behind_a_bypassed_step(), "stats", "'regions' and 'samples'"),
    "the shared step is a loop": (the_shared_step_is_a_loop(), "call", "'regions' and 'samples'"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", REFUSED)
async def test_the_check_the_plan_the_run_and_the_dry_run_refuse_it_with_one_sentence(
    tmp_path: Path, registry: Registry, shape: str
) -> None:
    workflow, step, loops = REFUSED[shape]
    sentence = _sentence(step, loops)

    for number, listed in enumerate(corner_orders(workflow)):
        checked = validate_workflow(listed, registry)
        assert not checked.valid
        assert checked.node_errors == {step: [{"code": "cycle", "message": sentence}]}
        assert checked.graph_errors == []

        result, _events = await _run(tmp_path / f"run{number}", listed)
        plan = await _dry(tmp_path / f"plan{number}", listed)
        assert (result["status"], result["error"]) == ("failed", sentence)
        assert (plan["status"], plan["error"]) == ("failed", sentence)
    assert CALLS == []


def test_the_refusal_is_the_same_in_every_order_of_the_lists(registry: Registry) -> None:
    for listed in orders(fed_by_two_loops()):
        with pytest.raises(PlanError) as refusal:
            build_execution_plan(listed, {}, registry)
        assert str(refusal.value) == refusal.value.announce == _sentence("call", "'regions' and 'samples'")


def test_three_loops_are_all_named(registry: Registry) -> None:
    workflow = fed_by_two_loops("foreach", "foreach", _edge("lanes", "iteration", "call", "extra"))
    workflow["nodes"].append(_node("lanes", "foreach", items=["l"]))

    with pytest.raises(PlanError) as refusal:
        build_execution_plan(workflow, {}, registry)

    assert str(refusal.value) == _sentence("call", "'lanes', 'regions' and 'samples'")


@pytest.mark.asyncio
async def test_inside_a_subgraph_it_is_refused_as_well(tmp_path: Path, registry: Registry) -> None:
    workflow = _inside_a_subgraph(fed_by_two_loops())
    sentence = _sentence("call", "'regions' and 'samples'")

    checked = validate_workflow(workflow, registry)
    assert checked.node_errors == {"sub": [{"code": "cycle", "message": f"Subgraph 'sub': {sentence}"}]}

    result, _events = await _run(tmp_path / "run", workflow)
    plan = await _dry(tmp_path / "plan", workflow)
    assert result["status"] == "failed"
    assert sentence in str(result["node_results"]["sub"]["error"])
    assert plan["nodes"][0]["inner_error"] == sentence
    assert CALLS == []


def test_a_run_of_selected_steps_is_refused_only_for_the_part_it_runs(registry: Registry) -> None:
    build_execution_plan(fed_by_two_loops(), {"target_nodes": ["prep"]}, registry)
    with pytest.raises(PlanError, match="gets values from the passes of the loops"):
        build_execution_plan(fed_by_two_loops(), {"target_nodes": ["call"]}, registry)


# ---------------------------------------------------------------------------
# What only looks like it
# ---------------------------------------------------------------------------


NESTED: dict[str, dict[str, Any]] = {
    "hand-backs": values.nested_loop_with_hand_backs(),
    "as drawn": values.nested_loop_as_drawn(),
    "three with hand-backs": values.three_loops_with_hand_backs(),
    "three as drawn": values.three_loops_as_drawn(),
    "foreach in a parallel for": values.foreach_in_a_parallel_for(),
    "try/catch in a loop": values.try_catch_in_a_loop_reading_the_body(),
    "loop in a try branch": values.loop_in_a_try_branch_reading_the_branch(),
    "outer step into the inner body": values.outer_step_feeding_only_an_inner_body(),
    "a result link joins the loops": two_loops_and_two_readers(),
    "a list both loops pull in": values.list_into_a_reader_and_into_a_step_of_the_middle_loop(),
    "a reader one loop deeper": values.state_reader_into_a_loop_and_a_step_one_loop_deeper(),
}


@pytest.mark.parametrize("shape", NESTED)
def test_loops_inside_each_other_are_not_refused(registry: Registry, shape: str) -> None:
    for listed in corner_orders(NESTED[shape]):
        assert WorkflowGraph.read(listed, registry).control.meeting_steps == []
        build_execution_plan(listed, {}, registry)


def test_no_nested_workflow_of_the_random_ones_has_such_a_step(registry: Registry) -> None:
    for seed in range(150):
        workflow = random_nested_workflow(seed)
        assert WorkflowGraph.read(workflow, registry).control.meeting_steps == [], seed


@pytest.mark.asyncio
async def test_a_value_of_the_outer_pass_wired_into_the_inner_loop_repairs_it(
    tmp_path: Path, registry: Registry
) -> None:
    """The first way out that the message names."""
    workflow = fed_by_two_loops("foreach", "foreach", _edge("prep", "out", "regions", "collect_mode"))
    for number, listed in enumerate(corner_orders(workflow)):
        CALLS.clear()
        assert validate_workflow(listed, registry).valid
        result, _events = await _run(tmp_path / str(number), listed)
        assert result["status"] == "completed"
        assert _calls("call") == [
            ("call", region, f"prep<{sample}|->") for sample in ("s1", "s2") for region in ("s1", "s2")
        ]


@pytest.mark.asyncio
async def test_the_results_of_the_other_loop_repair_it_too(tmp_path: Path, registry: Registry) -> None:
    """The second one."""
    workflow = fed_by_two_loops()
    workflow["edges"][1] = _edge("samples", "results", "call", "ref")
    for number, listed in enumerate(corner_orders(workflow)):
        CALLS.clear()
        assert validate_workflow(listed, registry).valid
        result, _events = await _run(tmp_path / str(number), listed)
        assert result["status"] == "completed"
        prepared = ["prep<s1|->", "prep<s2|->"]
        assert _calls("call") == [("call", "s1", prepared), ("call", "s2", prepared)]


def test_a_source_both_loops_pull_in_is_shared_by_nobody_s_pass(registry: Registry) -> None:
    workflow = _workflow(
        [
            _node("samples", "foreach", items=["a"]),
            _node("regions", "foreach", items=["r"]),
            _node("genome", "source", text="hg38"),
            _node("x", "step"),
            _node("y", "step"),
        ],
        _edge("samples", "iteration", "x"),
        _edge("regions", "iteration", "y"),
        _edge("genome", "value", "x", "ref"),
        _edge("genome", "value", "y", "ref"),
    )
    for listed in orders(workflow):
        build_execution_plan(listed, {}, registry)


@pytest.mark.asyncio
@pytest.mark.parametrize("section", ["ui", "meta"])
@pytest.mark.parametrize(
    ("node_id", "flag"),
    [("call", "muted"), ("call", "bypassed"), ("samples", "muted"), ("regions", "muted"), ("regions", "bypassed")],
)
async def test_a_step_that_does_not_run_is_not_refused(
    tmp_path: Path, registry: Registry, node_id: str, flag: str, section: str
) -> None:
    workflow = _mark(with_steps_behind() if flag == "muted" else fed_by_two_loops(), node_id, flag, section)
    for number, listed in enumerate(corner_orders(workflow)):
        assert validate_workflow(listed, registry).valid
        result, _events = await _run(tmp_path / str(number), listed)
        assert result["status"] == "completed"
        assert _calls("call") == []


@pytest.mark.parametrize("marks", [{"call": "muted"}, {"call": "bypassed"}, {"samples": "muted"}, {"samples": "muted", "regions": "muted"}])
def test_what_does_not_run_is_planned_the_same_in_every_order(registry: Registry, marks: dict[str, str]) -> None:
    workflow = with_steps_behind()
    # The results of one loop into the other: which of them owns the step decided whether that was a circle.
    workflow["edges"].append(_edge("regions", "results", "samples", "collect_mode"))
    for node_id, flag in marks.items():
        _mark(workflow, node_id, flag)
    if marks == {"call": "bypassed"}:
        workflow["edges"] = [edge for edge in workflow["edges"] if edge["from"]["node"] != "call"]

    assert len({plan_signature(listed, registry) for listed in itertools.islice(orders(workflow), 0, None, 23)}) == 1


def test_a_loop_beside_a_try_catch_stays_as_it_was(registry: Registry) -> None:
    workflow = through_a_branch()
    workflow["nodes"] = [node for node in workflow["nodes"] if node["id"] != "samples"]
    workflow["edges"] = workflow["edges"][1:]

    build_execution_plan(workflow, {}, registry)


def test_the_shipped_templates_hold_no_such_step() -> None:
    registry = NodeRegistry.create_isolated()
    levels = 0
    for path in sorted(TEMPLATES.rglob("*.json")):
        workflow = json.loads(path.read_text(encoding="utf-8"))
        pending = [workflow] if isinstance(workflow, dict) and isinstance(workflow.get("nodes"), list) else []
        while pending:
            level = pending.pop()
            levels += 1
            assert WorkflowGraph.read(level, registry).control.meeting_steps == [], path.name
            pending += [
                inner
                for node in level["nodes"]
                if isinstance(inner := (node.get("params") or {}).get("workflow"), dict) and inner.get("nodes")
            ]
    assert levels >= 20


def test_the_editor_reads_this_very_sentence() -> None:
    """``web/src/test/separateLoops.test.ts`` turns the errors of the fixture into rows of Issues."""
    fixture = json.loads((TEMPLATES.parent / "tests" / "fixtures" / "separate_loops.json").read_text(encoding="utf-8"))
    registry = NodeRegistry.create_isolated()

    assert validate_workflow(fixture["workflow"], registry).node_errors == fixture["node_errors"]
    around = validate_workflow(_inside_a_subgraph(fixture["workflow"]), registry)
    assert around.node_errors == fixture["inside_a_subgraph"]
