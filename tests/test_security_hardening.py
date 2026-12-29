from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from bionodulo.hpc.base import HPCJob
from bionodulo.hpc.slurm import SLURMBackend
from tests.support.routes import served_paths


def test_event_websocket_requires_token_in_collab_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import bionodulo.collab.auth as auth
    from server import create_app

    # Isolate the workspace root: enabling collab below writes to the settings
    # file, and without this it pollutes the shared ~/.bionodulo workspace and
    # breaks the local-mode test that expects collab off by default.
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-event-websocket-32-bytes-min")
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)
    with TestClient(create_app()) as client:
        # Enable collaboration so the event socket enforces auth.
        client.post("/api/settings", json={"settings": {"bionodulo.collab.enabled": True}})

        with client.websocket_connect("/ws") as ws:
            with pytest.raises(WebSocketDisconnect) as exc_info:
                ws.receive_json()

        token = client.post("/api/auth/token", json={"name": "Socket User"}).json()["token"]
        with client.websocket_connect(f"/ws?token={token}") as ws:
            assert ws.receive_json()["type"] == "connected"

    assert exc_info.value.code == 4401


def test_event_websocket_allows_anonymous_in_local_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """In local (single-user) mode the event stream is reachable without a JWT —
    run logs / install progress must work for the default, collab-disabled app."""
    from server import create_app

    # Isolate the workspace so this test sees collab disabled by default rather
    # than whatever a previous collab test may have written globally.
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    with TestClient(create_app()) as client:
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "connected"


def test_queue_mutations_require_auth_in_collab_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Queue/history mutations must reject anonymous callers once collab is on."""
    import bionodulo.collab.auth as auth
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-queue-auth-32-bytes-minimum")
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)

    with TestClient(create_app()) as client:
        client.post("/api/settings", json={"settings": {"bionodulo.collab.enabled": True}})

        # Anonymous mutations are rejected.
        assert client.post("/api/queue/clear").status_code == 401
        assert client.post("/api/history/clear").status_code == 401
        assert client.post("/api/queue/run-x/cancel").status_code == 401
        assert client.post("/api/runs/run-x/retry").status_code == 401
        assert client.post("/api/queue/reorder", json={"run_id": "run-x", "index": 0}).status_code == 401
        assert client.delete("/api/history/run-x").status_code == 401

        # With a valid token the gate is satisfied (cancel of an unknown run is
        # then a normal 404, not an auth failure).
        token = client.post("/api/auth/token", json={"name": "Op"}).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        assert client.post("/api/queue/clear", headers=headers).status_code == 200
        assert client.post("/api/queue/run-x/cancel", headers=headers).status_code == 404
        reorder = client.post("/api/queue/reorder", json={"run_id": "run-x", "index": 0}, headers=headers)
        assert reorder.status_code == 404
        assert client.delete("/api/history/run-x", headers=headers).status_code == 404


def test_queue_mutations_open_in_local_mode(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Local (collab-disabled) mode keeps queue endpoints unauthenticated by design."""
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    with TestClient(create_app()) as client:
        assert client.post("/api/queue/clear").status_code == 200
        assert client.post("/api/history/clear").status_code == 200
        # Unknown runs: the gate lets the call through, and the run is not there.
        assert client.post("/api/queue/reorder", json={"run_id": "run-x", "index": 0}).status_code == 404
        assert client.delete("/api/history/run-x").status_code == 404


