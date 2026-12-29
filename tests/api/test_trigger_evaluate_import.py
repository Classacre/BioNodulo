"""Evaluating workflow triggers imports its builtin node families through the registry's lock.

``bionodulo.workflow.trigger_runner`` imports a builtin facade at module level,
and the families behind it import each other in a cycle. Imported from the
event loop outside the registry's import lock, the first evaluation could meet
a worker thread's first import of a node of the same family from the other end
and fail with a deadlock error. Starting the backend imports no builtin node
module (tests/test_registry_lazy.py), so the import cannot move to module level.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
# The one-line facade the runner imports once its family is complete: it imports
# the family package and nothing imports it back, so it cannot meet another thread from the other end.
FACADE = "bionodulo.nodes.builtin.workflow_enhancement"


def _fresh_python(script: str, workspace: Path) -> dict[str, Any]:
    """Run ``script`` in a new interpreter and return the JSON object it prints last."""
    child_env = {key: value for key, value in os.environ.items() if not key.startswith("BIONODULO_")}
    child_env.update(
        BIONODULO_ROOT=str(workspace),
        PYTHONPATH=os.pathsep.join([str(REPO_ROOT), os.environ.get("PYTHONPATH", "")]),
    )
    completed = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script)],
        cwd=REPO_ROOT,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_the_first_evaluation_imports_no_builtin_module_outside_the_registry_lock(tmp_path: Path) -> None:
    result = _fresh_python(
        f"""
        import json, sys
        import bionodulo.nodes.registry as reg

        seen = []

        class Watch:
            def find_spec(self, name, path=None, target=None):
                if name.startswith("bionodulo.nodes.builtin."):
                    # threading.RLock has _is_owned on CPython: whether this thread holds the lock.
                    seen.append((name, reg._IMPORT_LOCK._is_owned()))
                return None

        sys.meta_path.insert(0, Watch())

        from fastapi.testclient import TestClient
        import server

        with TestClient(server.create_app()) as client:
            response = client.post("/api/workflow_triggers/evaluate", json={{}})
        print(json.dumps({{
            "status": response.status_code,
            "imports": len(seen),
            "unlocked": sorted({{name for name, held in seen if not held and name != "{FACADE}"}}),
        }}))
        """,
        tmp_path,
    )

    assert result["status"] == 200
    # The hook really saw the families being imported.
    assert result["imports"] > 0
    assert result["unlocked"] == []


def test_the_trigger_runner_is_imported_after_a_registry_lookup_on_a_worker_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bionodulo.api.routes import runtime_artifacts
    from bionodulo.nodes.registry import NodeRegistry
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    monkeypatch.delenv("BIONODULO_EDITOR_MODE", raising=False)
    calls: list[tuple[str, int]] = []
    real_get = NodeRegistry.get
    real_dir = runtime_artifacts._workflow_triggers_dir

    def recording_get(self: NodeRegistry, node_id: str) -> Any:
        calls.append((node_id, threading.get_ident()))
        return real_get(self, node_id)

    def recording_dir(settings: Any) -> Path:
        # Called by the handler itself, after the runner class is in hand.
        calls.append(("handler", threading.get_ident()))
        return real_dir(settings)

    monkeypatch.setattr(NodeRegistry, "get", recording_get)
    monkeypatch.setattr(runtime_artifacts, "_workflow_triggers_dir", recording_dir)

    with TestClient(create_app()) as client:
        response = client.post("/api/workflow_triggers/evaluate", json={})

    assert response.status_code == 200
    names = [name for name, _ in calls]
    assert "workflow_trigger" in names
    assert names.index("workflow_trigger") < names.index("handler")
    lookup_thread = dict(calls)["workflow_trigger"]
    assert lookup_thread != dict(calls)["handler"], "the lookup must not run on the event loop"
