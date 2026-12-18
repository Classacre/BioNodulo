"""One plan for a run and its preview: the same nodes in the same order, also for a resumed run."""

from __future__ import annotations

import functools
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.plan import (
    PlanError,
    build_execution_plan,
    find_loop_bodies,
    nodes_for_semantic_check,
)
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.control_flow import control_bodies
from bionodulo.workflow.graph import edge_ref
from bionodulo.workflow.semantic_checks import check_workflow_semantics

TEMPLATES = Path(__file__).resolve().parents[2] / "templates"


class Tool:
    """Hands on its own id and what it was given, so a test can see which value arrived."""

    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("ANY",)
    calls: list[tuple[str, Any, Any]] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"value": ("ANY", {}), "extra": ("ANY", {})}, "hidden": {}}

    def run(self, context: Any, value: Any = None, extra: Any = None) -> dict[str, Any]:
        Tool.calls.append((context.node_id, value, extra))
        return {"outputs": {"out": f"{context.node_id}({value},{extra})"}}


class Count:
    """One more than it was given: the value a while loop compares."""

    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("ANY",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    def run(self, context: Any, value: Any) -> dict[str, Any]:
        return {"outputs": {"out": int(value) + 1}}


@functools.lru_cache(maxsize=1)
def _builtin() -> NodeRegistry:
    registry = NodeRegistry()
    registry.load_builtin_nodes()
    return registry


class Registry:
    """The shipped control nodes, and two plain tools."""

    CONTROL = ("foreach", "while_loop", "parallel_for", "try_catch")

    def get(self, node_type: str) -> type | None:
        if node_type in ("tool", "count"):
            return Tool if node_type == "tool" else Count
        return _builtin().get(node_type) if node_type in self.CONTROL else None


def _edge(source: str, output: str, target: str, target_input: str) -> dict[str, str]:
    return {"source_node": source, "source_output": output, "target_node": target, "target_input": target_input}


def _tool(node_id: str, **inputs: Any) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": "tool",
        "inputs": {name: {"value": value} for name, value in inputs.items()},
        "outputs": {"out": {}},
    }


