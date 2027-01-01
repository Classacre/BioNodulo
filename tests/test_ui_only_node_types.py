"""Notes and group frames are drawn by the editor and ignored by everything that runs."""

from __future__ import annotations

import asyncio
import copy
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.converter.portable import portable_pipeline
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue, RunRequest
from bionodulo.manager.resolver import resolve_workflow_async
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.ui_nodes import UI_ONLY_NODE_TYPES, is_ui_only
from bionodulo.workflow.validation import validate_workflow
from tests.support.builtin_registry import shared_builtin_registry

GROUP = {"id": "group_1", "type": "group", "position": [0, 0], "params": {}, "ui": {"title": "Group", "width": 600}}
NOTE = {"id": "note_1", "type": "note", "position": [0, 0], "params": {"text": "why"}}


def _string_to_debug() -> dict[str, Any]:
    return {
        "name": "ui only",
        "nodes": [
            {"id": "s", "type": "string_primitive", "params": {"value": "hi"}},
            {"id": "d", "type": "debug", "params": {}},
        ],
        "edges": [{"source_node": "s", "source_output": "value", "target_node": "d", "target_input": "value"}],
    }


def _with(*extra: dict[str, Any]) -> dict[str, Any]:
    workflow = _string_to_debug()
    workflow["nodes"].extend(copy.deepcopy(node) for node in extra)
    return workflow


def _subgraph(inner: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": "outer",
        "nodes": [
            {
                "id": "sg",
                "type": "subgraph",
                "params": {"workflow": inner, "input_ports": [], "output_ports": []},
            }
        ],
        "edges": [],
    }


@pytest.fixture(scope="module")
def registry() -> NodeRegistry:
    return shared_builtin_registry()


def test_ui_only_types() -> None:
    assert UI_ONLY_NODE_TYPES == {"note", "group"}
    assert is_ui_only("group") and is_ui_only("note")
    assert not any(is_ui_only(value) for value in ("debug", "subgraph", "", None, 3))


def test_group_frame_validates_and_stays_out_of_the_order(registry: NodeRegistry) -> None:
    result = validate_workflow(_with(GROUP, NOTE), registry)

    assert result.valid, result.errors
    assert result.sorted_node_order == ["s", "d"]
    assert not any("group" in warning for warning in result.warnings)


def test_group_inside_a_subgraph_validates(registry: NodeRegistry) -> None:
    result = validate_workflow(_subgraph(_with(GROUP)), registry)

    assert result.valid, result.errors
    assert result.sorted_node_order == ["sg", "sg/s", "sg/d"]


def test_resolver_ignores_group_frame(registry: NodeRegistry, tmp_path: Path) -> None:
    plain = asyncio.run(resolve_workflow_async(_string_to_debug(), registry, tmp_path))
    grouped = asyncio.run(resolve_workflow_async(_with(GROUP, NOTE), registry, tmp_path))

    assert grouped.missing_nodes == []
    assert grouped.legacy_runtime_required == plain.legacy_runtime_required
    assert grouped.execution_ready == plain.execution_ready
    assert grouped.env_id == plain.env_id


def test_resolver_reports_subgraph_contents_not_the_container(registry: NodeRegistry, tmp_path: Path) -> None:
    ready = asyncio.run(resolve_workflow_async(_subgraph(_with(GROUP)), registry, tmp_path))
    assert ready.missing_nodes == []
    assert ready.legacy_runtime_required is False

    inner = _string_to_debug()
    inner["nodes"].append({"id": "x", "type": "not_installed_tool", "params": {}})
    missing = asyncio.run(resolve_workflow_async(_subgraph(inner), registry, tmp_path))
    assert [node.node_type for node in missing.missing_nodes] == ["not_installed_tool"]


def test_api_validate_resolve_and_dry_run_ignore_group(monkeypatch, tmp_path: Path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    workflow = _with(GROUP)
    with TestClient(create_app()) as client:
        validated = client.post("/api/workflow/validate", json={"workflow": workflow}).json()
        resolved = client.post("/api/manager/resolve", json={"workflow": workflow}).json()
        sub_resolved = client.post("/api/manager/resolve", json={"workflow": _subgraph(_with(GROUP))}).json()
        preview = client.post("/api/runs", json={"name": "ui only", "dry_run": True, "workflow": workflow}).json()

    assert validated["valid"] is True, validated["errors"]
    assert validated["sorted_node_order"] == ["s", "d"]
    assert resolved["missing_nodes"] == []
    assert sub_resolved["missing_nodes"] == []
    assert preview["status"] == "dry_run"
    assert preview["execution_order"] == ["s", "d"]


@pytest.mark.asyncio
async def test_run_with_group_frame_completes(registry: NodeRegistry, tmp_path: Path) -> None:
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry)

    result = await executor.execute(run_id="grouped", workflow=_with(GROUP, NOTE), force=True)

    assert result["status"] == "completed", result.get("error")
    assert set(result["metadata"]["nodes"]) == {"s", "d"}


def test_queue_plan_and_exporters_skip_group(registry: NodeRegistry) -> None:
    workflow = _with(GROUP)
    workflow["edges"][0]["id"] = "e1"

    assert RunQueue._execution_plan_for_request(RunRequest(run_id="r", workflow=workflow)) == ["s", "d"]
    steps = portable_pipeline(workflow, registry).steps
    assert [(step.node_id, step.after) for step in steps] == [("s", ()), ("d", ("s",))]
