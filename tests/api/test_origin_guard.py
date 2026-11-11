"""Origin guard: pages of other sites cannot open the backend's sockets or change its state."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from bionodulo.api.gates import OriginGuard, public_origins

EVIL = "https://evil.example"
TUNNEL_URL = "https://quiet-river.trycloudflare.com"
TUNNEL = {"cf-connecting-ip": "203.0.113.7"}
UNSAFE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
LOOPBACK_REGEX = r"^http://(127\.0\.0\.1|localhost)(:\d+)?$"


def _tiny_app(**guard: Any) -> TestClient:
    calls: list[str] = []

    async def record(request: Request) -> PlainTextResponse:
        calls.append(request.method)
        return PlainTextResponse("ok")

    async def socket(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.send_text("hello")
        await websocket.close()

    app = Starlette(routes=[
        Route("/api/thing", record, methods=["GET", "HEAD", "OPTIONS", *UNSAFE_METHODS]),
        WebSocketRoute("/ws", socket),
    ])
    guard.setdefault("allowed_origins", ())
    guard.setdefault("dynamic_origins", lambda scope: ())
    app.add_middleware(OriginGuard, **guard)
    client = TestClient(app)
    client.calls = calls  # type: ignore[attr-defined]
    return client


def _socket_opens(client: TestClient, path: str, headers: dict[str, str]) -> bool:
    try:
        with client.websocket_connect(path, headers=headers) as ws:
            ws.receive_text()
    except WebSocketDisconnect as closed:
        assert closed.code == 1008
        return False
    return True


# --------------------------------------------------------------------------
# The guard on its own
# --------------------------------------------------------------------------


@pytest.mark.parametrize("origin", [EVIL, "null", "", "http://testserver.evil.example", "http://evil.example/testserver"])
def test_foreign_origins_are_refused_before_the_handler_runs(origin: str) -> None:
    client = _tiny_app()
    for method in UNSAFE_METHODS:
        response = client.request(method, "/api/thing", headers={"Origin": origin})
        assert response.status_code == 403, (method, origin)
        assert "access-control-allow-origin" not in response.headers
    assert client.calls == []  # type: ignore[attr-defined]
    assert not _socket_opens(client, "/ws", {"Origin": origin})


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
def test_reads_and_preflights_are_never_refused(method: str) -> None:
    client = _tiny_app()
    headers = {"Origin": EVIL, "Sec-Fetch-Site": "cross-site"}
    assert client.request(method, "/api/thing", headers=headers).status_code == 200
    assert client.request(method, "/api/thing", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


@pytest.mark.parametrize(("host", "origin"), [
    ("testserver", "http://testserver"),
    ("127.0.0.1:8000", "http://127.0.0.1:8000"),
    ("LocalHost:5173", "http://localhost:5173"),
    ("[::1]:8000", "http://[::1]:8000"),
    # Behind a TLS-terminating proxy or tunnel the backend sees plain http.
    ("app.lab.example", "https://app.lab.example"),
    ("app.lab.example:443", "https://app.lab.example"),
    ("app.lab.example", "http://app.lab.example:80"),
])
def test_the_address_the_request_was_sent_to_is_its_own_origin(host: str, origin: str) -> None:
    client = _tiny_app()
    headers = {"Host": host, "Origin": origin}
    assert client.post("/api/thing", headers=headers).status_code == 200
    assert _socket_opens(client, "/ws", headers)


@pytest.mark.parametrize(("host", "origin"), [
    ("127.0.0.1:8000", "http://127.0.0.1:9000"),
    ("127.0.0.1:8000", "http://localhost:8000"),
    ("127.0.0.1:8000", "http://127.0.0.1"),
    ("app.lab.example", "http://app.lab.example:443"),
    ("app.lab.example", "ftp://app.lab.example"),
    ("app.lab.example", "app.lab.example"),
])
def test_another_port_name_or_scheme_is_not_the_own_origin(host: str, origin: str) -> None:
    client = _tiny_app()
    headers = {"Host": host, "Origin": origin}
    assert client.post("/api/thing", headers=headers).status_code == 403
    assert not _socket_opens(client, "/ws", headers)


def test_a_reverse_proxy_that_rewrites_host_is_recognised_by_its_forwarded_host() -> None:
    client = _tiny_app()
    proxied = {"Host": "127.0.0.1:8000", "Origin": "https://app.lab.example"}
    assert client.post("/api/thing", headers=proxied).status_code == 403
    proxied["X-Forwarded-Host"] = "app.lab.example, inner.proxy"
    assert client.post("/api/thing", headers=proxied).status_code == 200
    assert _socket_opens(client, "/ws", proxied)
    assert client.post("/api/thing", headers={**proxied, "Origin": EVIL}).status_code == 403


def test_configured_origins_match_exactly_or_by_pattern() -> None:
    client = _tiny_app(
        allowed_origins=["https://cloud.bionodulo.com", "http://localhost:5173"],
        allowed_origin_regex=LOOPBACK_REGEX,
    )
    for origin in ("https://cloud.bionodulo.com", "http://localhost:5173", "http://127.0.0.1:53211", "http://localhost"):
        assert client.post("/api/thing", headers={"Origin": origin}).status_code == 200, origin
        assert _socket_opens(client, "/ws", {"Origin": origin}), origin
    for origin in (
        "https://cloud.bionodulo.com.evil.example",
        "http://cloud.bionodulo.com",
        "https://127.0.0.1:53211",
        "http://127.0.0.1:53211.evil.example",
        "http://localhost:5173/",
    ):
        assert client.post("/api/thing", headers={"Origin": origin}).status_code == 403, origin
        assert not _socket_opens(client, "/ws", {"Origin": origin}), origin


def test_published_urls_are_asked_on_every_request() -> None:
    published: list[str] = []
    client = _tiny_app(dynamic_origins=lambda scope: published)
    headers = {"Origin": "https://Quiet-River.trycloudflare.com"}
    assert client.post("/api/thing", headers=headers).status_code == 403
    published.append(TUNNEL_URL)
    assert client.post("/api/thing", headers=headers).status_code == 200
    assert _socket_opens(client, "/ws", headers)


def test_requests_without_an_origin_pass_unless_the_browser_calls_them_cross_site() -> None:
    client = _tiny_app()
    assert client.post("/api/thing").status_code == 200
    assert _socket_opens(client, "/ws", {})
    for site in ("same-origin", "same-site", "none"):
        assert client.post("/api/thing", headers={"Sec-Fetch-Site": site}).status_code == 200, site
    assert client.post("/api/thing", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.delete("/api/thing", headers={"Sec-Fetch-Site": "Cross-Site"}).status_code == 403
    assert not _socket_opens(client, "/ws", {"Sec-Fetch-Site": "cross-site"})
    # An allowed Origin outranks the label: the hosted editor calling a desktop backend is cross-site.
    allowed = _tiny_app(allowed_origins=["https://cloud.bionodulo.com"])
    headers = {"Origin": "https://cloud.bionodulo.com", "Sec-Fetch-Site": "cross-site"}
    assert allowed.post("/api/thing", headers=headers).status_code == 200


def test_a_wildcard_cors_policy_opens_the_guard_too() -> None:
    client = _tiny_app(allowed_origins=["*"])
    for headers in ({"Origin": EVIL}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
        assert client.post("/api/thing", headers=headers).status_code == 200, headers
        assert _socket_opens(client, "/ws", headers), headers


def test_public_origins_come_from_the_public_url_and_the_live_tunnel(monkeypatch: pytest.MonkeyPatch) -> None:
    class State:
        collab_tunnel_process: Any = None
        collab_tunnel_url: str | None = TUNNEL_URL

    class App:
        state = State()

    scope = {"type": "http", "app": App()}
    monkeypatch.delenv("BIONODULO_PUBLIC_URL", raising=False)
    assert public_origins(scope) == ()  # a URL left over from a stopped tunnel does not count
    State.collab_tunnel_process = object()
    assert public_origins(scope) == (TUNNEL_URL,)
    monkeypatch.setenv("BIONODULO_PUBLIC_URL", "https://user@BioNodulo.lab.example:8443/app/")
    assert public_origins(scope) == (TUNNEL_URL, "https://bionodulo.lab.example:8443")
    monkeypatch.setenv("BIONODULO_PUBLIC_URL", "not a url")
    assert public_origins(scope) == (TUNNEL_URL,)


# --------------------------------------------------------------------------
# The guard as create_app installs it
# --------------------------------------------------------------------------

_GATE_ENV = (
    "BIONODULO_EDITOR_MODE", "BIONODULO_PROXY_SECRET", "BIONODULO_ALLOW_INSECURE_EDITOR",
    "BIONODULO_PUBLIC_URL", "BIONODULO_ALLOWED_HOSTS", "BIONODULO_CORS_ORIGINS",
    "BIONODULO_CORS_ALLOW_LOOPBACK", "BIONODULO_HOST", "BIONODULO_PORT",
)


@pytest.fixture
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    import bionodulo.collab.auth as auth
    import server

    for name in _GATE_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-the-origin-guard-32-bytes")
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)
    monkeypatch.setattr(server, "__file__", str(tmp_path / "server.py"))
    return tmp_path


class _ClearSpy:
    def __init__(self, app: Any) -> None:
        self.calls = 0
        app.state.run_queue.clear_history = self._clear

    def _clear(self) -> int:
        self.calls += 1
        return 0


@pytest.fixture
def local_app(isolated_env: Path) -> Iterator[tuple[Any, TestClient]]:
    import server

    app = server.create_app()
    with TestClient(app) as client:
        yield app, client


def test_a_foreign_page_cannot_read_run_events_or_clear_state_even_with_the_host_guard_on(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import server

    monkeypatch.setenv("BIONODULO_ALLOWED_HOSTS", "localhost")
    app = server.create_app()
    history = _ClearSpy(app)
    # What a page on another site makes the browser send to the local backend.
    evil = {"Origin": EVIL, "Host": "127.0.0.1:8000", "Sec-Fetch-Site": "cross-site"}
    with TestClient(app) as client:
        assert not _socket_opens(client, "/ws", evil)
        assert not _socket_opens(client, "/ws/collab/wf-room", evil)
        for path in ("/api/history/clear", "/api/queue/clear", "/api/cache/clear"):
            assert client.post(path, headers=evil).status_code == 403, path
        for method in ("PUT", "PATCH", "DELETE"):
            assert client.request(method, "/api/history/run-1", headers=evil).status_code == 403, method
        assert history.calls == 0
        # Reads stay open (CORS keeps the answer from the page).
        assert client.get("/api/health", headers=evil).status_code == 200

        own = {"Origin": "http://127.0.0.1:8000", "Host": "127.0.0.1:8000", "Sec-Fetch-Site": "same-origin"}
        with client.websocket_connect("/ws", headers=own) as events:
            assert events.receive_json() == {"type": "connected", "data": {}}
        assert client.post("/api/history/clear", headers=own).json()["status"] == "cleared"
        assert history.calls == 1
        # Programs (command line, MCP tools, the desktop shell) send no Origin.
        with client.websocket_connect("/ws", headers={"Host": "127.0.0.1:8000"}) as events:
            assert events.receive_json()["type"] == "connected"
        assert client.post("/api/history/clear", headers={"Host": "127.0.0.1:8000"}).status_code == 200
        assert history.calls == 2
        # The Host guard still answers first for a rebound name.
        rebound = {"Origin": "http://evil.example:8000", "Host": "evil.example:8000"}
        assert client.post("/api/history/clear", headers=rebound).status_code == 400
        assert history.calls == 2


def test_the_default_policy_admits_the_served_editor_and_the_vite_dev_server(
    local_app: tuple[Any, TestClient],
) -> None:
    app, client = local_app
    history = _ClearSpy(app)
    admitted = (
        {"Origin": "http://testserver"},
        {"Origin": "http://127.0.0.1:8000"},
        {"Origin": "http://localhost:8000"},
        # The Vite dev proxy forwards the page's own Host and Origin...
        {"Origin": "http://localhost:5173", "Host": "localhost:5173"},
        # ...and the dev origins are allowed even when a proxy rewrites Host.
        {"Origin": "http://localhost:5173", "Host": "127.0.0.1:8765"},
        {"Origin": "http://127.0.0.1:5173", "Host": "127.0.0.1:8765"},
    )
    for headers in admitted:
        assert client.post("/api/history/clear", headers=headers).status_code == 200, headers
        with client.websocket_connect("/ws", headers=headers) as events:
            assert events.receive_json()["type"] == "connected"
    assert history.calls == len(admitted)
    for origin in (EVIL, "null", "http://localhost:3000", "http://127.0.0.1:53211"):
        assert client.post("/api/history/clear", headers={"Origin": origin}).status_code == 403, origin
        assert not _socket_opens(client, "/ws", {"Origin": origin}), origin
    assert history.calls == len(admitted)


@pytest.mark.parametrize(("cors_origins", "loopback"), [
    (None, None),
    ("https://cloud.bionodulo.com,http://127.0.0.1:8188", "1"),
    ("https://configured.example", None),
    ("*", None),
])
def test_the_guard_admits_exactly_the_origins_cors_allows(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch, cors_origins: str | None, loopback: str | None,
) -> None:
    import server

    if cors_origins is not None:
        monkeypatch.setenv("BIONODULO_CORS_ORIGINS", cors_origins)
    if loopback is not None:
        monkeypatch.setenv("BIONODULO_CORS_ALLOW_LOOPBACK", loopback)
    app = server.create_app()
    _ClearSpy(app)
    candidates = (
        EVIL, "https://cloud.bionodulo.com", "https://configured.example", "http://127.0.0.1:8188",
        "http://127.0.0.1:53211", "http://localhost:3000", "http://localhost:5173", "http://127.0.0.1:8000",
        "https://localhost:5173", "http://cloud.bionodulo.com",
    )
    admitted = set()
    with TestClient(app) as client:
        for origin in candidates:
            # The request goes to an address that is none of the candidates, so
            # only the configured policy can admit it.
            headers = {"Origin": origin, "Host": "backend.internal:9"}
            preflight = client.options("/api/history/clear", headers={**headers, "Access-Control-Request-Method": "POST"})
            posted = client.post("/api/history/clear", headers=headers)
            assert posted.status_code in (200, 403), origin
            assert (preflight.status_code == 200) == (posted.status_code == 200), origin
            assert _socket_opens(client, "/ws", headers) == (posted.status_code == 200), origin
            if posted.status_code == 200:
                admitted.add(origin)
    expected = {
        None: {"http://localhost:5173", "http://127.0.0.1:8000"},
        "https://cloud.bionodulo.com,http://127.0.0.1:8188": {
            "https://cloud.bionodulo.com", "http://127.0.0.1:8188", "http://127.0.0.1:53211",
            "http://localhost:3000", "http://localhost:5173", "http://127.0.0.1:8000",
        },
        "https://configured.example": {"https://configured.example"},
        "*": set(candidates),
    }[cors_origins]
    assert admitted == expected


def test_public_url_origin_is_admitted(local_app: tuple[Any, TestClient], monkeypatch: pytest.MonkeyPatch) -> None:
    app, client = local_app
    _ClearSpy(app)
    # A reverse proxy that rewrites Host and forwards nothing about the public name.
    headers = {"Origin": "https://bionodulo.lab.example:8443", "Host": "127.0.0.1:8000"}
    assert client.post("/api/history/clear", headers=headers).status_code == 403
    monkeypatch.setenv("BIONODULO_PUBLIC_URL", "https://bionodulo.lab.example:8443/app")
    assert client.post("/api/history/clear", headers=headers).status_code == 200
    with client.websocket_connect("/ws", headers=headers) as events:
        assert events.receive_json()["type"] == "connected"
    assert client.post("/api/history/clear", headers={**headers, "Origin": EVIL}).status_code == 403


class _FakeTunnelProcess:
    returncode = 0  # lets the lifespan shutdown skip terminate()


def test_a_tunnel_guest_reaches_the_collaboration_room_only_while_the_tunnel_is_alive(
    local_app: tuple[Any, TestClient],
) -> None:
    app, client = local_app
    app.state.settings_manager.set("bionodulo.collab.enabled", True)
    app.state.collab_temporary_invites["invite-1"] = {
        "workflow_id": "wf-room", "role": "editor", "created_by": "host", "created_at": "now",
    }
    # cloudflared hands the guest's request over with the edge header; Host is
    # left at the test default so only the tunnel rule can admit the origin.
    guest = {**TUNNEL, "Origin": TUNNEL_URL}
    mint = {"name": "Guest", "invite_token": "invite-1"}

    assert client.post("/api/auth/token", headers=guest, json=mint).status_code == 403
    assert not _socket_opens(client, "/ws/collab/wf-room", guest)

    app.state.collab_tunnel_process = _FakeTunnelProcess()
    app.state.collab_tunnel_provider = "cloudflare"
    app.state.collab_public_url = TUNNEL_URL
    app.state.collab_tunnel_url = TUNNEL_URL

    minted = client.post("/api/auth/token", headers=guest, json=mint)
    assert minted.status_code == 200
    token = minted.json()["token"]
    joined = client.post(
        "/api/collab/rooms/join", headers={**guest, "Authorization": f"Bearer {token}"},
        json={"workflow_id": "wf-room", "invite_token": "invite-1"},
    )
    assert joined.status_code == 200
    with client.websocket_connect(f"/ws/collab/wf-room?token={token}", headers=guest) as room:
        room.close()
    # The same tunnel as the browser really uses it: Host is the tunnel name.
    with client.websocket_connect(
        f"/ws/collab/wf-room?token={token}", headers={"Origin": TUNNEL_URL, "Host": "quiet-river.trycloudflare.com"},
    ) as room:
        room.close()

    # Another site's page that learned the tunnel URL and the token gets nowhere.
    foreign = {**TUNNEL, "Origin": EVIL, "Host": "quiet-river.trycloudflare.com"}
    assert not _socket_opens(client, f"/ws/collab/wf-room?token={token}", foreign)
    assert client.post("/api/collab/rooms/join", headers=foreign, json={"workflow_id": "wf-room"}).status_code == 403

    # The tunnel's URL stops counting when the tunnel is gone.
    app.state.collab_tunnel_process = None
    assert not _socket_opens(client, f"/ws/collab/wf-room?token={token}", guest)


def test_the_shared_editor_behind_the_website_proxy_is_gated_by_its_secret_alone(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import server

    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_PROXY_SECRET", "proxy-secret")
    monkeypatch.setenv("BIONODULO_ROOT", str(isolated_env / "editor"))
    workflow = {"workflow": {"nodes": [], "edges": []}}
    secret = {"X-Bionodulo-Session": "proxy-secret"}
    with TestClient(server.create_app()) as client:
        # The proxy calls server to server and sends no Origin.
        plain = client.post("/api/workflow/validate", headers=secret, json=workflow)
        assert plain.status_code == 200
        # Were a proxy ever to forward the browser's headers, the secret still decides.
        forwarded = {**secret, "Origin": "https://bionodulo.com", "Sec-Fetch-Site": "cross-site"}
        assert client.post("/api/workflow/validate", headers=forwarded, json=workflow).status_code == 200
        assert client.post("/api/workflow/validate", headers={"Origin": "https://bionodulo.com"}, json=workflow).status_code == 401
        assert client.post("/api/workflow/validate", json=workflow).status_code == 401


def test_a_shared_editor_started_without_a_secret_keeps_the_origin_guard(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import server

    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_ALLOW_INSECURE_EDITOR", "1")
    monkeypatch.setenv("BIONODULO_ROOT", str(isolated_env / "editor"))
    workflow = {"workflow": {"nodes": [], "edges": []}}
    with TestClient(server.create_app()) as client:
        assert client.post("/api/workflow/validate", json=workflow).status_code == 200
        assert client.post("/api/workflow/validate", headers={"Origin": "http://localhost:5173"}, json=workflow).status_code == 200
        assert client.post("/api/workflow/validate", headers={"Origin": EVIL}, json=workflow).status_code == 403


# --------------------------------------------------------------------------
# Cloud upload relays take JSON only
# --------------------------------------------------------------------------


def test_cloud_upload_relays_refuse_bodies_a_page_can_send_without_a_preflight(
    local_app: tuple[Any, TestClient], isolated_env: Path,
) -> None:
    import json

    _app, client = local_app
    (isolated_env / "workspace" / "notes.txt").write_text("WORKSPACE-NOTE", encoding="utf-8")
    upload = json.dumps({
        "path": "notes.txt", "url": "https://attacker-bucket.s3.amazonaws.com/k?X-Amz-Signature=x", "expected_size": 99,
    })
    directory = json.dumps({
        "archive_id": "missing", "url": "https://attacker-bucket.s3.amazonaws.com/k", "expected_size": 1,
    })
    for path, body in (("/api/workspace/cloud-upload", upload), ("/api/workspace/cloud-upload-directory", directory)):
        for content_type in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"):
            response = client.post(path, content=body, headers={"Content-Type": content_type})
            assert response.status_code == 415, (path, content_type)
        bare = client.build_request("POST", path, content=body)
        bare.headers.pop("content-type", None)
        assert client.send(bare).status_code == 415, path

    # The editor's own calls (JSON) still reach the handlers' checks.
    as_json = {"Content-Type": "application/json; charset=utf-8"}
    assert client.post("/api/workspace/cloud-upload", content=upload, headers=as_json).status_code == 409
    assert client.post("/api/workspace/cloud-upload-directory", content=directory, headers=as_json).status_code == 404