@pytest.mark.asyncio
async def test_slurm_backend_uses_exec_not_shell(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    script = tmp_path / "job.sh"
    script.write_text("#!/bin/sh\necho hello\n", encoding="utf-8")
    calls: list[tuple[str, ...]] = []

    class Proc:
        returncode = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            return b"Submitted batch job 42\n", b""

    async def fake_exec(*args, **kwargs):
        del kwargs
        calls.append(tuple(str(arg) for arg in args))
        return Proc()

    async def fake_shell(*args, **kwargs):
        del args, kwargs
        raise AssertionError("create_subprocess_shell must not be used for SLURM commands")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(asyncio, "create_subprocess_shell", fake_shell)

    job = await SLURMBackend({"partition": "debug"}).submit_job(script)

    assert job.job_id == "42"
    assert calls[0] == ("sbatch", "--partition", "debug", str(script))


@pytest.mark.asyncio
async def test_slurm_rejects_shell_syntax_in_job_ids() -> None:
    backend = SLURMBackend()

    with pytest.raises(ValueError):
        await backend.cancel_job(HPCJob(job_id="123; rm -rf /"))


@pytest.mark.asyncio
async def test_sge_and_pbs_backends_use_exec_not_shell(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """SGE/PBS must submit via exec (argument list), never a shell string —
    otherwise a malicious dependency/extra_args element is command injection."""
    from bionodulo.hpc.pbs import PBSBackend
    from bionodulo.hpc.sge import SGEBackend

    script = tmp_path / "job.sh"
    script.write_text("#!/bin/sh\necho hello\n", encoding="utf-8")

    class Proc:
        returncode = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            return b"Your job 42 (\"job\") has been submitted\n", b""

    calls: list[tuple[str, ...]] = []

    async def fake_exec(*args, **kwargs):
        del kwargs
        calls.append(tuple(str(arg) for arg in args))
        return Proc()

    async def fake_shell(*args, **kwargs):
        del args, kwargs
        raise AssertionError("HPC backends must not use create_subprocess_shell")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(asyncio, "create_subprocess_shell", fake_shell)

    sge_job = await SGEBackend().submit_job(script)
    assert sge_job.job_id == "42"
    pbs_job = await PBSBackend().submit_job(script)
    assert pbs_job.job_id == "42"
    # argv is passed as separate arguments (not a shell-joined string), and the
    # script path is a distinct final arg — regressions to a single string fail.
    assert len(calls) == 2
    assert all(call[0] == "qsub" for call in calls)
    assert all(call[-1] == str(script) for call in calls)
    assert all(len(call) >= 2 for call in calls)


@pytest.mark.asyncio
async def test_sge_and_pbs_reject_shell_syntax_in_job_ids_and_args() -> None:
    from bionodulo.hpc.pbs import PBSBackend
    from bionodulo.hpc.sge import SGEBackend

    for backend in (SGEBackend(), PBSBackend()):
        with pytest.raises(ValueError):
            await backend.cancel_job(HPCJob(job_id="123; rm -rf /"))
        with pytest.raises(ValueError):
            await backend.check_status(HPCJob(job_id="$(whoami)"))
        # Leading-dash job IDs would be read by qdel/qstat as option flags.
        with pytest.raises(ValueError):
            await backend.cancel_job(HPCJob(job_id="--force"))

    # Malicious submit-time args (dependency / extra_args) are rejected too.
    import tempfile

    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as fh:
        fh.write("#!/bin/sh\n")
        script = fh.name
    for backend in (SGEBackend(), PBSBackend()):
        with pytest.raises(ValueError):
            await backend.submit_job(script, dependency="1; rm -rf /")
        with pytest.raises(ValueError):
            await backend.submit_job(script, extra_args=["--evil=$(id)"])


@pytest.mark.asyncio
async def test_assistant_turns_keep_concurrent_workflows_isolated(monkeypatch) -> None:
    """The explicit driver keeps request state separate without a cached graph."""
    from bionodulo.ai import assistant

    ready = asyncio.Event()
    entered = 0

    async def model(**kwargs):
        nonlocal entered
        messages = kwargs["messages"]
        if messages[-1]["role"] == "tool":
            return assistant.LLMResponse(messages[-1]["content"])
        entered += 1
        if entered == 2:
            ready.set()
        await asyncio.wait_for(ready.wait(), timeout=2)
        return assistant.LLMResponse("", [{
            "id": "same-provider-call-id", "name": "get_workflow_summary", "arguments": {"full": True},
        }])

    monkeypatch.setattr(assistant, "_call_llm", model)
    replies = await asyncio.gather(*[
        assistant.chat_with_tools(
            user_message="Inspect", workflow={"id": workflow_id, "nodes": [], "edges": []},
            workflow_id=workflow_id, history=[],
        )
        for workflow_id in ("alice-private", "bob-private")
    ])
    assert json.loads(replies[0].reply)["result"]["workflow"]["id"] == "alice-private"
    assert json.loads(replies[1].reply)["result"]["workflow"]["id"] == "bob-private"


def test_netguard_blocks_internal_addresses_and_allows_public():
    from bionodulo.core.netguard import assert_safe_url

    for blocked in (
        "http://127.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/secret",
        "http://[::1]/",
        "ftp://127.0.0.1/",
    ):
        with pytest.raises(ValueError):
            assert_safe_url(blocked)

    # A public IP literal is allowed (no DNS needed for the test).
    assert_safe_url("http://8.8.8.8/")
    # Private egress is permitted only when explicitly opted in.
    assert_safe_url("http://10.0.0.5/", allow_private=True)


@pytest.mark.asyncio
async def test_netguard_async_check_resolves_on_the_loop_not_by_blocking(monkeypatch) -> None:
    import socket

    from bionodulo.core import netguard

    def _blocking_lookup(*_args, **_kwargs):  # pragma: no cover - the failure itself
        raise AssertionError("the async check must not call socket.getaddrinfo on the loop")

    monkeypatch.setattr(netguard.socket, "getaddrinfo", _blocking_lookup)
    loop = asyncio.get_running_loop()
    resolved: dict[str, list] = {
        "metadata.internal": [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 80))],
        "public.example": [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))],
    }

    async def _loop_lookup(host, port, **_kwargs):
        if host not in resolved:
            raise socket.gaierror("unknown host")
        return resolved[host]

    monkeypatch.setattr(loop, "getaddrinfo", _loop_lookup)

    with pytest.raises(ValueError, match="169.254.169.254"):
        await netguard.assert_safe_url_async("http://metadata.internal/latest/meta-data/")
    with pytest.raises(ValueError, match="non-http"):
        await netguard.assert_safe_url_async("ftp://public.example/")
    await netguard.assert_safe_url_async("https://public.example/data.fastq")
    await netguard.assert_safe_url_async("https://does-not-resolve.example/")


