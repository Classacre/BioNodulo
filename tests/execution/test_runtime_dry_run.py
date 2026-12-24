"""Dry runs: the plan shown without running anything."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.command_node import CommandNode
from tests.support.paths import posix, posix_command


@pytest.mark.asyncio
async def test_executor_dry_run_preview_plans_command_outputs_and_cache(tmp_path: Path) -> None:
    class PreviewCommandNode(CommandNode):
        NODE_ID = "preview_command"
        COMMAND = ["echo", "{params.message}", ">", "{output}/result.out"]
        RETURN_TYPES = ("FILE",)
        RETURN_NAMES = ("result",)
        REQUIRED_EXECUTABLES = ["echo"]
        REQUIRED_CONDA_PACKAGES = ["coreutils"]
        SHELL = True

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"message": ("STRING", {})}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"preview_command": PreviewCommandNode}.get(node_type)

    workflow = {
        "parameters": [{"name": "message", "default": "hello"}],
        "nodes": [
            {
                "id": "preview",
                "type": "preview_command",
                "inputs": {"message": {"value": "{{message}}"}},
                "outputs": {"result": {}},
            }
        ],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    preview = await executor.dry_run(
        "dry-run-1",
        workflow,
        options={"parameters": {"message": "from-runtime"}},
    )

    assert preview["status"] == "dry_run"
    assert preview["run_id"] == "dry-run-1"
    assert preview["execution_order"] == ["preview"]
    node_plan = preview["nodes"][0]
    assert node_plan["node_id"] == "preview"
    assert node_plan["node_type"] == "preview_command"
    assert node_plan["inputs"]["message"] == "from-runtime"
    assert node_plan["params"]["message"] == "from-runtime"
    assert posix_command(node_plan["command"]) == posix(
        "echo from-runtime > "
        f"{tmp_path / 'runs' / 'dry-run-1' / 'preview' / 'preview_command' / 'result.out'}"
    )
    assert node_plan["shell"] is True
    assert node_plan["required_executables"] == ["echo"]
    assert node_plan["required_conda_packages"] == ["coreutils"]
    assert node_plan["cache"]["key"]
    assert node_plan["cache"]["hit"] is False
    assert node_plan["planned_outputs"] == {
        "result": str(tmp_path / "runs" / "dry-run-1" / "preview" / "preview_command" / "result.out")
    }
    assert not (tmp_path / "runs" / "dry-run-1" / "run_metadata.json").exists()


@pytest.mark.asyncio
async def test_executor_dry_run_redacts_secret_like_inputs_params_and_commands(tmp_path: Path) -> None:
    class SecretCommandNode(CommandNode):
        NODE_ID = "secret_command"
        COMMAND = ["curl", "-H", "Authorization: Bearer {params.api_key}", "{params.url}"]
        RETURN_TYPES = ("STRING",)
        RETURN_NAMES = ("result",)

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"secret_command": SecretCommandNode}.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "secret",
                "type": "secret_command",
                "params": {
                    "api_key": "secret-token",
                    "url": "https://example.test",
                },
                "outputs": {"result": {}},
            }
        ],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    preview = await executor.dry_run("secret-preview", workflow)

    node_plan = preview["nodes"][0]
    assert node_plan["params"]["api_key"] == "***"
    assert node_plan["params"]["url"] == "https://example.test"
    assert "secret-token" not in json.dumps(node_plan, sort_keys=True)
    assert "secret-token" not in json.dumps(preview, sort_keys=True)


@pytest.mark.asyncio
async def test_executor_dry_run_marks_checkpoint_resume_without_executing_upstream(tmp_path: Path) -> None:
    checkpoint_path = tmp_path / "checkpoints" / "saved.json"
    checkpoint_path.parent.mkdir()
    checkpoint_path.write_text(
        json.dumps({"version": "1.0", "checkpoint_name": "saved", "data": "restored"}),
        encoding="utf-8",
    )

    class AnyNode:
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

    class CheckpointNodeForTest:
        RETURN_NAMES = ("passthrough", "checkpoint_file", "checkpoint_info")

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

    class Registry:
        def get(self, node_type: str) -> type:
            return CheckpointNodeForTest if node_type == "checkpoint" else AnyNode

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
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    preview = await executor.dry_run(
        "resume-preview",
        workflow,
        options={
            "resume_checkpoint": {
                "checkpoint_name": "saved",
                "checkpoint_path": str(checkpoint_path),
                "compressed": False,
                "node_id": "checkpoint",
            }
        },
    )

    assert preview["status"] == "dry_run"
    assert preview["execution_order"] == ["checkpoint", "downstream"]
    assert preview["nodes"][0]["status"] == "resumed"
    assert preview["nodes"][0]["planned_outputs"]["passthrough"] == "restored"
    assert preview["resume_checkpoint"]["checkpoint_name"] == "saved"
