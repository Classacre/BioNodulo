"""Which environment a step of a run is started in."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution.engine import env_prefix
from bionodulo.execution.engine.env_prefix import WorkflowEnv, env_prefix_for_node, resolve_workflow_env
from bionodulo.execution.executor import WorkflowExecutor
from tests.support.builtin_registry import builtin_node_class
from tests.support.executor_doubles import StubRegistry, execution_settings


def test_env_prefix_skips_unready_env(tmp_path: Path) -> None:
    """A manifest left behind by a failed install must NOT be used to run.

    Previously the executor used the env as soon as a pixi.toml existed,
    so a half-installed (red) env wrapped every command in `pixi run` against an
    unsolvable env — which hangs the run. The env must be fully installed first.
    """
    from bionodulo.environments.plan import get_environment_plan_id, workflow_to_environment_plan
    from bionodulo.environments.store import get_env_dir

    class ToolNode:
        REQUIRED_CONDA_PACKAGES = ["samtools"]

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {}, "hidden": {}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"tool": ToolNode}.get(node_type)

    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())
    workflow = {"nodes": [{"id": "n1", "type": "tool"}], "edges": []}
    node = {"id": "n1", "type": "tool", "_node_class": ToolNode}

    # No manifest at all -> system PATH.
    assert env_prefix_for_node(executor.registry, node, resolve_workflow_env(executor, workflow)) == []

    # Manifest present but env never installed -> still system PATH (no pixi run).
    env_dir = get_env_dir(get_environment_plan_id(workflow_to_environment_plan(workflow, Registry())), tmp_path)
    env_dir.mkdir(parents=True, exist_ok=True)
    (env_dir / "pixi.toml").write_text("[workspace]\n", encoding="utf-8")
    assert resolve_workflow_env(executor, workflow).ready is False
    assert env_prefix_for_node(executor.registry, node, resolve_workflow_env(executor, workflow)) == []


def test_the_step_of_an_exported_pipeline_starts_its_programs_from_the_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pipeline made its environment. Without a prefix Coverage Plot, POD5 Subset and Python Code take the app's Python."""
    monkeypatch.setattr(env_prefix, "os", SimpleNamespace(name="posix"))
    on_path = WorkflowEnv(isolation="none", on_path=True)
    steps = {
        "reads_bigwig": type("ReadsBigWig", (), {"REQUIRED_CONDA_PACKAGES": ["pybigwig"]}),
        "needs_nothing": type("NeedsNothing", (), {"REQUIRED_CONDA_PACKAGES": []}),
    }

    def prefix(node_type: str, workflow_env: WorkflowEnv) -> list[str]:
        return env_prefix_for_node(steps, {"id": "n", "type": node_type}, workflow_env)

    assert prefix("reads_bigwig", on_path) == ["env"]
    # It runs in the app's own environment, so the app's Python is the right one.
    assert prefix("needs_nothing", on_path) == []
    assert prefix("reads_bigwig", WorkflowEnv(isolation="none")) == []