@pytest.mark.asyncio
async def test_safe_request_event_hook_blocks_redirect_to_metadata() -> None:
    """The httpx event hook must re-validate redirect hops: an allowed first
    host that 30x-bounces to a blocked internal/metadata address is rejected."""
    import httpx

    from bionodulo.core.netguard import safe_request_event_hook

    hook = safe_request_event_hook()
    # First-hop public host: allowed.
    await hook(httpx.Request("GET", "http://8.8.8.8/start"))
    # Redirect target to cloud metadata: blocked (httpx fires the hook per hop).
    with pytest.raises(ValueError):
        await hook(httpx.Request("GET", "http://169.254.169.254/latest/meta-data/"))


@pytest.mark.asyncio
async def test_download_dataset_tool_blocks_ssrf(tmp_path):
    from types import SimpleNamespace

    from bionodulo.ai.tools import ToolContext, aexecute_tool

    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))
    result = await aexecute_tool(
        "download_dataset", {"source": "http://169.254.169.254/latest/meta-data/"}, ctx
    )
    assert result["status"] == "error"


def test_workspace_root_is_read_only(tmp_path, monkeypatch):
    from server import create_app

    workspace = tmp_path / "ws"
    monkeypatch.setenv("BIONODULO_ROOT", str(workspace))
    other = tmp_path / "other"
    other.mkdir()
    with TestClient(create_app()) as client:
        assert client.get("/api/workspace/root").json()["root"] == str(workspace.resolve())
        # The root is chosen at start-up (BIONODULO_ROOT); nothing can switch it.
        assert client.post("/api/workspace/root", json={"path": str(other)}).status_code in (404, 405)
        assert client.get("/api/workspace/root").json()["root"] == str(workspace.resolve())


def test_editor_mode_fails_closed_without_proxy_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A shared editor backend must refuse to boot ungated: editor mode with no
    proxy secret (and no explicit insecure opt-out) raises rather than serving
    the multi-tenant editing API without its request gate."""
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.delenv("BIONODULO_PROXY_SECRET", raising=False)
    monkeypatch.delenv("BIONODULO_ALLOW_INSECURE_EDITOR", raising=False)

    with pytest.raises(RuntimeError, match="refuses to run ungated"):
        create_app()


def test_editor_mode_boots_with_proxy_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Editor mode WITH a proxy secret boots and gates unexempt paths (401 for
    requests missing the shared secret; /api/config stays open)."""
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_PROXY_SECRET", "test-proxy-secret-value")

    with TestClient(create_app()) as client:
        # No secret header -> 401 on a gated path.
        assert client.get("/api/object_info").status_code == 401
        # Exempt config path stays open.
        assert client.get("/api/config").status_code == 200
        # Correct secret is accepted.
        ok = client.get(
            "/api/object_info",
            headers={"X-Bionodulo-Session": "test-proxy-secret-value"},
        )
        assert ok.status_code == 200


