"""Which control node runs a step when loops and try/catch nodes are nested, for validation and the engine.

A step that two nested control nodes reach belongs to the innermost one, and
a control node waits for what the steps of the bodies nested in it read.
Validation and the engine take both rules from
:mod:`bionodulo.workflow.control_flow`, so a nested workflow one of them
accepts the other runs. The values such workflows compute are tested in
``tests/execution/test_loop_values.py``, which also defines them.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from bionodulo.execution.engine.plan import PlanError, build_execution_plan
from bionodulo.workflow.control_flow import innermost_bodies, nested_in_themselves, runner_in
from bionodulo.workflow.graph import WorkflowGraph
from bionodulo.workflow.validation import validate_for_run, validate_workflow
from tests.execution.test_loop_values import (
    Registry,
    _edge,
    _node,
    cycle_through_a_nested_body,
    foreach_in_a_parallel_for,
    loop_in_a_try_branch_reading_the_branch,
    nested_loop_as_drawn,
    nested_loop_with_hand_backs,
    outer_step_feeding_only_an_inner_body,
    three_loops_as_drawn,
    three_loops_with_hand_backs,
    try_catch_in_a_loop_reading_the_body,
    two_loops_claiming_each_other,
)


def _engine_bodies(workflow: dict[str, Any], registry: Registry) -> dict[str, set[str]]:
    """What each control node runs itself according to the engine (both branches of a try/catch node together)."""
    plan = build_execution_plan(workflow, {}, registry)
    bodies = {control_id: set(body) for control_id, body in plan.loop_bodies.items()}
    for control_id, branches in plan.try_catch_regions.items():
        bodies[control_id] = branches["try"] | branches["catch"]
    return bodies


def _validation_bodies(workflow: dict[str, Any], registry: Registry) -> dict[str, set[str]]:
    return WorkflowGraph.read(workflow, registry).control.bodies


def test_a_nested_loop_whose_inner_step_reads_the_outer_body_is_valid_and_planned_alike() -> None:
    registry = Registry()
    workflow = nested_loop_with_hand_backs()

    result = validate_workflow(workflow, registry)

    assert result.valid is True
    assert result.errors == []
    assert validate_for_run(workflow, registry, check_semantics=None) is None
    bodies = {"samples": {"prep", "regions"}, "regions": {"call"}}
    graph = WorkflowGraph.read(workflow, registry)
    assert graph.control.bodies == bodies
    assert build_execution_plan(workflow, {}, registry).loop_bodies == bodies
    assert sorted(link.ref.source for link in graph.feedback_links) == ["call", "regions"]


@pytest.mark.parametrize(
    "build",
    [
        nested_loop_as_drawn,
        foreach_in_a_parallel_for,
        try_catch_in_a_loop_reading_the_body,
        loop_in_a_try_branch_reading_the_branch,
        outer_step_feeding_only_an_inner_body,
        three_loops_as_drawn,
    ],
)
def test_validation_and_the_engine_give_a_nested_step_to_the_same_control_node(
    build: Callable[[], dict[str, Any]]
) -> None:
    registry = Registry()
    workflow = build()

    result = validate_workflow(workflow, registry)

    assert result.valid is True, result.errors
    assert _validation_bodies(workflow, registry) == _engine_bodies(workflow, registry)


def test_a_loop_reached_only_through_the_results_of_a_loop_nested_in_it_is_valid() -> None:
    """Three loops that hand their results up are valid; validation and the engine still place the middle one apart.

    ``l2`` is reached from the body of ``l1`` only through the results of
    ``l3``. The engine's walk follows the ordinary outputs of a nested
    control node and so finds ``l2`` in the body of ``l1``; validation's walk
    stops at ``l3``. That difference between the two walks is older than the
    innermost rule and not removed by it.
    """
    registry = Registry()
    workflow = three_loops_with_hand_backs()

    result = validate_workflow(workflow, registry)

    assert result.valid is True, result.errors
    assert _engine_bodies(workflow, registry) == {"l1": {"prep", "l2"}, "l2": {"l3"}, "l3": {"call"}}
    assert _validation_bodies(workflow, registry) == {"l1": {"prep", "l3"}, "l2": {"l3"}, "l3": {"call"}}


def test_a_cycle_through_a_nested_body_is_refused() -> None:
    """``x`` waits for the inner loop and a step of the inner loop waits for ``x``: the outer body has no order."""
    registry = Registry()
    workflow = cycle_through_a_nested_body()

    result = validate_workflow(workflow, registry)

    assert result.valid is False
    assert [entry["code"] for entry in result.node_errors["samples"]] == ["cycle"]
    assert "'regions', 'x'" in result.node_errors["samples"][0]["message"]
    assert validate_for_run(workflow, registry, check_semantics=None) is not None
    # The step that closes the cycle is run by the inner loop, not by the outer one.
    assert _validation_bodies(workflow, registry)["samples"] == {"prep", "regions", "x"}


def test_two_loops_that_claim_each_other_s_step_are_refused_and_not_planned() -> None:
    registry = Registry()
    workflow = two_loops_claiming_each_other()

    result = validate_workflow(workflow, registry)

    assert result.valid is False
    assert "cycle" in {entry["code"] for entry in result.node_errors.get("samples", [])} | {
        entry["code"] for entry in result.graph_errors
    }
    with pytest.raises(PlanError, match=r"Cycle detected involving nodes: \['samples', 'regions'\]"):
        build_execution_plan(workflow, {}, registry)


def test_an_inner_step_that_feeds_the_loop_around_its_own_loop_is_refused_and_not_planned() -> None:
    """Each loop sits in the other's body, so no node starts either of them."""
    registry = Registry()
    workflow = {
        "nodes": [
            _node("outer", "while_loop", value=1, max_iterations=2),
            _node("inner", "foreach"),
            _node("work", "step"),
        ],
        "edges": [
            _edge("outer", "iteration", "inner", "items"),
            _edge("inner", "iteration", "work"),
            _edge("work", "out", "outer", "value"),
        ],
    }

    result = validate_workflow(workflow, registry)

    assert result.valid is False
    assert [entry["code"] for entry in result.graph_errors] == ["cycle"]
    assert "'inner', 'outer'" in result.graph_errors[0]["message"]
    with pytest.raises(PlanError, match=r"Cycle detected involving nodes: \['outer', 'inner'\]"):
        build_execution_plan(workflow, {}, registry)


