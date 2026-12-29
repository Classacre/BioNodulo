"""Resuming from a checkpoint and waiting at a pause step."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from tests.support.builtin_registry import builtin_node_class
from tests.support.executor_doubles import StubRegistry


@pytest.mark.asyncio
async def test_executor_resumes_downstream_from_checkpoint_artifact(tmp_path: Path) -> None:
    checkpoint_path = tmp_path / "checkpoints" / "saved.json"
    checkpoint_path.parent.mkdir()
    checkpoint_path.write_text(
        json.dumps({"version": "1.0", "checkpoint_name": "saved", "data": "restored"}),
        encoding="utf-8",
    )
    checkpoint_entry = {
        "checkpoint_name": "saved",
        "checkpoint_path": str(checkpoint_path),
        "compressed": False,
        "run_id": "previous",
        "node_id": "checkpoint",
        "node_type": "checkpoint",
    }

    class SourceNode:
        RETURN_NAMES = ("out",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> tuple[str]:
            self.calls.append(context.node_id)
            return ("fresh",)

    class CheckpointNodeForTest:
        RETURN_NAMES = ("passthrough", "checkpoint_file", "checkpoint_info")
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **kwargs: Any) -> tuple[Any, str, str]:
            self.calls.append(context.node_id)
            return (kwargs.get("input"), "", "{}")

    class DownstreamNode:
        RETURN_NAMES = ("out",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **kwargs: Any) -> tuple[str]:
            self.calls.append(kwargs["input"])
            return (f"downstream:{kwargs['input']}",)

    class Registry:
        def get(self, node_type: str) -> type:
            return {
                "source": SourceNode,
                "checkpoint": CheckpointNodeForTest,
                "downstream": DownstreamNode,
            }[node_type]

    workflow = {
        "nodes": [
            {"id": "source", "type": "source", "outputs": {"out": {}}},
            {"id": "checkpoint", "type": "checkpoint", "outputs": {"passthrough": {}, "checkpoint_file": {}, "checkpoint_info": {}}},
            {"id": "downstream", "type": "downstream", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "source", "target_node": "checkpoint", "source_output": "out", "target_input": "input"},
            {"source_node": "checkpoint", "target_node": "downstream", "source_output": "passthrough", "target_input": "input"},
        ],
    }
    SourceNode.calls = []
    CheckpointNodeForTest.calls = []
    DownstreamNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute(
        "resume-run",
        workflow,
        options={"resume_checkpoint": checkpoint_entry},
    )

    assert result["status"] == "completed"
    assert SourceNode.calls == []
    assert CheckpointNodeForTest.calls == []
    assert DownstreamNode.calls == ["restored"]
    assert result["node_results"]["checkpoint"]["status"] == "resumed"
    assert result["outputs"]["checkpoint"]["passthrough"] == "restored"
    assert result["outputs"]["downstream"] == {"out": "downstream:restored"}
    assert result["metadata"]["resume_checkpoint"]["node_id"] == "checkpoint"


async def _wait_for_pause_request(task: asyncio.Task[dict[str, Any]], pause_file: Path) -> None:
    async with asyncio.timeout(5):
        while not pause_file.exists():
            if task.done():
                await task  # Surface an executor exception instead of masking it as a missing file.
                pytest.fail("Workflow executor finished before creating the pause request")
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_workflow_executor_blocks_downstream_until_pause_approval(tmp_path: Path) -> None:
    from bionodulo.nodes.builtin.workflow_enhancement import PauseResumeNode

    class SourceNode:
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> tuple[str]:
            return ("review-me",)

    class DownstreamNode:
        RETURN_NAMES = ("out",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **kwargs: Any) -> tuple[str]:
            self.calls.append(kwargs["input"])
            return (f"approved:{kwargs['input']}",)

    class Registry:
        def get(self, node_type: str) -> type:
            return {
                "source": SourceNode,
                "pause_resume": PauseResumeNode,
                "downstream": DownstreamNode,
            }[node_type]

    workflow = {
        "nodes": [
            {"id": "source", "type": "source", "outputs": {"out": {}}},
            {
                "id": "pause",
                "type": "pause_resume",
                "params": {
                    "timeout_seconds": 0,
                    "default_action": "wait",
                    "message": "Review before downstream.",
                },
                "outputs": {"output": {}, "approved": {}, "pause_info": {}},
            },
            {"id": "downstream", "type": "downstream", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "source", "target_node": "pause", "source_output": "out", "target_input": "input"},
            {"source_node": "pause", "target_node": "downstream", "source_output": "output", "target_input": "input"},
        ],
    }
    DownstreamNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    cancel_event = asyncio.Event()
    task = asyncio.create_task(executor.execute("pause-run", workflow, cancel_event=cancel_event))
    pause_file = tmp_path / "pause_requests" / "pause-run__pause.json"
    try:
        await _wait_for_pause_request(task, pause_file)
        assert pause_file.exists()
        assert DownstreamNode.calls == []
        assert not task.done()

        PauseResumeNode.resolve_pause_request(pause_file, action="approve", reviewer="ana")
        result = await asyncio.wait_for(task, timeout=1)

        assert result["status"] == "completed"
        assert DownstreamNode.calls == ["review-me"]
        assert result["outputs"]["downstream"] == {"out": "approved:review-me"}
    finally:
        if not task.done():
            cancel_event.set()
            await asyncio.wait_for(task, timeout=5)


@pytest.mark.asyncio
async def test_workflow_executor_fails_when_pause_request_is_rejected(tmp_path: Path) -> None:
    from bionodulo.nodes.builtin.workflow_enhancement import PauseResumeNode

    class SourceNode:
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> tuple[str]:
            return ("review-me",)

    class DownstreamNode:
        RETURN_NAMES = ("out",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **kwargs: Any) -> tuple[str]:
            self.calls.append(kwargs["input"])
            return (f"approved:{kwargs['input']}",)

    class Registry:
        def get(self, node_type: str) -> type:
            return {
                "source": SourceNode,
                "pause_resume": PauseResumeNode,
                "downstream": DownstreamNode,
            }[node_type]

    workflow = {
        "nodes": [
            {"id": "source", "type": "source", "outputs": {"out": {}}},
            {
                "id": "pause",
                "type": "pause_resume",
                "params": {"timeout_seconds": 0, "default_action": "wait"},
                "outputs": {"output": {}, "approved": {}, "pause_info": {}},
            },
            {"id": "downstream", "type": "downstream", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "source", "target_node": "pause", "source_output": "out", "target_input": "input"},
            {"source_node": "pause", "target_node": "downstream", "source_output": "output", "target_input": "input"},
        ],
    }
    DownstreamNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    cancel_event = asyncio.Event()
    task = asyncio.create_task(executor.execute("pause-reject-run", workflow, cancel_event=cancel_event))
    pause_file = tmp_path / "pause_requests" / "pause-reject-run__pause.json"
    try:
        await _wait_for_pause_request(task, pause_file)
        PauseResumeNode.resolve_pause_request(pause_file, action="reject", reviewer="ana")
        result = await asyncio.wait_for(task, timeout=1)

        assert result["status"] == "failed"
        assert "Pause request rejected" in result["node_results"]["pause"]["error"]
        assert DownstreamNode.calls == []
    finally:
        if not task.done():
            cancel_event.set()
            await asyncio.wait_for(task, timeout=5)


@pytest.mark.asyncio
async def test_a_step_does_not_wait_for_a_decision_nobody_can_make_any_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The folder with the review requests was deleted while the step waited."""
    pause = builtin_node_class("pause_resume")
    monkeypatch.setattr(sys.modules[pause.__mro__[1].__module__], "_UNREADABLE_REQUEST_SECONDS", 0.3)
    executor = WorkflowExecutor(
        workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=StubRegistry({"pause_resume": pause})
    )
    workflow = {"nodes": [{"id": "pause", "type": "pause_resume", "params": {"input": "x"}}], "edges": []}
    task = asyncio.create_task(executor.execute("gone", workflow))
    pause_file = tmp_path / "pause_requests" / "gone__pause.json"
    await _wait_for_pause_request(task, pause_file)
    pause_file.unlink()

    result = await asyncio.wait_for(task, timeout=20)
    assert "can no longer be read" in result["node_results"]["pause"]["error"]


