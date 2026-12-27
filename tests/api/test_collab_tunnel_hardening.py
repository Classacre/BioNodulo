"""Collaboration routes behind the app's own quick tunnel.

A guest reaches these routes through the tunnel with headers it chooses, so
the routes must not let it repoint invite links or create rooms, and a guest
the host revoked must not get back in by replaying the invite.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

TUNNEL_HOST = "quiet-river.trycloudflare.com"
TUNNEL_URL = f"https://{TUNNEL_HOST}"
# What a request through the tunnel carries: Cloudflare's edge header and the tunnel host.
TUNNEL = {"cf-connecting-ip": "203.0.113.7", "Host": TUNNEL_HOST}


class _LiveTunnelProcess:
    """A cloudflared process that is still running."""

    returncode: int | None = None

    def terminate(self) -> None:
        self.returncode = 0

    def kill(self) -> None:
        self.returncode = -9

    async def wait(self) -> int:
        return self.returncode or 0


@pytest.fixture
def app_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[tuple[Any, TestClient]]:
    import bionodulo.collab.auth as auth
    import server

    for name in (
        "BIONODULO_EDITOR_MODE", "BIONODULO_PROXY_SECRET", "BIONODULO_PUBLIC_URL",
        "BIONODULO_ALLOWED_HOSTS", "BIONODULO_COLLAB_OPEN_ROOMS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-collab-tunnel-hardening-32b")
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)
    app = server.create_app()
    with TestClient(app) as client:
        app.state.settings_manager.set("bionodulo.collab.enabled", True)
        yield app, client


def _start_tunnel(app: Any) -> None:
    """Leave the app state as a successful cloudflared quick tunnel start does."""
    app.state.collab_tunnel_process = _LiveTunnelProcess()
    app.state.collab_tunnel_provider = "cloudflare"
    app.state.collab_public_url = TUNNEL_URL
    app.state.collab_tunnel_url = TUNNEL_URL


def _host(client: TestClient) -> dict[str, str]:
    token = client.post("/api/auth/token", json={"name": "Host"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _room(client: TestClient, host: dict[str, str], workflow_id: str, role: str = "editor") -> dict[str, Any]:
    response = client.post("/api/collab/rooms", headers=host, json={"workflow_id": workflow_id, "role": role})
    assert response.status_code == 200, response.text
    return response.json()


def _guest(client: TestClient, invite: str, headers: dict[str, str] | None = None) -> tuple[dict[str, str], str]:
    minted = client.post("/api/auth/token", headers=headers or {}, json={"name": "Guest", "invite_token": invite})
    assert minted.status_code == 200, minted.text
    body = minted.json()
    return {**(headers or {}), "Authorization": f"Bearer {body['token']}"}, body["user_id"]


def _join(client: TestClient, guest: dict[str, str], workflow_id: str, invite: str) -> Any:
    return client.post(
        "/api/collab/rooms/join", headers=guest, json={"workflow_id": workflow_id, "invite_token": invite},
    )


# --------------------------------------------------------------------------
# The public URL invite links are built from
# --------------------------------------------------------------------------


def test_tunnel_visitor_cannot_repoint_the_hosts_next_invite_link(app_client: tuple[Any, TestClient]) -> None:
    app, client = app_client
    _start_tunnel(app)
    host = _host(client)
    forged = {
        **TUNNEL, "X-Forwarded-Host": "evil.example", "X-Forwarded-Proto": "https",
        "X-Forwarded-Prefix": "/phish",
    }

    # Only the host may record the public URL, and nothing answers a GET for it.
    assert client.post("/api/collab/tunnel", headers={**forged, **host}).status_code == 403
    assert client.get("/api/collab/tunnel", headers=forged).status_code in (404, 405)

    assert app.state.collab_public_url == TUNNEL_URL
    assert _room(client, host, "wf-link")["public_url"] == TUNNEL_URL


def test_host_links_use_the_tunnel_address_even_if_a_stale_url_was_recorded(
    app_client: tuple[Any, TestClient],
) -> None:
    app, client = app_client
    _start_tunnel(app)
    app.state.collab_public_url = "https://evil.example"
    host = _host(client)

    assert _room(client, host, "wf-stale")["public_url"] == TUNNEL_URL
    forwarded = client.post(
        "/api/collab/rooms", headers={**host, "X-Forwarded-Host": "evil.example"},
        json={"workflow_id": "wf-stale", "role": "editor"},
    )
    assert forwarded.json()["public_url"] == TUNNEL_URL
    started = client.post("/api/collab/tunnel", headers=host)
    assert started.status_code == 200 and started.json()["public_url"] == TUNNEL_URL


def test_a_tunnel_that_exited_is_replaced_instead_of_reused(
    app_client: tuple[Any, TestClient], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bionodulo.api import collab_runtime_routes

    app, client = app_client
    _start_tunnel(app)
    app.state.collab_tunnel_process.returncode = 1  # cloudflared exited
    host = _host(client)

    # Links built now would lead nowhere: the dead tunnel's address is not offered.
    assert _room(client, host, "wf-dead")["public_url"] is None
    monkeypatch.setattr(collab_runtime_routes, "_resolve_cloudflared", lambda: None)
    assert client.post("/api/collab/tunnel", headers=host).status_code == 503

    fresh_url = "https://fresh-dawn.trycloudflare.com"

    async def start_fresh_tunnel(request: Any) -> str:
        _start_tunnel(app)
        app.state.collab_public_url = app.state.collab_tunnel_url = fresh_url
        return fresh_url

    monkeypatch.setattr(collab_runtime_routes, "_start_cloudflare_tunnel", start_fresh_tunnel)
    started = client.post("/api/collab/tunnel", headers=host)

    assert started.status_code == 200
    assert started.json()["public_url"] == fresh_url
    assert _room(client, host, "wf-dead")["public_url"] == fresh_url


def test_configured_public_url_still_wins_over_the_tunnel(
    app_client: tuple[Any, TestClient], monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, client = app_client
    _start_tunnel(app)
    monkeypatch.setenv("BIONODULO_PUBLIC_URL", "https://lab.example/bionodulo/")

    assert _room(client, _host(client), "wf-configured")["public_url"] == "https://lab.example/bionodulo"


def test_reverse_proxy_without_an_app_tunnel_keeps_deriving_the_url_from_headers(
    app_client: tuple[Any, TestClient],
) -> None:
    app, client = app_client
    proxied = {"X-Forwarded-Host": "shared.example.test", "X-Forwarded-Proto": "https", "X-Forwarded-Prefix": "/app"}

    host = {**_host(client), **proxied}
    room = _room(client, host, "wf-proxied")

    assert room["public_url"] == "https://shared.example.test/app"
    # Creating a room reports the address; only the host's tunnel request records it.
    assert app.state.collab_public_url is None
    assert app.state.collab_tunnel_provider is None
    started = client.post("/api/collab/tunnel", headers=host)
    assert started.json() == {
        "public_url": "https://shared.example.test/app",
        "provider": "external",
        "status": "public",
        "message": "Public collaboration URL is available.",
    }
    assert app.state.collab_public_url == "https://shared.example.test/app"


# --------------------------------------------------------------------------
# Revoking a guest
# --------------------------------------------------------------------------


def test_revoked_guest_cannot_rejoin_with_the_same_invite_until_shared_again(
    app_client: tuple[Any, TestClient],
) -> None:
    _app, client = app_client
    host = _host(client)
    invite = _room(client, host, "wf-revoke")["invite_token"]
    alice, alice_id = _guest(client, invite)
    bob, bob_id = _guest(client, invite)
    assert _join(client, alice, "wf-revoke", invite).json()["role"] == "editor"
    assert _join(client, bob, "wf-revoke", invite).status_code == 200

    shares = client.get("/api/collab/shares/wf-revoke", headers=host).json()["shares"]
    alice_share = next(share for share in shares if share["user_id"] == alice_id)
    assert client.delete(f"/api/collab/share/{alice_share['id']}", headers=host).json() == {"status": "revoked"}

    rejoin = _join(client, alice, "wf-revoke", invite)
    assert rejoin.status_code == 403
    assert client.get("/api/collab/workflows/wf-revoke/snapshot", headers=alice).status_code == 403
    # Everyone else keeps the link: the guest who already joined and a new one.
    assert _join(client, bob, "wf-revoke", invite).status_code == 200
    carol, _carol_id = _guest(client, invite)
    assert _join(client, carol, "wf-revoke", invite).json()["role"] == "editor"
    # The block is per room.
    other_invite = _room(client, host, "wf-other")["invite_token"]
    assert _join(client, alice, "wf-other", other_invite).status_code == 200

    shared = client.post(
        "/api/collab/share", headers=host, json={"workflow_id": "wf-revoke", "user_id": alice_id, "role": "viewer"},
    )
    assert shared.status_code == 200
    again = _join(client, alice, "wf-revoke", invite)
    # The role the host let them back in with stands: the editor link does not raise it.
    assert again.status_code == 200 and again.json()["role"] == "viewer"
    assert client.get("/api/collab/workflows/wf-revoke/snapshot", headers=alice).status_code == 200
    assert bob_id != alice_id


# --------------------------------------------------------------------------
# Host-only collaboration actions
# --------------------------------------------------------------------------


def test_tunnel_guest_cannot_create_rooms_but_keeps_the_guest_surface(app_client: tuple[Any, TestClient]) -> None:
    app, client = app_client
    _start_tunnel(app)
    host = _host(client)
    invite = _room(client, host, "wf-host", role="viewer")["invite_token"]
    guest, guest_id = _guest(client, invite, TUNNEL)
    assert _join(client, guest, "wf-host", invite).json()["role"] == "viewer"

    squat = client.post("/api/collab/rooms", headers=guest, json={"workflow_id": "wf-fresh", "role": "editor"})
    assert squat.status_code == 403
    assert app.state.collab_store.list_shares("wf-fresh") == []
    assert client.post("/api/collab/tunnel", headers=guest).status_code == 403
    # The host on loopback still can.
    assert _room(client, host, "wf-fresh")["created_by"] != guest_id

    # The guest surface still answers through the tunnel.
    assert client.get("/api/collab/workflows/wf-host/snapshot", headers=guest).status_code == 200
    assert client.get("/api/collab/presence", headers=guest).status_code == 200
    assert client.get("/api/collab/shares/wf-host", headers=guest).status_code == 200
    token = guest["Authorization"].removeprefix("Bearer ")
    with client.websocket_connect(f"/ws/collab/wf-host?token={token}&client=y-websocket", headers=TUNNEL) as ws:
        assert ws.receive_bytes()[:2] == bytes([0, 0])
