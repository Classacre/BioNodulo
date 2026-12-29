"""A collaboration room that stops keeps every edit it applied.

The room writes each update to pycrdt-store in a background task, and
stopping the room cancelled the writes still waiting: a room whose last
socket left right after a burst of edits came back with only the first few.
A room stops only when the last of its sockets leaves.

A socket can also close while its room is still being opened or stopped. The
test client cancels the handler at that moment, as a server that shuts down
does, and nothing of the room may be left behind.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pycrdt
import pytest
from fastapi.testclient import TestClient
from pycrdt.websocket import YRoom

from bionodulo.collab import yjs_native_handler
from bionodulo.collab.doc_store import BioNoduloSQLiteYStore, load_doc_from_ystore

# Inside the default update budget of one socket (burst 60).
BURST = 55


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    import server

    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_PROXY_SECRET", "BIONODULO_COLLAB_OPEN_ROOMS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    with TestClient(server.create_app()) as test_client:
        yield test_client


def _sync_frame(sync_type: int, payload: bytes) -> bytes:
    return bytes([0, sync_type]) + pycrdt.write_message(payload)


def _apply_burst(client: TestClient, token: str, workflow_id: str, start: int = 0) -> None:
    """Send BURST node edits, make sure the room applied all of them, then leave."""
    with client.websocket_connect(f"/ws/collab/{workflow_id}?token={token}&client=y-websocket") as ws:
        assert ws.receive_bytes()[:2] == bytes([0, 0])
        doc = pycrdt.Doc()
        nodes = doc.get("nodes", type=pycrdt.Map)
        for i in range(start, start + BURST):
            before = doc.get_state()
            nodes[f"n{i}"] = {"id": f"n{i}", "position": {"x": i, "y": 0}}
            ws.send_bytes(_sync_frame(2, doc.get_update(before)))
        # The room answers this state request only after applying every earlier frame.
        ws.send_bytes(_sync_frame(0, b"\x00"))
        while ws.receive_bytes()[:2] != bytes([0, 1]):
            pass


def _host(client: TestClient, workflow_id: str) -> tuple[str, dict[str, str]]:
    token = client.post("/api/auth/token", json={"name": "Host"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    room = client.post("/api/collab/rooms", headers=headers, json={"workflow_id": workflow_id, "role": "editor"})
    assert room.status_code == 200, room.text
    return token, headers


def _snapshot_nodes(client: TestClient, headers: dict[str, str], workflow_id: str) -> set[str]:
    response = client.get(f"/api/collab/workflows/{workflow_id}/snapshot", headers=headers)
    assert response.status_code == 200, response.text
    return set(response.json()["snapshot"]["nodes"])


def _stored_nodes(workflow_id: str) -> set[str]:
    """What a restarted app loads: the document as pycrdt-store holds it."""
    doc = asyncio.run(load_doc_from_ystore(workflow_id))
    assert doc is not None
    return set(doc.get("nodes", type=pycrdt.Map).keys())


def test_a_room_that_stops_right_after_a_burst_keeps_every_edit(client: TestClient) -> None:
    workflow_id = f"wf-teardown-{uuid.uuid4().hex}"
    token, headers = _host(client, workflow_id)

    _apply_burst(client, token, workflow_id)

    expected = {f"n{i}" for i in range(BURST)}
    # Read straight away: the room may still be stopping, and the read waits for it.
    assert _snapshot_nodes(client, headers, workflow_id) == expected
    assert workflow_id not in yjs_native_handler._room_cache
    assert _stored_nodes(workflow_id) == expected


def test_a_reopened_room_starts_from_everything_the_last_one_applied(client: TestClient) -> None:
    workflow_id = f"wf-reopen-{uuid.uuid4().hex}"
    token, headers = _host(client, workflow_id)

    _apply_burst(client, token, workflow_id)
    _apply_burst(client, token, workflow_id, start=BURST)

    expected = {f"n{i}" for i in range(2 * BURST)}
    assert _snapshot_nodes(client, headers, workflow_id) == expected
    assert _stored_nodes(workflow_id) == expected


def _wait_until(condition: Callable[[], bool], timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out waiting for the room"
        time.sleep(0.02)


def _send_node(ws: Any, node_id: str) -> None:
    """Send one node edit and wait until the room has applied it."""
    doc = pycrdt.Doc()
    nodes = doc.get("nodes", type=pycrdt.Map)
    before = doc.get_state()
    nodes[node_id] = {"id": node_id}
    ws.send_bytes(_sync_frame(2, doc.get_update(before)))
    ws.send_bytes(_sync_frame(0, b"\x00"))
    while ws.receive_bytes()[:2] != bytes([0, 1]):
        pass


def test_a_room_stays_open_until_its_last_socket_leaves(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    workflow_id = f"wf-two-sockets-{uuid.uuid4().hex}"
    token, headers = _host(client, workflow_id)
    url = f"/ws/collab/{workflow_id}?token={token}&client=y-websocket"
    teardowns: list[str] = []
    cleanup = yjs_native_handler._cleanup_doc_cache

    async def _counting_cleanup(room_id: str) -> None:
        teardowns.append(room_id)
        await cleanup(room_id)

    monkeypatch.setattr(yjs_native_handler, "_cleanup_doc_cache", _counting_cleanup)

    with client.websocket_connect(url) as second:
        assert second.receive_bytes()[:2] == bytes([0, 0])
        with client.websocket_connect(url) as first:
            assert first.receive_bytes()[:2] == bytes([0, 0])
            _wait_until(lambda: yjs_native_handler._room_connections.get(workflow_id) == 2)
            _send_node(first, "from-first")
        _wait_until(lambda: yjs_native_handler._room_connections.get(workflow_id) == 1)

        assert teardowns == []
        assert workflow_id in yjs_native_handler._room_cache
        _send_node(second, "from-second")
        assert set(yjs_native_handler._room_cache[workflow_id].ydoc.get("nodes", type=pycrdt.Map).keys()) == {
            "from-first",
            "from-second",
        }

    _wait_until(lambda: workflow_id not in yjs_native_handler._room_connections and bool(teardowns))
    assert teardowns == [workflow_id]
    assert _snapshot_nodes(client, headers, workflow_id) == {"from-first", "from-second"}
    assert workflow_id not in yjs_native_handler._room_cache
    assert _stored_nodes(workflow_id) == {"from-first", "from-second"}


class _Gate:
    """Holds a coroutine of the server at one place until the test opens it."""

    def __init__(self) -> None:
        self.reached = threading.Event()
        self.opened = threading.Event()
        self.left_open = False

    async def wait(self) -> None:
        self.reached.set()
        try:
            while not self.opened.is_set():
                await asyncio.sleep(0.01)
        except asyncio.CancelledError:
            self.left_open = True
            raise


def _hold(monkeypatch: pytest.MonkeyPatch, owner: Any, name: str) -> _Gate:
    """Let ``owner.name`` wait at a gate before it does its work, a read of the store with its connection open."""
    gate, method = _Gate(), getattr(owner, name)

    async def _held(*args: Any, **kwargs: Any) -> Any:
        if name == "apply_updates":
            await args[0].db_initialized.wait()
        await gate.wait()
        return await method(*args, **kwargs)

    monkeypatch.setattr(owner, name, _held)
    return gate


@pytest.mark.parametrize(("owner", "name"), [
    pytest.param(BioNoduloSQLiteYStore, "start", id="the store starts"),
    pytest.param(BioNoduloSQLiteYStore, "apply_updates", id="the document is read"),
    pytest.param(BioNoduloSQLiteYStore, "stop", id="the store closes"),
    pytest.param(YRoom, "start", id="the room starts"),
])
def test_a_guest_who_leaves_while_the_room_is_being_opened_leaves_nothing_behind(
    owner: Any, name: str, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    workflow_id = f"wf-left-{uuid.uuid4().hex}"
    token, headers = _host(client, workflow_id)
    with monkeypatch.context() as held:
        gate = _hold(held, owner, name)
        with client.websocket_connect(f"/ws/collab/{workflow_id}?token={token}&client=y-websocket"):
            assert gate.reached.wait(10)
            if name == "stop":
                # The store always closes its connection, so what leaves here has to wait for it.
                threading.Timer(0.2, gate.opened.set).start()
        _wait_until(lambda: gate.left_open or gate.opened.is_set())
        _wait_until(lambda: workflow_id not in yjs_native_handler._room_teardowns)

    assert workflow_id not in yjs_native_handler._room_cache
    assert workflow_id not in yjs_native_handler._room_connections
    # The next one finds a room that works.
    _apply_burst(client, token, workflow_id)
    assert _snapshot_nodes(client, headers, workflow_id) == {f"n{i}" for i in range(BURST)}


def test_a_guest_whose_socket_ends_while_the_room_stops_loses_no_edit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    workflow_id = f"wf-stopping-{uuid.uuid4().hex}"
    token, headers = _host(client, workflow_id)
    gate = _hold(monkeypatch, yjs_native_handler, "_stop_room")

    _apply_burst(client, token, workflow_id)

    # The handler has ended, and the room has not begun to stop.
    assert gate.reached.wait(10)
    assert workflow_id in yjs_native_handler._room_teardowns
    gate.opened.set()
    expected = {f"n{i}" for i in range(BURST)}
    assert _snapshot_nodes(client, headers, workflow_id) == expected
    assert not gate.left_open
    assert _stored_nodes(workflow_id) == expected
