"""A second attempt of a step starts in a folder its failed attempt did not fill."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor


class _RetryPolicyNode:
    """Registers a retry policy for every later node, as the Retry node does."""

    RETURN_NAMES = ("passthrough", "retry_log")
    EXECUTOR_CACHE_POLICY = "always_run"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"input": ("ANY", {})},
            "optional": {"max_retries": ("INT", {"default": 1})},
        }

    def run(self, context, **kwargs: Any) -> dict[str, Any]:
        context.run_metadata.setdefault("retry_policies", []).append(
            {
                "node_id": context.node_id,
                "max_retries": int(kwargs.get("max_retries", 1)),
                "delay_seconds": 0.0,
                "backoff_multiplier": 1.0,
                "max_delay": 0.0,
                "retry_on": "all",
                "target_nodes": [],
                "delays_seconds": [0.0],
            }
        )
        return {"outputs": {"passthrough": kwargs["input"], "retry_log": "registered"}}


def _workflow(node_type: str, *, max_retries: int = 1) -> dict[str, Any]:
    return {
        "nodes": [
            {
                "id": "retry",
                "type": "retry",
                "outputs": {"passthrough": {}, "retry_log": {}},
                "params": {"input": "reads", "max_retries": max_retries},
            },
            {"id": "tool", "type": node_type, "outputs": {"out": {}}},
        ],
        "edges": [
            {
                "source_node": "retry",
                "target_node": "tool",
                "source_output": "passthrough",
                "target_input": "input",
            },
        ],
    }


def _executor(tmp_path: Path, node_class: type) -> WorkflowExecutor:
    class Registry:
        def get(self, node_type: str) -> type:
            return {"retry": _RetryPolicyNode, "tool": node_class}[node_type]

    return WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())


@pytest.mark.asyncio
async def test_a_tool_that_refuses_an_existing_folder_succeeds_on_the_second_attempt(
    tmp_path: Path,
) -> None:
    class RefusesItsOwnFolderNode:
        RETURN_NAMES = ("out",)
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            type(self).attempts += 1
            tool_out = Path(context.node_dir) / "tool_out"
            if tool_out.exists():
                raise RuntimeError(f"output folder {tool_out.name} already exists")
            tool_out.mkdir(parents=True)
            if type(self).attempts == 1:
                raise RuntimeError("transient failure after the folder was made")
            return {"outputs": {"out": f"{kwargs['input']}:attempt-{type(self).attempts}"}}

    result = await _executor(tmp_path, RefusesItsOwnFolderNode).execute(
        "retry-clean-folder", _workflow("tool")
    )

    assert result["status"] == "completed", result.get("error")
    assert result["outputs"]["tool"]["out"] == "reads:attempt-2"
    assert RefusesItsOwnFolderNode.attempts == 2


@pytest.mark.asyncio
async def test_what_was_staged_before_the_step_and_the_logs_of_the_failed_attempt_stay(
    tmp_path: Path,
) -> None:
    seen: list[list[str]] = []

    class WritesLogsAndJunkNode:
        RETURN_NAMES = ("out",)
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            type(self).attempts += 1
            node_dir = Path(context.node_dir)
            seen.append(sorted(path.name for path in node_dir.iterdir()))
            (node_dir / "tool.log").write_text(f"attempt {type(self).attempts}\n", encoding="utf-8")
            (node_dir / "partial.bam").write_bytes(b"partial")
            (node_dir / "work").mkdir(exist_ok=True)
            if type(self).attempts == 1:
                raise RuntimeError("transient failure")
            return {"outputs": {"out": f"{kwargs['input']}:done"}}

    executor = _executor(tmp_path, WritesLogsAndJunkNode)
    node_dir = Path(executor.workspace_dir) / "runs" / "retry-keeps-staged" / "tool"
    node_dir.mkdir(parents=True, exist_ok=True)
    (node_dir / "staged_input.fastq").write_text("@read\n", encoding="utf-8")

    result = await executor.execute("retry-keeps-staged", _workflow("tool"))

    assert result["status"] == "completed", result.get("error")
    assert WritesLogsAndJunkNode.attempts == 2
    # The second attempt saw what was staged and the log of the first, not its work.
    assert seen[0] == ["staged_input.fastq"]
    assert seen[1] == ["staged_input.fastq", "tool.log"]
    assert (node_dir / "staged_input.fastq").read_text(encoding="utf-8") == "@read\n"


@pytest.mark.asyncio
async def test_a_step_folder_that_does_not_exist_yet_is_no_error(tmp_path: Path) -> None:
    class MakesEverythingItselfNode:
        RETURN_NAMES = ("out",)
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            type(self).attempts += 1
            node_dir = Path(context.node_dir)
            tool_out = node_dir / "tool_out"
            if tool_out.exists():
                raise RuntimeError("output folder tool_out already exists")
            tool_out.mkdir(parents=True)
            if type(self).attempts == 1:
                raise RuntimeError("transient failure")
            return {"outputs": {"out": f"{kwargs['input']}:done"}}

    result = await _executor(tmp_path, MakesEverythingItselfNode).execute(
        "retry-no-folder-yet", _workflow("tool")
    )

    assert result["status"] == "completed", result.get("error")
    assert MakesEverythingItselfNode.attempts == 2


@pytest.mark.asyncio
async def test_a_step_without_a_retry_policy_keeps_everything_its_attempt_made(
    tmp_path: Path,
) -> None:
    class FailsOnceNode:
        RETURN_NAMES = ("out",)
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            type(self).attempts += 1
            (Path(context.node_dir) / "partial.bam").write_bytes(b"partial")
            raise RuntimeError("the only attempt fails")

    executor = _executor(tmp_path, FailsOnceNode)

    result = await executor.execute("retry-none", _workflow("tool", max_retries=0))

    assert result["status"] == "failed"
    assert FailsOnceNode.attempts == 1
    node_dir = Path(executor.workspace_dir) / "runs" / "retry-none" / "tool"
    assert (node_dir / "partial.bam").read_bytes() == b"partial"
