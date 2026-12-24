"""Validation reports a cycle exactly where the engine refuses to run, and both read one set of bodies.

The engine refuses a workflow when the plan cannot be built or when the
body of a loop or one branch of a try/catch node cannot be ordered.
Validation finds the bodies with the same function and orders the outer
graph and every body by the same links, so a wiring the run would refuse
as a circle is an error before the run, and nothing that runs is called a
cycle.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.plan import (
    PlanError,
    body_nodes_in_workflow_order,
    body_order,
    build_execution_plan,
)
from bionodulo.workflow.graph import WorkflowGraph
from bionodulo.workflow.validation import validate_workflow
from tests.execution.test_loop_ownership import random_nested_workflow
from tests.execution.test_loop_values import (
    CALLS,
    Registry,
    _calls,
    _dry,
    _edge,
    _node,
    _run,
    outer_step_feeding_only_an_inner_body,
    state_reader_into_foreach_and_body,
    three_loops_with_hand_backs,
)
from tests.support.builtin_registry import shared_builtin_registry

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"


@pytest.fixture(autouse=True)
def _fresh_records() -> None:
    CALLS.clear()


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry()


def engine_refuses(workflow: dict[str, Any], registry: Any) -> bool:
    """Whether a run of *workflow* stops at a cycle: in the plan, in a loop body or in a branch of a try/catch node."""
    try:
        plan = build_execution_plan(workflow, {}, registry)
    except PlanError:
        return True
    bodies = [*plan.loop_bodies.values()]
    for branches in plan.try_catch_regions.values():
        bodies.extend(branches.values())
    for node_ids in bodies:
        try:
            body_order(body_nodes_in_workflow_order(node_ids, plan.all_nodes), plan.edges, plan.owner_of)
        except ValueError:
            return True
    return False


def cycle_errors(workflow: dict[str, Any], registry: Any) -> tuple[list[str], dict[str, list[str]]]:
    """The cycles validation reports: the messages about the graph, and those per control node."""
    result = validate_workflow(workflow, registry)
    of_the_graph = [entry["message"] for entry in result.graph_errors if entry["code"] == "cycle"]
    per_node = {
        node_id: [entry["message"] for entry in entries if entry["code"] == "cycle"]
        for node_id, entries in result.node_errors.items()
    }
    return of_the_graph, {node_id: messages for node_id, messages in per_node.items() if messages}


def validate_says_cycle(workflow: dict[str, Any], registry: Any) -> bool:
    of_the_graph, per_node = cycle_errors(workflow, registry)
    return bool(of_the_graph or per_node)


def _levels(workflow: dict[str, Any], name: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """*workflow* and the workflow inside each of its subgraph nodes, at any depth."""
    yield name, workflow
    for node in workflow.get("nodes", []):
        inner = (node.get("params") or {}).get("workflow") if node.get("type") == "subgraph" else None
        if isinstance(inner, dict):
            yield from _levels(inner, f"{name}/{node['id']}")


# ---------------------------------------------------------------------------
# The same verdict
# ---------------------------------------------------------------------------


def test_validation_reports_a_cycle_exactly_where_the_engine_refuses_random_workflows_with_stray_links(
    registry: Registry,
) -> None:
    disagree: list[tuple[int, str]] = []
    refused = 0
    for seed in range(80000, 80200):
        workflow = random_nested_workflow(seed, stray_links=True)
        engine, validation = engine_refuses(workflow, registry), validate_says_cycle(workflow, registry)
        refused += engine
        if engine != validation:
            disagree.append((seed, "only the engine refuses" if engine else "only validation refuses"))

    assert disagree == []
    # The stray links make cycles common: both verdicts are really compared.
    assert 20 < refused < 180


def try_output_feeds_its_own_try_step() -> dict[str, Any]:
    """In a loop, ``s`` reads the output of ``guard`` and feeds ``t``, a step of the try branch of ``guard``."""
    return {
        "nodes": [
            _node("loop", "foreach", items=["a", "b"]),
            _node("guard", "try_catch", retry_delay=0, max_retries=0),
            _node("t", "step"),
            _node("s", "step"),
        ],
        "edges": [
            _edge("loop", "iteration", "guard", "try_input"),
            _edge("guard", "try", "t"),
            _edge("t", "out", "guard", "_try_result"),
            _edge("guard", "output", "s"),
            _edge("s", "out", "t", "ref"),
            _edge("s", "out", "loop", "body_result"),
        ],
    }


def outer_step_between_a_loop_s_result_and_its_body() -> dict[str, Any]:
    """``p`` reads the results of the loop and feeds ``work``, a step inside that loop."""
    return {
        "nodes": [_node("loop", "foreach", items=["a", "b"]), _node("work", "step"), _node("p", "step")],
        "edges": [
            _edge("loop", "iteration", "work"),
            _edge("work", "out", "loop", "body_result"),
            _edge("loop", "results", "p"),
            _edge("p", "out", "work", "ref"),
        ],
    }


def try_step_into_the_value_of_the_loop_around(*, on_the_way_to_the_result: bool) -> dict[str, Any]:
    """A step of the try branch of ``guard`` feeds the value of ``outer``, the loop that runs ``guard``.

    Either ``t``, which the result of the branch is made from, or ``u``, a
    step of the branch beside it.
    """
    nodes = [
        _node("outer", "while_loop", value=1, max_iterations=2),
        _node("guard", "try_catch", retry_delay=0, max_retries=0),
        _node("t", "step"),
    ]
    edges = [
        _edge("outer", "iteration", "guard", "try_input"),
        _edge("guard", "try", "t"),
        _edge("t", "out", "guard", "_try_result"),
    ]
    if on_the_way_to_the_result:
        edges.append(_edge("t", "out", "outer", "value"))
    else:
        nodes.append(_node("u", "step"))
        edges.extend([_edge("guard", "try", "u"), _edge("u", "out", "outer", "value")])
    edges.append(_edge("guard", "output", "outer", "body_result"))
    return {"nodes": nodes, "edges": edges}


@pytest.mark.asyncio
async def test_a_step_between_a_try_catch_s_output_and_its_own_try_branch_is_a_cycle_for_validation_too(
    tmp_path: Path, registry: Registry
) -> None:
    workflow = try_output_feeds_its_own_try_step()

    of_the_graph, per_node = cycle_errors(workflow, registry)

    assert of_the_graph == []
    assert list(per_node) == ["loop"]
    assert "'guard', 's'" in per_node["loop"][0]
    assert engine_refuses(workflow, registry)

    result, _events = await _run(tmp_path / "run", workflow)
    plan = await _dry(tmp_path / "plan", workflow)

    assert result["status"] == "failed"
    assert CALLS == []
    assert plan["status"] == "failed", plan


def test_an_outer_step_between_a_loop_s_result_and_its_body_is_a_cycle_for_validation_too(registry: Registry) -> None:
    workflow = outer_step_between_a_loop_s_result_and_its_body()

    of_the_graph, per_node = cycle_errors(workflow, registry)

    assert len(of_the_graph) == 1 and "'loop', 'p'" in of_the_graph[0]
    assert per_node == {}
    with pytest.raises(PlanError, match=r"Cycle detected involving nodes: \['loop', 'p'\]"):
        build_execution_plan(workflow, {}, registry)


@pytest.mark.parametrize("on_the_way_to_the_result", [True, False], ids=["the result step", "a step beside it"])
def test_a_step_of_a_try_branch_wired_into_the_loop_around_it_is_refused_by_the_plan_too(
    registry: Registry, on_the_way_to_the_result: bool
) -> None:
    """Each of the two control nodes waits for the other, so nothing starts the loop."""
    workflow = try_step_into_the_value_of_the_loop_around(on_the_way_to_the_result=on_the_way_to_the_result)

    of_the_graph, _per_node = cycle_errors(workflow, registry)

    assert len(of_the_graph) == 1 and "'guard', 'outer'" in of_the_graph[0]
    with pytest.raises(PlanError, match=r"Cycle detected involving nodes: \['outer', 'guard'\]"):
        build_execution_plan(workflow, {}, registry)


# ---------------------------------------------------------------------------
# What that refusal must not reach
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_step_beside_a_loop_fed_from_a_try_branch_still_does_its_work(
    tmp_path: Path, registry: Registry
) -> None:
    """``L`` reads a step of the try branch of ``G`` and gets nothing from it; ``side`` is no part of that."""
    workflow = {
        "nodes": [
            _node("O", "foreach", items=["a", "b"]),
            _node("G", "try_catch", retry_delay=0, max_retries=0),
            _node("t", "step"),
            _node("L", "foreach"),
            _node("w", "step"),
            _node("side", "step"),
        ],
        "edges": [
            _edge("O", "iteration", "G", "try_input"),
            _edge("O", "iteration", "L", "collect_mode"),
            _edge("O", "iteration", "side"),
            _edge("G", "try", "t"),
            _edge("t", "out", "G", "_try_result"),
            _edge("t", "out", "L", "items"),
            _edge("L", "iteration", "w"),
            _edge("w", "out", "L", "body_result"),
            _edge("L", "results", "O", "body_result"),
        ],
    }

    assert not validate_says_cycle(workflow, registry)
    assert not engine_refuses(workflow, registry)

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result.get("error")
    assert _calls("side") == [("side", "a", "-"), ("side", "b", "-")]


@pytest.mark.asyncio
async def test_a_step_behind_an_inner_loop_that_hands_the_outer_loop_its_result_is_no_cycle(
    tmp_path: Path, registry: Registry
) -> None:
    """``x`` reads the results of the inner loop, as it may read any step of the outer body."""
    workflow = {
        "nodes": [
            _node("O", "foreach", items=["a", "b"]),
            _node("L", "foreach", items=["c"]),
            _node("w", "step"),
            _node("x", "step"),
        ],
        "edges": [
            _edge("O", "iteration", "L", "collect_mode"),
            _edge("L", "iteration", "w"),
            _edge("w", "out", "L", "body_result"),
            _edge("L", "results", "x", "ref"),
            _edge("O", "results", "x"),
            _edge("x", "out", "O", "body_result"),
        ],
    }

    assert not engine_refuses(workflow, registry)
    assert cycle_errors(workflow, registry) == ([], {})

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result.get("error")
    assert _calls("w") == [("w", "c", "-"), ("w", "c", "-")]


# ---------------------------------------------------------------------------
# One set of bodies
# ---------------------------------------------------------------------------


def _same_bodies(level: dict[str, Any], registry: Any, name: str) -> None:
    control = WorkflowGraph.read(level, registry).control
    plan = build_execution_plan(level, {}, registry)

    assert control.loop_bodies == plan.loop_bodies, name
    assert control.branches == plan.try_catch_regions, name
    assert control.owner_of == plan.owner_of, name


def test_validation_and_the_plan_read_the_same_bodies_for_every_level_of_a_template_with_pulled_in_readers() -> None:
    registry = shared_builtin_registry()
    template = json.loads((TEMPLATES / "robust_designer.json").read_text(encoding="utf-8"))
    pulled_in = 0
    for name, level in _levels(template, "robust_designer"):
        _same_bodies(level, registry, name)
        control = WorkflowGraph.read(level, registry).control
        pulled_in += sum(len(body - control.steps[loop_id]) for loop_id, body in control.loop_bodies.items())

    assert pulled_in


def test_validation_and_the_plan_read_the_same_bodies_for_three_loops_that_hand_their_results_up(
    registry: Registry,
) -> None:
    _same_bodies(three_loops_with_hand_backs(), registry, "three loops")


def test_the_bodies_say_which_nodes_are_left_to_the_outer_graph_and_what_a_control_node_waits_for(
    registry: Registry,
) -> None:
    """``index`` is read only by a step of the inner loop: the outer loop, which runs it all, waits for it."""
    control = WorkflowGraph.read(outer_step_feeding_only_an_inner_body(), registry).control

    assert control.steps == {"samples": {"regions"}, "regions": {"call"}}
    assert control.owner_of == {"regions": "samples", "call": "regions"}
    assert control.outer == {"samples", "after", "src", "index"}
    assert control.waits == [("index", "samples")]
    assert control.circled == set()


def test_a_loop_s_steps_are_its_body_without_the_providers_it_pulled_in(registry: Registry) -> None:
    control = WorkflowGraph.read(state_reader_into_foreach_and_body(), registry).control

    assert control.steps == {"loop": {"work"}}
    # The reader that feeds the step, and the list behind that reader.
    assert control.loop_bodies == {"loop": {"work", "pick", "lst"}}
    assert control.owner_of == {"work": "loop", "pick": "loop", "lst": "loop"}
    # The reader feeds the loop node as well, so it also runs beside it, and takes the list it reads along.
    assert control.outer == {"lst", "pick", "loop"}


def test_control_nodes_that_reach_each_other_are_named_also_where_a_try_branch_was_narrowed(
    registry: Registry,
) -> None:
    """``u`` is no part of what the branch's result is made from, and still ties the two control nodes in a circle."""
    workflow = try_step_into_the_value_of_the_loop_around(on_the_way_to_the_result=False)

    control = WorkflowGraph.read(workflow, registry).control

    assert control.branches == {"guard": {"try": {"t"}, "catch": set()}}
    assert control.circled == {"outer", "guard"}


