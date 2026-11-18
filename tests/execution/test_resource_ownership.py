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


@pytest.mark.asyncio
async def test_hpc_runner_closes_cache_after_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    cache = _Cache(tmp_path / "workspace" / "cache", events)

    class Registry:
        def __init__(self) -> None:
            events.append("registry")

        def load_builtin_nodes(self) -> None:
            raise AssertionError("the job resolves its nodes on demand")

    class Executor:
        def __init__(self, **kwargs: Any) -> None:
            events.append("executor-init")
            assert kwargs["cache_dir"] == tmp_path / "workspace" / "cache"
            self.cache = cache

        async def execute(self, **kwargs: Any) -> dict[str, Any]:
            events.append("execute")
            assert kwargs["run_id"] == "run-1"
            return {"status": "completed"}

    workflow_path = tmp_path / "workflow.json"
    workflow_path.write_text('{"nodes": [], "edges": []}', encoding="utf-8")
    monkeypatch.setattr(
        hpc_job_runner,
        "NodeRegistry",
        SimpleNamespace(create_isolated=lambda: Registry()),
    )
    monkeypatch.setattr(hpc_job_runner, "WorkflowExecutor", Executor)

    result = await hpc_job_runner._execute(
        SimpleNamespace(
            workflow=str(workflow_path),
            workspace=str(tmp_path / "workspace"),
            run_id="run-1",
        )
    )

    assert result == {"status": "completed"}
    assert cache.closed
    assert events == ["registry", "executor-init", "execute", "cache-close"]


@pytest.mark.asyncio
async def test_hpc_runner_closes_cache_and_preserves_execution_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    cache = _Cache(tmp_path / "workspace" / "cache", events)

    class Registry:
        def __init__(self) -> None:
            events.append("registry")

        def load_builtin_nodes(self) -> None:
            raise AssertionError("the job resolves its nodes on demand")

    class Executor:
        def __init__(self, **_kwargs: Any) -> None:
            events.append("executor-init")
            self.cache = cache

        async def execute(self, **_kwargs: Any) -> dict[str, Any]:
            events.append("execute")
            raise RuntimeError("workflow failed")

    workflow_path = tmp_path / "workflow.json"
    workflow_path.write_text('{"nodes": [], "edges": []}', encoding="utf-8")
    monkeypatch.setattr(
        hpc_job_runner,
        "NodeRegistry",
        SimpleNamespace(create_isolated=lambda: Registry()),
    )
    monkeypatch.setattr(hpc_job_runner, "WorkflowExecutor", Executor)

    with pytest.raises(RuntimeError, match="workflow failed"):
        await hpc_job_runner._execute(
            SimpleNamespace(
                workflow=str(workflow_path),
                workspace=str(tmp_path / "workspace"),
                run_id="run-fail",
            )
        )

    assert cache.closed
    assert events == ["registry", "executor-init", "execute", "cache-close"]
