"""A guest behind the app's collaboration tunnel: identity, revocation and open rooms.

The editor checks a stored token with GET /api/auth/me when the page loads.
Refused through the tunnel, it made every reload sign the guest in again as a
new person, so a host's "remove" lasted only until the guest reloaded. Open
rooms (BIONODULO_COLLAB_OPEN_ROOMS) trust callers who reach the app directly,
never a guest arriving through the tunnel.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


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
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-tunnel-guest-identity-32b")
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)
    app = server.create_app()
    with TestClient(app) as client:
        app.state.settings_manager.set("bionodulo.collab.enabled", True)
        app.state.collab_tunnel_process = _LiveTunnelProcess()
        app.state.collab_tunnel_provider = "cloudflare"
        app.state.collab_public_url = TUNNEL_URL
        app.state.collab_tunnel_url = TUNNEL_URL
        yield app, client


def _token(client: TestClient, name: str, headers: dict[str, str] | None = None, invite: str | None = None) -> tuple[str, str]:
    body: dict[str, str] = {"name": name}
    if invite is not None:
        body["invite_token"] = invite
    minted = client.post("/api/auth/token", headers=headers or {}, json=body)
    assert minted.status_code == 200, minted.text
    return minted.json()["token"], minted.json()["user_id"]


def _bearer(token: str, headers: dict[str, str] | None = None) -> dict[str, str]:
    return {**(headers or {}), "Authorization": f"Bearer {token}"}


def _room(client: TestClient, host: dict[str, str], workflow_id: str, role: str = "editor") -> str:
    response = client.post("/api/collab/rooms", headers=host, json={"workflow_id": workflow_id, "role": role})
    assert response.status_code == 200, response.text
    return response.json()["invite_token"]


def _join(client: TestClient, guest: dict[str, str], workflow_id: str, invite: str) -> Any:
    return client.post(
        "/api/collab/rooms/join", headers=guest, json={"workflow_id": workflow_id, "invite_token": invite},
    )


def _socket_close_code(client: TestClient, workflow_id: str, token: str, headers: dict[str, str]) -> int | None:
    """Close code the room socket answers with, or None when it serves the room."""
    try:
        with client.websocket_connect(
            f"/ws/collab/{workflow_id}?token={token}&client=y-websocket", headers=headers,
        ) as ws:
            first = ws.receive_bytes()
    except WebSocketDisconnect as exc:
        return exc.code
    assert first[:2] == bytes([0, 0])
    return None


def _shares(app: Any, workflow_id: str) -> dict[str, str]:
    return {share.user_id: share.role for share in app.state.collab_store.list_shares(workflow_id)}


# --------------------------------------------------------------------------
# GET /api/auth/me through the tunnel
# --------------------------------------------------------------------------


def test_tunnel_guest_reads_back_only_its_own_identity(app_client: tuple[Any, TestClient]) -> None:
    _app, client = app_client
    host_token, host_id = _token(client, "Host")
    invite = _room(client, _bearer(host_token), "wf-me")
    guest_token, guest_id = _token(client, "Guest", TUNNEL, invite)

    me = client.get("/api/auth/me", headers=_bearer(guest_token, TUNNEL))

    assert me.status_code == 200
    assert me.json() == {"user_id": guest_id, "name": "Guest", "role": "editor"}
    assert host_id not in me.text
    assert client.get("/api/auth/me", headers=TUNNEL).status_code == 401
    assert client.get("/api/auth/me", headers=_bearer("not-a-token", TUNNEL)).status_code == 401


def test_only_get_on_the_identity_route_is_opened_through_the_tunnel(app_client: tuple[Any, TestClient]) -> None:
    _app, client = app_client
    host_token, _host_id = _token(client, "Host")
    invite = _room(client, _bearer(host_token), "wf-me")
    guest_token, _guest_id = _token(client, "Guest", TUNNEL, invite)
    guest = _bearer(guest_token, TUNNEL)

    assert client.post("/api/auth/me", headers=guest, json={}).status_code == 403
    assert client.head("/api/auth/me", headers=guest).status_code == 403
    assert client.get("/api/auth/token", headers=guest).status_code == 403
    assert client.post("/api/auth/token", headers=TUNNEL, json={"name": "Nobody"}).status_code == 403
    assert client.get("/api/settings", headers=guest).status_code == 403


# --------------------------------------------------------------------------
# A host's "remove" survives the guest's reload
# --------------------------------------------------------------------------


def test_revoked_guest_keeps_its_identity_across_a_reload_and_stays_refused(
    app_client: tuple[Any, TestClient],
) -> None:
    _app, client = app_client
    host_token, _host_id = _token(client, "Host")
    host = _bearer(host_token)
    invite = _room(client, host, "wf-revoke")
    guest_token, guest_id = _token(client, "Guest", TUNNEL, invite)
    guest = _bearer(guest_token, TUNNEL)
    assert _join(client, guest, "wf-revoke", invite).json()["role"] == "editor"

    shares = client.get("/api/collab/shares/wf-revoke", headers=host).json()["shares"]
    guest_share = next(share for share in shares if share["user_id"] == guest_id)
    assert client.delete(f"/api/collab/share/{guest_share['id']}", headers=host).json() == {"status": "revoked"}

    # The reload: the editor checks its stored token, then joins with the link's invite.
    me = client.get("/api/auth/me", headers=guest)
    assert me.status_code == 200 and me.json()["user_id"] == guest_id
    rejoin = _join(client, guest, "wf-revoke", invite)
    assert rejoin.status_code == 403
    assert rejoin.json()["detail"] == "The host removed your access to this room"
    assert client.get("/api/collab/workflows/wf-revoke/snapshot", headers=guest).status_code == 403
    assert _socket_close_code(client, "wf-revoke", guest_token, TUNNEL) == 4403


# --------------------------------------------------------------------------
# BIONODULO_COLLAB_OPEN_ROOMS
# --------------------------------------------------------------------------


def test_open_rooms_give_a_tunnel_guest_no_role_anywhere(
    app_client: tuple[Any, TestClient], monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, client = app_client
    monkeypatch.setenv("BIONODULO_COLLAB_OPEN_ROOMS", "1")
    host_token, host_id = _token(client, "Host")
    host = _bearer(host_token)
    invite = _room(client, host, "wf-shared", role="viewer")
    _room(client, host, "wf-private")
    guest_token, guest_id = _token(client, "Guest", TUNNEL, invite)
    guest = _bearer(guest_token, TUNNEL)
    assert _join(client, guest, "wf-shared", invite).json()["role"] == "viewer"

    # A workflow id nobody owns yet, and a room of the host's the guest was never invited to.
    for workflow_id in ("wf-unowned", "wf-private"):
        assert client.get(f"/api/collab/workflows/{workflow_id}/snapshot", headers=guest).status_code == 403
        assert client.get(f"/api/collab/shares/{workflow_id}", headers=guest).status_code == 403
        assert client.post(
            f"/api/collab/workflows/{workflow_id}/snapshot", headers=guest, json={"snapshot": {"nodes": {}}},
        ).status_code == 403
        assert _socket_close_code(client, workflow_id, guest_token, TUNNEL) == 4403
    assert _shares(app, "wf-unowned") == {}
    assert _shares(app, "wf-private") == {host_id: "owner"}
    # The invited room keeps the invite's role; open rooms do not raise it to editor.
    assert _shares(app, "wf-shared")[guest_id] == "viewer"
    assert client.post(
        "/api/collab/workflows/wf-shared/snapshot", headers=guest, json={"snapshot": {"nodes": {}}},
    ).status_code == 403

    # Presence through the tunnel lists only rooms the guest may read.
    with client.websocket_connect(f"/ws/collab/wf-private?token={host_token}&client=y-websocket") as ws:
        ws.receive_bytes()
        rooms = {user["workflow_id"] for user in client.get("/api/collab/presence", headers=guest).json()["users"]}
        assert "wf-private" not in rooms
        assert "wf-private" in {
            user["workflow_id"] for user in client.get("/api/collab/presence", headers=host).json()["users"]
        }


def test_open_rooms_still_admit_callers_who_reach_the_app_directly(
    app_client: tuple[Any, TestClient], monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, client = app_client
    monkeypatch.setenv("BIONODULO_COLLAB_OPEN_ROOMS", "1")
    first_token, first_id = _token(client, "First")
    second_token, second_id = _token(client, "Second")
    third_token, third_id = _token(client, "Third")

    assert client.get("/api/collab/workflows/wf-open/snapshot", headers=_bearer(first_token)).status_code == 200
    assert client.get("/api/collab/workflows/wf-open/snapshot", headers=_bearer(second_token)).status_code == 200
    assert _socket_close_code(client, "wf-open-socket", third_token, {}) is None

    assert _shares(app, "wf-open") == {first_id: "owner", second_id: "editor"}
    assert _shares(app, "wf-open-socket") == {third_id: "editor"}


# --------------------------------------------------------------------------
# The host ends the session
# --------------------------------------------------------------------------


def test_ending_a_session_disconnects_the_guests_and_retires_the_link(app_client: tuple[Any, TestClient]) -> None:
    _app, client = app_client
    host_token, _host_id = _token(client, "Host")
    host = _bearer(host_token)
    invite = _room(client, host, "wf-end")
    other_invite = _room(client, host, "wf-other")
    guest_token, _guest_id = _token(client, "Guest", TUNNEL, invite)
    guest = _bearer(guest_token, TUNNEL)
    assert _join(client, guest, "wf-end", invite).status_code == 200

    with client.websocket_connect(f"/ws/collab/wf-end?token={guest_token}&client=y-websocket", headers=TUNNEL) as ws:
        assert ws.receive_bytes()[:2] == bytes([0, 0])
        # Only the host, and not through the tunnel.
        assert client.post("/api/collab/rooms/end", headers=guest, json={"workflow_ids": ["wf-end"]}).status_code == 403
        ended = client.post("/api/collab/rooms/end", headers=host, json={"workflow_ids": ["wf-end"]})
        assert ended.status_code == 200 and ended.json() == {"ended": ["wf-end"]}
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                ws.receive_bytes()
    assert closed.value.code == 4410

    # The link of that session no longer lets anyone in; another room's link still does.
    assert _join(client, guest, "wf-end", invite).status_code == 403
    second_token, _second_id = _token(client, "Second guest", TUNNEL, other_invite)
    assert _join(client, _bearer(second_token, TUNNEL), "wf-other", other_invite).status_code == 200


def test_a_session_is_ended_by_the_app_itself_and_by_no_guest(app_client: tuple[Any, TestClient]) -> None:
    _app, client = app_client
    host_token, _host_id = _token(client, "Host")
    invite = _room(client, _bearer(host_token), "wf-mine")
    guest_token, _guest_id = _token(client, "Guest", TUNNEL, invite)
    # A guest's token ends nothing, also when it does not come through the tunnel.
    assert client.post(
        "/api/collab/rooms/end", headers=_bearer(guest_token), json={"workflow_ids": ["wf-mine"]},
    ).json() == {"ended": []}
    assert _join(client, _bearer(guest_token, TUNNEL), "wf-mine", invite).status_code == 200

    # Each sign-in of the host gives a new id, so the app's own page is not asked for the one that opened the room.
    again_token, _again_id = _token(client, "Host again")
    again = _bearer(again_token)
    assert client.post("/api/collab/rooms/end", headers=again, json={"workflow_ids": ["wf-mine"]}).json() == {"ended": ["wf-mine"]}
    assert client.post("/api/collab/rooms/end", headers=again, json={"workflow_ids": ["bad id!"]}).status_code == 400


def test_a_bad_room_id_ends_none_of_the_rooms_named_with_it(app_client: tuple[Any, TestClient]) -> None:
    _app, client = app_client
    host_token, _host_id = _token(client, "Host")
    host = _bearer(host_token)
    invite = _room(client, host, "wf-kept")

    refused = client.post("/api/collab/rooms/end", headers=host, json={"workflow_ids": ["wf-kept", "bad id!"]})

    assert refused.status_code == 400
    # The valid room named first was not ended: its link still lets a guest in.
    guest_token, _guest_id = _token(client, "Guest", TUNNEL, invite)
    assert _join(client, _bearer(guest_token, TUNNEL), "wf-kept", invite).status_code == 200