@pytest.mark.asyncio
async def test_workflow_executor_cancels_while_pause_request_is_waiting(tmp_path: Path) -> None:
    from bionodulo.nodes.builtin.workflow_enhancement import PauseResumeNode

    class SourceNode:
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> tuple[str]:
            return ("review-me",)

    class Registry:
        def get(self, node_type: str) -> type:
            return {
                "source": SourceNode,
                "pause_resume": PauseResumeNode,
            }[node_type]

    workflow = {
        "nodes": [
            {"id": "source", "type": "source", "outputs": {"out": {}}},
            {
                "id": "pause",
                "type": "pause_resume",
                "params": {"timeout_seconds": 0, "default_action": "wait"},
                "outputs": {"output": {}, "approved": {}, "pause_info": {}},
            },
        ],
        "edges": [
            {"source_node": "source", "target_node": "pause", "source_output": "out", "target_input": "input"},
        ],
    }
    cancel_event = asyncio.Event()
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    task = asyncio.create_task(executor.execute("pause-cancel-run", workflow, cancel_event=cancel_event))
    pause_path = tmp_path / "pause_requests" / "pause-cancel-run__pause.json"
    try:
        await _wait_for_pause_request(task, pause_path)
        assert pause_path.exists()
        assert not task.done()
        cancel_event.set()
        result = await asyncio.wait_for(task, timeout=1)

        assert result["status"] == "cancelled"
        saved = json.loads((tmp_path / "pause_requests" / "pause-cancel-run__pause.json").read_text(encoding="utf-8"))
        assert saved["status"] == "cancelled"
        assert saved["approved"] is False
    finally:
        if not task.done():
            cancel_event.set()
            await asyncio.wait_for(task, timeout=5)
