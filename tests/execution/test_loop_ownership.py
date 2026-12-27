"""A loop gives the same result however its nodes and links are listed.

Which loop runs a step, and so what a pass reads, follows from the wiring
alone: the order of a workflow's node list and of its edge list is how the
canvas happened to save it. Every shape here is planned in many such orders
and must get one plan, and is run in four of them and must hand back the
same values.

What still follows the lists, and is not tested here: a step two try/catch
nodes side by side both reach, which of several last steps is the result of a
loop without a result link, and two links into one input that takes one value.
A step the passes of two loops side by side both feed is refused in every order
(``test_a_step_fed_by_two_loops.py``).
"""

from __future__ import annotations

import itertools
import json
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.plan import (
    PlanError,
    body_nodes_in_workflow_order,
    body_order,
    body_sinks,
    build_execution_plan,
)
from tests.execution.test_loop_values import (
    CALLS,
    Registry,
    _calls,
    _dry,
    _edge,
    _entry,
    _listed,
    _node,
    _outputs,
    _run,
    _statuses,
    nested_loop_with_hand_backs,
)


@pytest.fixture(autouse=True)
def _fresh_records() -> None:
    CALLS.clear()


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry()


# ---------------------------------------------------------------------------
# The shapes
# ---------------------------------------------------------------------------


def two_loops_and_two_readers() -> dict[str, Any]:
    """``Y`` and ``X`` are steps of loop ``A``; ``X`` also feeds a step of loop ``B``, which so runs inside ``A``."""
    return {
        "nodes": [
            _node("A", "foreach", items=["a", "b"]),
            _node("B", "foreach", items=["c1"]),
            _node("Y", "reader"),
            _node("X", "reader"),
            _node("call", "step"),
            _node("after", "step"),
        ],
        "edges": [
            _edge("A", "iteration", "Y", "data"),
            _edge("Y", "value", "A", "body_result"),
            _edge("Y", "value", "X", "data"),
            _edge("X", "value", "call", "ref"),
            _edge("B", "iteration", "call"),
            _edge("call", "out", "B", "body_result"),
            _edge("X", "value", "after"),
        ],
    }


def readers_of_the_body_around_a_loop(outer: dict[str, Any], port: str, result: str) -> dict[str, Any]:
    """``Y`` and ``X`` are steps of the body of *outer*; ``X`` also feeds a step of the loop ``L`` in that body."""
    return {
        "nodes": [
            outer,
            _node("L", "foreach", items=["c1"]),
            _node("Y", "reader"),
            _node("X", "reader"),
            _node("call", "step"),
            _node("z", "step"),
        ],
        "edges": [
            _edge(outer["id"], port, "Y", "data"),
            _edge("Y", "value", "X", "data"),
            _edge("X", "value", "call", "ref"),
            _edge(outer["id"], port, "L", "collect_mode"),
            _edge("L", "iteration", "call"),
            _edge("call", "out", "L", "body_result"),
            _edge("X", "value", "z"),
            _edge("L", "results", outer["id"], result),
        ],
    }


def two_readers_in_a_row(loop: dict[str, Any], port: str) -> dict[str, Any]:
    """``src0`` feeds ``rd0``, which feeds ``rd1``; ``rd1`` feeds input *port* of the loop and a step inside it."""
    return {
        "nodes": [
            _node("w00", "step"),
            _node("w01", "step"),
            _node("src0", "source", text=["s1", "s2"]),
            loop,
            _node("rd0", "reader"),
            _node("rd1", "reader"),
        ],
        "edges": [
            _edge("c0", "iteration", "w00"),
            _edge("c0", "iteration", "w01"),
            _edge("w01", "out", "c0", "body_result"),
            _edge("src0", "value", "rd0", "data"),
            _edge("rd0", "value", "rd1", "data"),
            _edge("rd0", "value", "w00", "ref"),
            _edge("rd1", "value", "c0", port),
            _edge("rd1", "value", "w01", "ref"),
        ],
    }


