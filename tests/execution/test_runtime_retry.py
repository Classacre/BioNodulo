"""Failing steps: continue on fail and the retry policy."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry


@pytest.mark.asyncio
async def test_workflow_executor_continue_on_fail_routes_error_outputs(tmp_path: Path) -> None:
    class FailingNode:
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> dict[str, Any]:
            raise RuntimeError("tool_error: alignment failed")

    class CaptureNode:
        calls: list[str] = []
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"message": ("STRING", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            type(self).calls.append(str(kwargs["message"]))
            return {"outputs": {"out": f"handled:{kwargs['message']}"}}

    class Registry:
        def get(self, node_type: str) -> type:
            return {
                "failing": FailingNode,
                "capture": CaptureNode,
            }[node_type]

    workflow = {
        "nodes": [
            {
                "id": "bad",
                "type": "failing",
                "continueOnFail": True,
                "outputs": {
                    "out": {},
                    "error": {},
                    "error_message": {},
                    "error_type": {},
                    "traceback": {},
                    "attempts": {},
                },
            },
            {"id": "handler", "type": "capture", "outputs": {"out": {}}},
        ],
        "edges": [
            {
                "source_node": "bad",
                "target_node": "handler",
                "source_output": "error",
                "target_input": "message",
            },
        ],
    }
    CaptureNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("continue-on-fail-run", workflow)

    assert result["status"] == "completed"
    assert result["node_results"]["bad"]["status"] == "failed"
    assert result["node_results"]["bad"]["continue_on_fail"] is True
    assert "tool_error: alignment failed" in result["node_results"]["bad"]["error"]
    assert result["outputs"]["bad"]["error"] == "Execution failed for bad: tool_error: alignment failed"
    assert result["outputs"]["bad"]["error_message"] == "tool_error: alignment failed"
    assert result["outputs"]["bad"]["error_type"] == "RuntimeError"
    assert result["outputs"]["bad"]["attempts"] == 1
    assert CaptureNode.calls == ["Execution failed for bad: tool_error: alignment failed"]
    assert result["outputs"]["handler"] == {"out": "handled:Execution failed for bad: tool_error: alignment failed"}
    assert result["metadata"]["failed_nodes"] == ["bad"]
    assert result["metadata"]["status"] == "completed"


@pytest.mark.asyncio
async def test_workflow_executor_continue_on_fail_accepts_meta_flag(tmp_path: Path) -> None:
    class FailingNode:
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> dict[str, Any]:
            raise ValueError("validation: missing sample")

    class Registry:
        def get(self, _node_type: str) -> type[FailingNode]:
            return FailingNode

    workflow = {
        "nodes": [
            {
                "id": "bad",
                "type": "failing",
                "meta": {"continue_on_fail": True},
                "outputs": {"error": {}, "error_message": {}},
            }
        ],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("continue-on-fail-meta-run", workflow)

    assert result["status"] == "completed"
    assert result["node_results"]["bad"]["status"] == "failed"
    assert result["outputs"]["bad"]["error_message"] == "validation: missing sample"


@pytest.mark.asyncio
async def test_workflow_executor_retries_downstream_node_after_retry_policy(tmp_path: Path) -> None:
    class RetryPolicyNode:
        RETURN_NAMES = ("passthrough", "retry_log")
        EXECUTOR_CACHE_POLICY = "always_run"

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {
                "required": {"input": ("ANY", {})},
                "optional": {
                    "max_retries": ("INT", {"default": 1}),
                    "delay_seconds": ("FLOAT", {"default": 0.0}),
                    "backoff_multiplier": ("FLOAT", {"default": 1.0}),
                    "max_delay": ("INT", {"default": 1}),
                    "retry_on": (["all"], {"default": "all"}),
                    "only_retry_specific_nodes": ("STRING", {"default": ""}),
                },
            }

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            policy = {
                "node_id": context.node_id,
                "max_retries": int(kwargs.get("max_retries", 1)),
                "delay_seconds": float(kwargs.get("delay_seconds", 0.0)),
                "backoff_multiplier": float(kwargs.get("backoff_multiplier", 1.0)),
                "max_delay": float(kwargs.get("max_delay", 1.0)),
                "retry_on": str(kwargs.get("retry_on", "all")),
                "target_nodes": [
                    value.strip()
                    for value in str(kwargs.get("only_retry_specific_nodes", "")).split(",")
                    if value.strip()
                ],
                "delays_seconds": [0.0],
            }
            context.run_metadata.setdefault("retry_policies", []).append(policy)
            return {"outputs": {"passthrough": kwargs["input"], "retry_log": "registered"}}

    class FlakyNode:
        NODE_ID = "flaky_registered"
        RETURN_NAMES = ("out",)
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            type(self).attempts += 1
            if type(self).attempts == 1:
                raise RuntimeError("temporary failure")
            return {"outputs": {"out": f"{kwargs['input']}:attempt-{type(self).attempts}"}}

    class Registry:
        def get(self, node_type: str) -> type:
            return {
                "retry": RetryPolicyNode,
                "flaky": FlakyNode,
            }[node_type]

    workflow = {
        "nodes": [
            {
                "id": "retry",
                "type": "retry",
                "outputs": {"passthrough": {}, "retry_log": {}},
                "params": {"input": "reads", "max_retries": 1, "delay_seconds": 0.0},
            },
            {"id": "flaky", "type": "flaky", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "retry", "target_node": "flaky", "source_output": "passthrough", "target_input": "input"},
        ],
    }
    FlakyNode.attempts = 0
    events: list[tuple[str, dict[str, Any]]] = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("retry-run", workflow, emit=lambda event, payload: events.append((event, payload)))

    assert result["status"] == "completed"
    assert result["outputs"]["flaky"]["out"] == "reads:attempt-2"
    assert result["node_results"]["flaky"]["attempts"] == 2
    assert FlakyNode.attempts == 2
    assert (
        "node_retry",
        {
            "run_id": "retry-run", "node_id": "flaky", "attempt": 2, "max_attempts": 2, "scope": "outer",
            "error": "temporary failure", "delay_seconds": 0.0,
        },
    ) in events


@pytest.mark.asyncio
async def test_workflow_executor_retry_policy_applies_to_branch_descendants(tmp_path: Path) -> None:
    class RetryPolicyNode:
        RETURN_NAMES = ("passthrough", "retry_log")
        EXECUTOR_CACHE_POLICY = "always_run"

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {
                "required": {"input": ("ANY", {})},
                "optional": {"max_retries": ("INT", {"default": 1}), "delay_seconds": ("FLOAT", {"default": 0.0})},
            }

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            context.run_metadata.setdefault("retry_policies", []).append({
                "node_id": context.node_id,
                "max_retries": int(kwargs.get("max_retries", 1)),
                "delay_seconds": float(kwargs.get("delay_seconds", 0.0)),
                "backoff_multiplier": 1.0,
                "max_delay": 1.0,
                "retry_on": "all",
                "target_nodes": [],
                "delays_seconds": [0.0],
            })
            return {"outputs": {"passthrough": kwargs["input"], "retry_log": "registered"}}

    class PrepNode:
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            return {"outputs": {"out": f"{kwargs['input']}:prepared"}}

    class FlakyNode:
        RETURN_NAMES = ("out",)
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            type(self).attempts += 1
            if type(self).attempts == 1:
                raise RuntimeError("descendant transient failure")
            return {"outputs": {"out": f"{kwargs['input']}:attempt-{type(self).attempts}"}}

    class Registry:
        def get(self, node_type: str) -> type:
            return {
                "retry": RetryPolicyNode,
                "prep": PrepNode,
                "flaky": FlakyNode,
            }[node_type]

    workflow = {
        "nodes": [
            {
                "id": "retry",
                "type": "retry",
                "outputs": {"passthrough": {}, "retry_log": {}},
                "params": {"input": "reads", "max_retries": 1, "delay_seconds": 0.0},
            },
            {"id": "prep", "type": "prep", "outputs": {"out": {}}},
            {"id": "flaky", "type": "flaky", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "retry", "target_node": "prep", "source_output": "passthrough", "target_input": "input"},
            {"source_node": "prep", "target_node": "flaky", "source_output": "out", "target_input": "input"},
        ],
    }
    FlakyNode.attempts = 0
    events: list[tuple[str, dict[str, Any]]] = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute(
        "retry-descendant-run",
        workflow,
        emit=lambda event, payload: events.append((event, payload)),
    )

    assert result["status"] == "completed"
    assert result["outputs"]["flaky"]["out"] == "reads:prepared:attempt-2"
    assert result["node_results"]["flaky"]["attempts"] == 2
    assert FlakyNode.attempts == 2
    assert (
        "node_retry",
        {
            "run_id": "retry-descendant-run", "node_id": "flaky", "attempt": 2, "max_attempts": 2, "scope": "outer",
            "error": "descendant transient failure", "delay_seconds": 0.0,
        },
    ) in events


@pytest.mark.asyncio
async def test_workflow_executor_retry_policy_respects_specific_target_nodes(tmp_path: Path) -> None:
    class RetryPolicyNode:
        RETURN_NAMES = ("passthrough", "retry_log")
        EXECUTOR_CACHE_POLICY = "always_run"

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {
                "required": {"input": ("ANY", {})},
                "optional": {
                    "max_retries": ("INT", {"default": 2}),
                    "delay_seconds": ("FLOAT", {"default": 0.0}),
                    "only_retry_specific_nodes": ("STRING", {"default": "flaky_allowed"}),
                },
            }

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            context.run_metadata.setdefault("retry_policies", []).append({
                "node_id": context.node_id,
                "max_retries": int(kwargs.get("max_retries", 2)),
                "delay_seconds": float(kwargs.get("delay_seconds", 0.0)),
                "backoff_multiplier": 1.0,
                "max_delay": 1.0,
                "retry_on": "all",
                "target_nodes": [
                    value.strip()
                    for value in str(kwargs.get("only_retry_specific_nodes", "")).split(",")
                    if value.strip()
                ],
                "delays_seconds": [0.0, 0.0],
            })
            return {"outputs": {"passthrough": kwargs["input"], "retry_log": "registered"}}

    class FlakyNode:
        RETURN_NAMES = ("out",)
        attempts_by_node: dict[str, int] = {}

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            attempts = type(self).attempts_by_node.get(context.node_id, 0) + 1
            type(self).attempts_by_node[context.node_id] = attempts
            raise RuntimeError(f"{context.node_id} fails on attempt {attempts}")

    class Registry:
        def get(self, node_type: str) -> type:
            return {
                "retry": RetryPolicyNode,
                "flaky": FlakyNode,
            }[node_type]

    workflow = {
        "nodes": [
            {
                "id": "retry",
                "type": "retry",
                "outputs": {"passthrough": {}, "retry_log": {}},
                "params": {
                    "input": "reads",
                    "max_retries": 2,
                    "delay_seconds": 0.0,
                    "only_retry_specific_nodes": "flaky_allowed",
                },
            },
            {"id": "flaky_blocked", "type": "flaky", "outputs": {"out": {}}},
        ],
        "edges": [
            {
                "source_node": "retry",
                "target_node": "flaky_blocked",
                "source_output": "passthrough",
                "target_input": "input",
            },
        ],
    }
    FlakyNode.attempts_by_node = {}
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("retry-target-run", workflow)

    assert result["status"] == "failed"
    assert FlakyNode.attempts_by_node == {"flaky_blocked": 1}
    assert result["node_results"]["flaky_blocked"]["attempts"] == 1


@pytest.mark.asyncio
async def test_workflow_executor_consumes_registered_retry_node_policy(tmp_path: Path) -> None:
    class FlakyNode:
        NODE_ID = "flaky_registered"
        RETURN_NAMES = ("out",)
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            type(self).attempts += 1
            if type(self).attempts == 1:
                raise RuntimeError("transient CLI failure")
            return {"outputs": {"out": f"{kwargs['input']}:ok"}}

    registry = NodeRegistry.create_isolated()
    registry.register(FlakyNode)
    workflow = {
        "nodes": [
            {
                "id": "retry",
                "type": "retry",
                "outputs": {"passthrough": {}, "retry_log": {}},
                "params": {
                    "input": "sample.bam",
                    "max_retries": 1,
                    "delay_seconds": 0.0,
                    "backoff_multiplier": 1.0,
                    "max_delay": 1,
                    "retry_on": "all",
                },
            },
            {"id": "flaky", "type": "flaky_registered", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "retry", "target_node": "flaky", "source_output": "passthrough", "target_input": "input"},
        ],
    }
    FlakyNode.attempts = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry)

    result = await executor.execute("registered-retry-run", workflow)

    assert result["status"] == "completed"
    assert result["outputs"]["flaky"]["out"] == "sample.bam:ok"
    assert result["metadata"]["retry_policies"][0]["executor_retry_supported"] is True
    assert result["node_results"]["flaky"]["attempts"] == 2
