"""The passes a Parallel For runs side by side share the machine's cores.

A step's threads are raised to the cores of the machine. In a Parallel For
several passes run at once, so each of their steps is raised to its share.
Everywhere else a step runs with all of them, and the share is never part of
what a stored result is found by.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.control_flow import planned_passes
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry

CALLS: list[tuple[str, Any, int]] = []


class Tool:
    """A tool with a threads setting: it records what it ran on and returns the threads it was given."""

    RETURN_NAMES = ("threads",)
    RETURN_TYPES = ("INT",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {"threads": ("INT", {"default": 1})}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, threads: int = 1, **_: Any) -> dict[str, Any]:
        CALLS.append((context.node_id, value, threads))
        return {"outputs": {"threads": threads}}


class Source:
    """Hands on its value, which a dry run does not know."""

    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"value": ("ANY", {})}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        return {"outputs": {"out": value}}


class PlannedSource(Source):
    """Hands on its value, which a dry run knows too."""

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], _scratch_dir: Path) -> dict[str, Any]:
        return {"out": inputs.get("value")}


class Registry:
    """The stubs above and the real control nodes."""

    STUBS: dict[str, type] = {"tool": Tool, "source": Source, "planned_source": PlannedSource}

    def __init__(self) -> None:
        self._real = NodeRegistry.create_isolated()

    def get(self, node_type: str) -> type | None:
        return self.STUBS.get(node_type) or self._real.get(node_type)


@pytest.fixture(autouse=True)
def _eight_cores(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_MAX_THREADS", "8")
    CALLS.clear()


def _node(node_id: str, node_type: str, **inputs: Any) -> dict[str, Any]:
    values = {name: {"value": value} for name, value in inputs.items()}
    return {"id": node_id, "type": node_type, "params": {}, "inputs": values}


def _edge(source: str, output: str, target: str, port: str = "value") -> dict[str, Any]:
    return {"from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


def _subgraph(node_id: str, inner: dict[str, Any], port_in: str, port_out: str, **inputs: Any) -> dict[str, Any]:
    """A subgraph with the ports ``sample`` and ``result``, given as ``inner node.slot``."""

    def port(name: str, target: str) -> dict[str, str]:
        inner_id, slot = target.split(".")
        return {"name": name, "innerNodeId": inner_id, "innerSlot": slot}

    node = _node(node_id, "subgraph", **inputs)
    node["params"] = {
        "workflow": inner,
        "input_ports": [port("sample", port_in)],
        "output_ports": [port("result", port_out)],
    }
    return node


def _fan(items: Any, **inputs: Any) -> dict[str, Any]:
    """``fan``, a Parallel For over *items* that runs ``tool``."""
    return {
        "nodes": [_node("fan", "parallel_for", items=items, **inputs), _node("tool", "tool")],
        "edges": [_edge("fan", "iteration", "tool"), _edge("tool", "threads", "fan", "_parallel_results")],
    }


def _fan_over_subgraph(items: Any, **inputs: Any) -> dict[str, Any]:
    """``fan``, a Parallel For over *items* that runs ``beside`` and the subgraph ``sub`` with ``tool`` in it."""
    inner = {"nodes": [_node("tool", "tool")], "edges": []}
    return {
        "nodes": [
            _node("fan", "parallel_for", items=items, **inputs),
            _node("beside", "tool"),
            _subgraph("sub", inner, "tool.value", "tool.threads"),
        ],
        "edges": [
            _edge("fan", "iteration", "beside"),
            _edge("fan", "iteration", "sub", "sample"),
            _edge("sub", "result", "fan", "_parallel_results"),
        ],
    }


def _executor(tmp_path: Path) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())


async def _run(tmp_path: Path, workflow: dict[str, Any], *, run_id: str = "run", force: bool = True) -> dict[str, Any]:
    result = await _executor(tmp_path).execute(run_id, workflow, force=force)
    assert result["status"] == "completed", result["node_results"]
    return result


async def _planned_threads(tmp_path: Path, workflow: dict[str, Any]) -> dict[str, Any]:
    plan = await _executor(tmp_path).dry_run("plan", workflow)
    assert plan["status"] == "dry_run", plan
    return {entry["node_id"]: entry["params"]["threads"] for entry in plan["nodes"] if "threads" in entry["params"]}


def _threads(node_id: str) -> set[int]:
    return {threads for called, _value, threads in CALLS if called == node_id}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "items, max_concurrency, own, expected",
    [
        (4, 4, 1, 2),
        (2, 4, 1, 4),  # only two passes to run
        (6, 16, 1, 1),
        (16, 16, 1, 1),  # more passes than cores
        (4, 3, 1, 2),
        (4, 1, 1, 8),
        (1, 4, 1, 8),
        (4, 4, 3, 3),  # a value above the share is kept
        (4, 4, 12, 12),
    ],
)
async def test_a_step_gets_its_share_of_the_cores(
    tmp_path: Path, items: int, max_concurrency: int, own: int, expected: int
) -> None:
    workflow = _fan([f"s{number}" for number in range(items)], max_concurrency=max_concurrency)
    workflow["nodes"][1]["inputs"]["threads"] = {"value": own}

    await _run(tmp_path, workflow)

    assert [threads for _node_id, _value, threads in CALLS] == [expected] * items


@pytest.mark.asyncio
async def test_the_share_is_by_chunk_not_by_item(tmp_path: Path) -> None:
    await _run(tmp_path, _fan(["a", "b", "c", "d"], max_concurrency=4, chunk_size=2))

    assert _threads("tool") == {4}


@pytest.mark.asyncio
async def test_a_parallel_for_in_a_parallel_for_shares_further_and_the_step_behind_gets_all(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("outer", "parallel_for", items=[["a", "b"], ["c", "d"]], max_concurrency=2),
            _node("inner", "parallel_for", max_concurrency=2),
            _node("tool", "tool"),
            _node("behind", "tool"),
        ],
        "edges": [
            _edge("outer", "iteration", "inner", "items"),
            _edge("inner", "iteration", "tool"),
            _edge("tool", "threads", "inner", "_parallel_results"),
            _edge("inner", "results", "outer", "_parallel_results"),
            _edge("outer", "results", "behind"),
        ],
    }

    await _run(tmp_path, workflow)

    assert _threads("tool") == {2}
    assert _threads("behind") == {8}


@pytest.mark.asyncio
async def test_a_foreach_in_a_parallel_for_keeps_the_share_of_its_pass(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("fan", "parallel_for", items=[["a", "b"], ["c"], ["d"], ["e"]], max_concurrency=4),
            _node("each", "foreach"),
            _node("tool", "tool"),
        ],
        "edges": [
            _edge("fan", "iteration", "each", "items"),
            _edge("each", "iteration", "tool"),
            _edge("tool", "threads", "each", "body_result"),
            _edge("each", "results", "fan", "_parallel_results"),
        ],
    }

    await _run(tmp_path, workflow)

    assert _threads("tool") == {2}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "control, port, result_port",
    [
        (_node("control", "foreach", items=["a", "b", "c", "d"]), "iteration", "body_result"),
        (
            _node("control", "while_loop", value=1, condition=True, condition_mode="boolean_is_true", max_iterations=2),
            "iteration",
            "body_result",
        ),
        (_node("control", "try_catch", try_input="x"), "try", "_try_result"),
    ],
    ids=["For Each", "While", "Try / Catch"],
)
async def test_a_body_whose_passes_follow_each_other_gets_all_cores(
    tmp_path: Path, control: dict[str, Any], port: str, result_port: str
) -> None:
    workflow = {
        "nodes": [control, _node("tool", "tool")],
        "edges": [_edge("control", port, "tool"), _edge("tool", "threads", "control", result_port)],
    }

    await _run(tmp_path, workflow)

    assert _threads("tool") == {8}


@pytest.mark.asyncio
async def test_a_step_in_a_subgraph_in_a_pass_gets_the_share(tmp_path: Path) -> None:
    await _run(tmp_path, _fan_over_subgraph(["a", "b", "c", "d"], max_concurrency=4))

    assert _threads("beside") == {2}
    assert _threads("tool") == {2}


@pytest.mark.asyncio
async def test_a_result_is_found_again_when_the_share_changes(tmp_path: Path) -> None:
    await _run(tmp_path, _fan_over_subgraph(["a", "b"]), run_id="first", force=False)
    CALLS.clear()

    result = await _run(
        tmp_path, _fan_over_subgraph(["a", "b", "c"], max_concurrency=4), run_id="second", force=False
    )

    assert [value for node_id, value, _threads in CALLS if node_id == "tool"] == ["c"]
    assert len(result["node_results"]["fan"]["outputs"]["results"]) == 3


@pytest.mark.asyncio
async def test_the_dry_run_shows_the_threads_the_run_uses(tmp_path: Path) -> None:
    workflow = _fan_over_subgraph("a,b")

    planned = await _planned_threads(tmp_path, workflow)
    await _run(tmp_path, workflow)

    assert planned == {"beside": 4, "sub/tool": 4}
    assert _threads("beside") == _threads("tool") == {4}


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "threads"), [("samples.txt", 2), ("permissions.json", 8)])
async def test_the_dry_run_does_not_count_the_lines_of_one_of_the_app_s_own_files(
    tmp_path: Path, name: str, threads: int
) -> None:
    """The run refuses the step, so the preview does not read the file either and counts one pass."""
    listed = tmp_path / name
    listed.write_text("a\nb\nc\nd\n", encoding="utf-8")

    assert await _planned_threads(tmp_path, _fan(str(listed))) == {"tool": threads}


@pytest.mark.asyncio
@pytest.mark.parametrize("typed", [None, "a", ["a"]], ids=["nothing", "a text", "a list"])
async def test_the_dry_run_counts_on_all_passes_when_the_items_are_not_known_yet(tmp_path: Path, typed: Any) -> None:
    # What the node still holds itself is not what the link will bring.
    workflow = _fan_over_subgraph(typed)
    workflow["nodes"].append(_node("samples", "source", value=["a", "b", "c", "d"]))
    workflow["edges"].append(_edge("samples", "out", "fan", "items"))

    planned = await _planned_threads(tmp_path, workflow)
    await _run(tmp_path, workflow)

    assert planned == {"beside": 2, "sub/tool": 2}
    assert _threads("beside") == _threads("tool") == {2}


@pytest.mark.asyncio
async def test_the_dry_run_counts_the_items_a_link_is_known_to_bring(tmp_path: Path) -> None:
    workflow = _fan(None)
    workflow["nodes"].append(_node("samples", "planned_source", value=["a", "b"]))
    workflow["edges"].append(_edge("samples", "out", "fan", "items"))

    assert await _planned_threads(tmp_path, workflow) == {"tool": 4}


@pytest.mark.asyncio
@pytest.mark.parametrize("typed", [None, ["a"]], ids=["nothing", "a list"])
@pytest.mark.parametrize("linked", [False, True], ids=["set on the subgraph", "linked into the subgraph"])
async def test_the_dry_run_counts_on_all_passes_when_a_port_brings_the_items(
    tmp_path: Path, linked: bool, typed: Any
) -> None:
    samples = ["a", "b", "c", "d"]
    given = {} if linked else {"sample": samples}
    workflow = {"nodes": [_subgraph("sub", _fan(typed), "fan.items", "fan.results", **given)], "edges": []}
    if linked:
        workflow["nodes"].append(_node("samples", "source", value=samples))
        workflow["edges"].append(_edge("samples", "out", "sub", "sample"))

    planned = await _planned_threads(tmp_path, workflow)
    await _run(tmp_path, workflow)

    assert planned == {"sub/tool": 2}
    assert _threads("tool") == {2}


@pytest.mark.parametrize(
    "params, items_linked, expected",
    [
        ({"items": ["a", "b", "c"], "max_concurrency": 2}, False, 2),
        ({"items": ["a", "b", "c"], "max_concurrency": 8, "chunk_size": 2}, False, 2),
        ({"items": []}, False, 1),
        ({}, False, 1),
        ({}, True, 4),
        ({"max_concurrency": "3"}, True, 3),
        ({"max_concurrency": 0}, True, 1),
        ({"max_concurrency": None}, True, 4),
        ({"max_concurrency": "many"}, True, 4),
        ({"max_concurrency": float("inf")}, True, 4),
        ({"items": "abcde", "max_concurrency": 9}, True, 9),
        ({"items": ["a", "b"], "chunk_size": "none"}, False, 1),
        ({"items": ["a", "b"], "chunk_size": None}, False, 1),
    ],
)
def test_planned_passes(params: dict[str, Any], items_linked: bool, expected: int) -> None:
    assert planned_passes(params, items_linked=items_linked) == expected


def test_planned_passes_counts_the_lines_of_a_file(tmp_path: Path) -> None:
    listed = tmp_path / "samples.txt"
    listed.write_text("a\nb\nc\n", encoding="utf-8")
    unreadable = tmp_path / "samples.bin"
    unreadable.write_bytes(b"\xff\xfe\x00\xd8")

    assert planned_passes({"items": str(listed)}, items_linked=False) == 3
    assert planned_passes({"items": str(unreadable)}, items_linked=False) == 1
    # Not a path the system can look up; what matters is that the preview survives it.
    assert planned_passes({"items": "a\0b" + "x" * 5000}, items_linked=False) == 1