def reader_read_at_two_depths() -> dict[str, Any]:
    """``k`` feeds a step of the outer loop and a step of the loop inside it."""
    return {
        "nodes": [
            _node("O", "foreach", items=["a", "b"]),
            _node("L", "foreach", items=["c1"]),
            _node("k", "reader"),
            _node("src", "source", text="K"),
            _node("so", "step"),
            _node("call", "step"),
        ],
        "edges": [
            _edge("O", "iteration", "so"),
            _edge("so", "out", "L", "collect_mode"),
            _edge("L", "iteration", "call"),
            _edge("src", "value", "k", "data"),
            _edge("k", "value", "so", "ref"),
            _edge("k", "value", "call", "ref"),
            _edge("call", "out", "L", "body_result"),
            _edge("L", "results", "O", "body_result"),
        ],
    }


def constant_two_loops_side_by_side_read() -> dict[str, Any]:
    return {
        "nodes": [
            _node("A", "foreach", items=["a"]),
            _node("B", "foreach", items=["b"]),
            _node("k", "source", text="K"),
            _node("sa", "step"),
            _node("sb", "step"),
        ],
        "edges": [
            _edge("A", "iteration", "sa"),
            _edge("B", "iteration", "sb"),
            _edge("k", "value", "sa", "ref"),
            _edge("k", "value", "sb", "ref"),
            _edge("sa", "out", "A", "body_result"),
            _edge("sb", "out", "B", "body_result"),
        ],
    }


def constant_into_result_and_items() -> dict[str, Any]:
    return {
        "nodes": [_node("k", "source", text=["s1", "s2"]), _node("loop", "foreach"), _node("work", "step")],
        "edges": [
            _edge("k", "value", "loop", "items"),
            _edge("k", "value", "loop", "body_result"),
            _edge("loop", "iteration", "work"),
            _edge("k", "value", "work", "ref"),
        ],
    }


# ---------------------------------------------------------------------------
# Random nested workflows
# ---------------------------------------------------------------------------

_BODY_PORT = {"foreach": "iteration", "while_loop": "iteration", "parallel_for": "iteration", "try_catch": "try"}
_RESULT_INPUT = {
    "foreach": "body_result",
    "while_loop": "body_result",
    "parallel_for": "_parallel_results",
    "try_catch": "_try_result",
}
_OUTPUT = {"foreach": "results", "while_loop": "results", "parallel_for": "results", "try_catch": "output"}
_SIDE_INPUT = {
    "foreach": "collect_mode",
    "while_loop": "max_iterations_unused",
    "parallel_for": "collect_mode_unused",
    "try_catch": "try_input",
}
_CONTROL_PARAMS: dict[str, dict[str, Any]] = {
    "foreach": {"items": ["a", "b"]},
    "parallel_for": {"items": ["a", "b"], "max_concurrency": 1},
    "while_loop": {"value": 3, "max_iterations": 2},
    "try_catch": {"try_input": 7, "retry_delay": 0, "max_retries": 0},
}