def test_editor_mode_insecure_optout_boots_ungated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The explicit local-dev opt-out lets editor mode run without a secret."""
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.delenv("BIONODULO_PROXY_SECRET", raising=False)
    monkeypatch.setenv("BIONODULO_ALLOW_INSECURE_EDITOR", "1")

    # Should not raise; app boots (ungated) for local development.
    with TestClient(create_app()) as client:
        assert client.get("/api/config").status_code == 200


# ---------------------------------------------------------------------------
# Audit remediation 2026-07 regression tests
# ---------------------------------------------------------------------------


def test_editor_mode_blocks_code_loading_routes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """C2: in shared-editor mode the routes that write files or install programs
    are 403'd at the ASGI layer, routes the editor itself serves included."""
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_PROXY_SECRET", "test-proxy-secret-value")
    hdr = {"X-Bionodulo-Session": "test-proxy-secret-value"}

    app = create_app()
    served = served_paths(app)
    with TestClient(app) as client:
        # Even WITH the valid proxy secret, these routes are hard-blocked (403),
        # not merely gated — editor mode must never load/mutate code.
        for path in ("/api/workspace/upload", "/api/host_status/install-pixi", "/api/manager/ensure-workflow-env"):
            # Each is a route the editor mounts, so the 403 is the lockdown's, not a missing route.
            assert path in served, path
            assert client.post(path, json={}, headers=hdr).status_code == 403, path
        assert "/api/workspace/file" in served
        saved = client.put("/api/workspace/file", data={"path": "a.txt"}, files={"file": ("a", b"x")}, headers=hdr)
        assert saved.status_code == 403
        assert not (tmp_path / "a.txt").exists()


def test_editor_mode_disables_anonymous_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """M9: anonymous editor-JWT minting is denied in editor mode unless opted in."""
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_PROXY_SECRET", "test-proxy-secret-value")
    hdr = {"X-Bionodulo-Session": "test-proxy-secret-value"}

    with TestClient(create_app()) as client:
        resp = client.post("/api/auth/token", json={"name": "x"}, headers=hdr)
        assert resp.status_code == 403


def test_local_mode_allows_anonymous_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """M9: single-user local mode keeps the existing anonymous-token behaviour."""
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_EDITOR_MODE", raising=False)

    with TestClient(create_app()) as client:
        resp = client.post("/api/auth/token", json={"name": "x"})
        assert resp.status_code == 200
        assert resp.json().get("token")


def test_subprocess_env_strips_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    """H2: sensitive vars are removed from the tool subprocess environment."""
    from bionodulo.execution.subprocess_runner import (
        _is_sensitive_env_name,
        sanitized_parent_env,
    )

    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret")
    monkeypatch.setenv("DATABASE_URL", "postgres://x")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_x")
    monkeypatch.setenv("PATH", "/usr/bin")  # must survive

    env = sanitized_parent_env()
    assert "OPENAI_API_KEY" not in env
    assert "AWS_SECRET_ACCESS_KEY" not in env
    assert "DATABASE_URL" not in env
    assert "STRIPE_WEBHOOK_SECRET" not in env
    assert env.get("PATH") == "/usr/bin"
    assert _is_sensitive_env_name("MY_API_KEY")
    assert _is_sensitive_env_name("SOME_TOKEN")
    assert not _is_sensitive_env_name("PATH")


def test_preview_endpoint_blocks_path_traversal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """M3: the preview endpoint must not serve files outside the project root."""
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_EDITOR_MODE", raising=False)

    with TestClient(create_app()) as client:
        # Absolute path outside the root -> 403/404, never the file contents.
        resp = client.get(
            "/api/previews/run1/node1", params={"path": "/etc/passwd"}
        )
        assert resp.status_code in (403, 404)
        # Traversal escape -> 403.
        resp2 = client.get(
            "/api/previews/run1/node1",
            params={"path": "../../../../etc/passwd"},
        )
        assert resp2.status_code in (403, 404)


