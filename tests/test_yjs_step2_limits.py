"""A writer's Yjs sync step 2 is a document change: rate-limited and audited like an update.

pycrdt applies the payload of step 2 exactly as it applies an update, so a
writer that framed its edits as step 2 used to skip both the update rate limit
and the crdt_update audit trail.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pycrdt
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from bionodulo.collab.models import CollabStore
from bionodulo.collab.rate_limiter import RateLimiter
from bionodulo.collab.yjs_native_handler import RATE_LIMIT_CLOSE_CODE, FastAPIYChannel

WORKFLOW_ID = "wf-step2"


class _FakeSocket:
    """Feeds client frames to a channel, then disconnects like a closed browser tab."""

    def __init__(self, frames: list[bytes]) -> None:
        self.frames = list(frames)
        self.closed: tuple[int, str | None] | None = None

    async def receive_bytes(self) -> bytes:
        await asyncio.sleep(0)
        if self.closed is not None or not self.frames:
            raise WebSocketDisconnect(code=1000)
        return self.frames.pop(0)

    async def send_bytes(self, data: bytes) -> None:
        pass

    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        self.closed = (code, reason)


def _update_bytes(key: str) -> bytes:
    doc: pycrdt.Doc = pycrdt.Doc()
    doc.get("nodes", type=pycrdt.Map)[key] = "x"
    return doc.get_update()


def _sync_frame(sync_type: int, update: bytes) -> bytes:
    return bytes([0, sync_type]) + pycrdt.write_message(update)


def _step1() -> bytes:
    return bytes(pycrdt.create_sync_message(pycrdt.Doc()))


def _channel(socket: _FakeSocket, store: CollabStore, *, read_only: bool, limiter: RateLimiter) -> FastAPIYChannel:
    return FastAPIYChannel(
        socket,  # type: ignore[arg-type]
        workflow_id=WORKFLOW_ID,
        user_id="writer-1",
        read_only=read_only,
        rate_limiter=limiter,
        store=store,
    )


def _drain(channel: FastAPIYChannel) -> list[bytes]:
    async def run() -> list[bytes]:
        return [message async for message in channel]

    return asyncio.run(run())


def _audit_rows(store: CollabStore) -> list[dict[str, object]]:
    return [
        entry.payload for entry in store.list_audit_entries(WORKFLOW_ID, limit=10_000)
        if entry.action == "crdt_update"
    ]


def test_step2_flood_from_a_writer_closes_the_socket_like_an_update_flood() -> None:
    limiter = RateLimiter(rates={"update": (0.0, 3.0), "sync": (10.0, 20.0), "awareness": (20.0, 40.0)})
    socket = _FakeSocket([_sync_frame(1, _update_bytes(f"n{i}")) for i in range(5)])
    store = CollabStore(":memory:")

    delivered = _drain(_channel(socket, store, read_only=False, limiter=limiter))

    assert len(delivered) == 3
    assert socket.closed is not None and socket.closed[0] == RATE_LIMIT_CLOSE_CODE
    assert len(socket.frames) == 1
    assert len(_audit_rows(store)) == 3


def test_one_step2_from_a_writer_is_audited_once() -> None:
    update = _update_bytes("trusted")
    frame = _sync_frame(1, update)
    store = CollabStore(":memory:")

    delivered = _drain(_channel(_FakeSocket([frame]), store, read_only=False, limiter=RateLimiter()))

    assert delivered == [frame]
    assert _audit_rows(store) == [{"update_bytes": len(frame) - 2}]


def test_empty_step2_of_a_reconnect_spends_budget_but_writes_no_audit_row() -> None:
    limiter = RateLimiter(rates={"update": (0.0, 1.0), "sync": (10.0, 20.0), "awareness": (20.0, 40.0)})
    empty = _sync_frame(1, pycrdt.Doc().get_update())
    socket = _FakeSocket([empty, empty])
    store = CollabStore(":memory:")

    delivered = _drain(_channel(socket, store, read_only=False, limiter=limiter))

    assert delivered == [empty]
    assert socket.closed is not None and socket.closed[0] == RATE_LIMIT_CLOSE_CODE
    assert _audit_rows(store) == []


def test_read_only_step2_is_still_dropped_without_spending_or_auditing() -> None:
    limiter = RateLimiter(rates={"update": (0.0, 1.0), "sync": (10.0, 20.0), "awareness": (20.0, 40.0)})
    socket = _FakeSocket([_sync_frame(1, _update_bytes(f"v{i}")) for i in range(3)])
    store = CollabStore(":memory:")

    delivered = _drain(_channel(socket, store, read_only=True, limiter=limiter))

    assert delivered == []
    assert socket.closed is None
    assert _audit_rows(store) == []


def test_an_honest_reconnect_fits_the_default_update_budget() -> None:
    # y-websocket answers the server's step 1 with one step 2, then streams
    # updates; a full burst of edits right after reconnecting must still fit.
    burst = 59
    frames = [_step1(), _sync_frame(1, _update_bytes("offline"))]
    frames += [_sync_frame(2, _update_bytes(f"u{i}")) for i in range(burst)]
    socket = _FakeSocket(frames)
    store = CollabStore(":memory:")

    delivered = _drain(_channel(socket, store, read_only=False, limiter=RateLimiter()))

    assert len(delivered) == len(frames)
    assert socket.closed is None
    assert len(_audit_rows(store)) == burst + 1


def test_step2_flood_through_the_room_socket_closes_with_4429(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_COLLAB_OPEN_ROOMS", raising=False)
    app = create_app()
    with TestClient(app) as client:
        host = client.post("/api/auth/token", json={"name": "Host"}).json()
        headers = {"Authorization": f"Bearer {host['token']}"}
        assert client.post(
            "/api/collab/rooms", headers=headers, json={"workflow_id": WORKFLOW_ID, "role": "editor"},
        ).status_code == 200

        close_code: int | None = None
        with client.websocket_connect(f"/ws/collab/{WORKFLOW_ID}?token={host['token']}&client=y-websocket") as ws:
            ws.receive_bytes()
            for i in range(400):
                ws.send_bytes(_sync_frame(1, _update_bytes(f"s{i}")))
            # A socket that is still open answers this state request with step 2.
            ws.send_bytes(_step1())
            try:
                while ws.receive_bytes()[:2] != bytes([0, 1]):
                    pass
            except WebSocketDisconnect as exc:
                close_code = exc.code

        store = app.state.collab_store
        audited = [
            entry for entry in store.list_audit_entries(WORKFLOW_ID, limit=10_000) if entry.action == "crdt_update"
        ]

    assert close_code == RATE_LIMIT_CLOSE_CODE
    assert 0 < len(audited) < 400