def random_nested_workflow(seed: int, *, stray_links: bool = False) -> dict[str, Any]:
    """One to three loops or try/catch nodes inside each other, with sources and state readers wired at any depth.

    ``c0`` is the outermost control node and ``w<depth><n>`` its steps. One
    or two sources feed one or two readers and steps of any body; the readers
    feed steps, inputs of the control nodes and ``after``, which no loop
    runs. With *stray_links*, one or two more links join any two nodes, which
    makes cycles common. The node list is shuffled.
    """
    rng = random.Random(seed)
    depth = rng.choice([1, 2, 2, 2, 3, 3])
    kinds = [
        rng.choice(["foreach", "foreach", "foreach", "while_loop", "parallel_for", "try_catch"]) for _ in range(depth)
    ]
    nodes = [_node(f"c{level}", kind, **_CONTROL_PARAMS[kind]) for level, kind in enumerate(kinds)]
    edges: list[dict[str, Any]] = []
    steps_at: dict[int, list[str]] = {}

    def add_step(level: int, step_id: str) -> None:
        nodes.append(_node(step_id, "step", value="d"))
        steps_at[level].append(step_id)
        edges.append(_edge(f"c{level}", _BODY_PORT[kinds[level]], step_id, "value"))

    for level, kind in enumerate(kinds):
        steps_at[level] = []
        for number in range(rng.randint(0 if level < depth - 1 else 1, 2)):
            add_step(level, f"w{level}{number}")
        if level + 1 == depth:
            if rng.random() < 0.85:
                edges.append(_edge(rng.choice(steps_at[level]), "out", f"c{level}", _RESULT_INPUT[kind]))
            continue
        inner, inner_kind = f"c{level + 1}", kinds[level + 1]
        feeder = rng.choice(steps_at[level]) if steps_at[level] and rng.random() < 0.5 else None
        if inner_kind in ("while_loop", "parallel_for"):
            # These take a value from a step only: without one, a step of this level ties the nesting.
            if feeder is None:
                feeder = f"t{level}"
                add_step(level, feeder)
            edges.append(_edge(feeder, "out", inner, "items" if inner_kind == "parallel_for" else "value"))
        else:
            port = "collect_mode" if inner_kind == "foreach" else "try_input"
            if feeder is None:
                edges.append(_edge(f"c{level}", _BODY_PORT[kind], inner, port))
            else:
                edges.append(_edge(feeder, "out", inner, port))
        if rng.random() < 0.8:
            edges.append(_edge(inner, _OUTPUT[inner_kind], f"c{level}", _RESULT_INPUT[kind]))

    nodes.append(_node("after", "step", value="d"))
    sources = [f"src{number}" for number in range(rng.randint(1, 2))]
    readers = [f"rd{number}" for number in range(rng.randint(1, 2))]
    nodes.extend(_node(source, "source", text=["s1", "s2"]) for source in sources)
    nodes.extend(_node(reader, "reader") for reader in readers)
    all_steps = [step for steps in steps_at.values() for step in steps]
    taken: set[tuple[str, str]] = set()

    def feed(source: str, output: str, target: str, port: str) -> None:
        if (target, port) not in taken:
            taken.add((target, port))
            edges.append(_edge(source, output, target, port))

    def feed_control(source: str, level: int, *, readers_too: bool) -> None:
        if kinds[level] in ("foreach", "parallel_for"):
            feed(source, "value", f"c{level}", "items")
        elif readers_too:
            feed(source, "value", f"c{level}", "value" if kinds[level] == "while_loop" else "try_input")

    feed(sources[0], "value", readers[0], "data")
    if len(readers) > 1:
        feed(readers[0] if rng.random() < 0.6 else rng.choice(sources), "value", readers[1], "data")
    for source in sources:
        for _ in range(rng.randint(0, 2)):
            feed(source, "value", rng.choice(all_steps), rng.choice(["ref", "extra"]))
        if rng.random() < 0.15:
            feed_control(source, rng.randrange(depth), readers_too=False)
    for reader in readers:
        for _ in range(rng.randint(1, 3)):
            draw = rng.random()
            if draw < 0.55:
                feed(reader, "value", rng.choice(all_steps), rng.choice(["ref", "extra"]))
            elif draw < 0.8:
                feed_control(reader, rng.randrange(depth), readers_too=True)
            else:
                feed(reader, "value", "after", rng.choice(["value", "ref"]))
    if ("after", "value") not in taken and rng.random() < 0.6:
        feed("c0", _OUTPUT[kinds[0]], "after", "value")
    rng.shuffle(nodes)

    if stray_links:
        ids = [node["id"] for node in nodes]
        kind_of = {node["id"]: node["type"] for node in nodes}
        for _ in range(rng.randint(1, 2)):
            source, target = rng.choice(ids), rng.choice(ids)
            if source == target:
                continue
            source_kind, target_kind = kind_of[source], kind_of[target]
            if source_kind == "step":
                output = "out"
            elif source_kind in ("source", "reader"):
                output = "value"
            else:
                output = rng.choice([_OUTPUT[source_kind], _BODY_PORT[source_kind]])
            if target_kind == "step":
                port = rng.choice(["ref", "extra"])
            elif target_kind == "reader":
                port = "data"
            else:
                port = _SIDE_INPUT.get(target_kind, "text")
            edges.append(_edge(source, output, target, port))
    return {"nodes": nodes, "edges": edges}


# ---------------------------------------------------------------------------
# One plan in every order
# ---------------------------------------------------------------------------