DIAMOND = {
    "nodes": [_tool("a", value=1), _tool("b"), _tool("c"), _tool("d"), {"id": "memo", "type": "note"}],
    "edges": [_edge("a", "out", "b", "value"), _edge("a", "out", "c", "value"),
              _edge("b", "out", "d", "value"), _edge("c", "out", "d", "extra")],
}
# "ref" feeds a node inside the loop: an edge that is not part of the outer graph.
FOREACH = {
    "nodes": [
        {"id": "loop", "type": "foreach", "inputs": {"items": {"value": ["x", "y"]}}},
        _tool("step"),
        _tool("after"),
        _tool("first", value=0),
        _tool("ref"),
    ],
    "edges": [
        _edge("loop", "iteration", "step", "value"),
        _edge("ref", "out", "step", "extra"),
        _edge("step", "out", "loop", "body_result"),
        _edge("loop", "results", "after", "value"),
        _edge("first", "out", "ref", "value"),
    ],
}
WHILE = {
    "nodes": [
        {
            "id": "loop",
            "type": "while_loop",
            "inputs": {
                "condition_mode": {"value": "numeric_less"},
                "value": {"value": 0},
                "compare_to": {"value": "2"},
                "max_iterations": {"value": 5},
            },
        },
        {"id": "step", "type": "count", "outputs": {"out": {}}},
        _tool("after"),
    ],
    "edges": [
        _edge("loop", "iteration", "step", "value"),
        _edge("step", "out", "loop", "value"),
        _edge("step", "out", "loop", "_body_result"),
        _edge("loop", "results", "after", "value"),
    ],
}
PARALLEL_FOR = {
    "nodes": [
        {
            "id": "fanout",
            "type": "parallel_for",
            "inputs": {"items": {"value": ["s1", "s2"]}, "chunk_size": {"value": 1}, "gather": {"value": "all"}},
        },
        _tool("step"),
        _tool("after"),
    ],
    "edges": [
        _edge("fanout", "iteration", "step", "value"),
        _edge("step", "out", "fanout", "_parallel_results"),
        _edge("fanout", "results", "after", "value"),
    ],
}
TRY_CATCH = {
    "nodes": [
        {"id": "guard", "type": "try_catch", "inputs": {"try_input": {"value": "in"}, "max_retries": {"value": 0}}},
        _tool("risky"),
        _tool("recovery"),
        _tool("after"),
        _tool("ref", value="r"),
    ],
    "edges": [
        _edge("guard", "try", "risky", "value"),
        _edge("ref", "out", "risky", "extra"),
        _edge("risky", "out", "guard", "_try_result"),
        _edge("guard", "catch", "recovery", "value"),
        _edge("recovery", "out", "guard", "_catch_result"),
        _edge("guard", "output", "after", "value"),
    ],
}
SUBGRAPH = {
    "nodes": [
        _tool("before", value="b"),
        {
            "id": "sub",
            "type": "subgraph",
            "params": {
                "workflow": {"nodes": [_tool("inner")], "edges": []},
                "input_ports": [{"name": "in", "type": "ANY", "innerNodeId": "inner", "innerSlot": "value"}],
                "output_ports": [{"name": "result", "type": "ANY", "innerNodeId": "inner", "innerSlot": "out"}],
            },
            "outputs": {"result": {}},
        },
        _tool("after"),
    ],
    "edges": [_edge("before", "out", "sub", "in"), _edge("sub", "result", "after", "value")],
}
# The run restarts at "ckpt". "side" is not behind it and feeds "join"; "ref", fed by "pre", feeds the loop's body.
RESUME = {
    "nodes": [
        _tool("src", value="fresh"),
        _tool("ckpt"),
        _tool("side", value="s"),
        _tool("join", extra="literal"),
        {"id": "loop", "type": "foreach", "inputs": {"items": {"value": ["x"]}}},
        _tool("step"),
        _tool("ref"),
        _tool("pre", value="p"),
        _tool("unrelated", value="u"),
    ],
    "edges": [
        _edge("src", "out", "ckpt", "value"),
        _edge("ckpt", "passthrough", "join", "value"),
        _edge("side", "out", "join", "extra"),
        _edge("ckpt", "passthrough", "loop", "items"),
        _edge("loop", "iteration", "step", "value"),
        _edge("ref", "out", "step", "extra"),
        _edge("step", "out", "loop", "body_result"),
        _edge("pre", "out", "ref", "value"),
    ],
}


def _checkpoint(folder: Path, node_id: str = "ckpt") -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "saved.json"
    path.write_text(json.dumps({"data": "restored"}), encoding="utf-8")
    return {"node_id": node_id, "checkpoint_name": "saved", "checkpoint_path": str(path)}


def _cases(tmp_path: Path) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    return {
        "plain": (DIAMOND, {}),
        "foreach": (FOREACH, {}),
        "while": (WHILE, {}),
        "parallel_for": (PARALLEL_FOR, {}),
        "try_catch": (TRY_CATCH, {}),
        "subgraph": (SUBGRAPH, {}),
        "target_nodes": (DIAMOND, {"target_nodes": ["b"]}),
        "resume": (RESUME, {"resume_checkpoint": _checkpoint(tmp_path / "checkpoint")}),
    }


CASE_NAMES = ("plain", "foreach", "while", "parallel_for", "try_catch", "subgraph", "target_nodes", "resume")


def _executor(tmp_path: Path) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=Registry())


