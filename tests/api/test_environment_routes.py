"""Environment routes read what is on disk: no pixi process, no temporary copies."""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.api.routes import workflow
from bionodulo.environments import store
from bionodulo.environments.lockfiles import materialize_committed_environment, set_lock_cache
from bionodulo.environments.plan import WorkflowEnvironmentPlan, get_environment_plan_id

SAMTOOLS = WorkflowEnvironmentPlan(default_packages=("samtools",))


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    from server import create_app

    workspace = tmp_path / "ws"
    (workspace / "custom_nodes").mkdir(parents=True)
    monkeypatch.setenv("BIONODULO_ROOT", str(workspace))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-environment-routes-32b")
    with TestClient(create_app()) as http:
        yield SimpleNamespace(http=http, workspace=workspace)


def _no_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **_kwargs: Any) -> Any:
        raise AssertionError(f"a process was started: {args!r}")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", refuse)


def test_the_environment_list_reads_versions_from_the_lock_without_starting_pixi(
    client: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_dir = client.workspace / "envs" / get_environment_plan_id(SAMTOOLS)
    materialize_committed_environment(env_dir, SAMTOOLS)
    monkeypatch.setattr(store, "host_conda_subdir", lambda: "linux-64")
    _no_processes(monkeypatch)

    response = client.http.get("/api/manager/environments")

    assert response.status_code == 200, response.text
    (environment,) = response.json()["environments"]
    assert environment["id"] == env_dir.name
    assert environment["packages"] == [{"name": "samtools", "version": "1.23.1"}]
    assert environment["ready"] is False


def test_a_platform_the_lock_does_not_cover_shows_no_version(
    client: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_dir = client.workspace / "envs" / get_environment_plan_id(SAMTOOLS)
    materialize_committed_environment(env_dir, SAMTOOLS)
    monkeypatch.setattr(store, "host_conda_subdir", lambda: "win-64")

    (environment,) = client.http.get("/api/manager/environments").json()["environments"]

    assert environment["packages"] == [{"name": "samtools", "version": "*"}]


def test_the_workspace_listing_leaves_out_files_still_being_written(client: SimpleNamespace) -> None:
    data = client.workspace / "data"
    data.mkdir()
    (data / "reads.fq").write_text("@r\nACGT\n+\n!!!!\n", encoding="utf-8")
    (data / ".reads2.fq.k3j9x.part").write_text("@r\nAC", encoding="utf-8")

    response = client.http.get("/api/workspace/files", params={"path": "data"})

    assert response.status_code == 200, response.text
    assert [entry["name"] for entry in response.json()["entries"]] == ["reads.fq"]


def test_readiness_finds_the_lock_without_a_temporary_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    class Node:
        REQUIRED_CONDA_PACKAGES = ["samtools"]

    class Registry:
        def get(self, node_type: str) -> Any:
            return {"tool": Node}.get(node_type)

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("readiness wrote a temporary directory")

    monkeypatch.setattr(tempfile, "TemporaryDirectory", refuse)
    monkeypatch.setattr(tempfile, "mkdtemp", refuse)
    monkeypatch.delenv("ENV_LOCK_CACHE_BUCKET", raising=False)
    set_lock_cache(None)

    readiness = workflow._environment_readiness({"nodes": [{"id": "n", "type": "tool"}], "edges": []}, Registry())

    assert readiness == {"id": get_environment_plan_id(SAMTOOLS), "packages": ["samtools"], "lock_available": True}

    Node.REQUIRED_CONDA_PACKAGES = ["definitely-not-a-real-package-xyz"]
    missing = workflow._environment_readiness({"nodes": [{"id": "n", "type": "tool"}], "edges": []}, Registry())

    assert missing["lock_available"] is False
    assert missing["manifest"].startswith("[workspace]")