def _fresh_jwt_secret(monkeypatch: pytest.MonkeyPatch, workspace: Path) -> object:
    import bionodulo.collab.auth as auth

    monkeypatch.setenv("BIONODULO_ROOT", str(workspace))
    monkeypatch.delenv("BIONODULO_JWT_SECRET", raising=False)
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)
    return auth


def test_jwt_secret_lives_in_the_state_directory_not_the_workspace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    state = tmp_path / "state"
    monkeypatch.setenv("BIONODULO_STATE_DIR", str(state))
    auth = _fresh_jwt_secret(monkeypatch, workspace)

    secret = auth._jwt_secret()  # type: ignore[attr-defined]

    assert len(secret) == 64
    assert list(workspace.iterdir()) == []
    [secret_file] = list(state.glob("jwt-*.secret"))
    assert secret_file.read_text(encoding="utf-8").strip() == secret
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)
    assert auth._jwt_secret() == secret  # type: ignore[attr-defined]
    other = tmp_path / "other-workspace"
    other.mkdir()
    _fresh_jwt_secret(monkeypatch, other)
    assert auth._jwt_secret() != secret  # type: ignore[attr-defined]


def test_legacy_workspace_jwt_secret_is_replaced_not_adopted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Older versions exposed this file through the workspace API, so tokens it
    # signed must stop validating after the upgrade.
    legacy = "legacy-secret-value-0123456789abcdef"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / ".bionodulo_jwt_secret").write_text(legacy + "\n", encoding="utf-8")
    state = tmp_path / "state"
    monkeypatch.setenv("BIONODULO_STATE_DIR", str(state))
    auth = _fresh_jwt_secret(monkeypatch, workspace)
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", legacy)
    forged = auth.create_token("owner-1", "Owner", "owner")  # type: ignore[attr-defined]
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)

    secret = auth._jwt_secret()  # type: ignore[attr-defined]

    assert secret != legacy
    assert len(secret) == 64
    assert not (workspace / ".bionodulo_jwt_secret").exists()
    [secret_file] = list(state.glob("jwt-*.secret"))
    assert secret_file.read_text(encoding="utf-8").strip() == secret
    assert auth.validate_token(forged) is None  # type: ignore[attr-defined]


def test_legacy_workspace_jwt_secret_is_removed_even_without_a_writable_state_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    legacy = "legacy-secret-value-0123456789abcdef"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / ".bionodulo_jwt_secret").write_text(legacy + "\n", encoding="utf-8")
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("", encoding="utf-8")
    monkeypatch.setenv("BIONODULO_STATE_DIR", str(blocker))
    auth = _fresh_jwt_secret(monkeypatch, workspace)

    secret = auth._jwt_secret()  # type: ignore[attr-defined]

    assert secret != legacy
    assert list(workspace.iterdir()) == []


def test_unwritable_state_directory_falls_back_to_an_in_memory_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("", encoding="utf-8")
    monkeypatch.setenv("BIONODULO_STATE_DIR", str(blocker))
    auth = _fresh_jwt_secret(monkeypatch, workspace)

    with caplog.at_level("WARNING", logger="bionodulo.collab.auth"):
        secret = auth._jwt_secret()  # type: ignore[attr-defined]
        assert auth._jwt_secret() == secret  # type: ignore[attr-defined]

    assert len(secret) == 64
    assert list(workspace.iterdir()) == []
    assert len([r for r in caplog.records if "not writable" in r.getMessage()]) == 1


def test_server_start_and_token_issue_leave_no_secret_in_the_workspace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from server import create_app

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / ".bionodulo_jwt_secret").write_text("legacy-secret-value-0123456789abcdef\n", encoding="utf-8")
    auth = _fresh_jwt_secret(monkeypatch, workspace)

    with TestClient(create_app()) as client:
        token = client.post("/api/auth/token", json={"name": "Owner"}).json()["token"]
        listing = client.get("/api/workspace/file", params={"path": ".bionodulo_jwt_secret"})

    assert auth.validate_token(token) is not None  # type: ignore[attr-defined]
    assert not (workspace / ".bionodulo_jwt_secret").exists()
    assert listing.status_code == 403