@pytest.mark.asyncio
@pytest.mark.parametrize("name", CASE_NAMES)
async def test_the_preview_and_the_run_use_the_same_plan_order(tmp_path: Path, name: str) -> None:
    workflow, options = _cases(tmp_path)[name]
    executor = _executor(tmp_path)
    plan = build_execution_plan(workflow, options, Registry())

    preview = await executor.dry_run("preview", workflow, options=options)

    assert preview["status"] == "dry_run", preview
    assert preview["execution_order"] == plan.order

    events: list[tuple[str, dict[str, Any]]] = []
    result = await executor.execute(
        "run", workflow, force=True, options={**options, "embed_provenance": False},
        emit=lambda event, data: events.append((event, data)),
    )

    assert result["status"] == "completed", result["node_results"]
    assert [data["total_nodes"] for event, data in events if event == "start"] == [len(plan.order)]
    # Every node of the outer graph says where it stands in the run's order.
    outer_starts = [data for event, data in events if event == "node_start" and "progress" in data
                    and "subgraph_path" not in data]
    assert outer_starts, events
    for data in outer_starts:
        position, total = (int(part) for part in data["progress"].split("/"))
        assert total == len(plan.order)
        assert plan.order[position - 1] == data["node_id"]
    # Nothing outside the plan ran in the outer graph, and nothing in it was left out.
    restored = {plan.resume.node_id} if plan.resume is not None else set()
    assert {data["node_id"] for data in outer_starts} | restored == set(plan.order)


def test_the_plan_leaves_out_notes_and_the_nodes_a_control_node_runs() -> None:
    plan = build_execution_plan(DIAMOND, {}, Registry())
    assert plan.order == ["a", "b", "c", "d"]
    assert "memo" not in plan.all_nodes

    plan = build_execution_plan(FOREACH, {}, Registry())
    assert plan.loop_bodies == {"loop": {"step"}}
    assert set(plan.nodes) == {"loop", "after", "first", "ref"}
    assert set(plan.all_nodes) == {"loop", "step", "after", "first", "ref"}
    # The loop waits for the provider of its body; no value travels along that link.
    assert plan.upstream_of["loop"] == ["ref"]
    assert plan.edge_map["loop"] == []
    assert plan.order.index("ref") < plan.order.index("loop") < plan.order.index("after")

    plan = build_execution_plan(TRY_CATCH, {}, Registry())
    assert plan.try_catch_regions == {"guard": {"try": {"risky"}, "catch": {"recovery"}}}
    assert plan.upstream_of["guard"] == ["ref"]


def test_a_run_of_target_nodes_plans_the_targets_and_what_they_read() -> None:
    plan = build_execution_plan(DIAMOND, {"target_nodes": ["b"]}, Registry())
    assert plan.order == ["a", "b"]
    assert plan.target_nodes == {"b"}
    # A note is a known node, but nothing runs for it.
    assert build_execution_plan(DIAMOND, {"target_nodes": ["memo"]}, Registry()).order == []


def test_a_resumed_run_keeps_the_ordering_links_and_the_providers_of_what_runs_again(tmp_path: Path) -> None:
    plan = build_execution_plan(RESUME, {"resume_checkpoint": _checkpoint(tmp_path)}, Registry())

    assert plan.resume is not None and plan.resume.node_id == "ckpt"
    assert plan.resume.outputs["passthrough"] == "restored"
    # What is behind the checkpoint, and what those nodes read from. Not the
    # checkpoint's own input, and not a node nothing behind it reads.
    assert set(plan.nodes) == {"ckpt", "join", "loop", "side", "ref", "pre"}
    assert plan.edge_map["ckpt"] == []
    assert [edge["source_node"] for edge in plan.edge_map["join"]] == ["ckpt", "side"]
    # The loop still waits for the provider of its body.
    assert [edge["source_node"] for edge in plan.edge_map["loop"]] == ["ckpt"]
    assert sorted(plan.upstream_of["loop"]) == ["ckpt", "ref"]
    assert plan.order.index("pre") < plan.order.index("ref") < plan.order.index("loop")
    assert plan.order.index("side") < plan.order.index("join")


