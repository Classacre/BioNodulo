"""How the server module builds its app.

Importing ``server`` builds nothing. ``uvicorn server:create_app --factory``
(main.py, the desktop, Docker, CI) and ``uvicorn server:app`` (the website's
editor image) each build exactly one app, so a start recovers persisted runs
once. The shared editor never loads the collaboration stack. The checks that
depend on a fresh interpreter run in a subprocess: other tests in this
process have long since imported everything.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.support.routes import served_paths

REPO_ROOT = Path(__file__).resolve().parents[1]

# Counts every FastAPI app, RunQueue and recovery pass a script causes, and
# prints them as JSON on the last line.
_PROBE_PRELUDE = textwrap.dedent(
    """
    import json, sys
    import fastapi
    from bionodulo.execution import queue as queue_module

    counts = {"apps": 0, "queues": 0, "recoveries": 0}

    def counting(cls, name, key):
        original = getattr(cls, name)
        def wrapper(self, *args, **kwargs):
            counts[key] += 1
            return original(self, *args, **kwargs)
        setattr(cls, name, wrapper)

    counting(fastapi.FastAPI, "__init__", "apps")
    counting(queue_module.RunQueue, "__init__", "queues")
    counting(queue_module.RunQueue, "recover", "recoveries")
    """
)


def _probe(script: str, workspace: Path, **env: str) -> dict[str, Any]:
    child_env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("BIONODULO_") or key in {"BIONODULO_STATE_DIR", "BIONODULO_EXTERNAL_BINARY_OFFLINE"}
    }
    child_env.update(
        BIONODULO_ROOT=str(workspace),
        PYTHONPATH=os.pathsep.join([str(REPO_ROOT), os.environ.get("PYTHONPATH", "")]),
        **env,
    )
    completed = subprocess.run(
        [sys.executable, "-c", _PROBE_PRELUDE + textwrap.dedent(script)],
        cwd=REPO_ROOT,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    return json.loads(completed.stdout.strip().splitlines()[-1])


def _store_pending_run(workspace: Path, run_id: str) -> None:
    from bionodulo.execution.run_store import RunStore

    store = RunStore(workspace / "runs" / "runs.db")
    try:
        store.upsert({
            "run_id": run_id, "status": "pending", "workflow": {"nodes": []}, "options": {},
            "metadata": {}, "force": False, "force_nodes": [], "result": None,
            "created_at": time.time(), "started_at": None, "finished_at": None,
        })
    finally:
        store.close()


def test_factory_start_builds_one_app_and_recovers_a_pending_run_once(tmp_path: Path) -> None:
    _store_pending_run(tmp_path, "pending-run")

    result = _probe(
        """
        import server
        after_import = dict(counts)
        import uvicorn
        config = uvicorn.Config("server:create_app", factory=True, log_config=None)
        config.load()
        app = config.loaded_app
        while not hasattr(app, "state"):
            app = app.app
        queued = [request.run_id for request in app.state.run_queue._pending_items]
        print(json.dumps({"after_import": after_import, "after_start": counts, "queued": queued,
                          "app_attribute_built": "app" in vars(server)}))
        """,
        tmp_path,
        BIONODULO_EXECUTION__ON_INTERRUPT="auto_resume",
    )

    assert result["after_import"] == {"apps": 0, "queues": 0, "recoveries": 0}
    assert result["after_start"] == {"apps": 1, "queues": 1, "recoveries": 1}
    assert result["queued"] == ["pending-run"]
    assert result["app_attribute_built"] is False


def test_server_app_attribute_builds_one_app_on_first_access(tmp_path: Path) -> None:
    _store_pending_run(tmp_path, "pending-run")

    result = _probe(
        """
        import uvicorn
        config = uvicorn.Config("server:app", log_config=None)
        config.load()
        import server
        same = server.app is server.app
        print(json.dumps({"counts": counts, "same": same,
                          "queued": [r.run_id for r in server.app.state.run_queue._pending_items]}))
        """,
        tmp_path,
        BIONODULO_EXECUTION__ON_INTERRUPT="auto_resume",
    )

    assert result["counts"] == {"apps": 1, "queues": 1, "recoveries": 1}
    assert result["same"] is True
    assert result["queued"] == ["pending-run"]


def test_editor_mode_never_loads_the_collaboration_stack(tmp_path: Path) -> None:
    result = _probe(
        """
        import server
        app = server.create_app()
        heavy = sorted(name for name in ("sqlalchemy", "pycrdt", "casbin", "fastapi_users")
                       if name in sys.modules)
        collab = sorted(name for name in sys.modules if name.startswith("bionodulo.collab"))
        from tests.support.routes import served_paths
        paths = sorted(served_paths(app))
        print(json.dumps({"counts": counts, "heavy": heavy, "collab": collab, "paths": paths}))
        """,
        tmp_path,
        BIONODULO_EDITOR_MODE="1",
        BIONODULO_PROXY_SECRET="factory-test-secret",
    )

    assert result["counts"] == {"apps": 1, "queues": 0, "recoveries": 0}
    assert result["heavy"] == []
    assert result["collab"] == []
    assert "/api/health" in result["paths"]
    assert not [path for path in result["paths"] if path.startswith(("/ws", "/api/collab", "/api/auth"))]


def test_local_mode_still_serves_collaboration_and_the_event_socket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import server

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    paths = served_paths(server.create_app())

    assert {"/ws", "/api/auth/token", "/ws/collab/{workflow_id}"} <= paths
    assert any(path.startswith("/api/collab") for path in paths)


def test_create_app_leaves_the_environment_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import server

    monkeypatch.delenv("BIONODULO_ROOT", raising=False)
    monkeypatch.setattr(server, "__file__", str(tmp_path / "server.py"))

    app = server.create_app()

    assert "BIONODULO_ROOT" not in os.environ
    assert app.state.settings.project_root == (tmp_path / "workspace").resolve()
    assert (tmp_path / "workspace" / "runs" / "runs.db").exists()


def test_object_info_matches_an_eagerly_loaded_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The app may defer imports, but the node catalogue it serves must stay
    # exactly what a registry holding every builtin class produces, in order.
    import server
    from bionodulo.nodes.registry import NodeRegistry

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    with TestClient(server.create_app()) as client:
        served = client.get("/api/object_info").json()

    eager = NodeRegistry.create_isolated()
    eager.load_builtin_nodes()
    expected = json.loads(json.dumps(eager.object_info()))

    assert list(served) == list(expected)
    assert json.dumps(served) == json.dumps(expected)


@pytest.fixture
def built_frontend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import server

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    dist = tmp_path / "web" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>shell</title>")
    (dist / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (dist / "assets" / "index-abc123.js").write_text("console.log('app');")
    (tmp_path / "server.py").write_text("SECRET = 'not for the browser'")
    monkeypatch.setattr(server, "__file__", str(tmp_path / "server.py"))
    return dist


def test_top_level_frontend_files_are_served_as_themselves(built_frontend: Path) -> None:
    import server

    with TestClient(server.create_app()) as client:
        favicon = client.get("/favicon.svg")
        index = client.get("/index.html")
        missing = client.get("/missing.svg")

    assert favicon.status_code == 200
    assert favicon.text.startswith("<svg")
    assert favicon.headers["content-type"].startswith("image/svg+xml")
    assert index.text == "<!doctype html><title>shell</title>"
    assert index.headers["cache-control"] == "no-cache"
    assert missing.text == "<!doctype html><title>shell</title>"


def test_spa_fallback_answers_unknown_api_and_socket_paths_with_404(built_frontend: Path) -> None:
    import server

    with TestClient(server.create_app()) as client:
        for path in ("/api", "/api/no-such-route", "/ws", "/ws/nothing"):
            response = client.get(path)
            assert response.status_code == 404, path
            assert "shell" not in response.text, path
        # Client-side paths that only start like an old API prefix get the shell.
        for path in ("/workflows", "/shared/abc", "/historyview"):
            response = client.get(path)
            assert response.status_code == 200, path
            assert response.text == "<!doctype html><title>shell</title>", path


def test_spa_fallback_never_serves_a_file_outside_the_build(built_frontend: Path) -> None:
    import server

    with TestClient(server.create_app()) as client:
        for path in ("/..%5Cserver.py", "/%2E%2E%5Cserver.py"):
            response = client.get(path)
            assert "not for the browser" not in response.text, path


def test_spa_fallback_answers_names_the_file_system_cannot_look_up_with_the_shell(
    built_frontend: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import errno

    import server

    long_name = "a" * 300
    original_is_file = Path.is_file

    def _is_file(self: Path, *args: Any, **kwargs: Any) -> bool:
        # What Linux and macOS report for a name over 255 bytes; Windows
        # answers False on its own, so the error is raised here on every platform.
        if self.name == long_name:
            raise OSError(errno.ENAMETOOLONG, "File name too long", str(self))
        return original_is_file(self, *args, **kwargs)

    with TestClient(server.create_app(), raise_server_exceptions=False) as client:
        unpatched = client.get(f"/{long_name}")
        monkeypatch.setattr(Path, "is_file", _is_file)
        too_long = client.get(f"/{long_name}")
        upper_case_shell = client.get("/INDEX.HTML")

    for response in (unpatched, too_long):
        assert response.status_code == 200
        assert response.text == "<!doctype html><title>shell</title>"
    assert upper_case_shell.text == "<!doctype html><title>shell</title>"
    assert upper_case_shell.headers["cache-control"] == "no-cache"
