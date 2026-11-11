"""Collaboration access control at the protocol and REST boundaries.

Viewer cases mirror the Cloudflare room Worker's permission tests, so the
desktop/self-hosted Python room enforces the same rule: a read-only client may
request state (sync step 1) and send awareness, but never document changes.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pycrdt
import pytest
from fastapi.testclient import TestClient
from pycrdt.websocket import YRoom
from starlette.websockets import WebSocketDisconnect

from bionodulo.api.app_state import app_state_from_app
from bionodulo.collab.models import CollabStore, WorkflowShare
from bionodulo.collab.permissions import PermissionChecker
from bionodulo.collab.rate_limiter import RateLimiter
from bionodulo.collab.yjs_native_handler import RATE_LIMIT_CLOSE_CODE, FastAPIYChannel


class _FakeSocket:
    """Feeds client frames to a channel, then disconnects like a closed browser tab."""

    def __init__(self, frames: list[bytes]) -> None:
        self.frames = list(frames)
        self.sent: list[bytes] = []
        self.closed: tuple[int, str | None] | None = None

    async def receive_bytes(self) -> bytes:
        await asyncio.sleep(0)
        if self.closed is not None or not self.frames:
            raise WebSocketDisconnect(code=1000)
        return self.frames.pop(0)

    async def send_bytes(self, data: bytes) -> None:
        self.sent.append(data)

    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        self.closed = (code, reason)


def _doc_with(key: str, value: str) -> pycrdt.Doc:
    doc: pycrdt.Doc = pycrdt.Doc()
    doc.get("nodes", type=pycrdt.Map)[key] = value
    return doc


def _step1(doc: pycrdt.Doc) -> bytes:
    return bytes(pycrdt.create_sync_message(doc))


def _step2(doc: pycrdt.Doc) -> bytes:
    update = doc.get_update()
    return bytes([0, 1]) + bytes(pycrdt.write_var_uint(len(update))) + update


def _update(doc: pycrdt.Doc) -> bytes:
    return bytes(pycrdt.create_update_message(doc.get_update()))


def _awareness() -> bytes:
    return bytes([1]) + bytes(pycrdt.write_var_uint(1)) + b"\x00"


def _channel(
    socket: _FakeSocket, *, read_only: bool, rate_limiter: RateLimiter | None = None,
) -> FastAPIYChannel:
    return FastAPIYChannel(
        socket,  # type: ignore[arg-type]
        workflow_id="wf-protocol",
        user_id="user-1",
        read_only=read_only,
        rate_limiter=rate_limiter or RateLimiter(),
        store=CollabStore(":memory:"),
    )


def test_read_only_channel_allows_state_requests_but_no_document_changes() -> None:
    doc = _doc_with("injected", "true")
    viewer = _channel(_FakeSocket([]), read_only=True)
    editor = _channel(_FakeSocket([]), read_only=False)

    assert viewer._allow_message(_step1(doc)) is True
    assert viewer._allow_message(_step2(doc)) is False
    assert viewer._allow_message(_update(doc)) is False
    assert viewer._allow_message(_awareness()) is True
    assert viewer._allow_message(b"\x00") is False

    assert editor._allow_message(_step2(doc)) is True
    assert editor._allow_message(_update(doc)) is True


def test_room_ignores_viewer_handshake_and_update_mutations_but_applies_editor_ones() -> None:
    async def scenario() -> tuple[dict[str, Any], dict[str, Any]]:
        room = YRoom(ready=True)
        async with room:
            injected = _doc_with("injected", "viewer")
            await room.serve(_channel(_FakeSocket([_step2(injected), _update(injected)]), read_only=True))
            after_viewer = room.ydoc.get("nodes", type=pycrdt.Map).to_py()

            trusted = _doc_with("trusted", "editor")
            await room.serve(_channel(_FakeSocket([_step2(trusted)]), read_only=False))
            after_editor = room.ydoc.get("nodes", type=pycrdt.Map).to_py()
        return after_viewer, after_editor

    after_viewer, after_editor = asyncio.run(scenario())

    assert after_viewer == {}
    assert after_editor == {"trusted": "editor"}


def test_update_rate_breach_closes_the_socket_instead_of_dropping_the_update() -> None:
    doc = _doc_with("a", "1")
    socket = _FakeSocket([_update(doc), _update(doc), _update(doc)])
    limiter = RateLimiter(rates={"update": (0.0, 1.0), "sync": (10.0, 20.0), "awareness": (20.0, 40.0)})
    channel = _channel(socket, read_only=False, rate_limiter=limiter)

    async def drain() -> list[bytes]:
        return [message async for message in channel]

    delivered = asyncio.run(drain())

    assert len(delivered) == 1
    assert socket.closed is not None
    assert socket.closed[0] == RATE_LIMIT_CLOSE_CODE == 4429
    # The third frame was never read: the socket closed at the first rejected update.
    assert len(socket.frames) == 1


def _client_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_COLLAB_OPEN_ROOMS", raising=False)
    return TestClient(create_app())


def _token(client: TestClient, name: str) -> tuple[str, str]:
    from bionodulo.collab.auth import validate_token

    token = client.post("/api/auth/token", json={"name": name}).json()["token"]
    payload = validate_token(token)
    assert payload is not None
    return token, str(payload["sub"])


def test_revoking_a_share_removes_access_now_and_after_a_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workflow_id = "wf-revoke"
    with _client_for(tmp_path, monkeypatch) as client:
        owner_token, owner_id = _token(client, "Owner")
        checker = app_state_from_app(client.app).permission_checker
        checker.grant(workflow_id, owner_id, "owner")
        share = checker.grant(workflow_id, "bob", "editor", invited_by=owner_id)
        assert checker.can_write(workflow_id, "bob")

        response = client.delete(
            f"/api/collab/share/{share.id}", headers={"Authorization": f"Bearer {owner_token}"},
        )

        assert response.status_code == 200
        assert response.json() == {"status": "revoked"}
        assert not checker.can_write(workflow_id, "bob")
        assert not checker.can_read(workflow_id, "bob")
        store = app_state_from_app(client.app).collab_store

    restarted = PermissionChecker(store=store, fallback_file=tmp_path / "permissions.json")
    assert not restarted.can_write(workflow_id, "bob")
    assert restarted.can_share(workflow_id, owner_id)
    persisted = json.loads((tmp_path / "permissions.json").read_text(encoding="utf-8"))
    assert "bob" not in persisted["permissions"].get(workflow_id, {})


def test_revoke_requires_authentication_before_looking_up_the_share(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _client_for(tmp_path, monkeypatch) as client:
        checker = app_state_from_app(client.app).permission_checker
        share = checker.grant("wf-oracle", "bob", "editor")

        existing = client.delete(f"/api/collab/share/{share.id}")
        missing = client.delete("/api/collab/share/does-not-exist")

        assert existing.status_code == missing.status_code == 401
        assert checker.can_write("wf-oracle", "bob")


def test_stale_role_left_in_the_fallback_file_by_an_old_revoke_is_dropped(tmp_path: Path) -> None:
    store = CollabStore(tmp_path / "collab.db")
    store.add_share(WorkflowShare(workflow_id="wf-1", user_id="owner-1", role="owner", invited_by="owner-1"))
    fallback = tmp_path / "permissions.json"
    fallback.write_text(
        json.dumps({"permissions": {"wf-1": {"owner-1": "owner", "bob": "editor"}}}), encoding="utf-8",
    )

    checker = PermissionChecker(store=store, fallback_file=fallback)

    assert not checker.can_read("wf-1", "bob")
    assert checker.can_share("wf-1", "owner-1")
    assert json.loads(fallback.read_text(encoding="utf-8")) == {"permissions": {"wf-1": {"owner-1": "owner"}}}