@pytest.mark.asyncio
async def test_a_resumed_run_hands_a_consumer_its_connected_input_not_its_own_value(tmp_path: Path) -> None:
    executor = _executor(tmp_path)
    options = {"resume_checkpoint": _checkpoint(tmp_path / "checkpoint"), "embed_provenance": False}
    Tool.calls = []

    result = await executor.execute("resumed", RESUME, options=options)

    assert result["status"] == "completed", result["node_results"]
    assert result["node_results"]["ckpt"]["status"] == "resumed"
    assert "src" not in result["node_results"] and "unrelated" not in result["node_results"]
    calls = {node_id: (value, extra) for node_id, value, extra in Tool.calls}
    assert calls["join"] == ("restored", "side(s,None)")
    assert calls["step"] == ("restored", "ref(pre(p,None),None)")

    # A provider that completed before is replayed from the cache, not run again.
    Tool.calls = []
    again = await executor.execute("resumed-again", RESUME, options=options)
    assert again["status"] == "completed", again["node_results"]
    assert again["node_results"]["side"]["status"] == "cached"
    assert again["node_results"]["ref"]["status"] == "cached"
    assert not {"side", "ref", "pre"} & {node_id for node_id, _value, _extra in Tool.calls}


@pytest.mark.parametrize(
    ("workflow", "options", "message"),
    [
        (DIAMOND, {"target_nodes": ["nowhere"]}, "Unknown target node(s): nowhere"),
        ({**DIAMOND, "parameters": {"not": "a list"}}, {}, "Workflow parameters must be a list"),
        (
            {"nodes": [_tool("a"), _tool("b")], "edges": [_edge("a", "out", "b", "value"), _edge("b", "out", "a", "value")]},
            {},
            "Cycle detected involving nodes: ['a', 'b']",
        ),
        (DIAMOND, {"resume_checkpoint": "after_qc"}, "resume_checkpoint must be an object"),
    ],
)
def test_a_workflow_that_cannot_be_planned_says_why(workflow: dict[str, Any], options: dict[str, Any], message: str) -> None:
    with pytest.raises(PlanError) as refused:
        build_execution_plan(workflow, options, Registry())
    assert str(refused.value) == message


def test_a_resume_at_a_node_that_does_not_run_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PlanError, match="Resume checkpoint node 'step' is not executable"):
        build_execution_plan(FOREACH, {"resume_checkpoint": _checkpoint(tmp_path, "step")}, Registry())


def test_an_environment_declaration_that_cannot_be_read_refuses_the_plan() -> None:
    def unreadable() -> Any:
        raise ValueError("two names for one environment")

    with pytest.raises(PlanError, match="Invalid environment declaration: two names for one environment"):
        build_execution_plan(DIAMOND, {}, Registry(), resolve_env=unreadable)
    decided = object()
    assert build_execution_plan(DIAMOND, {}, Registry(), resolve_env=lambda: decided).workflow_env is decided


@pytest.mark.asyncio
async def test_the_run_and_the_preview_refuse_what_the_plan_refuses(tmp_path: Path) -> None:
    executor = _executor(tmp_path)
    options = {"target_nodes": ["nowhere"]}
    events: list[tuple[str, dict[str, Any]]] = []

    run = await executor.execute("run", DIAMOND, options=options, emit=lambda event, data: events.append((event, data)))
    preview = await executor.dry_run("preview", DIAMOND, options=options)

    assert run == {"status": "failed", "run_id": "run", "error": "Unknown target node(s): nowhere"}
    assert preview == {"status": "failed", "run_id": "preview", "error": "Unknown target node(s): nowhere"}
    assert events == [("error", {"run_id": "run", "message": "Unknown target node(s): nowhere"})]


