"""Execution settings take effect when saved; runs at once and nodes at once are separate settings."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient


class _Blocking:
    """Every run starts and then waits to be released."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.started: list[str] = []
        self.release = asyncio.Event()
        self._lock = threading.Lock()

    def check_semantics(self, workflow: dict[str, Any], options: dict[str, Any]) -> Any:
        return SimpleNamespace(ok=True, to_dict=dict)

    async def execute(self, *, run_id: str, **_: Any) -> dict[str, Any]:
        with self._lock:
            self.started.append(run_id)
        await self.release.wait()
        return {"status": "completed"}

    def wait_for_starts(self, count: int, timeout: float = 10) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if len(self.started) >= count:
                    return True
            time.sleep(0.02)
        return False


@pytest.fixture
def workspace(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_ALLOWED_HOSTS", "BIONODULO_CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    return tmp_path


def _saved(workspace: Path) -> dict[str, Any]:
    path = workspace / "bionodulo.settings.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def test_saving_max_concurrent_runs_starts_waiting_runs_without_a_restart(workspace: Path) -> None:
    import server

    with TestClient(server.create_app()) as client:
        queue = client.app.state.run_queue
        assert queue.max_concurrent == 1
        executor = _Blocking(workspace)
        queue.executor = executor
        workflow = {"nodes": [], "edges": []}
        first = client.post("/api/runs", json={"workflow": workflow, "name": "one"}).json()["run_id"]
        second = client.post("/api/runs", json={"workflow": workflow, "name": "two"}).json()["run_id"]
        try:
            assert executor.wait_for_starts(1)
            time.sleep(0.2)
            assert executor.started == [first]
            assert [run["run_id"] for run in client.get("/api/queue").json()["pending"]] == [second]

            saved = client.post("/api/settings", json={"settings": {"bionodulo.execution.maxConcurrentRuns": 2}})

            assert saved.status_code == 200
            assert queue.max_concurrent == 2
            assert executor.wait_for_starts(2)
            assert executor.started == [first, second]
            state = client.get("/api/queue").json()
            assert state["max_concurrent"] == 2 and len(state["running"]) == 2
        finally:
            client.portal.call(executor.release.set)
            client.portal.call(queue.drain)


def test_the_other_execution_settings_apply_on_save(workspace: Path) -> None:
    import server

    with TestClient(server.create_app()) as client:
        settings = client.app.state.settings
        queue = client.app.state.run_queue
        client.post("/api/settings", json={"settings": {
            "bionodulo.execution.maxWorkers": 3,
            "bionodulo.execution.contentHashing": "strong",
            "bionodulo.execution.envIsolation": "off",
            "bionodulo.execution.timeoutSeconds": 99,
            "bionodulo.queueHistorySize": 7,
            "bionodulo.execution.runRetention": 50,
        }})

        assert (settings.execution.max_workers, settings.execution.content_hashing) == (3, "strong")
        assert (settings.execution.env_isolation, settings.execution.timeout_seconds) == ("off", 99)
        assert (queue.max_history, queue.retention) == (7, 50)
        # Nodes at once no longer decide runs at once.
        assert queue.max_concurrent == 1

        # A retention that is no number deletes nothing.
        client.post("/api/settings", json={"settings": {"bionodulo.execution.runRetention": "not a number"}})
        assert queue.retention == 0


def test_a_changed_max_workers_is_carried_over_to_max_concurrent_runs_once(workspace: Path) -> None:
    import server

    (workspace / "bionodulo.settings.json").write_text(
        json.dumps({"bionodulo.execution.maxWorkers": 8}), encoding="utf-8"
    )
    with TestClient(server.create_app()) as client:
        assert client.app.state.run_queue.max_concurrent == 8
        assert client.app.state.settings.execution.max_workers == 8
    assert _saved(workspace)["bionodulo.execution.maxConcurrentRuns"] == 8

    # Once it is saved, maxWorkers no longer changes it.
    (workspace / "bionodulo.settings.json").write_text(
        json.dumps({**_saved(workspace), "bionodulo.execution.maxWorkers": 2}), encoding="utf-8"
    )
    with TestClient(server.create_app()) as client:
        assert client.app.state.run_queue.max_concurrent == 8
        assert client.app.state.settings.execution.max_workers == 2


@pytest.mark.parametrize("saved", [{}, {"bionodulo.execution.maxWorkers": 4}])
def test_the_default_max_workers_carries_nothing_over(workspace: Path, saved: dict[str, Any]) -> None:
    import server

    if saved:
        (workspace / "bionodulo.settings.json").write_text(json.dumps(saved), encoding="utf-8")
    with TestClient(server.create_app()) as client:
        assert client.app.state.run_queue.max_concurrent == 1
    assert "bionodulo.execution.maxConcurrentRuns" not in _saved(workspace)


def test_the_config_file_sets_the_run_concurrency_too(workspace: Path) -> None:
    import server

    (workspace / "bionodulo.yaml").write_text("execution:\n  max_concurrent_runs: 3\n", encoding="utf-8")
    with TestClient(server.create_app()) as client:
        assert client.app.state.run_queue.max_concurrent == 3


def test_config_reports_the_protocol_version_and_what_this_backend_offers(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import server

    with TestClient(server.create_app()) as client:
        local = client.get("/api/config").json()
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_PROXY_SECRET", "editor-test-secret")
    with TestClient(server.create_app()) as client:
        editor = client.get("/api/config").json()

    assert local["apiVersion"] == editor["apiVersion"] == 1
    assert local["capabilities"] == {"runs": True, "collab": True, "customNodes": True}
    assert editor["capabilities"] == {"runs": False, "collab": False, "customNodes": False}
