"""Request gates: shared secret, Host allowlist and the collaboration tunnel guard."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route, WebSocketRoute
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocket, WebSocketDisconnect

from bionodulo.api.gates import HostGuard, SharedSecretGate, configured_hosts, is_tunnel_request

TUNNEL_URL = "https://quiet-river.trycloudflare.com"
TUNNEL = {"cf-connecting-ip": "203.0.113.7"}


def _tiny_app() -> Starlette:
    async def ok(request: Request) -> PlainTextResponse:
        return PlainTextResponse("ok")

    async def socket(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.send_text("hello")
        await websocket.close()

    return Starlette(routes=[
        Route("/api/health", ok),
        Route("/api/config", ok),
        Route("/api/object_info", ok),
        WebSocketRoute("/ws/collab/room", socket),
    ])


# --------------------------------------------------------------------------
# SharedSecretGate
# --------------------------------------------------------------------------


def test_shared_secret_gate_admits_only_the_secret_outside_exempt_paths() -> None:
    app = _tiny_app()
    app.add_middleware(SharedSecretGate, secret="s3cret", exempt_http_paths=("/api/health",))
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/config").status_code == 401
    assert client.get("/api/config", headers={"X-Bionodulo-Session": "wrong"}).status_code == 401
    assert client.get("/api/config", headers={"X-Bionodulo-Session": "s3cret"}).text == "ok"


def test_shared_secret_gate_closes_websockets_without_the_secret() -> None:
    app = _tiny_app()
    app.add_middleware(SharedSecretGate, secret="s3cret", exempt_http_paths=("/ws/collab/room",))
    client = TestClient(app)

    # Exempt paths cover HTTP only: a socket always needs the secret.
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/ws/collab/room"):
            pass
    assert closed.value.code == 1008
    with client.websocket_connect("/ws/collab/room", headers={"X-Bionodulo-Session": "s3cret"}) as ws:
        assert ws.receive_text() == "hello"


def test_shared_secret_gate_refuses_an_empty_secret() -> None:
    with pytest.raises(ValueError):
        SharedSecretGate(_tiny_app(), secret="")


# --------------------------------------------------------------------------
# HostGuard
# --------------------------------------------------------------------------


class _FakeTunnelProcess:
    returncode = 0  # lets the lifespan shutdown skip terminate()


def _start_fake_tunnel(app: Any) -> None:
    """Leave the app state as a successful cloudflared quick tunnel start does."""
    app.state.collab_tunnel_process = _FakeTunnelProcess()
    app.state.collab_tunnel_provider = "cloudflare"
    app.state.collab_public_url = TUNNEL_URL
    app.state.collab_tunnel_url = TUNNEL_URL


def test_configured_hosts_parses_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BIONODULO_ALLOWED_HOSTS", raising=False)
    assert configured_hosts() is None
    monkeypatch.setenv("BIONODULO_ALLOWED_HOSTS", "*")
    assert configured_hosts() is None
    monkeypatch.setenv("BIONODULO_ALLOWED_HOSTS", "App.Example.org, *.lab.test")
    assert configured_hosts() == {"app.example.org", "*.lab.test"}
    monkeypatch.setenv("BIONODULO_ALLOWED_HOSTS", "a*.example.org")
    with pytest.raises(ValueError):
        configured_hosts()
    monkeypatch.setenv("BIONODULO_ALLOWED_HOSTS", "localhost")
    monkeypatch.setenv("BIONODULO_PORT", "8123")
    hosts = configured_hosts()
    assert hosts is not None
    assert {"localhost", "127.0.0.1", "[::1]", "localhost:8123", "testserver"} <= hosts


def test_host_guard_matches_names_with_and_without_port_case_insensitively() -> None:
    app = _tiny_app()
    app.add_middleware(HostGuard, static_hosts={"localhost", "*.lab.test", "[::1]"}, dynamic_hosts=lambda scope: ())
    client = TestClient(app)

    for host in ("localhost", "LOCALHOST:8000", "node1.lab.test", "[::1]:8000"):
        assert client.get("/api/health", headers={"Host": host}).status_code == 200, host
    for host in ("evil.example", "lab.test", "localhost.evil.example", ""):
        response = client.get("/api/health", headers={"Host": host})
        assert response.status_code == 400, host
        assert response.text == "Invalid host header"
    with pytest.raises(WebSocketDenialResponse):
        with client.websocket_connect("/ws/collab/room", headers={"Host": "evil.example"}):
            pass


@pytest.fixture
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    import bionodulo.collab.auth as auth
    import server

    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_PROXY_SECRET", "BIONODULO_PUBLIC_URL", "BIONODULO_ALLOWED_HOSTS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-request-gates-32-bytes-min")
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)
    # A built editor shell, so the SPA routes exist.
    monkeypatch.setattr(server, "__file__", str(tmp_path / "server.py"))
    dist = tmp_path / "web" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>app shell</html>", encoding="utf-8")
    (dist / "assets" / "x.js").write_text("console.log('x')", encoding="utf-8")
    return tmp_path


def test_host_guard_accepts_the_tunnel_host_once_the_tunnel_is_known(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import server

    monkeypatch.setenv("BIONODULO_ALLOWED_HOSTS", "localhost")
    app = server.create_app()
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/health", headers={"Host": "attacker.example"}).status_code == 400
        tunnel_host = {"Host": "quiet-river.trycloudflare.com"}
        assert client.get("/api/health", headers=tunnel_host).status_code == 400

        _start_fake_tunnel(app)
        assert client.get("/api/health", headers=tunnel_host).status_code == 200
        assert client.get("/api/health", headers={"Host": "attacker.example"}).status_code == 400

        # The collaboration routes may record a URL learned from request headers;
        # that must not widen the Host allowlist.
        app.state.collab_public_url = "http://attacker.example"
        assert client.get("/api/health", headers={"Host": "attacker.example"}).status_code == 400
        assert client.get("/api/health", headers=tunnel_host).status_code == 200

        monkeypatch.setenv("BIONODULO_PUBLIC_URL", "https://bionodulo.lab.example:8443/app")
        assert client.get("/api/health", headers={"Host": "bionodulo.lab.example:8443"}).status_code == 200


def test_host_guard_is_off_unless_configured(isolated_env: Path) -> None:
    import server

    with TestClient(server.create_app()) as client:
        assert client.get("/api/health", headers={"Host": "anything.example"}).status_code == 200


# --------------------------------------------------------------------------
# TunnelExposureGuard and the routes it leaves open
# --------------------------------------------------------------------------


@pytest.fixture
def tunnel_app(isolated_env: Path) -> Iterator[tuple[Any, TestClient]]:
    import server

    app = server.create_app()
    with TestClient(app) as client:
        _start_fake_tunnel(app)
        app.state.settings_manager.set("bionodulo.collab.enabled", True)
        yield app, client


def _invite(app: Any, workflow_id: str = "wf-room") -> str:
    token = "invite-" + workflow_id
    app.state.collab_temporary_invites[token] = {
        "workflow_id": workflow_id, "role": "editor", "created_by": "host", "created_at": "now",
    }
    return token


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/workspace/file?path=notes.txt"),
    ("GET", "/api/workspace/files"),
    ("PUT", "/api/workspace/file"),
    ("POST", "/api/runs"),
    ("GET", "/api/runs"),
    ("GET", "/api/settings"),
    ("POST", "/api/settings"),
    ("GET", "/api/queue"),
    ("GET", "/api/history"),
    ("GET", "/api/system_stats"),
    ("GET", "/api/host_status"),
    ("POST", "/api/manager/resolve"),
    ("GET", "/api/workflow_templates"),
    ("GET", "/api/registry/nodes"),
    ("POST", "/api/auth/me"),
    ("HEAD", "/api/auth/me"),
    ("GET", "/api/auth/me/extra"),
    ("GET", "/api/auth/token"),
    ("POST", "/api/object_info"),
    ("DELETE", "/api/config"),
    ("GET", "/proxy/8000/api/settings"),
    ("GET", "/assets/../api/settings"),
])
def test_tunnel_requests_cannot_reach_the_local_api(
    tunnel_app: tuple[Any, TestClient], method: str, path: str,
) -> None:
    _app, client = tunnel_app
    response = client.request(method, path, headers=TUNNEL, json={})
    assert response.status_code == 403, (method, path, response.status_code)


def test_tunnel_requests_reach_the_guest_surface(tunnel_app: tuple[Any, TestClient]) -> None:
    _app, client = tunnel_app
    assert client.get("/", headers=TUNNEL).text == "<html>app shell</html>"
    assert client.get("/?workflow=wf-room&invite=x", headers=TUNNEL).status_code == 200
    assert client.get("/index.html", headers=TUNNEL).status_code == 200
    assert client.get("/assets/x.js", headers=TUNNEL).text == "console.log('x')"
    assert client.get("/proxy/8000/assets/x.js", headers=TUNNEL).status_code == 200
    assert client.get("/api/health", headers=TUNNEL).status_code == 200
    config = client.get("/api/config", headers=TUNNEL)
    assert config.status_code == 200 and config.json()["editorMode"] is False
    # The page is told it is a guest here, so a reload without its invitation stays one.
    assert config.json()["tunnelGuest"] is True
    assert client.get("/api/config").json()["tunnelGuest"] is False
    catalogue = client.get("/api/object_info", headers=TUNNEL)
    assert catalogue.status_code == 200 and catalogue.json()
    node_id = next(iter(catalogue.json()))
    assert client.get(f"/api/object_info/{node_id}", headers=TUNNEL).status_code == 200
    # Collaboration routes and the token check answer for themselves (here: no token yet).
    assert client.get("/api/auth/me", headers=TUNNEL).status_code == 401
    assert client.get("/api/collab/presence", headers=TUNNEL).status_code == 401
    assert client.post("/api/collab/rooms/join", headers=TUNNEL, json={"workflow_id": "wf-room"}).status_code == 401


def test_tunnel_host_header_alone_marks_a_tunnel_request(tunnel_app: tuple[Any, TestClient]) -> None:
    _app, client = tunnel_app
    for headers in ({"Host": "quiet-river.trycloudflare.com"}, {"X-Forwarded-Host": "Quiet-River.trycloudflare.com"}):
        assert client.get("/api/settings", headers=headers).status_code == 403, headers
        assert client.get("/api/health", headers=headers).status_code == 200, headers


def test_tunnel_websockets_reach_only_collaboration_rooms(tunnel_app: tuple[Any, TestClient]) -> None:
    _app, client = tunnel_app
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/ws", headers=TUNNEL):
            pass
    assert closed.value.code == 1008
    # The room socket itself rejects the missing token: the guard let it through.
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/ws/collab/wf-room", headers=TUNNEL) as ws:
            ws.receive_text()
    assert closed.value.code == 4401


def test_no_restriction_without_tunnel_headers_or_without_an_app_tunnel(
    tunnel_app: tuple[Any, TestClient],
) -> None:
    app, client = tunnel_app
    assert client.get("/api/settings").status_code == 200
    assert client.get("/api/queue").status_code == 200
    # The event socket answers for itself (collaboration is on, no token).
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()
    assert closed.value.code == 4401

    # An externally published app (no quick tunnel of its own) is not restricted.
    app.state.collab_tunnel_process = None
    assert client.get("/api/settings", headers=TUNNEL).status_code == 200
    assert client.get("/api/settings", headers={"Host": "quiet-river.trycloudflare.com"}).status_code == 200


def test_tunnel_token_requires_a_live_invite_and_cannot_run(tunnel_app: tuple[Any, TestClient]) -> None:
    app, client = tunnel_app
    invite = _invite(app)

    assert client.post("/api/auth/token", headers=TUNNEL, json={"name": "Guest"}).status_code == 403
    unknown = client.post("/api/auth/token", headers=TUNNEL, json={"name": "Guest", "invite_token": "nope"})
    assert unknown.status_code == 403

    minted = client.post("/api/auth/token", headers=TUNNEL, json={"name": "Guest", "invite_token": invite})
    assert minted.status_code == 200
    token = minted.json()["token"]
    assert jwt.decode(token, options={"verify_signature": False})["scope"] == "collab"

    guest = {"Authorization": f"Bearer {token}"}
    joined = client.post(
        "/api/collab/rooms/join", headers={**TUNNEL, **guest},
        json={"workflow_id": "wf-room", "invite_token": invite},
    )
    assert joined.status_code == 200 and joined.json()["role"] == "editor"
    with client.websocket_connect(f"/ws/collab/wf-room?token={token}", headers=TUNNEL) as room:
        room.close()

    # Not even from the host's own address can a guest token start a run.
    for workflow in ({"nodes": [], "edges": []}, {"id": "wf-room", "nodes": [], "edges": []}):
        response = client.post("/api/runs", headers=guest, json={"workflow": workflow})
        assert response.status_code == 403, workflow
    assert client.post("/api/queue/clear", headers=guest).status_code == 403


def test_host_token_minting_is_unchanged(tunnel_app: tuple[Any, TestClient]) -> None:
    _app, client = tunnel_app
    minted = client.post("/api/auth/token", json={"name": "Host", "invite_token": "ignored"})
    assert minted.status_code == 200
    assert "scope" not in jwt.decode(minted.json()["token"], options={"verify_signature": False})


def _request(app: Any, headers: dict[str, str]) -> Request:
    return Request({
        "type": "http", "method": "POST", "path": "/api/runs", "query_string": b"", "app": app,
        "headers": [(name.lower().encode("latin-1"), value.encode("latin-1")) for name, value in headers.items()],
    })


def test_execute_gate_denies_an_id_less_workflow_from_the_tunnel(tunnel_app: tuple[Any, TestClient]) -> None:
    from bionodulo.api.deps import require_execute_permission
    from bionodulo.collab.auth import create_token

    app, _client = tunnel_app
    owner = {"Authorization": "Bearer " + create_token("host-user", "Host", role="owner")}

    assert is_tunnel_request(_request(app, {**owner, **TUNNEL}))
    with pytest.raises(HTTPException) as denied:
        require_execute_permission(_request(app, {**owner, **TUNNEL}), None)
    assert denied.value.status_code == 403
    # The same token from the host's own address keeps today's behaviour.
    assert not is_tunnel_request(_request(app, owner))
    assert require_execute_permission(_request(app, owner), None)["sub"] == "host-user"


def test_public_config_keeps_its_key_set(isolated_env: Path) -> None:
    import server

    with TestClient(server.create_app()) as client:
        config = client.get("/api/config").json()
    assert set(config) == {
        "editorMode", "user", "team", "accountUrl", "clerkPublishableKey", "oauth",
        "apiVersion", "capabilities", "tunnelGuest",
    }
    assert config["tunnelGuest"] is False
    # accountUrl is null here because the page was opened under another name (testserver).
    assert config["user"] is config["team"] is config["accountUrl"] is None
    assert config["oauth"]["clientId"]