def test_the_semantic_check_is_told_about_notes_and_about_everything_for_an_unknown_target() -> None:
    assert list(nodes_for_semantic_check(DIAMOND, {})) == ["a", "b", "c", "d", "memo"]
    assert list(nodes_for_semantic_check(DIAMOND, {"target_nodes": ["b"]})) == ["a", "b"]
    assert list(nodes_for_semantic_check(DIAMOND, {"target_nodes": ["b", "nowhere"]})) == ["a", "b", "c", "d", "memo"]
    keyed = {"nodes": {"a": {"type": "tool"}, "b": "not a node"}, "edges": []}
    assert nodes_for_semantic_check(keyed, {}) == {"a": {"type": "tool", "id": "a"}}


def _levels(workflow: dict[str, Any], name: str) -> Any:
    yield name, workflow
    for node in workflow.get("nodes", []):
        inner = (node.get("params") or {}).get("workflow") if node.get("type") == "subgraph" else None
        if isinstance(inner, dict):
            yield from _levels(inner, f"{name}/{node['id']}")


def test_the_run_gives_the_semantic_verdict_the_editor_s_validation_gives(tmp_path: Path) -> None:
    """Loop bodies are known to both: no made-up cycle, and the links of a body are checked."""
    registry = _builtin()
    executor = WorkflowExecutor(workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=registry)
    template = json.loads((TEMPLATES / "robust_designer.json").read_text(encoding="utf-8"))
    looped = 0
    for name, level in _levels(template, "robust_designer"):
        of_the_run = executor.check_semantics(level)
        of_validation = check_workflow_semantics(level, registry=registry)
        assert of_the_run.ok == of_validation.ok, name
        assert [violation.explanation() for violation in of_the_run.violations] == [
            violation.explanation() for violation in of_validation.violations
        ], name
        assert of_the_run.warnings == of_validation.warnings, name
        assert not [warning for warning in of_the_run.warnings if "cycle" in warning], name
        looped += any(str(node.get("type")) == "while_loop" for node in level["nodes"])
    assert looped >= 3


def test_a_loop_runs_what_validation_calls_its_body_and_the_providers_it_pulls_in() -> None:
    """The engine's body is validation's body plus the state readers and constants that must run per round."""
    registry = _builtin()
    template = json.loads((TEMPLATES / "robust_designer.json").read_text(encoding="utf-8"))
    pulled_in = 0
    for name, level in _levels(template, "robust_designer"):
        nodes = {str(node["id"]): node for node in level["nodes"] if node.get("type") not in ("note", "group")}
        edges = level.get("edges", [])
        refs = [ref for ref in map(edge_ref, edges) if ref is not None]
        shared = control_bodies(nodes, refs, lambda node_id: registry.get(str(nodes[node_id].get("type")))).loop_bodies
        engine = find_loop_bodies(registry, nodes, edges)
        assert set(engine) == set(shared), name
        for loop_id, body in engine.items():
            assert body >= shared[loop_id], (name, loop_id)
            for provider in body - shared[loop_id]:
                pulled_in += 1
                # Outside the walk from the loop, and feeding a node inside it.
                assert any(ref.source == provider and ref.target in shared[loop_id] for ref in refs), (name, provider)
    assert pulled_in


def test_reading_the_plan_module_does_not_load_the_node_registry() -> None:
    script = (
        "import sys\n"
        "import bionodulo.execution.engine.plan\n"
        "loaded = sorted(name for name in sys.modules if name.startswith('bionodulo.nodes'))\n"
        "assert not loaded, loaded\n"
    )
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr[-2000:]


@pytest.mark.parametrize("first", ["node_runner", "control_flow", "run_state", "dry_run", "subgraph"])
def test_every_engine_module_can_be_the_first_one_imported(first: str) -> None:
    """The node runner and the control nodes call each other, whichever is loaded first."""
    script = f"import bionodulo.execution.engine.{first}\nfrom bionodulo.execution.executor import WorkflowExecutor\n"
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
