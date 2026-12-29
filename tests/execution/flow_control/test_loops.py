"""Loops: For Each, Parallel For, While, the counter they share and the best result.

The loop nodes on their own, and the runs in which the engine repeats a body
subgraph: what each iteration is given, what a break or a continue does to the
iterations that are left, and what the loop hands back at the end.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry

@pytest.mark.asyncio
async def test_foreach_rejects_items_beyond_max_iterations_without_body() -> None:
    node = builtin_node_class("foreach")()

    with pytest.raises(RuntimeError, match="Loop foreach would exceed max_iterations=2"):
        await node.run(items=["S1", "S2", "S3"], max_iterations=2)

@pytest.mark.asyncio
async def test_executor_runs_foreach_body_subgraph_for_each_item(tmp_path: Path) -> None:
    foreach_node = builtin_node_class("foreach")

    class BodyNode:
        NODE_ID = "body"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[tuple[str, Any]] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append((context.node_id, value))
            return {"outputs": {"out": f"{context.node_id}:{value}"}}

    class CollectorNode:
        NODE_ID = "collector"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "foreach": foreach_node,
                "body": BodyNode,
                "collector": CollectorNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "foreach",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3"]},
                    "iteration_mode": {"value": "single"},
                    "collect_mode": {"value": "list"},
                    "max_iterations": {"value": 10},
                },
                "outputs": {"iteration": {}, "results": {}, "count": {}, "all_succeeded": {}},
            },
            {"id": "step_a", "type": "body", "outputs": {"out": {}}},
            {"id": "step_b", "type": "body", "outputs": {"out": {}}},
            {"id": "after_loop", "type": "collector", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "step_a", "source_output": "iteration", "target_input": "value"},
            {"source_node": "step_a", "target_node": "step_b", "source_output": "out", "target_input": "value"},
            {"source_node": "step_b", "target_node": "loop", "source_output": "out", "target_input": "body_result"},
            {"source_node": "loop", "target_node": "after_loop", "source_output": "results", "target_input": "value"},
        ],
    }
    BodyNode.calls = []
    CollectorNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("foreach-body", workflow, force=True)

    expected_results = [
        "step_b:step_a:S1",
        "step_b:step_a:S2",
        "step_b:step_a:S3",
    ]
    assert result["status"] == "completed"
    assert BodyNode.calls == [
        ("step_a", "S1"),
        ("step_b", "step_a:S1"),
        ("step_a", "S2"),
        ("step_b", "step_a:S2"),
        ("step_a", "S3"),
        ("step_b", "step_a:S3"),
    ]
    assert result["outputs"]["loop"]["iteration"] is None
    assert result["outputs"]["loop"]["results"] == expected_results
    assert result["outputs"]["loop"]["count"] == 3
    assert result["outputs"]["loop"]["all_succeeded"] is True
    assert CollectorNode.calls == [expected_results]
    assert result["outputs"]["after_loop"] == {"out": expected_results}

@pytest.mark.asyncio
async def test_executor_foreach_injects_shared_loop_state_and_iteration_for_counter_accumulator(
    tmp_path: Path,
) -> None:
    registry = shared_builtin_registry()
    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "foreach",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3"]},
                    "iteration_mode": {"value": "single"},
                    "collect_mode": {"value": "list"},
                    "max_iterations": {"value": 10},
                },
                "outputs": {"iteration": {}, "results": {}, "count": {}, "all_succeeded": {}},
            },
            {
                "id": "accumulate",
                "type": "counter_accumulator",
                "inputs": {
                    "operation": {"value": "append"},
                    "accumulator_key": {"value": "samples"},
                },
                "outputs": {"value": {}, "count": {}, "accumulator": {}},
            },
        ],
        "edges": [
            {
                "source_node": "loop",
                "target_node": "accumulate",
                "source_output": "iteration",
                "target_input": "operand",
            },
            {
                "source_node": "accumulate",
                "target_node": "loop",
                "source_output": "value",
                "target_input": "body_result",
            },
        ],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry)

    result = await executor.execute("foreach-counter", workflow, force=True)

    assert result["status"] == "completed"
    assert result["outputs"]["loop"]["results"] == [
        ["S1"],
        ["S1", "S2"],
        ["S1", "S2", "S3"],
    ]
    assert result["outputs"]["loop"]["count"] == 3

@pytest.mark.asyncio
async def test_executor_foreach_continue_skips_remaining_body_for_iteration(tmp_path: Path) -> None:
    foreach_node = builtin_node_class("foreach")
    break_continue_node = builtin_node_class("break_continue")

    class ContinueOnS2Node:
        NODE_ID = "continue_on_s2"
        RETURN_NAMES = ("signal", "value", "triggered", "reason")
        RETURN_TYPES = ("STRING", "ANY", "BOOLEAN", "STRING")
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return await break_continue_node().run(
                action="continue",
                condition=value == "S2",
                value=value,
                reason="skip S2",
            )

    class BodyNode:
        NODE_ID = "body"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": f"processed:{value}"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "foreach": foreach_node,
                "continue_on_s2": ContinueOnS2Node,
                "body": BodyNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "foreach",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3"]},
                    "iteration_mode": {"value": "single"},
                    "collect_mode": {"value": "list"},
                },
                "outputs": {"iteration": {}, "results": {}, "count": {}, "all_succeeded": {}},
            },
            {"id": "control", "type": "continue_on_s2", "outputs": {"signal": {}, "value": {}, "triggered": {}, "reason": {}}},
            {"id": "body", "type": "body", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "control", "source_output": "iteration", "target_input": "value"},
            {"source_node": "control", "target_node": "body", "source_output": "value", "target_input": "value"},
            {"source_node": "body", "target_node": "loop", "source_output": "out", "target_input": "body_result"},
        ],
    }
    ContinueOnS2Node.calls = []
    BodyNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("foreach-continue", workflow, force=True)

    assert result["status"] == "completed"
    assert ContinueOnS2Node.calls == ["S1", "S2", "S3"]
    assert BodyNode.calls == ["S1", "S3"]
    assert result["outputs"]["loop"]["results"] == ["processed:S1", "processed:S3"]
    assert result["outputs"]["loop"]["count"] == 3
    assert result["outputs"]["loop"]["all_succeeded"] is True

@pytest.mark.asyncio
async def test_executor_foreach_break_stops_remaining_iterations(tmp_path: Path) -> None:
    foreach_node = builtin_node_class("foreach")
    break_continue_node = builtin_node_class("break_continue")

    class BreakOnS2Node:
        NODE_ID = "break_on_s2"
        RETURN_NAMES = ("signal", "value", "triggered", "reason")
        RETURN_TYPES = ("STRING", "ANY", "BOOLEAN", "STRING")
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return await break_continue_node().run(
                action="break",
                condition=value == "S2",
                value=value,
                reason="stop at S2",
            )

    class BodyNode:
        NODE_ID = "body"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": f"processed:{value}"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "foreach": foreach_node,
                "break_on_s2": BreakOnS2Node,
                "body": BodyNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "foreach",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3"]},
                    "iteration_mode": {"value": "single"},
                    "collect_mode": {"value": "list"},
                },
                "outputs": {"iteration": {}, "results": {}, "count": {}, "all_succeeded": {}},
            },
            {"id": "control", "type": "break_on_s2", "outputs": {"signal": {}, "value": {}, "triggered": {}, "reason": {}}},
            {"id": "body", "type": "body", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "control", "source_output": "iteration", "target_input": "value"},
            {"source_node": "control", "target_node": "body", "source_output": "value", "target_input": "value"},
            {"source_node": "body", "target_node": "loop", "source_output": "out", "target_input": "body_result"},
        ],
    }
    BreakOnS2Node.calls = []
    BodyNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("foreach-break", workflow, force=True)

    assert result["status"] == "completed"
    assert BreakOnS2Node.calls == ["S1", "S2"]
    assert BodyNode.calls == ["S1"]
    assert result["outputs"]["loop"]["results"] == ["processed:S1"]
    assert result["outputs"]["loop"]["count"] == 2
    assert result["outputs"]["loop"]["all_succeeded"] is True

@pytest.mark.asyncio
async def test_executor_foreach_body_honors_inactive_branch_outputs(tmp_path: Path) -> None:
    foreach_node = builtin_node_class("foreach")
    if_node = builtin_node_class("if_condition")

    class BranchRecorderNode:
        NODE_ID = "branch_recorder"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[tuple[str, Any]] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append((context.node_id, value))
            return {"outputs": {"out": f"{context.node_id}:{value}"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "foreach": foreach_node,
                "if_condition": if_node,
                "branch_recorder": BranchRecorderNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "foreach",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3"]},
                    "iteration_mode": {"value": "single"},
                    "collect_mode": {"value": "list"},
                },
                "outputs": {"iteration": {}, "results": {}, "count": {}, "all_succeeded": {}},
            },
            {
                "id": "route",
                "type": "if_condition",
                "inputs": {
                    "condition_mode": {"value": "string_equal"},
                    "compare_to": {"value": "S2"},
                },
                "outputs": {"true": {}, "false": {}, "condition_result": {}},
            },
            {"id": "true_body", "type": "branch_recorder", "outputs": {"out": {}}},
            {"id": "false_body", "type": "branch_recorder", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "route", "source_output": "iteration", "target_input": "value"},
            {"source_node": "route", "target_node": "true_body", "source_output": "true", "target_input": "value"},
            {"source_node": "route", "target_node": "false_body", "source_output": "false", "target_input": "value"},
            {"source_node": "true_body", "target_node": "loop", "source_output": "out", "target_input": "body_result"},
            {"source_node": "false_body", "target_node": "loop", "source_output": "out", "target_input": "body_result"},
        ],
    }
    BranchRecorderNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("foreach-branch-routing", workflow, force=True)

    assert result["status"] == "completed"
    assert BranchRecorderNode.calls == [
        ("false_body", "S1"),
        ("true_body", "S2"),
        ("false_body", "S3"),
    ]
    assert result["outputs"]["loop"]["results"] == [
        "false_body:S1",
        "true_body:S2",
        "false_body:S3",
    ]

@pytest.mark.asyncio
async def test_parallel_for_scatter_chunks_items() -> None:
    node = builtin_node_class("parallel_for")()

    result = await node.run(
        items=["chr1", "chr2", "chr3", "chr4", "chr5"],
        chunk_size=2,
        max_concurrency=3,
        gather="all",
    )

    assert result["outputs"] == {"iteration": None, "results": [], "completed_count": 0, "all_succeeded": False}
    assert result["inactive_outputs"] == ["iteration", "results", "completed_count", "all_succeeded"]
    assert result["flow_control"] == {
        "type": "parallel_for",
        "phase": "scatter",
        "chunks": [["chr1", "chr2"], ["chr3", "chr4"], ["chr5"]],
        "max_concurrency": 3,
        "gather": "all",
        "first_n": 1,
        "sort_key": "",
    }

@pytest.mark.asyncio
async def test_parallel_for_gathers_first_non_null_results() -> None:
    node = builtin_node_class("parallel_for")()

    any_result = await node.run(items=["a", "b"], gather="any", _parallel_results=[None, "ready", "late"])
    first_result = await node.run(
        items=["a", "b", "c"],
        gather="first",
        first_n=2,
        _parallel_results=["one", None, "two", "three"],
    )

    assert any_result["outputs"] == {
        "iteration": None,
        "results": "ready",
        "completed_count": 2,
        "all_succeeded": False,
    }
    assert any_result["inactive_outputs"] == ["iteration"]
    assert first_result["outputs"] == {
        "iteration": None,
        "results": ["one", "two"],
        "completed_count": 3,
        "all_succeeded": False,
    }

@pytest.mark.asyncio
async def test_parallel_for_sorts_dict_results_by_key() -> None:
    node = builtin_node_class("parallel_for")()

    result = await node.run(
        items=["S2", "S1", "S3"],
        gather="sorted",
        sort_key="sample",
        _parallel_results=[
            {"sample": "S2", "vcf": "s2.vcf"},
            None,
            {"sample": "S1", "vcf": "s1.vcf"},
        ],
    )

    assert result["outputs"] == {
        "iteration": None,
        "results": [
            {"sample": "S1", "vcf": "s1.vcf"},
            {"sample": "S2", "vcf": "s2.vcf"},
        ],
        "completed_count": 2,
        "all_succeeded": False,
    }
    assert result["flow_control"]["phase"] == "gather"

@pytest.mark.asyncio
async def test_executor_runs_parallel_for_body_subgraph_and_gathers_results(tmp_path: Path) -> None:
    parallel_for_node = builtin_node_class("parallel_for")

    class BodyNode:
        NODE_ID = "body"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[tuple[str, Any]] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append((context.node_id, value))
            return {"outputs": {"out": f"{context.node_id}:{value}"}}

    class CollectorNode:
        NODE_ID = "collector"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "parallel_for": parallel_for_node,
                "body": BodyNode,
                "collector": CollectorNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "fanout",
                "type": "parallel_for",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3"]},
                    "chunk_size": {"value": 1},
                    "max_concurrency": {"value": 2},
                    "gather": {"value": "all"},
                },
                "outputs": {"iteration": {}, "results": {}, "completed_count": {}, "all_succeeded": {}},
            },
            {"id": "step_a", "type": "body", "outputs": {"out": {}}},
            {"id": "step_b", "type": "body", "outputs": {"out": {}}},
            {"id": "after_fanout", "type": "collector", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "fanout", "target_node": "step_a", "source_output": "iteration", "target_input": "value"},
            {"source_node": "step_a", "target_node": "step_b", "source_output": "out", "target_input": "value"},
            {"source_node": "step_b", "target_node": "fanout", "source_output": "out", "target_input": "_parallel_results"},
            {"source_node": "fanout", "target_node": "after_fanout", "source_output": "results", "target_input": "value"},
        ],
    }
    BodyNode.calls = []
    CollectorNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("parallel-for-body", workflow, force=True)

    expected_results = [
        "step_b:step_a:S1",
        "step_b:step_a:S2",
        "step_b:step_a:S3",
    ]
    assert result["status"] == "completed"
    # Iterations run concurrently (max_concurrency=2), so cross-iteration call
    # order is completion timing, not contract. Within ONE iteration the body
    # order is sequential: step_a always completes before step_b of the same
    # item. The gathered `results` order below is the real contract.
    assert len(BodyNode.calls) == 6
    assert {node_id for node_id, _ in BodyNode.calls} == {"step_a", "step_b"}
    for item in ("S1", "S2", "S3"):
        a_index = BodyNode.calls.index(("step_a", item))
        b_index = BodyNode.calls.index(("step_b", f"step_a:{item}"))
        assert a_index < b_index, (item, a_index, b_index)
    assert result["outputs"]["fanout"]["iteration"] is None
    assert result["outputs"]["fanout"]["results"] == expected_results
    assert result["outputs"]["fanout"]["completed_count"] == 3
    assert result["outputs"]["fanout"]["all_succeeded"] is True
    assert CollectorNode.calls == [expected_results]
    assert result["outputs"]["after_fanout"] == {"out": expected_results}

@pytest.mark.asyncio
async def test_executor_parallel_for_honors_max_concurrency_and_preserves_result_order(tmp_path: Path) -> None:
    parallel_for_node = builtin_node_class("parallel_for")
    two_active = asyncio.Event()

    class SlowBodyNode:
        NODE_ID = "slow_body"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        active = 0
        max_active = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            type(self).active += 1
            type(self).max_active = max(type(self).max_active, type(self).active)
            try:
                if type(self).active == 2:
                    two_active.set()
                try:
                    await asyncio.wait_for(two_active.wait(), timeout=30)
                finally:
                    # When no second step came, the later ones need not wait as long.
                    two_active.set()
                # Time for a wrong third step to show up. A slow machine can
                # only miss it here, never report one that is not there.
                await asyncio.sleep(0.02)
                return {"outputs": {"out": f"done:{value}"}}
            finally:
                type(self).active -= 1

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "parallel_for": parallel_for_node,
                "slow_body": SlowBodyNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "fanout",
                "type": "parallel_for",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3", "S4"]},
                    "chunk_size": {"value": 1},
                    "max_concurrency": {"value": 2},
                    "gather": {"value": "all"},
                },
                "outputs": {"iteration": {}, "results": {}, "completed_count": {}, "all_succeeded": {}},
            },
            {"id": "body", "type": "slow_body", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "fanout", "target_node": "body", "source_output": "iteration", "target_input": "value"},
            {"source_node": "body", "target_node": "fanout", "source_output": "out", "target_input": "_parallel_results"},
        ],
    }
    SlowBodyNode.active = 0
    SlowBodyNode.max_active = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("parallel-for-concurrency", workflow, force=True)

    assert result["status"] == "completed"
    assert SlowBodyNode.max_active == 2
    assert result["outputs"]["fanout"]["results"] == ["done:S1", "done:S2", "done:S3", "done:S4"]
    assert result["outputs"]["fanout"]["completed_count"] == 4
    assert result["outputs"]["fanout"]["all_succeeded"] is True

@pytest.mark.asyncio
async def test_while_loop_initial_condition_false_converges_without_iteration(tmp_path: Path) -> None:
    node = builtin_node_class("while_loop")()
    marker = tmp_path / "done.txt"
    marker.write_text("ok", encoding="utf-8")

    result = await node.run(condition_mode="file_not_exists", value=str(marker), max_iterations=5)

    assert result["outputs"] == {"iteration": None, "results": [], "iterations": 0, "converged": True}
    assert result["inactive_outputs"] == ["iteration"]
    assert result["flow_control"]["phase"] == "completed"
    assert result["flow_control"]["is_complete"] is True

@pytest.mark.asyncio
async def test_while_loop_initial_condition_true_requests_iteration() -> None:
    node = builtin_node_class("while_loop")()

    result = await node.run(condition_mode="numeric_less", value=1, compare_to="3", max_iterations=5)

    assert result["outputs"] == {"iteration": None, "results": [], "iterations": 0, "converged": False}
    assert result["inactive_outputs"] == ["results", "iterations", "converged", "iteration"]
    assert result["flow_control"]["phase"] == "iterating"
    assert result["flow_control"]["is_complete"] is False
    assert result["flow_control"]["loop_state"]["iteration"] == 0
    assert result["flow_control"]["loop_state"]["max_iterations"] == 5

@pytest.mark.asyncio
async def test_while_loop_iteration_accumulates_result_and_converges() -> None:
    node = builtin_node_class("while_loop")()
    initial = await node.run(condition_mode="numeric_less", value=1, compare_to="3", max_iterations=5)
    loop_state = initial["flow_control"]["loop_state"]

    result = await node.run(
        condition_mode="numeric_less",
        value=4,
        compare_to="3",
        _is_loop_iteration=True,
        _loop_state=loop_state,
        _body_result={"iteration": 1, "score": 4},
    )

    assert result["outputs"] == {
        "iteration": None,
        "results": [{"iteration": 1, "score": 4}],
        "iterations": 1,
        "converged": True,
    }
    assert result["inactive_outputs"] == ["iteration"]
    assert result["flow_control"]["phase"] == "completed"
    assert result["flow_control"]["is_complete"] is True

@pytest.mark.asyncio
async def test_while_loop_honors_check_frequency_between_condition_checks() -> None:
    node = builtin_node_class("while_loop")()
    initial = await node.run(
        condition_mode="numeric_less",
        value=1,
        compare_to="3",
        max_iterations=5,
        check_frequency=2,
    )
    loop_state = initial["flow_control"]["loop_state"]

    first_iteration = await node.run(
        condition_mode="numeric_less",
        value=4,
        compare_to="3",
        _is_loop_iteration=True,
        _loop_state=loop_state,
        _body_result={"iteration": 1, "score": 4},
    )

    assert first_iteration["outputs"] == {
        "iteration": None,
        "results": [{"iteration": 1, "score": 4}],
        "iterations": 1,
        "converged": False,
    }
    assert first_iteration["inactive_outputs"] == ["results", "iterations", "converged", "iteration"]
    assert first_iteration["flow_control"]["phase"] == "iterating"
    assert first_iteration["flow_control"]["is_complete"] is False

    second_iteration = await node.run(
        condition_mode="numeric_less",
        value=4,
        compare_to="3",
        _is_loop_iteration=True,
        _loop_state=first_iteration["flow_control"]["loop_state"],
        _body_result={"iteration": 2, "score": 4},
    )

    assert second_iteration["outputs"] == {
        "iteration": None,
        "results": [
            {"iteration": 1, "score": 4},
            {"iteration": 2, "score": 4},
        ],
        "iterations": 2,
        "converged": True,
    }
    assert second_iteration["flow_control"]["phase"] == "completed"
    assert second_iteration["flow_control"]["is_complete"] is True

@pytest.mark.asyncio
async def test_while_loop_stops_at_max_iterations_without_convergence() -> None:
    node = builtin_node_class("while_loop")()
    initial = await node.run(condition_mode="boolean_is_true", value=True, max_iterations=1)
    loop_state = initial["flow_control"]["loop_state"]

    result = await node.run(
        condition_mode="boolean_is_true",
        value=True,
        _is_loop_iteration=True,
        _loop_state=loop_state,
        _body_result="round-1",
    )

    assert result["outputs"] == {"iteration": None, "results": ["round-1"], "iterations": 1, "converged": False}
    assert result["inactive_outputs"] == ["iteration"]
    assert result["flow_control"]["phase"] == "max_iterations"
    assert result["flow_control"]["is_complete"] is True

@pytest.mark.asyncio
async def test_executor_runs_while_loop_body_until_condition_is_false(tmp_path: Path) -> None:
    while_node = builtin_node_class("while_loop")

    class IncrementNode:
        NODE_ID = "increment"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            type(self).calls += 1
            return {"outputs": {"out": type(self).calls}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"while_loop": while_node, "increment": IncrementNode}.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "while_loop",
                "inputs": {
                    "condition_mode": {"value": "numeric_less"},
                    "value": {"value": 0},
                    "compare_to": {"value": "3"},
                    "max_iterations": {"value": 5},
                },
                "outputs": {"iteration": {}, "results": {}, "iterations": {}, "converged": {}},
            },
            {"id": "step", "type": "increment", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "step", "source_output": "iteration", "target_input": "value"},
            {"source_node": "step", "target_node": "loop", "source_output": "out", "target_input": "value"},
            {"source_node": "step", "target_node": "loop", "source_output": "out", "target_input": "_body_result"},
        ],
    }
    IncrementNode.calls = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("while-loop-body", workflow, force=True)

    assert result["status"] == "completed"
    assert IncrementNode.calls == 3
    assert result["outputs"]["loop"]["results"] == [1, 2, 3]
    assert result["outputs"]["loop"]["iterations"] == 3
    assert result["outputs"]["loop"]["converged"] is True

@pytest.mark.asyncio
async def test_executor_while_loop_honors_break_continue_break_signal(tmp_path: Path) -> None:
    while_node = builtin_node_class("while_loop")
    break_continue_node = builtin_node_class("break_continue")

    class BreakNode:
        NODE_ID = "break_node"
        RETURN_NAMES = ("signal", "value", "triggered", "reason")
        RETURN_TYPES = ("STRING", "ANY", "BOOLEAN", "STRING")
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            type(self).calls += 1
            return await break_continue_node().run(
                action="break",
                condition=True,
                value=value,
                reason="stop while loop",
            )

    class SentinelNode:
        NODE_ID = "sentinel"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            type(self).calls += 1
            return {"outputs": {"out": f"processed:{value}"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "while_loop": while_node,
                "break_node": BreakNode,
                "sentinel": SentinelNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "while_loop",
                "inputs": {
                    "condition_mode": {"value": "boolean_is_true"},
                    "value": {"value": True},
                    "max_iterations": {"value": 5},
                },
                "outputs": {"iteration": {}, "results": {}, "iterations": {}, "converged": {}},
            },
            {
                "id": "control",
                "type": "break_node",
                "outputs": {"signal": {}, "value": {}, "triggered": {}, "reason": {}},
            },
            {"id": "sentinel", "type": "sentinel", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "control", "source_output": "iteration", "target_input": "value"},
            {"source_node": "control", "target_node": "sentinel", "source_output": "value", "target_input": "value"},
            {"source_node": "sentinel", "target_node": "loop", "source_output": "out", "target_input": "_body_result"},
        ],
    }
    BreakNode.calls = 0
    SentinelNode.calls = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("while-loop-break", workflow, force=True)

    assert result["status"] == "completed"
    assert BreakNode.calls == 1
    assert SentinelNode.calls == 0
    assert result["outputs"]["loop"]["results"] == []
    assert result["outputs"]["loop"]["iterations"] == 1
    assert result["outputs"]["loop"]["converged"] is False

@pytest.mark.asyncio
async def test_executor_while_loop_honors_break_continue_continue_signal(tmp_path: Path) -> None:
    while_node = builtin_node_class("while_loop")
    break_continue_node = builtin_node_class("break_continue")

    class ContinueNode:
        NODE_ID = "continue_node"
        RETURN_NAMES = ("signal", "value", "triggered", "reason")
        RETURN_TYPES = ("STRING", "ANY", "BOOLEAN", "STRING")
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            type(self).calls += 1
            return await break_continue_node().run(
                action="continue",
                condition=True,
                value=False,
                reason="finish after skipped body",
            )

    class SentinelNode:
        NODE_ID = "sentinel"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            type(self).calls += 1
            return {"outputs": {"out": f"processed:{value}"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "while_loop": while_node,
                "continue_node": ContinueNode,
                "sentinel": SentinelNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "while_loop",
                "inputs": {
                    "condition_mode": {"value": "boolean_is_true"},
                    "value": {"value": True},
                    "max_iterations": {"value": 5},
                },
                "outputs": {"iteration": {}, "results": {}, "iterations": {}, "converged": {}},
            },
            {
                "id": "control",
                "type": "continue_node",
                "outputs": {"signal": {}, "value": {}, "triggered": {}, "reason": {}},
            },
            {"id": "sentinel", "type": "sentinel", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "control", "source_output": "iteration", "target_input": "value"},
            {"source_node": "control", "target_node": "sentinel", "source_output": "value", "target_input": "value"},
            {"source_node": "control", "target_node": "loop", "source_output": "value", "target_input": "value"},
            {
                "source_node": "control",
                "target_node": "loop",
                "source_output": "value",
                "target_input": "_body_result",
            },
        ],
    }
    ContinueNode.calls = 0
    SentinelNode.calls = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("while-loop-continue", workflow, force=True)

    assert result["status"] == "completed"
    assert ContinueNode.calls == 1
    assert SentinelNode.calls == 0
    assert result["outputs"]["loop"]["results"] == []
    assert result["outputs"]["loop"]["iterations"] == 1
    assert result["outputs"]["loop"]["converged"] is True

@pytest.mark.asyncio
async def test_while_loop_survives_non_path_feedback_value(tmp_path: Path) -> None:
    from bionodulo.nodes.builtin.flow_control_family.adapter import _WhileLoopContract

    blob = '{"best": "' + "ATG" * 400 + '"}'
    node = _WhileLoopContract()
    result = await node.run(
        value=blob,
        condition_mode="file_not_exists",
        max_iterations=3,
        check_frequency=1,
    )
    outputs = result["outputs"]
    assert outputs["converged"] is False

@pytest.mark.asyncio
async def test_while_loop_patience_tolerates_plateau_before_completing() -> None:
    """Convergence stopping with patience: a condition failing for a few
    iterations must not stop the loop early, and a recovery must reset the
    failure count; only patience+1 consecutive failures complete it."""
    node = builtin_node_class("while_loop")()

    def state_from(result: dict) -> dict:
        return result["flow_control"]["loop_state"]

    # Iteration 0 (initial call) initialises state with patience=2.
    result = await node.run(
        condition_mode="numeric_greater",
        value=1.0,
        compare_to="0.5",
        max_iterations=50,
        patience=2,
    )
    state = state_from(result)

    async def iterate(value: float, state: dict) -> dict:
        return await node.run(
            condition_mode="numeric_greater",
            value=value,
            compare_to="0.5",
            _loop_state=dict(state),
            _is_loop_iteration=True,
        )

    # Plateau: two failed conditions (0.0 <= 0.5) tolerated with patience=2.
    r = await iterate(0.0, state)

    state = state_from(r)
    assert not state["is_complete"], "first failure must be tolerated"
    r = await iterate(0.0, state)

    state = state_from(r)
    assert not state["is_complete"], "second failure must be tolerated"
    # Recovery resets the counter.
    r = await iterate(1.0, state)

    state = state_from(r)
    assert not state["is_complete"]
    assert state.get("consecutive_failures", 0) == 0
    # Three consecutive failures (patience 2 + 1) complete the loop.
    r = await iterate(0.0, state)

    state = state_from(r)
    assert not state["is_complete"]
    r = await iterate(0.0, state)

    state = state_from(r)
    assert not state["is_complete"]
    r = await iterate(0.0, state)

    state = state_from(r)
    assert state["is_complete"], "patience+1 consecutive failures must complete"
    assert r["outputs"]["converged"] is True

@pytest.mark.asyncio
async def test_while_loop_condition_operand_separate_from_value() -> None:
    """Convergence stopping: the condition operand is distinct from the data
    carried by 'value' (foreach items, loop-carried payloads).

    Design loops use 'value' to carry pair data through wl.iteration into the
    body; wiring best_so_far.improved into the SAME port breaks that flow. A
    dedicated 'condition' input stops the loop without touching data flow.
    """
    node = builtin_node_class("while_loop")()

    # Initial call: value is the data payload (a dict), condition is PI.
    result = await node.run(
        condition_mode="numeric_greater",
        value={"pair": "egfp__s13"},
        condition=3.14159,
        compare_to="0.5",
        max_iterations=50,
        patience=2,
    )
    state = result["flow_control"]["loop_state"]
    assert not state["is_complete"], "PI condition must start the loop"

    async def iterate(condition, state):
        return await node.run(
            condition_mode="numeric_greater",
            value={"pair": "egfp__s13"},
            condition=condition,
            compare_to="0.5",
            _loop_state=dict(state),
            _is_loop_iteration=True,
        )

    # Plateau on the condition; the value payload rides along untouched.
    r = await iterate(0.0, state)

    state = r["flow_control"]["loop_state"]
    assert not state["is_complete"]
    r = await iterate(0.0, state)

    state = r["flow_control"]["loop_state"]
    assert not state["is_complete"]
    r = await iterate(0.0, state)

    state = r["flow_control"]["loop_state"]
    assert state["is_complete"], "patience+1 consecutive failures complete"
    assert r["outputs"]["converged"] is True

@pytest.mark.asyncio
async def test_counter_accumulator_increments_shared_loop_state() -> None:
    node = builtin_node_class("counter_accumulator")()
    loop_state: dict[str, Any] = {}

    first = await node.run(operation="increment", accumulator_key="samples", _loop_state=loop_state, _iteration=0)
    second = await node.run(operation="increment", accumulator_key="samples", _loop_state=loop_state, _iteration=1)

    assert first["outputs"] == {"value": 1, "count": 0, "accumulator": {"samples": 1}}
    assert second["outputs"] == {"value": 2, "count": 1, "accumulator": {"samples": 2}}
    assert loop_state == {"samples": 2}

@pytest.mark.asyncio
async def test_counter_accumulator_add_and_reset_operations() -> None:
    node = builtin_node_class("counter_accumulator")()
    loop_state: dict[str, Any] = {}

    added = await node.run(
        operation="add",
        operand=25,
        initial_value=100,
        accumulator_key="reads",
        _loop_state=loop_state,
        _iteration=3,
    )
    reset = await node.run(
        operation="reset",
        initial_value=10,
        accumulator_key="reads",
        _loop_state=loop_state,
        _iteration=4,
    )

    assert added["outputs"] == {"value": 125, "count": 3, "accumulator": {"reads": 125}}
    assert reset["outputs"] == {"value": 10, "count": 4, "accumulator": {"reads": 10}}

@pytest.mark.asyncio
async def test_counter_accumulator_appends_and_reports_length() -> None:
    node = builtin_node_class("counter_accumulator")()
    loop_state: dict[str, Any] = {}

    await node.run(operation="append", operand="S1", accumulator_key="samples", _loop_state=loop_state)
    appended = await node.run(operation="append", operand="S2", accumulator_key="samples", _loop_state=loop_state)
    length = await node.run(operation="length", accumulator_key="samples", _loop_state=loop_state, _iteration=2)

    assert appended["outputs"]["value"] == ["S1", "S2"]
    assert length["outputs"] == {"value": 2, "count": 2, "accumulator": {"samples": ["S1", "S2"]}}
    assert loop_state == {"samples": ["S1", "S2"]}

@pytest.mark.asyncio
async def test_counter_accumulator_length_leaves_the_list_in_place() -> None:
    node = builtin_node_class("counter_accumulator")()
    loop_state: dict[str, Any] = {}

    await node.run(operation="append", operand="S1", accumulator_key="samples", _loop_state=loop_state)
    await node.run(operation="length", accumulator_key="samples", _loop_state=loop_state)
    appended = await node.run(operation="append", operand="S2", accumulator_key="samples", _loop_state=loop_state)

    assert appended["outputs"]["value"] == ["S1", "S2"]

@pytest.mark.asyncio
async def test_counter_accumulator_starts_min_max_multiply_and_divide_at_the_first_operand() -> None:
    node = builtin_node_class("counter_accumulator")()

    async def fold(operation: str, operands: list[Any]) -> Any:
        loop_state: dict[str, Any] = {}
        value: Any = None
        for operand in operands:
            result = await node.run(
                operation=operation,
                operand=operand,
                accumulator_key="metric",
                _loop_state=loop_state,
            )
            value = result["outputs"]["value"]
        return value

    assert await fold("min", [5, 3, 8]) == 3
    assert await fold("max", [-5, -3]) == -3
    assert await fold("multiply", [5, 3]) == 15
    assert await fold("divide", [5]) == 5

@pytest.mark.asyncio
async def test_counter_accumulator_read_only_does_not_mutate_state() -> None:
    node = builtin_node_class("counter_accumulator")()
    loop_state: dict[str, Any] = {"reads": 42}

    result = await node.run(
        operation="add",
        operand=10,
        accumulator_key="reads",
        access_mode="read_only",
        _loop_state=loop_state,
        _iteration=7,
    )

    assert result["outputs"] == {"value": 42, "count": 7, "accumulator": {"reads": 42}}
    assert loop_state == {"reads": 42}

def test_best_so_far_joins_winning_sequence(tmp_path):
    """The e3 data-contract fix: with a candidates pool wired, the best record
    carries best_cds (the winning candidate's sequence), so downstream FASTA
    conversion of the winning design works. Seen live when the learned-
    evaluator leg died on "Column(s) not found: best_cds"."""
    import asyncio
    import json
    from types import SimpleNamespace

    from bionodulo.nodes.builtin.ml_design_family.best_so_far import BestSoFarNode

    pool = tmp_path / "candidates.tsv"
    pool.write_text(
        "id\tcds\tcomposite\ncand_1\tATGAAA\t1.2\ncand_2\tATGCCC\t1.9\n",
        encoding="utf-8",
    )
    ranked = tmp_path / "ranked.tsv"
    ranked.write_text(
        "id\tcomposite\ncand_2\t1.9\ncand_1\t1.2\n",
        encoding="utf-8",
    )
    node = BestSoFarNode()
    ctx = SimpleNamespace(node_dir=str(tmp_path))
    best_path, improved, score = asyncio.run(
        node.run(context=ctx, incoming=str(ranked), candidates=str(pool), mode="maximize", key="composite")
    )
    best = json.loads(Path(best_path).read_text(encoding="utf-8"))
    assert improved is True and score == 1.9
    assert best["id"] == "cand_2"
    assert best["best_cds"] == "ATGCCC"

def test_best_so_far_sequence_join_tolerates_missing_pool(tmp_path):
    """No candidates wired, or no sequence column, or no matching row: the best
    record is unchanged and nothing raises (backward-compatible behavior)."""
    import asyncio
    import json
    from types import SimpleNamespace

    from bionodulo.nodes.builtin.ml_design_family.best_so_far import BestSoFarNode

    ranked = tmp_path / "ranked.tsv"
    ranked.write_text("id\tcomposite\ncand_1\t1.5\n", encoding="utf-8")
    node = BestSoFarNode()
    ctx = SimpleNamespace(node_dir=str(tmp_path))

    # no candidates input at all
    best_path, _, _ = asyncio.run(
        node.run(context=ctx, incoming=str(ranked), mode="maximize", key="composite")
    )
    best = json.loads(Path(best_path).read_text(encoding="utf-8"))
    assert "best_cds" not in best

    # pool without the winning id
    pool = tmp_path / "pool.tsv"
    pool.write_text("id\tcds\nother\tATG\n", encoding="utf-8")
    best_path, _, _ = asyncio.run(
        node.run(context=ctx, incoming=str(ranked), candidates=str(pool), mode="maximize", key="composite")
    )
    best = json.loads(Path(best_path).read_text(encoding="utf-8"))
    assert "best_cds" not in best