def test_named_env_prefix_uses_the_ready_workflow_manifest_and_locked_manta_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bionodulo.environments import pixi
    from bionodulo.environments.plan import get_environment_plan_id, workflow_to_environment_plan
    from bionodulo.environments.store import get_env_dir

    class DefaultNode:
        REQUIRED_CONDA_PACKAGES = ["samtools"]
        REQUIRED_EXECUTABLES: list[str] = []
        REQUIRED_R_PACKAGES: list[str] = []
        ENVIRONMENT: dict[str, str] = {}

    class MantaNode:
        REQUIRED_CONDA_PACKAGES = ["manta"]
        REQUIRED_EXECUTABLES: list[str] = []
        REQUIRED_R_PACKAGES: list[str] = []
        ENVIRONMENT = {"type": "pixi", "name": "manta"}

    class Registry:
        @staticmethod
        def get(node_type: str) -> type | None:
            return {"default": DefaultNode, "manta": MantaNode}.get(node_type)

    registry = Registry()
    workflow = {
        "nodes": [
            {"id": "sort", "type": "default"},
            {"id": "sv", "type": "manta"},
        ],
        "edges": [],
    }
    plan = workflow_to_environment_plan(workflow, registry)
    env_dir = get_env_dir(get_environment_plan_id(plan), tmp_path)
    (env_dir / ".pixi/envs/default/bin").mkdir(parents=True)
    (env_dir / ".pixi/envs/manta/bin").mkdir(parents=True)
    manifest_path = env_dir / "pixi.toml"
    manifest_path.write_text("[workspace]\n", encoding="utf-8")
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: Path("/opt/pixi"))

    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry)
    node = {"id": "sv", "type": "manta", "_node_class": MantaNode}

    assert env_prefix_for_node(executor.registry, node, resolve_workflow_env(executor, workflow)) == [
        str(Path("/opt/pixi")),
        "run",
        "--locked",
        "--manifest-path",
        str(manifest_path),
        "-e",
        "manta",
        "--",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("isolation", ["auto", "off"])
async def test_loop_body_nodes_follow_the_env_isolation_setting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    isolation: str,
) -> None:
    from bionodulo.environments import pixi
    from bionodulo.environments.plan import get_environment_plan_id, workflow_to_environment_plan
    from bionodulo.environments.store import get_env_dir

    class Tool:
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        REQUIRED_CONDA_PACKAGES = ["samtools"]
        prefixes: list[list[str]] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        def run(self, context: Any, value: Any) -> dict[str, Any]:
            Tool.prefixes.append(list(context.env_prefix))
            return {"outputs": {"out": value}}

    registry = StubRegistry({"foreach": builtin_node_class("foreach"), "tool": Tool})
    workflow = {
        "nodes": [
            {"id": "loop", "type": "foreach", "inputs": {"items": {"value": ["a", "b"]}}},
            {"id": "step", "type": "tool"},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "step", "source_output": "iteration", "target_input": "value"},
            {"source_node": "step", "target_node": "loop", "source_output": "out", "target_input": "body_result"},
        ],
    }
    plan = workflow_to_environment_plan(workflow, registry)
    env_dir = get_env_dir(get_environment_plan_id(plan), tmp_path)
    (env_dir / ".pixi/envs/default/bin").mkdir(parents=True)
    manifest_path = env_dir / "pixi.toml"
    manifest_path.write_text("[workspace]\n", encoding="utf-8")
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: Path("/opt/pixi"))
    Tool.prefixes = []
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=registry,
        settings=execution_settings(env_isolation=isolation),
    )

    result = await executor.execute("isolation", workflow, force=True)

    assert result["status"] == "completed", result["node_results"]
    expected = (
        [str(Path("/opt/pixi")), "run", "--locked", "--manifest-path", str(manifest_path), "--"]
        if isolation == "auto"
        else []
    )
    assert Tool.prefixes == [expected, expected]


@pytest.mark.asyncio
async def test_a_malformed_named_environment_fails_the_run_before_any_node(tmp_path: Path) -> None:
    class Ran:
        RETURN_NAMES = ("out",)
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {}, "hidden": {}}

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            Ran.calls += 1
            return {"outputs": {"out": 1}}

    class BadEnvironment(Ran):
        ENVIRONMENT = {"type": "pixi", "name": "not a valid name!"}

    events: list[tuple[str, dict[str, Any]]] = []
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry({"ran": Ran, "bad": BadEnvironment}),
        settings=execution_settings(env_isolation="auto"),
    )
    workflow = {"nodes": [{"id": "first", "type": "ran"}, {"id": "bad", "type": "bad"}], "edges": []}

    result = await executor.execute("bad-env", workflow, force=True, emit=lambda event, data: events.append((event, data)))

    assert result["status"] == "failed"
    assert "invalid named Pixi environment" in result["error"]
    assert Ran.calls == 0
    assert events and events[0][0] == "error"
