"""A collaboration room that stops keeps every edit it applied.

The room writes each update to pycrdt-store in a background task, and
stopping the room cancelled the writes still waiting: a room whose last
socket left right after a burst of edits came back with only the first few.
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

import pycrdt
import pytest
from fastapi.testclient import TestClient

from bionodulo.api.rate_limits import limiter
from bionodulo.collab import yjs_native_handler
from bionodulo.collab.doc_store import load_doc_from_ystore

# Inside the default update budget of one socket (burst 60).
BURST = 55


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    import server

    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_PROXY_SECRET", "BIONODULO_COLLAB_OPEN_ROOMS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    limiter.reset()
    with TestClient(server.create_app()) as test_client:
        yield test_client
    limiter.reset()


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