def plan_signature(workflow: dict[str, Any], registry: Any) -> str:
    """What the plan of *workflow* says about who runs what, in a form that two orders of one workflow share.

    Only the word ``refused`` for a workflow the plan refuses: its message
    lists the nodes in the order of the node list.
    """
    try:
        plan = build_execution_plan(workflow, {}, registry)
    except PlanError:
        return "refused"
    bodies = dict(plan.loop_bodies)
    for control_id, branches in plan.try_catch_regions.items():
        for branch, node_ids in branches.items():
            bodies[f"{control_id}:{branch}"] = node_ids
    last_steps: dict[str, Any] = {}
    for name, node_ids in bodies.items():
        try:
            order = body_order(body_nodes_in_workflow_order(node_ids, plan.all_nodes), plan.edges, plan.owner_of)
        except ValueError:
            last_steps[name] = "cycle"
        else:
            last_steps[name] = sorted(body_sinks(order, plan.edges, plan.owner_of))
    return json.dumps(
        {
            "loop_bodies": {loop_id: sorted(body) for loop_id, body in plan.loop_bodies.items()},
            "try_catch_regions": {
                control_id: {branch: sorted(node_ids) for branch, node_ids in branches.items()}
                for control_id, branches in plan.try_catch_regions.items()
            },
            "owner_of": plan.owner_of,
            "outer_nodes": sorted(plan.nodes),
            "inner_outputs": {node_id: sorted(ports) for node_id, ports in plan.inner_outputs.items()},
            "upstream_of": {node_id: sorted(set(sources)) for node_id, sources in plan.upstream_of.items()},
            "last_steps": last_steps,
        },
        sort_keys=True,
    )


