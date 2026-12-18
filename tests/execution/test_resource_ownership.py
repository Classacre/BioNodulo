from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import bionodulo.execution.hpc_job_runner as hpc_job_runner


class _Cache:
    def __init__(self, cache_dir: Path, events: list[str]) -> None:
        self.cache_dir = cache_dir
        self.events = events
        self.closed = False

    def close(self) -> None:
        self.events.append("cache-close")
        self.closed = True


def _builder(events: list[str], executor: Any) -> Any:
    def build_executor(workspace: Path, **kwargs: Any) -> Any:
        events.append("build")
        executor.workspace = workspace
        assert kwargs == {"cache_dir": workspace / "cache"}
        return executor

    return build_executor


@pytest.mark.asyncio
async def test_hpc_runner_closes_cache_after_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    cache = _Cache(tmp_path / "workspace" / "cache", events)

    class Executor:
        def __init__(self) -> None:
            self.cache = cache

        async def execute(self, **kwargs: Any) -> dict[str, Any]:
            events.append("execute")
            assert kwargs["run_id"] == "run-1"
            return {"status": "completed"}

    executor = Executor()
    workflow_path = tmp_path / "workflow.json"
    workflow_path.write_text('{"nodes": [], "edges": []}', encoding="utf-8")
    monkeypatch.setattr(hpc_job_runner, "build_executor", _builder(events, executor))

    result = await hpc_job_runner._execute(
        SimpleNamespace(
            workflow=str(workflow_path),
            workspace=str(tmp_path / "workspace"),
            run_id="run-1",
        )
    )

    assert result == {"status": "completed"}
    assert executor.workspace == tmp_path / "workspace"
    assert cache.closed
    assert events == ["build", "execute", "cache-close"]


@pytest.mark.asyncio
async def test_hpc_runner_closes_cache_and_preserves_execution_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    cache = _Cache(tmp_path / "workspace" / "cache", events)

    class Executor:
        def __init__(self) -> None:
            self.cache = cache

        async def execute(self, **_kwargs: Any) -> dict[str, Any]:
            events.append("execute")
            raise RuntimeError("workflow failed")

    workflow_path = tmp_path / "workflow.json"
    workflow_path.write_text('{"nodes": [], "edges": []}', encoding="utf-8")
    monkeypatch.setattr(hpc_job_runner, "build_executor", _builder(events, Executor()))

    with pytest.raises(RuntimeError, match="workflow failed"):
        await hpc_job_runner._execute(
            SimpleNamespace(
                workflow=str(workflow_path),
                workspace=str(tmp_path / "workspace"),
                run_id="run-fail",
            )
        )

    assert cache.closed
    assert events == ["build", "execute", "cache-close"]


@pytest.mark.asyncio
async def test_hpc_runner_keeps_its_cache_in_the_job_workspace_whatever_the_project_root_says(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    elsewhere = tmp_path / "elsewhere"
    monkeypatch.setenv("BIONODULO_PROJECT_ROOT", str(elsewhere))
    workspace = tmp_path / "workspace"
    workflow_path = tmp_path / "workflow.json"
    workflow_path.write_text('{"nodes": [], "edges": []}', encoding="utf-8")
    built: list[Any] = []
    build_executor = hpc_job_runner.build_executor

    def keep(workspace: Path, **kwargs: Any) -> Any:
        built.append(build_executor(workspace, **kwargs))
        return built[-1]

    monkeypatch.setattr(hpc_job_runner, "build_executor", keep)

    result = await hpc_job_runner._execute(
        SimpleNamespace(workflow=str(workflow_path), workspace=str(workspace), run_id="cache-home")
    )

    assert result["status"] == "completed"
    assert built[0].settings.project_root == elsewhere.resolve()
    assert built[0].cache.cache_dir == workspace / "cache"
    assert (workspace / "cache").is_dir()
    assert not (elsewhere / "cache").exists()
