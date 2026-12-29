"""What a loop computes: the values its steps were called with and the results it hands back.

What a person draws on the canvas and expects to work:

* a list (or a file, or a constant) wired into a loop node and also into a
  step inside that loop still gives the loop its items;
* a Counter in a Try/Catch in a loop keeps counting from pass to pass;
* a step of a loop inside a loop may read a value the loop around it made;
* a While loop whose steps return no value hands on a list of such values.

Every test runs the real engine with the real loop, try/catch and counter
nodes and looks at values, never only at the status of the run.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.plan import build_execution_plan
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry

CALLS: list[tuple[Any, ...]] = []
FLAKY_CALLS = {"count": 0}


class Step:
    """A step that records what it was called with; it fails on the value ``boom``."""

    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"value": ("ANY", {})},
            "optional": {"ref": ("ANY", {"default": "-"}), "extra": ("ANY", {"default": "-"})},
            "hidden": {},
        }

    async def run(self, context: Any, value: Any = None, ref: Any = "-", extra: Any = "-", **_: Any) -> dict[str, Any]:
        CALLS.append((context.node_id, value, ref))
        if value == "boom":
            raise RuntimeError(f"{context.node_id} cannot read boom")
        return {"outputs": {"out": f"{context.node_id}<{value}|{ref}>"}}


class Source:
    """A source: no input, one value, which a dry run knows as well."""

    RETURN_NAMES = ("value",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"text": ("ANY", {})}, "hidden": {}}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], _scratch_dir: Path) -> dict[str, Any]:
        return {"value": inputs.get("text")}

    async def run(self, context: Any, text: Any = None, **_: Any) -> dict[str, Any]:
        CALLS.append((context.node_id, "ran"))
        return {"outputs": {"value": text}}


class Reader:
    """Passes its data on and says which pass of a loop it ran in (``outside`` when in none)."""

    RETURN_NAMES = ("value", "index")

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"data": ("ANY", {})},
            "optional": {},
            "hidden": {"_loop_state": ("ANY", {}), "_iteration": ("INT", {})},
        }

    async def run(
        self, context: Any, data: Any = None, _loop_state: Any = None, _iteration: Any = "outside", **_: Any
    ) -> dict[str, Any]:
        CALLS.append((context.node_id, _iteration))
        return {"outputs": {"value": data, "index": _iteration}}


class Flaky:
    """Fails on its first, third, fifth ... call."""

    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        FLAKY_CALLS["count"] += 1
        CALLS.append((context.node_id, value))
        if FLAKY_CALLS["count"] % 2 == 1:
            raise RuntimeError("temporary failure")
        return {"outputs": {"out": f"{context.node_id}<{value}>"}}


class Scripted:
    """Returns the next value of ``returns`` on each call."""

    RETURN_NAMES = ("out",)
    returns: list[Any] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        CALLS.append((context.node_id, value))
        return {"outputs": {"out": Scripted.returns.pop(0)}}


class Registry:
    """The stubs above and the real loop, try/catch and counter nodes."""

    STUBS: dict[str, type] = {"step": Step, "source": Source, "reader": Reader, "flaky": Flaky, "scripted": Scripted}

    def __init__(self) -> None:
        self._real = NodeRegistry.create_isolated()

    def get(self, node_type: str) -> type | None:
        return self.STUBS.get(node_type) or self._real.get(node_type)


@pytest.fixture(autouse=True)
def _fresh_records() -> None:
    CALLS.clear()
    FLAKY_CALLS["count"] = 0


def _node(node_id: str, node_type: str, **params: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "position": [0, 0], "params": dict(params)}


def _edge(source: str, output: str, target: str, port: str = "value") -> dict[str, Any]:
    return {
        "id": f"{source}.{output}-{target}.{port}",
        "from": {"node": source, "output": output},
        "to": {"node": target, "input": port},
    }


def _listed(workflow: dict[str, Any], *order: str) -> dict[str, Any]:
    """*workflow* with its node list in *order*."""
    by_id = {node["id"]: node for node in workflow["nodes"]}
    assert sorted(order) == sorted(by_id)
    return {**workflow, "nodes": [by_id[node_id] for node_id in order]}


def _executor(tmp_path: Path) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())


async def _run(tmp_path: Path, workflow: dict[str, Any]) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    result = await _executor(tmp_path).execute(
        "run", workflow, force=True, emit=lambda event, data: events.append((event, data))
    )
    return result, events


async def _dry(tmp_path: Path, workflow: dict[str, Any]) -> dict[str, Any]:
    return await _executor(tmp_path).dry_run("plan", workflow)


def _outputs(result: dict[str, Any], node_id: str) -> dict[str, Any]:
    return result["node_results"][node_id]["outputs"]


def _calls(node_id: str) -> list[tuple[Any, ...]]:
    return [call for call in CALLS if call[0] == node_id]


def _statuses(result: dict[str, Any]) -> dict[str, str]:
    return {node_id: str(entry.get("status")) for node_id, entry in result["node_results"].items()}


def _planned(plan: dict[str, Any]) -> list[str]:
    return [entry["node_id"] for entry in plan["nodes"]]


def _entry(plan: dict[str, Any], node_id: str) -> dict[str, Any]:
    (entry,) = [entry for entry in plan["nodes"] if entry["node_id"] == node_id]
    return entry


# ---------------------------------------------------------------------------
# A source wired into a loop node and into a step inside the loop
# ---------------------------------------------------------------------------


def source_into_foreach_and_body(*, into_body: bool = True) -> dict[str, Any]:
    """``samples`` feeds the loop its items and, with *into_body*, hands the whole list to the step as well."""
    edges = [
        _edge("samples", "value", "loop", "items"),
        _edge("loop", "iteration", "work"),
        _edge("work", "out", "loop", "body_result"),
        _edge("loop", "count", "after"),
    ]
    if into_body:
        edges.insert(2, _edge("samples", "value", "work", "ref"))
    return {
        "nodes": [
            _node("samples", "source", text=["s1", "s2", "s3"]),
            _node("loop", "foreach"),
            _node("work", "step"),
            _node("after", "step"),
        ],
        "edges": edges,
    }


def source_into_while_and_body(*, into_body: bool = True) -> dict[str, Any]:
    edges = [
        _edge("start", "value", "loop", "value"),
        _edge("loop", "iteration", "work"),
        _edge("work", "out", "loop", "body_result"),
    ]
    if into_body:
        edges.insert(2, _edge("start", "value", "work", "ref"))
    return {
        "nodes": [
            _node("start", "source", text=5),
            _node("loop", "while_loop", max_iterations=2),
            _node("work", "step"),
        ],
        "edges": edges,
    }


def state_reader_into_foreach_and_body(*, reverse_edges: bool = False) -> dict[str, Any]:
    """``pick`` declares the hidden loop state; it feeds the loop its items and a step inside the loop."""
    edges = [
        _edge("lst", "value", "pick", "data"),
        _edge("pick", "value", "loop", "items"),
        _edge("loop", "iteration", "work"),
        _edge("pick", "value", "work", "ref"),
        _edge("work", "out", "loop", "body_result"),
    ]
    return {
        "nodes": [
            _node("lst", "source", text=["s1", "s2"]),
            _node("pick", "reader"),
            _node("loop", "foreach"),
            _node("work", "step"),
        ],
        "edges": edges[::-1] if reverse_edges else edges,
    }


def state_reader_into_a_loop_and_a_step_one_loop_deeper(*, reverse_edges: bool = False) -> dict[str, Any]:
    """``pick`` feeds the outer loop its items; the step that reads it as well sits in the loop inside that loop."""
    edges = [
        _edge("lst", "value", "pick", "data"),
        _edge("pick", "value", "samples", "items"),
        _edge("samples", "iteration", "regions", "collect_mode"),
        _edge("regions", "iteration", "call"),
        _edge("pick", "value", "call", "ref"),
        _edge("call", "out", "regions", "body_result"),
        _edge("regions", "results", "samples", "body_result"),
    ]
    return {
        "nodes": [
            _node("lst", "source", text=["s1", "s2"]),
            _node("pick", "reader"),
            _node("samples", "foreach"),
            _node("regions", "foreach", items=["c1"]),
            _node("call", "step"),
        ],
        "edges": edges[::-1] if reverse_edges else edges,
    }


def state_reader_into_a_body_step_and_a_step_outside(*, reverse_edges: bool = False) -> dict[str, Any]:
    """``pick`` feeds a step inside the loop and ``after``, which no loop runs."""
    edges = [
        _edge("lst", "value", "pick", "data"),
        _edge("pick", "value", "work", "ref"),
        _edge("loop", "iteration", "work"),
        _edge("work", "out", "loop", "body_result"),
        _edge("pick", "value", "after"),
    ]
    return {
        "nodes": [
            _node("lst", "source", text=["s1", "s2"]),
            _node("pick", "reader"),
            _node("loop", "foreach", items=["a", "b"]),
            _node("work", "step"),
            _node("after", "step"),
        ],
        "edges": edges[::-1] if reverse_edges else edges,
    }


def list_into_a_reader_and_into_a_step_of_the_loop_around(
    *, reader_feeds_items: bool, reverse_edges: bool = False
) -> dict[str, Any]:
    """``lst`` feeds ``pick`` and ``prep``, a step of the outer loop; ``pick`` feeds a step of the inner loop.

    So the outer loop holds the list and the inner loop holds the reader. ``pick`` also gives the outer loop
    its items, or feeds ``after``, which no loop runs.
    """
    edges = [
        _edge("lst", "value", "pick", "data"),
        _edge("lst", "value", "prep", "ref"),
        _edge("pick", "value", "samples", "items") if reader_feeds_items else _edge("pick", "value", "after"),
        _edge("samples", "iteration", "prep"),
        _edge("prep", "out", "regions", "collect_mode"),
        _edge("regions", "iteration", "call"),
        _edge("pick", "value", "call", "ref"),
        _edge("call", "out", "regions", "body_result"),
        _edge("regions", "results", "samples", "body_result"),
    ]
    nodes = [
        _node("lst", "source", text=["s1", "s2"]),
        _node("pick", "reader"),
        _node("samples", "foreach") if reader_feeds_items else _node("samples", "foreach", items=["a", "b"]),
        _node("prep", "step"),
        _node("regions", "foreach", items=["c1"]),
        _node("call", "step"),
    ]
    if not reader_feeds_items:
        nodes.append(_node("after", "step"))
    return {"nodes": nodes, "edges": edges[::-1] if reverse_edges else edges}


def list_into_a_reader_and_into_a_step_of_the_middle_loop(*, reverse_edges: bool = False) -> dict[str, Any]:
    """Three loops: ``lst`` feeds ``pick`` and ``prep``, a step of the middle loop.

    ``pick`` gives the middle loop its items and feeds a step of the innermost loop, which is listed first.
    The outermost loop runs the middle one, so it is the outermost of the loops that hold the reader.
    """
    edges = [
        _edge("lst", "value", "pick", "data"),
        _edge("lst", "value", "prep", "ref"),
        _edge("pick", "value", "l2", "items"),
        _edge("l1", "iteration", "l2", "collect_mode"),
        _edge("l2", "iteration", "prep"),
        _edge("prep", "out", "l3", "collect_mode"),
        _edge("l3", "iteration", "call"),
        _edge("pick", "value", "call", "ref"),
        _edge("call", "out", "l3", "body_result"),
        _edge("l3", "results", "l2", "body_result"),
        _edge("l2", "results", "l1", "body_result"),
    ]
    return {
        "nodes": [
            _node("lst", "source", text=["s1", "s2"]),
            _node("pick", "reader"),
            _node("l3", "foreach", items=["c1"]),
            _node("l2", "foreach"),
            _node("l1", "foreach", items=["a", "b"]),
            _node("prep", "step"),
            _node("call", "step"),
        ],
        "edges": edges[::-1] if reverse_edges else edges,
    }


def readers_of_an_outer_body_that_feed_the_inner_loop(outer: dict[str, Any], port: str, result: str) -> dict[str, Any]:
    """``first`` and ``second`` are steps of the body of *outer*; ``second`` also feeds a step of the loop inside.

    The inner loop is listed before the control node around it and the edge
    list ends with the link that starts the chain. The inner loop pulls in
    both readers, and being listed first must not make it their owner.
    """
    return {
        "nodes": [
            _node("regions", "foreach", items=["c1"]),
            outer,
            _node("first", "reader"),
            _node("second", "reader"),
            _node("call", "step"),
            _node("beside", "step"),
        ],
        "edges": [
            _edge("regions", "results", outer["id"], result),
            _edge("second", "value", "beside"),
            _edge("call", "out", "regions", "body_result"),
            _edge("regions", "iteration", "call"),
            _edge(outer["id"], port, "regions", "collect_mode"),
            _edge("second", "value", "call", "ref"),
            _edge("first", "value", "second", "data"),
            _edge(outer["id"], port, "first", "data"),
        ],
    }


def source_into_a_loop_in_a_try_branch() -> dict[str, Any]:
    return {
        "nodes": [
            _node("guard", "try_catch", try_input=5),
            _node("samples", "source", text=["s1", "s2"]),
            _node("each", "foreach"),
            _node("work", "step"),
        ],
        "edges": [
            _edge("guard", "try", "each", "max_iterations"),
            _edge("samples", "value", "each", "items"),
            _edge("each", "iteration", "work"),
            _edge("samples", "value", "work", "ref"),
            _edge("work", "out", "each", "body_result"),
            _edge("each", "results", "guard", "_try_result"),
        ],
    }


@pytest.mark.asyncio
async def test_a_list_wired_into_a_foreach_and_into_a_step_inside_it_still_feeds_the_loop(tmp_path: Path) -> None:
    result, _events = await _run(tmp_path / "both", source_into_foreach_and_body())

    assert result["status"] == "completed", result["node_results"]
    whole = "['s1', 's2', 's3']"
    assert _outputs(result, "loop")["results"] == [f"work<s1|{whole}>", f"work<s2|{whole}>", f"work<s3|{whole}>"]
    assert _outputs(result, "loop")["count"] == 3
    assert _calls("after") == [("after", 3, "-")]
    assert _calls("samples") == [("samples", "ran")]
    assert result["node_results"]["samples"]["status"] == "completed"

    CALLS.clear()
    alone, _events = await _run(tmp_path / "items-only", source_into_foreach_and_body(into_body=False))

    assert _outputs(alone, "loop")["results"] == ["work<s1|->", "work<s2|->", "work<s3|->"]
    assert _calls("after") == [("after", 3, "-")]


@pytest.mark.asyncio
async def test_a_value_wired_into_a_while_loop_and_into_a_step_inside_it_starts_the_loop(tmp_path: Path) -> None:
    result, _events = await _run(tmp_path / "both", source_into_while_and_body())

    assert result["status"] == "completed", result["node_results"]
    # The first pass gets the source's value, the second what the body made of it.
    assert _calls("work") == [("work", 5, 5), ("work", "work<5|5>", 5)]
    assert _outputs(result, "loop")["results"] == ["work<5|5>", "work<work<5|5>|5>"]
    assert _outputs(result, "loop")["iterations"] == 2
    assert _calls("start") == [("start", "ran")]

    CALLS.clear()
    alone, _events = await _run(tmp_path / "value-only", source_into_while_and_body(into_body=False))

    assert _calls("work") == [("work", 5, "-"), ("work", "work<5|->", "-")]
    assert _outputs(alone, "loop")["iterations"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("reverse_edges", [False, True], ids=["edges as drawn", "edges reversed"])
async def test_a_state_reader_wired_into_a_loop_and_its_body_runs_beside_the_loop_and_in_every_pass(
    tmp_path: Path, reverse_edges: bool
) -> None:
    result, _events = await _run(tmp_path, state_reader_into_foreach_and_body(reverse_edges=reverse_edges))

    assert result["status"] == "completed", result["node_results"]
    assert _outputs(result, "loop")["results"] == ["work<s1|['s1', 's2']>", "work<s2|['s1', 's2']>"]
    assert _outputs(result, "loop")["count"] == 2
    # Once beside the loop node, which gives the loop its items, and once per pass with the pass's state.
    assert _calls("pick") == [("pick", "outside"), ("pick", 0), ("pick", 1)]


@pytest.mark.asyncio
async def test_a_state_reader_wired_into_a_while_loop_and_its_body_starts_the_loop_and_refreshes_it(
    tmp_path: Path,
) -> None:
    """The loop starts from the reader's value, and takes it again after every pass, as it always did."""
    workflow = {
        "nodes": [
            _node("seed", "source", text=7),
            _node("pick", "reader"),
            _node("loop", "while_loop", max_iterations=2),
            _node("work", "step"),
        ],
        "edges": [
            _edge("seed", "value", "pick", "data"),
            _edge("pick", "value", "loop", "value"),
            _edge("loop", "iteration", "work"),
            _edge("pick", "value", "work", "ref"),
            _edge("work", "out", "loop", "body_result"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert _calls("work") == [("work", 7, 7), ("work", 7, 7)]
    assert _calls("pick") == [("pick", "outside"), ("pick", 0), ("pick", 1)]
    assert _outputs(result, "loop")["results"] == ["work<7|7>", "work<7|7>"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reverse_edges", [False, True], ids=["edges as drawn", "edges reversed"])
async def test_a_state_reader_read_one_loop_deeper_still_gives_the_outer_loop_its_items(
    tmp_path: Path, reverse_edges: bool
) -> None:
    workflow = state_reader_into_a_loop_and_a_step_one_loop_deeper(reverse_edges=reverse_edges)

    result, _events = await _run(tmp_path / "run", workflow)

    assert result["status"] == "completed", result["node_results"]
    whole = "['s1', 's2']"
    assert _outputs(result, "samples")["results"] == [[f"call<c1|{whole}>"], [f"call<c1|{whole}>"]]
    assert _outputs(result, "samples")["count"] == 2
    # The list is there before the reader runs beside the loops, although the inner loop holds the list too.
    assert CALLS[:2] == [("lst", "ran"), ("pick", "outside")]
    assert _calls("call") == [("call", "c1", ["s1", "s2"]), ("call", "c1", ["s1", "s2"])]
    # In the passes it runs in the inner loop, which hands it that loop's pass.
    assert _calls("pick")[1:] == [("pick", 0), ("pick", 0)]

    plan = await _dry(tmp_path / "plan", workflow)

    assert plan["status"] == "dry_run", plan
    assert [entry["node_id"] for entry in plan["nodes"] if "scope" not in entry] == ["lst", "pick", "samples"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reverse_edges", [False, True], ids=["edges as drawn", "edges reversed"])
async def test_a_state_reader_a_step_outside_the_loop_reads_too_runs_there_on_its_input(
    tmp_path: Path, reverse_edges: bool
) -> None:
    workflow = state_reader_into_a_body_step_and_a_step_outside(reverse_edges=reverse_edges)

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert _calls("after") == [("after", ["s1", "s2"], "-")]
    assert CALLS[:2] == [("lst", "ran"), ("pick", "outside")]
    assert _outputs(result, "loop")["results"] == ["work<a|['s1', 's2']>", "work<b|['s1', 's2']>"]
    assert _calls("pick")[1:] == [("pick", 0), ("pick", 1)]


@pytest.mark.asyncio
@pytest.mark.parametrize("reverse_edges", [False, True], ids=["edges as drawn", "edges reversed"])
async def test_a_list_the_outer_loop_holds_still_reaches_the_reader_that_gives_that_loop_its_items(
    tmp_path: Path, reverse_edges: bool
) -> None:
    workflow = list_into_a_reader_and_into_a_step_of_the_loop_around(
        reader_feeds_items=True, reverse_edges=reverse_edges
    )

    result, _events = await _run(tmp_path / "run", workflow)

    assert result["status"] == "completed", result["node_results"]
    whole = "['s1', 's2']"
    assert _outputs(result, "samples")["results"] == [[f"call<c1|{whole}>"], [f"call<c1|{whole}>"]]
    assert _outputs(result, "samples")["count"] == 2
    # The list is there before the reader runs beside the loops, although another loop holds it than the reader.
    assert CALLS[:2] == [("lst", "ran"), ("pick", "outside")]
    assert _calls("prep") == [("prep", "s1", ["s1", "s2"]), ("prep", "s2", ["s1", "s2"])]
    assert _calls("call") == [("call", "c1", ["s1", "s2"]), ("call", "c1", ["s1", "s2"])]
    assert _calls("pick")[1:] == [("pick", 0), ("pick", 0)]

    plan = await _dry(tmp_path / "plan", workflow)

    assert plan["status"] == "dry_run", plan
    assert [entry["node_id"] for entry in plan["nodes"] if "scope" not in entry] == ["lst", "pick", "samples"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reverse_edges", [False, True], ids=["edges as drawn", "edges reversed"])
async def test_a_list_the_outer_loop_holds_still_reaches_the_reader_a_step_outside_the_loops_reads(
    tmp_path: Path, reverse_edges: bool
) -> None:
    workflow = list_into_a_reader_and_into_a_step_of_the_loop_around(
        reader_feeds_items=False, reverse_edges=reverse_edges
    )

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert _calls("after") == [("after", ["s1", "s2"], "-")]
    assert CALLS[:2] == [("lst", "ran"), ("pick", "outside")]
    whole = "['s1', 's2']"
    assert _outputs(result, "samples")["results"] == [[f"call<c1|{whole}>"], [f"call<c1|{whole}>"]]
    assert _calls("prep") == [("prep", "a", ["s1", "s2"]), ("prep", "b", ["s1", "s2"])]
    assert _calls("pick")[1:] == [("pick", 0), ("pick", 0)]


@pytest.mark.asyncio
@pytest.mark.parametrize("reverse_edges", [False, True], ids=["edges as drawn", "edges reversed"])
async def test_a_list_the_middle_of_three_loops_holds_still_reaches_the_reader_that_gives_that_loop_its_items(
    tmp_path: Path, reverse_edges: bool
) -> None:
    workflow = list_into_a_reader_and_into_a_step_of_the_middle_loop(reverse_edges=reverse_edges)

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    whole = "['s1', 's2']"
    per_pass = [[f"call<c1|{whole}>"], [f"call<c1|{whole}>"]]
    assert _outputs(result, "l1")["results"] == [per_pass, per_pass]
    # The outermost loop runs the reader in its passes: it gives the middle loop its items there, not outside.
    assert CALLS[:2] == [("lst", "ran"), ("pick", 0)]
    assert _calls("prep") == [("prep", "s1", ["s1", "s2"]), ("prep", "s2", ["s1", "s2"])] * 2
    assert _calls("call") == [("call", "c1", ["s1", "s2"])] * 4


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("outer", "port", "result", "handed_back"),
    [
        (
            _node("samples", "foreach", items=["a", "b"]),
            "iteration",
            "body_result",
            ("results", [["call<c1|a>"], ["call<c1|b>"]]),
        ),
        (_node("guard", "try_catch", try_input="t"), "try", "_try_result", ("output", ["call<c1|t>"])),
    ],
    ids=["in a loop", "in a try branch"],
)
async def test_a_step_of_an_outer_body_the_inner_loop_pulled_in_is_not_taken_out_of_that_body(
    tmp_path: Path, outer: dict[str, Any], port: str, result: str, handed_back: tuple[str, Any]
) -> None:
    """``first`` reads the control node around the loops, so it cannot run before that node: the run is not a cycle."""
    workflow = readers_of_an_outer_body_that_feed_the_inner_loop(outer, port, result)

    plan = build_execution_plan(workflow, {}, Registry())
    ran, _events = await _run(tmp_path, workflow)

    assert {"first", "second"} <= plan.loop_bodies["regions"]
    assert "first" not in plan.nodes
    assert ran["status"] == "completed", ran.get("error")
    output, value = handed_back
    assert _outputs(ran, outer["id"])[output] == value


@pytest.mark.asyncio
async def test_a_loop_in_a_try_branch_gets_the_list_a_step_inside_it_reads_too(tmp_path: Path) -> None:
    result, _events = await _run(tmp_path, source_into_a_loop_in_a_try_branch())

    assert result["status"] == "completed", result["node_results"]
    assert _outputs(result, "guard")["output"] == ["work<s1|['s1', 's2']>", "work<s2|['s1', 's2']>"]
    assert _outputs(result, "guard")["succeeded"] is True


@pytest.mark.asyncio
async def test_the_dry_run_lists_such_a_source_outside_the_loop_and_the_loop_with_its_items(tmp_path: Path) -> None:
    plan = await _dry(tmp_path, source_into_foreach_and_body())

    assert plan["status"] == "dry_run", plan
    assert "scope" not in _entry(plan, "samples")
    assert _entry(plan, "loop")["inputs"]["items"] == ["s1", "s2", "s3"]
    assert _entry(plan, "work")["scope"] == "loop_body"
    assert _entry(plan, "work")["inputs"]["ref"] == ["s1", "s2", "s3"]


@pytest.mark.asyncio
async def test_a_source_only_a_step_in_the_loop_reads_still_runs_in_every_pass(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("loop", "foreach", items=["a", "b"]), _node("ref", "source", text="hg38"), _node("work", "step")],
        "edges": [
            _edge("loop", "iteration", "work"),
            _edge("ref", "value", "work", "ref"),
            _edge("work", "out", "loop", "body_result"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert _outputs(result, "loop")["results"] == ["work<a|hg38>", "work<b|hg38>"]
    assert _calls("ref") == [("ref", "ran"), ("ref", "ran")]


@pytest.mark.asyncio
async def test_a_source_wired_into_a_step_and_into_the_loop_s_result_stays_the_result_of_every_pass(
    tmp_path: Path,
) -> None:
    """A link into the result input hands a result back; it is no input the loop starts from."""
    workflow = {
        "nodes": [_node("const", "source", text="K"), _node("loop", "foreach", items=["a", "b"]), _node("work", "step")],
        "edges": [
            _edge("loop", "iteration", "work"),
            _edge("const", "value", "work", "ref"),
            _edge("const", "value", "loop", "body_result"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert _outputs(result, "loop")["results"] == ["K", "K"]
    assert _calls("work") == [("work", "a", "K"), ("work", "b", "K")]
    assert _calls("const") == [("const", "ran"), ("const", "ran")]
    assert "const" not in result["node_results"]


@pytest.mark.asyncio
async def test_a_state_reader_that_only_hands_the_result_back_does_not_run_beside_the_loop(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("lst", "source", text=["s1", "s2"]),
            _node("pick", "reader"),
            _node("loop", "foreach", items=["a", "b"]),
            _node("work", "step"),
        ],
        "edges": [
            _edge("lst", "value", "pick", "data"),
            _edge("loop", "iteration", "work"),
            _edge("pick", "index", "work", "ref"),
            _edge("pick", "index", "loop", "body_result"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert _outputs(result, "loop")["results"] == [0, 1]
    assert _calls("pick") == [("pick", 0), ("pick", 1)]
    assert _calls("work") == [("work", "a", 0), ("work", "b", 1)]


# ---------------------------------------------------------------------------
# The loop's state inside a try/catch in the loop
# ---------------------------------------------------------------------------


def _guarded_counter(loop: dict[str, Any], operation: str) -> dict[str, Any]:
    """``total`` counts in the try branch of ``guard``, which runs once per pass of *loop*."""
    return {
        "nodes": [
            loop,
            _node("guard", "try_catch"),
            _node("total", "counter_accumulator", operation=operation, initial_value=0),
        ],
        "edges": [
            _edge("loop", "iteration", "guard", "try_input"),
            _edge("guard", "try", "total", "operand"),
            _edge("total", "value", "guard", "_try_result"),
            _edge("guard", "output", "loop", "body_result"),
        ],
    }


def _bare_counter(loop: dict[str, Any], operation: str) -> dict[str, Any]:
    return {
        "nodes": [loop, _node("total", "counter_accumulator", operation=operation, initial_value=0)],
        "edges": [_edge("loop", "iteration", "total", "operand"), _edge("total", "value", "loop", "body_result")],
    }


@pytest.mark.asyncio
async def test_a_counter_in_a_try_branch_in_a_foreach_keeps_its_running_total(tmp_path: Path) -> None:
    bare, _events = await _run(tmp_path / "bare", _bare_counter(_node("loop", "foreach", items=[1, 2, 3]), "add"))
    guarded, _events = await _run(
        tmp_path / "guarded", _guarded_counter(_node("loop", "foreach", items=[1, 2, 3]), "add")
    )

    assert _outputs(bare, "loop")["results"] == [1, 3, 6]
    assert guarded["status"] == "completed", guarded["node_results"]
    assert _outputs(guarded, "loop")["results"] == [1, 3, 6]


@pytest.mark.asyncio
async def test_a_counter_in_a_catch_branch_in_a_foreach_counts_the_failures(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("loop", "foreach", items=[1, 2, 3]),
            _node("guard", "try_catch", retry_delay=0),
            _node("bad", "step", value="boom"),
            _node("cnt", "counter_accumulator", operation="increment", initial_value=0),
        ],
        "edges": [
            _edge("loop", "iteration", "guard", "try_input"),
            _edge("guard", "try", "bad", "ref"),
            _edge("bad", "out", "guard", "_try_result"),
            _edge("guard", "catch", "cnt", "operand"),
            _edge("cnt", "value", "guard", "_catch_result"),
            _edge("guard", "output", "loop", "body_result"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert _outputs(result, "loop")["results"] == [1, 2, 3]


@pytest.mark.asyncio
async def test_a_counter_in_a_try_branch_in_a_while_loop_counts_the_passes(tmp_path: Path) -> None:
    def loop() -> dict[str, Any]:
        return _node("loop", "while_loop", value=1, max_iterations=3)

    bare, _events = await _run(tmp_path / "bare", _bare_counter(loop(), "increment"))
    guarded, _events = await _run(tmp_path / "guarded", _guarded_counter(loop(), "increment"))

    assert _outputs(bare, "loop")["results"] == [1, 2, 3]
    assert guarded["status"] == "completed", guarded["node_results"]
    assert _outputs(guarded, "loop")["results"] == [1, 2, 3]


@pytest.mark.asyncio
async def test_a_step_in_a_try_branch_in_a_loop_gets_the_pass_number(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("loop", "foreach", items=["a", "b"]), _node("guard", "try_catch"), _node("r", "reader")],
        "edges": [
            _edge("loop", "iteration", "guard", "try_input"),
            _edge("guard", "try", "r", "data"),
            _edge("r", "index", "guard", "_try_result"),
            _edge("guard", "output", "loop", "body_result"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert _outputs(result, "loop")["results"] == [0, 1]


@pytest.mark.asyncio
async def test_a_counter_two_try_catch_nodes_deep_in_a_loop_keeps_its_running_total(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("loop", "foreach", items=[1, 2, 3]),
            _node("outer_guard", "try_catch"),
            _node("inner_guard", "try_catch"),
            _node("total", "counter_accumulator", operation="add", initial_value=0),
        ],
        "edges": [
            _edge("loop", "iteration", "outer_guard", "try_input"),
            _edge("outer_guard", "try", "inner_guard", "try_input"),
            _edge("inner_guard", "try", "total", "operand"),
            _edge("total", "value", "inner_guard", "_try_result"),
            _edge("inner_guard", "output", "outer_guard", "_try_result"),
            _edge("outer_guard", "output", "loop", "body_result"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert _outputs(result, "loop")["results"] == [1, 3, 6]


@pytest.mark.asyncio
async def test_a_try_catch_outside_any_loop_hands_its_branch_no_pass_number(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("guard", "try_catch", try_input="x"), _node("r", "reader")],
        "edges": [_edge("guard", "try", "r", "data"), _edge("r", "index", "guard", "_try_result")],
    }

    result, _events = await _run(tmp_path, workflow)

    assert _outputs(result, "guard")["output"] == "outside"


@pytest.mark.asyncio
async def test_a_loop_in_a_try_branch_in_a_loop_keeps_a_state_of_its_own(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("outer", "foreach", items=["a", "b"]),
            _node("guard", "try_catch"),
            _node("each", "foreach", items=[1, 2, 3]),
            _node("total", "counter_accumulator", operation="add", initial_value=0),
        ],
        "edges": [
            _edge("outer", "iteration", "guard", "try_input"),
            # Any text that is neither "concat" nor "merge" collects the passes as a list.
            _edge("guard", "try", "each", "collect_mode"),
            _edge("each", "iteration", "total", "operand"),
            _edge("total", "value", "each", "body_result"),
            _edge("each", "results", "guard", "_try_result"),
            _edge("guard", "output", "outer", "body_result"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    # The inner loop starts counting again in every pass of the outer one.
    assert _outputs(result, "outer")["results"] == [[1, 3, 6], [1, 3, 6]]


@pytest.mark.asyncio
async def test_a_retried_try_branch_keeps_what_its_failed_attempt_wrote_into_the_loop_state(tmp_path: Path) -> None:
    """An attempt is a run of the branch: the counter counts the attempt that failed after it as well."""
    workflow = {
        "nodes": [
            _node("loop", "foreach", items=[1, 2, 3]),
            _node("guard", "try_catch", max_retries=1, retry_delay=0),
            _node("total", "counter_accumulator", operation="add", initial_value=0),
            _node("fl", "flaky"),
        ],
        "edges": [
            _edge("loop", "iteration", "guard", "try_input"),
            _edge("guard", "try", "total", "operand"),
            _edge("total", "value", "fl"),
            _edge("fl", "out", "guard", "_try_result"),
            _edge("guard", "output", "loop", "body_result"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert [value for _node_id, value in _calls("fl")] == [1, 2, 4, 6, 9, 12]
    assert _outputs(result, "loop")["results"] == ["fl<2>", "fl<6>", "fl<12>"]


# ---------------------------------------------------------------------------
# A loop or try/catch inside a loop whose inner step reads a value of the body around it
# ---------------------------------------------------------------------------


def nested_loop_with_hand_backs() -> dict[str, Any]:
    """For each sample: prep; for each region: call(region, prep). Both loops are handed their result."""
    return {
        "nodes": [
            _node("samples", "foreach", items=["s1", "s2"]),
            _node("prep", "step"),
            _node("regions", "foreach", items=["chr1", "chr2"]),
            _node("call", "step"),
            _node("after", "step"),
        ],
        "edges": [
            _edge("samples", "iteration", "prep"),
            _edge("regions", "iteration", "call"),
            _edge("prep", "out", "call", "ref"),
            _edge("call", "out", "regions", "body_result"),
            _edge("regions", "results", "samples", "body_result"),
            _edge("samples", "results", "after"),
        ],
    }


def nested_loop_as_drawn() -> dict[str, Any]:
    """The form the canvas draws: the inner loop is fed from the outer body and no link hands a result back."""
    return {
        "nodes": [
            _node("samples", "foreach", items=[["chr1", "chr2"], ["chr3"]]),
            _node("prep", "step"),
            _node("regions", "foreach"),
            _node("call", "step"),
            _node("after", "step"),
        ],
        "edges": [
            _edge("samples", "iteration", "prep"),
            _edge("samples", "iteration", "regions", "items"),
            _edge("regions", "iteration", "call"),
            _edge("prep", "out", "call", "ref"),
            _edge("samples", "results", "after"),
        ],
    }


def three_loops_with_hand_backs() -> dict[str, Any]:
    return {
        "nodes": [
            _node("l1", "foreach", items=["s1", "s2"]),
            _node("l2", "foreach", items=["r1"]),
            _node("l3", "foreach", items=["t1", "t2"]),
            _node("prep", "step"),
            _node("call", "step"),
        ],
        "edges": [
            _edge("l1", "iteration", "prep"),
            _edge("l2", "iteration", "l3", "collect_mode"),
            _edge("l3", "iteration", "call"),
            _edge("prep", "out", "call", "ref"),
            _edge("call", "out", "l3", "body_result"),
            _edge("l3", "results", "l2", "body_result"),
            _edge("l2", "results", "l1", "body_result"),
        ],
    }


def foreach_in_a_parallel_for() -> dict[str, Any]:
    return {
        "nodes": [
            _node("fan", "parallel_for", items=["s1", "s2"], max_concurrency=1),
            _node("each", "foreach", items=["r1", "r2"]),
            _node("prep", "step"),
            _node("call", "step"),
        ],
        "edges": [
            _edge("fan", "iteration", "prep"),
            _edge("each", "iteration", "call"),
            _edge("prep", "out", "call", "ref"),
            _edge("call", "out", "each", "body_result"),
            _edge("each", "results", "fan", "_parallel_results"),
        ],
    }


def try_catch_in_a_loop_reading_the_body() -> dict[str, Any]:
    return {
        "nodes": [
            _node("loop", "foreach", items=["a", "b"]),
            _node("prep", "step"),
            _node("guard", "try_catch"),
            _node("risky", "step"),
        ],
        "edges": [
            _edge("loop", "iteration", "prep"),
            _edge("loop", "iteration", "guard", "try_input"),
            _edge("guard", "try", "risky"),
            _edge("prep", "out", "risky", "ref"),
            _edge("risky", "out", "guard", "_try_result"),
            _edge("guard", "output", "loop", "body_result"),
        ],
    }


def loop_in_a_try_branch_reading_the_branch() -> dict[str, Any]:
    return {
        "nodes": [
            _node("guard", "try_catch", try_input="x"),
            _node("fetch", "step"),
            _node("each", "foreach", items=["r1", "r2"]),
            _node("work", "step"),
        ],
        "edges": [
            _edge("guard", "try", "fetch"),
            _edge("each", "iteration", "work"),
            _edge("fetch", "out", "work", "ref"),
            _edge("work", "out", "each", "body_result"),
            _edge("each", "results", "guard", "_try_result"),
        ],
    }


def outer_step_feeding_only_an_inner_body() -> dict[str, Any]:
    """``index`` is outside both loops and only ``call``, a step of the inner loop, reads it."""
    return {
        "nodes": [
            _node("samples", "foreach", items=[5]),
            _node("regions", "foreach", items=["chr1", "chr2"]),
            _node("call", "step"),
            _node("after", "step"),
            _node("src", "source", text="raw"),
            _node("index", "step"),
        ],
        "edges": [
            _edge("samples", "iteration", "regions", "max_iterations"),
            _edge("regions", "iteration", "call"),
            _edge("src", "value", "index"),
            _edge("index", "out", "call", "ref"),
            _edge("call", "out", "regions", "body_result"),
            _edge("regions", "results", "samples", "body_result"),
            _edge("samples", "count", "after"),
        ],
    }


def cycle_through_a_nested_body() -> dict[str, Any]:
    """``x`` needs the inner loop's results, and the inner loop's body needs ``x``."""
    return {
        "nodes": [
            _node("samples", "foreach", items=["s1"]),
            _node("prep", "step"),
            _node("regions", "foreach", items=["chr1"]),
            _node("call", "step"),
            _node("x", "step"),
        ],
        "edges": [
            _edge("samples", "iteration", "prep"),
            _edge("regions", "iteration", "call"),
            _edge("prep", "out", "call", "ref"),
            _edge("call", "out", "regions", "body_result"),
            _edge("regions", "results", "x"),
            _edge("prep", "out", "x", "ref"),
            _edge("x", "out", "call", "extra"),
            _edge("x", "out", "samples", "body_result"),
        ],
    }


def two_loops_claiming_each_other() -> dict[str, Any]:
    """``call`` hands its result to both loops, so each loop is behind a step of the other."""
    workflow = nested_loop_with_hand_backs()
    workflow["edges"] = [
        _edge("call", "out", "samples", "body_result") if edge["id"] == "regions.results-samples.body_result" else edge
        for edge in workflow["edges"]
    ]
    return workflow


def three_loops_as_drawn() -> dict[str, Any]:
    """Three levels in the form the canvas draws: each loop starts the next, no link hands a result back."""
    return {
        "nodes": [
            _node("l1", "foreach", items=["s1", "s2"]),
            _node("l2", "foreach", items=["r1"]),
            _node("l3", "foreach", items=["t1", "t2"]),
            _node("prep", "step"),
            _node("call", "step"),
            _node("after", "step"),
        ],
        "edges": [
            _edge("l1", "iteration", "prep"),
            _edge("l1", "iteration", "l2", "collect_mode"),
            _edge("l2", "iteration", "l3", "collect_mode"),
            _edge("l3", "iteration", "call"),
            _edge("prep", "out", "call", "ref"),
            _edge("l1", "results", "after"),
        ],
    }


NODE_ORDERS_NESTED = {
    "prep first": ("samples", "prep", "regions", "call", "after"),
    "inner loop first": ("samples", "regions", "call", "prep", "after"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("order", NODE_ORDERS_NESTED.values(), ids=NODE_ORDERS_NESTED.keys())
async def test_a_step_of_an_inner_loop_reads_a_value_of_the_loop_around_it(tmp_path: Path, order: tuple[str, ...]) -> None:
    workflow = _listed(nested_loop_with_hand_backs(), *order)

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    nested = [
        ["call<chr1|prep<s1|->>", "call<chr2|prep<s1|->>"],
        ["call<chr1|prep<s2|->>", "call<chr2|prep<s2|->>"],
    ]
    assert _outputs(result, "samples")["results"] == nested
    assert [call for call in CALLS if call[0] in ("prep", "call")] == [
        ("prep", "s1", "-"),
        ("call", "chr1", "prep<s1|->"),
        ("call", "chr2", "prep<s1|->"),
        ("prep", "s2", "-"),
        ("call", "chr1", "prep<s2|->"),
        ("call", "chr2", "prep<s2|->"),
    ]
    assert _calls("after") == [("after", nested, "-")]
    starts = [data["scoped_id"] for event, data in events if event == "node_start" and data.get("node_id") == "call"]
    assert starts == [
        "samples@0001/regions@0001/call",
        "samples@0001/regions@0002/call",
        "samples@0002/regions@0001/call",
        "samples@0002/regions@0002/call",
    ]

    plan = await _dry(tmp_path / "dry", workflow)

    assert plan["status"] == "dry_run", plan
    assert sorted(_planned(plan)) == ["after", "call", "prep", "regions", "samples"]
    assert {node_id: _entry(plan, node_id).get("scope") for node_id in ("prep", "regions", "call")} == {
        "prep": "loop_body",
        "regions": "loop_body",
        "call": "loop_body",
    }


@pytest.mark.asyncio
async def test_a_nested_loop_as_the_canvas_draws_it_hands_back_one_entry_per_pass(tmp_path: Path) -> None:
    workflow = nested_loop_as_drawn()

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    first, second = "prep<['chr1', 'chr2']|->", "prep<['chr3']|->"
    assert _calls("call") == [("call", "chr1", first), ("call", "chr2", first), ("call", "chr3", second)]
    # Without a result link a pass hands back the outputs of its last step, here the inner loop.
    assert [entry["results"] for entry in _outputs(result, "samples")["results"]] == [
        [f"call<chr1|{first}>", f"call<chr2|{first}>"],
        [f"call<chr3|{second}>"],
    ]
    assert result["node_results"]["after"]["status"] == "completed"
    assert "skipped" not in _statuses(result).values()

    plan = await _dry(tmp_path / "dry", workflow)

    assert _planned(plan).count("call") == 1


@pytest.mark.asyncio
async def test_three_loops_inside_each_other_hand_their_results_up(tmp_path: Path) -> None:
    result, _events = await _run(tmp_path, three_loops_with_hand_backs())

    assert result["status"] == "completed", result["node_results"]
    assert _outputs(result, "l1")["results"] == [
        [["call<t1|prep<s1|->>", "call<t2|prep<s1|->>"]],
        [["call<t1|prep<s2|->>", "call<t2|prep<s2|->>"]],
    ]


@pytest.mark.asyncio
async def test_a_foreach_in_a_parallel_for_reads_a_value_of_the_parallel_pass(tmp_path: Path) -> None:
    result, _events = await _run(tmp_path, foreach_in_a_parallel_for())

    assert result["status"] == "completed", result["node_results"]
    assert _outputs(result, "fan")["results"] == [
        ["call<r1|prep<s1|->>", "call<r2|prep<s1|->>"],
        ["call<r1|prep<s2|->>", "call<r2|prep<s2|->>"],
    ]


@pytest.mark.asyncio
async def test_a_step_in_a_try_branch_in_a_loop_reads_a_value_of_the_pass(tmp_path: Path) -> None:
    result, _events = await _run(tmp_path, try_catch_in_a_loop_reading_the_body())

    assert result["status"] == "completed", result["node_results"]
    assert _outputs(result, "loop")["results"] == ["risky<a|prep<a|->>", "risky<b|prep<b|->>"]


@pytest.mark.asyncio
async def test_a_step_of_a_loop_in_a_try_branch_reads_a_value_of_the_branch(tmp_path: Path) -> None:
    result, _events = await _run(tmp_path, loop_in_a_try_branch_reading_the_branch())

    assert result["status"] == "completed", result["node_results"]
    assert _outputs(result, "guard")["output"] == ["work<r1|fetch<x|->>", "work<r2|fetch<x|->>"]
    assert _outputs(result, "guard")["succeeded"] is True


NODE_ORDERS_OUTER_STEP = {
    "provider last": ("samples", "regions", "call", "after", "src", "index"),
    "provider first": ("src", "index", "samples", "regions", "call", "after"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("order", NODE_ORDERS_OUTER_STEP.values(), ids=NODE_ORDERS_OUTER_STEP.keys())
async def test_a_step_outside_the_loops_that_only_an_inner_step_reads_runs_first(
    tmp_path: Path, order: tuple[str, ...]
) -> None:
    workflow = _listed(outer_step_feeding_only_an_inner_body(), *order)

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert _calls("call") == [("call", "chr1", "index<raw|->"), ("call", "chr2", "index<raw|->")]
    ran = [call[0] for call in CALLS]
    assert ran.index("index") < ran.index("call")
    assert _outputs(result, "samples")["results"] == [["call<chr1|index<raw|->>", "call<chr2|index<raw|->>"]]
    assert "index" in build_execution_plan(workflow, {}, Registry()).upstream_of["samples"]


@pytest.mark.asyncio
async def test_a_cycle_through_a_nested_body_fails_the_run_and_the_dry_run_says_so(tmp_path: Path) -> None:
    workflow = cycle_through_a_nested_body()

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "failed"
    error = str(result["node_results"]["samples"]["error"])
    assert "Cycle detected" in error
    assert "'regions'" in error and "'x'" in error
    assert _calls("call") == []

    plan = await _dry(tmp_path / "dry", workflow)

    assert plan["status"] == "failed", plan
    assert "samples" in plan["error"] and "Cycle detected" in plan["error"]


@pytest.mark.asyncio
async def test_two_loops_that_claim_each_other_s_step_still_fail_the_run(tmp_path: Path) -> None:
    result, _events = await _run(tmp_path, two_loops_claiming_each_other())

    assert result["status"] == "failed"
    assert "Cycle detected" in str(result.get("error")) + str(
        [entry.get("error") for entry in result.get("node_results", {}).values()]
    )
    assert _calls("call") == []


NODE_ORDERS_THREE = {
    "loops first": ("l1", "l2", "l3", "prep", "call", "after"),
    "steps first": ("prep", "call", "l1", "l2", "l3", "after"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("order", NODE_ORDERS_THREE.values(), ids=NODE_ORDERS_THREE.keys())
async def test_three_loops_as_the_canvas_draws_them_hand_back_the_nested_results(
    tmp_path: Path, order: tuple[str, ...]
) -> None:
    workflow = _listed(three_loops_as_drawn(), *order)

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert [call for call in CALLS if call[0] in ("prep", "call")] == [
        ("prep", "s1", "-"),
        ("call", "t1", "prep<s1|->"),
        ("call", "t2", "prep<s1|->"),
        ("prep", "s2", "-"),
        ("call", "t1", "prep<s2|->"),
        ("call", "t2", "prep<s2|->"),
    ]
    handed_back = _outputs(result, "l1")["results"]
    assert len(handed_back) == 2
    for sample, entry in zip(("s1", "s2"), handed_back, strict=True):
        assert entry["results"][0]["results"] == [f"call<t1|prep<{sample}|->>", f"call<t2|prep<{sample}|->>"]
    assert result["node_results"]["after"]["status"] == "completed"
    assert "skipped" not in _statuses(result).values()

    plan = await _dry(tmp_path / "dry", workflow)

    assert _planned(plan).count("call") == 1


# ---------------------------------------------------------------------------
# A While loop whose passes return None
# ---------------------------------------------------------------------------


def two_passes_of(work: str, *more: dict[str, Any], edges: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    """A While loop of two passes over a *work* step whose output is the result; ``after`` reads the results."""
    return {
        "nodes": [
            _node("loop", "while_loop", condition_mode="boolean_is_true", condition=True, value="v", max_iterations=2),
            _node("work", work),
            *more,
            _node("after", "step"),
        ],
        "edges": [
            _edge("loop", "iteration", "work"),
            _edge("work", "out", "loop", "body_result"),
            _edge("loop", "results", "after"),
            *edges,
        ],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("returned", [[None, None], ["x", None], [None, "x"]], ids=str)
async def test_a_while_loop_keeps_a_pass_that_returned_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, returned: list[Any]
) -> None:
    monkeypatch.setattr(Scripted, "returns", list(returned))

    result, _events = await _run(tmp_path, two_passes_of("scripted"))

    loop = result["node_results"]["loop"]
    assert loop["outputs"]["results"] == returned
    assert loop["outputs"]["iterations"] == 2
    assert "results" not in loop.get("inactive_outputs", [])
    assert _calls("after") == [("after", returned, "-")]


@pytest.mark.asyncio
async def test_a_while_loop_that_breaks_keeps_the_none_of_the_pass_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Scripted, "returns", [None, "stop"])
    leave = _node("leave", "break_continue", action="break")
    workflow = two_passes_of("scripted", leave, edges=(_edge("work", "out", "leave", "condition"),))

    result, _events = await _run(tmp_path, workflow)

    assert _outputs(result, "loop")["results"] == [None]
    assert _calls("after") == [("after", [None], "-")]


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["continue", "empty link"])
async def test_a_while_loop_whose_passes_have_no_result_leaves_its_results_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    monkeypatch.setattr(Scripted, "returns", ["x", "y"])
    workflow = two_passes_of("scripted")
    if why == "continue":
        workflow["nodes"].append(_node("next", "break_continue", action="continue"))
        workflow["edges"].append(_edge("work", "out", "next", "value"))
    else:
        # The result comes from the side of a condition that is not taken.
        workflow["nodes"].append(_node("branch", "if_condition", condition_mode="boolean", compare_to=""))
        workflow["edges"][1:2] = [_edge("work", "out", "branch"), _edge("branch", "false", "loop", "body_result")]

    result, _events = await _run(tmp_path, workflow)

    loop = result["node_results"]["loop"]
    assert loop["outputs"]["results"] == []
    assert "results" in loop["inactive_outputs"]
    assert _statuses(result)["after"] == "skipped"


# ---------------------------------------------------------------------------
# A Parallel For whose passes return None, fail, or have no result
# ---------------------------------------------------------------------------


def parallel_over(items: list[Any], work_type: str) -> dict[str, Any]:
    return {
        "nodes": [_node("loop", "parallel_for", items=items, max_concurrency=1), _node("work", work_type)],
        "edges": [_edge("loop", "iteration", "work"), _edge("work", "out", "loop", "_parallel_results")],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("returned", [[None, None], ["x", None], ["x", "y"]], ids=str)
async def test_a_parallel_for_counts_a_pass_that_returned_none_as_completed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, returned: list[Any]
) -> None:
    monkeypatch.setattr(Scripted, "returns", list(returned))

    result, _events = await _run(tmp_path, parallel_over(["a", "b"], "scripted"))

    outputs = _outputs(result, "loop")
    assert (outputs["completed_count"], outputs["all_succeeded"]) == (2, True)


@pytest.mark.asyncio
async def test_a_parallel_for_does_not_count_a_failed_pass_as_completed(tmp_path: Path) -> None:
    result, _events = await _run(tmp_path, parallel_over(["a", "boom", "c"], "step"))

    outputs = _outputs(result, "loop")
    assert (outputs["completed_count"], outputs["all_succeeded"]) == (2, False)


@pytest.mark.asyncio
async def test_a_pass_without_a_result_is_no_failure_and_not_counted(tmp_path: Path) -> None:
    """Its result comes from the side of a condition that was not taken."""
    workflow = parallel_over([True, False], "if_condition")
    workflow["nodes"][1]["params"] = {"condition_mode": "boolean", "compare_to": ""}
    workflow["edges"] = [_edge("loop", "iteration", "work"), _edge("work", "true", "loop", "_parallel_results")]

    result, _events = await _run(tmp_path, workflow)

    outputs = _outputs(result, "loop")
    assert len(outputs["results"]) == 1
    assert (outputs["completed_count"], outputs["all_succeeded"]) == (1, True)