def orders(workflow: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Every order of the node list with the edge list as written and reversed, and 200 shuffles of both lists."""
    for nodes in itertools.permutations(workflow["nodes"]):
        yield {"nodes": list(nodes), "edges": workflow["edges"]}
        yield {"nodes": list(nodes), "edges": workflow["edges"][::-1]}
    rng = random.Random(119)
    for _ in range(200):
        nodes, edges = list(workflow["nodes"]), list(workflow["edges"])
        rng.shuffle(nodes)
        rng.shuffle(edges)
        yield {"nodes": nodes, "edges": edges}


def corner_orders(workflow: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """The nodes as written and reversed, each with the edges as written and reversed."""
    for nodes in (workflow["nodes"], workflow["nodes"][::-1]):
        for edges in (workflow["edges"], workflow["edges"][::-1]):
            yield {"nodes": list(nodes), "edges": list(edges)}


def the_one_plan(workflow: dict[str, Any], registry: Any) -> dict[str, Any]:
    """The plan every order of *workflow* gets, as :func:`plan_signature` describes it."""
    signatures = {plan_signature(listed, registry) for listed in orders(workflow)}
    assert len(signatures) == 1, sorted(signatures)
    (signature,) = signatures
    assert signature != "refused"
    return json.loads(signature)


@pytest.mark.asyncio
async def test_a_step_of_the_outer_loop_that_also_feeds_a_second_loop_stays_a_step_of_the_outer_loop(
    tmp_path: Path, registry: Registry
) -> None:
    """The loop that reaches a reader by itself owns it, not a loop that only pulled it in: no order makes a cycle."""
    workflow = two_loops_and_two_readers()

    plan = the_one_plan(workflow, registry)

    assert plan["outer_nodes"] == ["A"]
    assert plan["owner_of"] == {"B": "A", "X": "A", "Y": "A", "after": "A", "call": "B"}
    for number, listed in enumerate(corner_orders(workflow)):
        CALLS.clear()
        result, _events = await _run(tmp_path / str(number), listed)

        assert result["status"] == "completed", (number, result.get("error"))
        assert set(result["node_results"]) == {"A"}, number
        assert _outputs(result, "A")["results"] == ["a", "b"], number
        assert _calls("call") == [("call", "c1", "a"), ("call", "c1", "b")], number
        assert _calls("after") == [("after", "a", "-"), ("after", "b", "-")], number


@pytest.mark.asyncio
async def test_readers_of_an_outer_loop_that_feed_the_loop_inside_it_never_run_outside_the_loops(
    tmp_path: Path, registry: Registry
) -> None:
    workflow = readers_of_the_body_around_a_loop(_node("O", "foreach", items=["a", "b"]), "iteration", "body_result")

    plan = the_one_plan(workflow, registry)

    assert plan["outer_nodes"] == ["O"]
    for number, listed in enumerate(corner_orders(workflow)):
        CALLS.clear()
        result, _events = await _run(tmp_path / str(number), listed)

        assert result["status"] == "completed", (number, result.get("error"))
        assert set(result["node_results"]) == {"O"}, number
        assert _outputs(result, "O")["results"] == [["call<c1|a>"], ["call<c1|b>"]], number
        assert ("X", "outside") not in CALLS, number


@pytest.mark.asyncio
async def test_a_step_outside_a_try_branch_that_reads_a_reader_of_that_branch_is_skipped(
    tmp_path: Path, registry: Registry
) -> None:
    """What a step of a try branch hands on exists inside the branch only, also when a loop in the branch reads it."""
    guard = _node("G", "try_catch", try_input="t", retry_delay=0, max_retries=0)
    workflow = readers_of_the_body_around_a_loop(guard, "try", "_try_result")

    plan = the_one_plan(workflow, registry)

    assert plan["outer_nodes"] == ["G", "z"]
    for number, listed in enumerate(corner_orders(workflow)):
        CALLS.clear()
        result, _events = await _run(tmp_path / str(number), listed)

        assert result["status"] == "completed", (number, result.get("error"))
        assert _outputs(result, "G")["output"] == ["call<c1|t>"], number
        assert result["node_results"]["z"]["status"] == "skipped", number
        assert result["node_results"]["z"]["reason"] == "inactive_branch", number
        assert _calls("z") == [], number
        assert "X" not in result["node_results"], number


@pytest.mark.asyncio
async def test_two_readers_in_a_row_refresh_a_while_loop_s_value_after_every_pass(
    tmp_path: Path, registry: Registry
) -> None:
    """Both readers and the source behind them run in every pass; the second reader's value starts each pass."""
    workflow = two_readers_in_a_row(_node("c0", "while_loop", max_iterations=2), "value")

    plan = the_one_plan(workflow, registry)

    assert plan["loop_bodies"]["c0"] == ["rd0", "rd1", "src0", "w00", "w01"]
    whole = "['s1', 's2']"
    for number, listed in enumerate(corner_orders(workflow)):
        CALLS.clear()
        result, _events = await _run(tmp_path / str(number), listed)

        assert result["status"] == "completed", (number, result.get("error"))
        assert _outputs(result, "c0")["results"] == [f"w01<{whole}|{whole}>", f"w01<{whole}|{whole}>"], number


@pytest.mark.asyncio
async def test_two_readers_in_a_row_give_a_foreach_its_items_and_run_in_every_pass(
    tmp_path: Path, registry: Registry
) -> None:
    workflow = two_readers_in_a_row(_node("c0", "foreach"), "items")

    plan = the_one_plan(workflow, registry)

    assert plan["loop_bodies"]["c0"] == ["rd0", "rd1", "src0", "w00", "w01"]
    whole = "['s1', 's2']"
    for number, listed in enumerate(corner_orders(workflow)):
        CALLS.clear()
        result, _events = await _run(tmp_path / str(number), listed)

        assert result["status"] == "completed", (number, result.get("error"))
        assert _outputs(result, "c0")["results"] == [f"w01<s1|{whole}>", f"w01<s2|{whole}>"], number
        for reader in ("rd0", "rd1"):
            # Beside the loop, which it gives its items, and in each of the two passes.
            assert {call[1] for call in _calls(reader)} == {"outside", 0, 1}, number
            assert len(_calls(reader)) == 3, number


@pytest.mark.asyncio
async def test_a_reader_two_nested_loops_read_belongs_to_the_outer_loop(tmp_path: Path, registry: Registry) -> None:
    workflow = reader_read_at_two_depths()

    plan = the_one_plan(workflow, registry)

    assert plan["outer_nodes"] == ["O"]
    assert plan["owner_of"]["k"] == "O"
    for number, listed in enumerate(corner_orders(workflow)):
        CALLS.clear()
        result, _events = await _run(tmp_path / str(number), listed)

        assert result["status"] == "completed", (number, result.get("error"))
        assert set(result["node_results"]) == {"O"}, number
        assert _outputs(result, "O")["results"] == [["call<c1|K>"], ["call<c1|K>"]], number


@pytest.mark.asyncio
async def test_a_constant_two_loops_side_by_side_read_belongs_to_the_loop_whose_id_sorts_first(
    tmp_path: Path, registry: Registry
) -> None:
    workflow = constant_two_loops_side_by_side_read()

    plan = the_one_plan(workflow, registry)

    assert plan["owner_of"]["k"] == "A"
    assert plan["outer_nodes"] == ["A", "B", "k"]
    for number, listed in enumerate(corner_orders(workflow)):
        CALLS.clear()
        result, _events = await _run(tmp_path / str(number), listed)

        assert result["status"] == "completed", (number, result.get("error"))
        assert _outputs(result, "A")["results"] == ["sa<a|K>"], number
        assert _outputs(result, "B")["results"] == ["sb<b|K>"], number


def test_random_nested_workflows_get_one_plan_in_six_orders(registry: Registry) -> None:
    more_than_one: list[int] = []
    for seed in range(150):
        workflow = random_nested_workflow(seed)
        rng = random.Random(seed)
        listings = [
            workflow,
            {**workflow, "edges": workflow["edges"][::-1]},
            {**workflow, "nodes": workflow["nodes"][::-1]},
        ]
        for _ in range(3):
            nodes, edges = list(workflow["nodes"]), list(workflow["edges"])
            rng.shuffle(nodes)
            rng.shuffle(edges)
            listings.append({"nodes": nodes, "edges": edges})
        if len({plan_signature(listed, registry) for listed in listings}) > 1:
            more_than_one.append(seed)

    assert more_than_one == []


# ---------------------------------------------------------------------------
# The check for a body with nothing to run orders the body as the run does
# ---------------------------------------------------------------------------

NODE_ORDERS_MUTED_PREP = {
    "as written": ("samples", "prep", "regions", "call", "after"),
    "inner loop before the muted step": ("samples", "regions", "prep", "call", "after"),
    "reversed": ("after", "call", "regions", "prep", "samples"),
    "inner loop first": ("regions", "call", "after", "samples", "prep"),
    "muted step first": ("prep", "samples", "regions", "call", "after"),
    "steps first": ("call", "prep", "after", "regions", "samples"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("order", NODE_ORDERS_MUTED_PREP.values(), ids=NODE_ORDERS_MUTED_PREP.keys())
async def test_a_muted_step_the_inner_loop_reads_skips_the_outer_loop_in_every_node_order(
    tmp_path: Path, order: tuple[str, ...]
) -> None:
    """``prep`` is muted and only ``call``, a step of the inner loop, reads it: no step of either loop can run."""
    workflow = _listed(nested_loop_with_hand_backs(), *order)
    for node in workflow["nodes"]:
        if node["id"] == "prep":
            node["ui"] = {"muted": True}

    result, _events = await _run(tmp_path / "run", workflow)

    assert result["status"] == "completed", result.get("error")
    assert _statuses(result) == {"samples": "skipped", "after": "skipped"}
    assert CALLS == []

    plan = await _dry(tmp_path / "plan", workflow)

    assert plan["status"] == "dry_run", plan
    assert _entry(plan, "samples")["status"] == "skipped"


# ---------------------------------------------------------------------------
# A constant wired into a loop's result input and into its items
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("reverse_edges", [False, True], ids=["edges as drawn", "edges reversed"])
async def test_a_constant_wired_into_a_loop_s_result_and_items_hands_back_the_last_step_s_output(
    tmp_path: Path, reverse_edges: bool
) -> None:
    """The constant is an input of the loop, so its link into the result input is not read.

    This pins what happens today. Nobody is known to have such a workflow,
    and the owner may still decide that the link wins.
    """
    workflow = constant_into_result_and_items()
    if reverse_edges:
        workflow["edges"].reverse()

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result.get("error")
    whole = "['s1', 's2']"
    assert _outputs(result, "loop")["results"] == [f"work<s1|{whole}>", f"work<s2|{whole}>"]