def test_a_pulled_in_reader_that_feeds_its_loop_node_stays_an_input_of_the_loop_for_the_order_of_the_checks(
    registry: Registry,
) -> None:
    """The loop pulls ``pick`` into its body, and still waits for it: the link is no hand-back of a result."""
    graph = WorkflowGraph.read(state_reader_into_foreach_and_body(), registry)

    assert "pick" in graph.control.loop_bodies["loop"]
    assert "pick" not in [link.ref.source for link in graph.feedback_links]
    assert graph.order.index("pick") < graph.order.index("loop")


def test_an_edge_without_a_source_counts_as_an_input_of_its_target_for_validation_and_the_plan(
    registry: Registry,
) -> None:
    """``const`` then is no source without inputs, so the loop does not pull it into its body."""
    workflow = {
        "nodes": [
            _node("loop", "foreach", items=["a", "b"]),
            _node("const", "source", text="K"),
            _node("work", "step"),
        ],
        "edges": [
            _edge("loop", "iteration", "work"),
            _edge("const", "value", "work", "ref"),
            _edge("work", "out", "loop", "body_result"),
            {"id": "dangling", "to": {"node": "const", "input": "text"}},
        ],
    }

    plan = build_execution_plan(workflow, {}, registry)
    control = WorkflowGraph.read(workflow, registry).control

    assert plan.loop_bodies == {"loop": {"work"}}
    assert control.loop_bodies == plan.loop_bodies
    assert control.owner_of == plan.owner_of


