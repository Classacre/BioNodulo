"""Which steps a run executes, in which order and how many at once."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target, edge_target_port, topological_sort


def test_graph_helpers_support_frontend_and_legacy_edge_shapes() -> None:
    frontend_edge = {
        "from": {"node": "input", "output": "reads"},
        "to": {"node": "qc", "input": "reads"},
    }
    legacy_edge = {
        "source_node": "qc",
        "target_node": "multiqc",
        "source_output": "report",
        "target_input": "reports",
    }
    workflow = {
        "nodes": [{"id": "input"}, {"id": "qc"}, {"id": "multiqc"}],
        "edges": [frontend_edge, legacy_edge],
    }

    assert edge_source(frontend_edge) == "input"
    assert edge_source_port(frontend_edge) == "reads"
    assert edge_target(frontend_edge) == "qc"
    assert edge_target_port(frontend_edge) == "reads"
    assert edge_source(legacy_edge) == "qc"
    assert edge_target(legacy_edge) == "multiqc"
    assert topological_sort(workflow) == ["input", "qc", "multiqc"]


@pytest.mark.asyncio
async def test_workflow_executor_target_nodes_execute_upstream_dependencies_only(tmp_path: Path) -> None:
    class RecordingNode:
        RETURN_NAMES = ("out",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> dict[str, Any]:
            self.calls.append(context.node_id)
            return {"outputs": {"out": context.node_id}}

    class Registry:
        def get(self, _node_type: str) -> type[RecordingNode]:
            return RecordingNode

    workflow = {
        "nodes": [
            {"id": "a", "type": "record", "outputs": {"out": {}}},
            {"id": "b", "type": "record", "outputs": {"out": {}}},
            {"id": "c", "type": "record", "outputs": {"out": {}}},
            {"id": "d", "type": "record", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "a", "target_node": "b", "source_output": "out", "target_input": "in"},
            {"source_node": "b", "target_node": "c", "source_output": "out", "target_input": "in"},
            {"source_node": "a", "target_node": "d", "source_output": "out", "target_input": "in"},
        ],
    }
    RecordingNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("targeted", workflow, options={"target_nodes": ["c"]})

    assert result["status"] == "completed"
    assert RecordingNode.calls == ["a", "b", "c"]
    assert set(result["outputs"]) == {"a", "b", "c"}
    assert result["metadata"]["target_nodes"] == ["c"]


@pytest.mark.asyncio
async def test_executor_runs_independent_nodes_concurrently(tmp_path: Path) -> None:
    """Independent DAG branches must overlap under the parallel scheduler.

    The old serial executor processed nodes one at a time, so the peak number
    of simultaneously-running nodes would always be 1. Three unconnected nodes
    should now run together.
    """
    state = {"active": 0, "peak": 0}

    class SleepNode:
        RETURN_NAMES = ("done",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {}, "hidden": {}}

        async def run(self, context: Any = None, **_: Any) -> dict[str, Any]:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
            await asyncio.sleep(0.15)
            state["active"] -= 1
            return {"outputs": {"done": "ok"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"sleep_node": SleepNode}.get(node_type)

    workflow = {
        "nodes": [
            {"id": "a", "type": "sleep_node"},
            {"id": "b", "type": "sleep_node"},
            {"id": "c", "type": "sleep_node"},
        ],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("concurrent-run", workflow, force=True)

    assert result["status"] == "completed"
    assert state["peak"] >= 2


@pytest.mark.asyncio
async def test_executor_serializes_chained_nodes(tmp_path: Path) -> None:
    """A linear chain A->B->C must never overlap regardless of max_workers."""
    state = {"active": 0, "peak": 0}

    class ChainNode:
        RETURN_NAMES = ("value",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {"value": ("STRING", {})}, "hidden": {}}

        async def run(self, context: Any = None, **_: Any) -> dict[str, Any]:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
            await asyncio.sleep(0.05)
            state["active"] -= 1
            return {"outputs": {"value": "ok"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"chain_node": ChainNode}.get(node_type)

    workflow = {
        "nodes": [
            {"id": "a", "type": "chain_node"},
            {"id": "b", "type": "chain_node"},
            {"id": "c", "type": "chain_node"},
        ],
        "edges": [
            {"source": "a", "sourceHandle": "value", "target": "b", "targetHandle": "value"},
            {"source": "b", "sourceHandle": "value", "target": "c", "targetHandle": "value"},
        ],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("chain-run", workflow, force=True)

    assert result["status"] == "completed"
    assert state["peak"] == 1
