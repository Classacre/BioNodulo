"""Loop and try/catch bodies: cancellation and working directories.

A cancel that lands while a body runs must end the run "cancelled" at once: it
is not a failed iteration, not a failed parallel chunk and not an error for the
try/catch to retry or catch. Body working directories hang off the control
node's own directory, so nested runs never overwrite each other.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.subprocess_runner import CommandCancelledError
from bionodulo.nodes.registry import NodeRegistry

_REGISTRY = NodeRegistry()
_REGISTRY.load_builtin_nodes()


def _flow_class(node_id: str) -> type:
    node_class = _REGISTRY.get(node_id)
    assert node_class is not None, node_id
    return node_class


class _Recorder:
    """Body node base: records each call and cancels on a chosen value."""

    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("ANY",)
    calls: list[tuple[str, Any]] = []
    cancel_on: Any = None
    raise_on_cancel = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any) -> dict[str, Any]:
        type(self).calls.append((context.node_id, value))
        if value == type(self).cancel_on:
            # What a user's cancel does while this node's command runs.
            context.cancel_event.set()
            if type(self).raise_on_cancel:
                raise CommandCancelledError(f"tool {value}")
        return {"outputs": {"out": f"{context.node_id}:{value}"}}


class _Registry:
    def __init__(self, classes: dict[str, type]) -> None:
        self._classes = classes

    def get(self, node_type: str) -> type | None:
        return self._classes.get(node_type)


def _executor(tmp_path: Path, classes: dict[str, type]) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry(classes))


def _loop_workflow(loop_type: str, loop_inputs: dict[str, Any], result_port: str) -> dict[str, Any]:
    return {
        "nodes": [
            {"id": "loop", "type": loop_type, "inputs": {key: {"value": value} for key, value in loop_inputs.items()}},
            {"id": "step_a", "type": "body"},
            {"id": "step_b", "type": "body"},
            {"id": "after", "type": "body"},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "step_a", "source_output": "iteration", "target_input": "value"},
            {"source_node": "step_a", "target_node": "step_b", "source_output": "out", "target_input": "value"},
            {"source_node": "step_b", "target_node": "loop", "source_output": "out", "target_input": result_port},
            {"source_node": "loop", "target_node": "after", "source_output": "results", "target_input": "value"},
        ],
    }


def _assert_cancelled(result: dict[str, Any], control_node: str) -> None:
    assert result["status"] == "cancelled"
    assert result["node_results"][control_node]["status"] == "cancelled"
    assert result["metadata"]["nodes"][control_node]["status"] == "cancelled"
    assert result["node_results"]["after"]["status"] == "skipped_cancelled"


@pytest.mark.asyncio
@pytest.mark.parametrize("raise_on_cancel", [True, False])
async def test_cancel_inside_a_foreach_body_stops_the_loop(tmp_path: Path, raise_on_cancel: bool) -> None:
    class Body(_Recorder):
        calls: list[tuple[str, Any]] = []
        cancel_on = "S2"

    Body.raise_on_cancel = raise_on_cancel
    workflow = _loop_workflow(
        "foreach",
        # stop_on_error=False used to record the cancel as a failed iteration
        # and run on into the next item.
        {"items": ["S1", "S2", "S3"], "stop_on_error": False, "max_iterations": 10},
        "body_result",
    )
    executor = _executor(tmp_path, {"foreach": _flow_class("foreach"), "body": Body})

    result = await executor.execute("foreach-cancel", workflow, force=True)

    _assert_cancelled(result, "loop")
    assert Body.calls == [("step_a", "S1"), ("step_b", "step_a:S1"), ("step_a", "S2")]


@pytest.mark.asyncio
@pytest.mark.parametrize("raise_on_cancel", [True, False])
async def test_cancel_inside_a_parallel_for_body_stops_every_chunk(tmp_path: Path, raise_on_cancel: bool) -> None:
    class Body(_Recorder):
        calls: list[tuple[str, Any]] = []
        cancel_on = "S2"

    Body.raise_on_cancel = raise_on_cancel
    workflow = _loop_workflow(
        "parallel_for",
        {"items": ["S1", "S2", "S3", "S4"], "chunk_size": 1, "max_concurrency": 1, "gather": "all"},
        "_parallel_results",
    )
    executor = _executor(tmp_path, {"parallel_for": _flow_class("parallel_for"), "body": Body})

    result = await executor.execute("parallel-cancel", workflow, force=True)

    _assert_cancelled(result, "loop")
    assert Body.calls == [("step_a", "S1"), ("step_b", "step_a:S1"), ("step_a", "S2")]


@pytest.mark.asyncio
async def test_cancel_inside_a_try_branch_is_neither_retried_nor_caught(tmp_path: Path) -> None:
    class Risky(_Recorder):
        calls: list[tuple[str, Any]] = []
        cancel_on = "sample.bam"

    class Recovery(_Recorder):
        calls: list[tuple[str, Any]] = []

    workflow = {
        "nodes": [
            {
                "id": "guard",
                "type": "try_catch",
                "inputs": {
                    "try_input": {"value": "sample.bam"},
                    "max_retries": {"value": 2},
                    "retry_delay": {"value": 0},
                    "catch_errors": {"value": ""},
                },
            },
            {"id": "risky", "type": "risky"},
            {"id": "recovery", "type": "recovery"},
            {"id": "after", "type": "recovery"},
        ],
        "edges": [
            {"source_node": "guard", "target_node": "risky", "source_output": "try", "target_input": "value"},
            {"source_node": "risky", "target_node": "guard", "source_output": "out", "target_input": "_try_result"},
            {"source_node": "guard", "target_node": "recovery", "source_output": "catch", "target_input": "value"},
            {"source_node": "recovery", "target_node": "guard", "source_output": "out", "target_input": "_catch_result"},
            {"source_node": "guard", "target_node": "after", "source_output": "output", "target_input": "value"},
        ],
    }
    executor = _executor(
        tmp_path,
        {"try_catch": _flow_class("try_catch"), "risky": Risky, "recovery": Recovery},
    )

    result = await executor.execute("try-cancel", workflow, force=True)

    assert result["status"] == "cancelled"
    assert result["node_results"]["guard"]["status"] == "cancelled"
    assert result["node_results"]["after"]["status"] == "skipped_cancelled"
    assert Risky.calls == [("risky", "sample.bam")]
    assert Recovery.calls == []


class _DirRecorder:
    """Writes its value into its working directory and remembers where."""

    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("FILE",)
    dirs: list[Path] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any) -> dict[str, Any]:
        node_dir = Path(context.node_dir)
        type(self).dirs.append(node_dir)
        target = node_dir / "value.txt"
        target.write_text(str(value), encoding="utf-8")
        return {"outputs": {"out": str(target)}}


@pytest.mark.asyncio
async def test_parallel_for_inside_a_foreach_body_writes_one_directory_per_outer_iteration(
    tmp_path: Path,
) -> None:
    class Work(_DirRecorder):
        dirs: list[Path] = []

    workflow = {
        "nodes": [
            {"id": "outer", "type": "foreach", "inputs": {"items": {"value": [["x", "y"], ["z"]]}}},
            {
                "id": "fan",
                "type": "parallel_for",
                "inputs": {"chunk_size": {"value": 1}, "max_concurrency": {"value": 1}},
            },
            {"id": "work", "type": "work"},
        ],
        "edges": [
            {"source_node": "outer", "target_node": "fan", "source_output": "iteration", "target_input": "items"},
            {"source_node": "fan", "target_node": "work", "source_output": "iteration", "target_input": "value"},
            {"source_node": "work", "target_node": "fan", "source_output": "out", "target_input": "_parallel_results"},
            {"source_node": "fan", "target_node": "outer", "source_output": "results", "target_input": "body_result"},
        ],
    }
    executor = _executor(
        tmp_path,
        {"foreach": _flow_class("foreach"), "parallel_for": _flow_class("parallel_for"), "work": Work},
    )

    result = await executor.execute("nested-dirs", workflow, force=True)

    assert result["status"] == "completed", result["node_results"]
    outer_dir = tmp_path / "runs" / "nested-dirs" / "outer"
    assert Work.dirs == [
        outer_dir / "iterations" / "0001" / "fan" / "parallel" / "0001" / "work",
        outer_dir / "iterations" / "0001" / "fan" / "parallel" / "0002" / "work",
        outer_dir / "iterations" / "0002" / "fan" / "parallel" / "0001" / "work",
    ]
    # Every iteration's file survives: the second outer iteration did not
    # overwrite what the first one collected.
    assert [(path / "value.txt").read_text(encoding="utf-8") for path in Work.dirs] == ["x", "y", "z"]


@pytest.mark.asyncio
async def test_try_catch_inside_a_subgraph_writes_inside_the_subgraph_directory(tmp_path: Path) -> None:
    class Work(_DirRecorder):
        dirs: list[Path] = []

    inner = {
        "nodes": [
            {"id": "guard", "type": "try_catch", "inputs": {"try_input": {"value": "payload"}}},
            {"id": "work", "type": "work"},
        ],
        "edges": [
            {"source_node": "guard", "target_node": "work", "source_output": "try", "target_input": "value"},
            {"source_node": "work", "target_node": "guard", "source_output": "out", "target_input": "_try_result"},
        ],
    }
    workflow = {
        "nodes": [
            {
                "id": "sg",
                "type": "subgraph",
                "params": {
                    "workflow": inner,
                    "input_ports": [],
                    "output_ports": [{"name": "result", "innerNodeId": "guard", "innerSlot": "output"}],
                },
            },
        ],
        "edges": [],
    }
    executor = _executor(tmp_path, {"try_catch": _flow_class("try_catch"), "work": Work})

    result = await executor.execute("sub-dirs", workflow, force=True)

    assert result["status"] == "completed", result["node_results"]
    assert Work.dirs == [tmp_path / "runs" / "sub-dirs" / "sg" / "guard" / "try_catch" / "try-1" / "work"]