def test_links_that_cannot_be_read_do_not_keep_validation_or_the_plan_from_finding_the_bodies(
    registry: Registry,
) -> None:
    workflow = {
        "nodes": [
            _node("loop", "foreach", items=["a", "b"]),
            _node("const", "source", text="K"),
            _node("work", "step"),
        ],
        "edges": [
            _edge("loop", "iteration", "work"),
            _edge("const", "value", "work", "ref"),
            _edge("work", "out", "loop", "body_result"),
            {"id": "half", "from": {"node": "work", "output": "out"}},
            None,
            7,
        ],
    }

    assert not validate_says_cycle(workflow, registry)
    control = WorkflowGraph.read(workflow, registry).control
    plan = build_execution_plan(workflow, {}, registry)

    assert control.loop_bodies == plan.loop_bodies == {"loop": {"work", "const"}}
    assert control.outer == set(plan.nodes) == {"loop"}


# ---------------------------------------------------------------------------
# A try/catch node whose branch cannot be ordered
# ---------------------------------------------------------------------------


def try_catch_with_a_circle_in_one_branch(branch: str) -> dict[str, Any]:
    """``a`` and ``b`` read each other in *branch*; the other branch is the one step ``c``."""
    other = "catch" if branch == "try" else "try"
    return {
        "nodes": [
            _node("guard", "try_catch", try_input="t", retry_delay=0, max_retries=0),
            _node("a", "step"),
            _node("b", "step"),
            _node("c", "step"),
            _node("after", "step"),
        ],
        "edges": [
            _edge("guard", branch, "a"),
            _edge("a", "out", "b"),
            _edge("b", "out", "a", "ref"),
            _edge("b", "out", "guard", f"_{branch}_result"),
            _edge("guard", other, "c"),
            _edge("c", "out", "guard", f"_{other}_result"),
            _edge("guard", "output", "after"),
        ],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("branch", ["try", "catch"])
async def test_a_try_catch_node_with_a_branch_that_cannot_be_ordered_fails_before_any_of_its_steps_runs(
    tmp_path: Path, registry: Registry, branch: str
) -> None:
    """A circle in a branch is a fault of the wiring, not a failed attempt for the catch branch to handle."""
    workflow = try_catch_with_a_circle_in_one_branch(branch)

    result, _events = await _run(tmp_path / "run", workflow)

    assert result["status"] == "failed"
    guard = result["node_results"]["guard"]
    assert guard["status"] == "failed"
    assert "Cycle detected involving nodes: ['a', 'b']" in str(guard["error"])
    assert CALLS == []

    of_the_graph, per_node = cycle_errors(workflow, registry)
    plan = await _dry(tmp_path / "plan", workflow)

    assert of_the_graph == [] and list(per_node) == ["guard"]
    assert len(per_node["guard"]) == 1
    assert plan["status"] == "failed", plan
    assert "The body of 'guard' cannot be ordered" in plan["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("branch", ["try", "catch"])
@pytest.mark.parametrize("muted", [False, True])
async def test_a_loop_in_a_branch_whose_own_body_cannot_be_ordered_fails_the_run(
    tmp_path: Path, registry: Registry, branch: str, muted: bool
) -> None:
    """The Try/Catch around it would take that for a failed attempt, and the run would end "completed"."""
    workflow = try_catch_with_a_circle_in_one_branch(branch)
    workflow["nodes"].append(_node("loop", "foreach", items=["x"]))
    if muted:
        workflow["nodes"][-1]["ui"] = {"muted": True}
    workflow["edges"][0] = _edge("guard", branch, "loop", "items")
    workflow["edges"][3:4] = [
        _edge("loop", "iteration", "a"),
        _edge("b", "out", "loop", "body_result"),
        _edge("loop", "results", "guard", f"_{branch}_result"),
    ]
    _of_the_graph, per_node = cycle_errors(workflow, registry)
    assert list(per_node) == ["loop"]

    result, _events = await _run(tmp_path / "run", workflow)
    plan = await _dry(tmp_path / "plan", workflow)

    assert result["status"] == plan["status"] == "failed"
    assert result["error"] == plan["error"]
    assert result["error"] == "The body of 'loop' cannot be ordered: Cycle detected involving nodes: ['a', 'b']"
    assert CALLS == []