# ---------------------------------------------------------------------------
# The rules themselves
# ---------------------------------------------------------------------------


def test_a_node_two_control_nodes_reach_belongs_to_the_inner_one() -> None:
    assert innermost_bodies({"a": {"x", "b", "y"}, "b": {"y"}}) == {"a": {"x", "b"}, "b": {"y"}}


@pytest.mark.parametrize("reverse", [False, True], ids=["outermost first", "innermost first"])
def test_the_innermost_rule_follows_control_nodes_nested_at_any_depth(reverse: bool) -> None:
    """``a`` reaches ``x`` and ``b`` but never ``c``, which runs ``x``: one level down would leave ``x`` in ``a``."""
    reached = {"a": {"p", "b", "x"}, "b": {"c"}, "c": {"x"}}
    if reverse:
        reached = dict(reversed(list(reached.items())))

    assert innermost_bodies(reached) == {"a": {"p", "b"}, "b": {"c"}, "c": {"x"}}


def test_two_control_nodes_that_reach_each_other_keep_what_they_reached() -> None:
    reached = {"a": {"x", "b"}, "b": {"x", "a"}}

    assert innermost_bodies(reached) == reached


def test_the_innermost_rule_does_not_change_what_it_is_given() -> None:
    reached = {"a": {"x", "b", "y"}, "b": {"y"}}

    innermost_bodies(reached)

    assert reached == {"a": {"x", "b", "y"}, "b": {"y"}}


def test_the_node_of_a_level_that_runs_a_step_nested_at_any_depth() -> None:
    owner_of = {"z": "c", "c": "b"}

    assert runner_in({"b", "x"}, "z", owner_of) == "b"
    assert runner_in({"c", "x"}, "z", owner_of) == "c"
    # The level holds the step itself, not a control node around it.
    assert runner_in({"z"}, "z", owner_of) is None
    assert runner_in({"x"}, "z", owner_of) is None
    assert runner_in({"x"}, "z", {"z": "c", "c": "d", "d": "c"}) is None


def test_control_nodes_that_sit_in_their_own_body_are_named() -> None:
    assert nested_in_themselves({"x": "a", "b": "a"}) == set()
    assert nested_in_themselves({"x": "a", "a": "b", "b": "a"}) == {"a", "b"}
    assert nested_in_themselves({"x": "a", "a": "b", "b": "c", "c": "a"}) == {"a", "b", "c"}
