"""What a node is given about its run, and what the run keeps about each node."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from tests.support.executor_doubles import StubRegistry, execution_settings


@pytest.mark.asyncio
async def test_workflow_executor_passes_registry_to_node_context(tmp_path: Path) -> None:
    class RegistryAwareNode:
        RETURN_NAMES = ("registry_name",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> dict[str, Any]:
            return {"outputs": {"registry_name": context.registry.name}}

    class Registry:
        name = "runtime-registry"

        def get(self, node_type: str) -> type[RegistryAwareNode] | None:
            return {"registry_aware": RegistryAwareNode}.get(node_type)

    workflow = {
        "nodes": [{"id": "reader", "type": "registry_aware", "outputs": {"registry_name": {}}}],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("registry-context-run", workflow)

    assert result["status"] == "completed"
    assert result["outputs"]["reader"] == {"registry_name": "runtime-registry"}


@pytest.mark.asyncio
async def test_workflow_executor_context_exposes_executor_and_shared_run_metadata(tmp_path: Path) -> None:
    class ContextProbeNode:
        RETURN_NAMES = ("out",)
        observations: list[dict[str, Any]] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> dict[str, Any]:
            context.run_metadata.setdefault("context_probe", []).append(context.node_id)
            self.observations.append({
                "node_id": context.node_id,
                "has_executor": context.executor is not None,
                "shared_metadata": context.run_metadata,
            })
            return {"outputs": {"out": context.node_id}}

    class Registry:
        def get(self, _node_type: str) -> type[ContextProbeNode]:
            return ContextProbeNode

    workflow = {
        "nodes": [{"id": "probe", "type": "context_probe", "outputs": {"out": {}}}],
        "edges": [],
    }
    ContextProbeNode.observations = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("context-run", workflow)

    assert result["status"] == "completed"
    assert result["metadata"]["context_probe"] == ["probe"]
    assert ContextProbeNode.observations == [{
        "node_id": "probe",
        "has_executor": True,
        "shared_metadata": result["metadata"],
    }]


@pytest.mark.asyncio
async def test_workflow_executor_persists_artifacts_in_run_metadata(tmp_path: Path) -> None:
    class FileWriterNode:
        RETURN_TYPES = ("FILE",)
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> dict[str, Any]:
            output_path = context.node_dir / "result.txt"
            output_path.write_bytes(b"persisted artifact\n")
            return {"outputs": {"out": str(output_path)}}

    class Registry:
        def get(self, _node_type: str) -> type[FileWriterNode]:
            return FileWriterNode

    workflow = {
        "nodes": [{"id": "writer", "type": "file_writer", "outputs": {"out": {}}}],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("artifact-run", workflow)

    metadata_path = tmp_path / "runs" / "artifact-run" / "run_metadata.json"
    persisted = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert result["artifacts"] == [
        {
            "node_id": "writer",
            "node_type": "file_writer",
            "port": "out",
            "path": str(tmp_path / "runs" / "artifact-run" / "writer" / "result.txt"),
            "size": len("persisted artifact\n"),
        }
    ]
    assert persisted["artifacts"] == result["artifacts"]


@pytest.mark.asyncio
async def test_failed_node_keeps_its_error_and_attempts_when_the_run_continues(tmp_path: Path) -> None:
    class Boom:
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {}, "hidden": {}}

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            raise RuntimeError("tool exploded")

    class Fine:
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {}, "hidden": {}}

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            return {"outputs": {"out": "ok"}}

    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry({"boom": Boom, "fine": Fine}),
        settings=execution_settings(env_isolation="off"),
    )
    workflow = {"nodes": [{"id": "boom", "type": "boom"}, {"id": "fine", "type": "fine"}], "edges": []}

    result = await executor.execute("keep-errors", workflow, force=True, options={"stop_on_error": False})

    assert result["status"] == "failed"
    stored = json.loads((tmp_path / "runs" / "keep-errors" / "run_metadata.json").read_text(encoding="utf-8"))
    failed = stored["nodes"]["boom"]
    assert failed["status"] == "failed"
    assert "tool exploded" in failed["error"]
    assert failed["attempts"] == 1
    assert stored["nodes"]["fine"]["status"] == "completed"
    assert stored["nodes"]["fine"]["output_summary"] == {"out": "ok"}


@pytest.mark.asyncio
async def test_run_metadata_keeps_node_times_and_a_bounded_output_summary(tmp_path: Path) -> None:
    class Wide:
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {}, "hidden": {}}

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            outputs: dict[str, Any] = {
                "text": "x" * 5000,
                "count": 3,
                "ratio": 0.5,
                "flag": True,
                "nothing": None,
                "not_a_number": float("nan"),
                "table": [1, 2],
                "record": {"a": 1},
                "api_token": "secret-value",
            }
            outputs.update({f"extra_{index}": index for index in range(10)})
            return {"outputs": outputs}

    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry({"wide": Wide}),
        settings=execution_settings(env_isolation="off"),
    )

    before = time.time()
    result = await executor.execute("summary", {"nodes": [{"id": "wide", "type": "wide"}], "edges": []}, force=True)
    after = time.time()

    assert result["status"] == "completed"
    stored = json.loads((tmp_path / "runs" / "summary" / "run_metadata.json").read_text(encoding="utf-8"))
    entry = stored["nodes"]["wide"]
    assert before <= entry["started_at"] <= entry["finished_at"] <= after
    summary = entry["output_summary"]
    assert len(summary) == 12
    assert summary["text"] == "x" * 200
    assert summary["count"] == 3 and summary["ratio"] == 0.5 and summary["flag"] is True
    assert summary["nothing"] is None
    assert summary["api_token"] == "***"
    assert not {"not_a_number", "table", "record"} & set(summary)
    # The run result itself still carries every output in full.
    assert result["node_results"]["wide"]["outputs"]["text"] == "x" * 5000
