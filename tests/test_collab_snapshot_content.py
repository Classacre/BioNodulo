"""What a host's workflow snapshot puts into its collaboration room.

A host posts its workflow when it creates a link. The room then holds that
workflow whole: its nodes, edges and groups, and also its workflow parameters
and its comments. The host's own editor takes the room's content back at its
first sync, so anything the snapshot dropped was gone from the host's tab.
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pycrdt
import pytest
from fastapi.testclient import TestClient

from bionodulo.api.collab_runtime_routes import workflow_payload_to_flat_snapshot
from bionodulo.collab import doc_store, yjs_native_handler
from bionodulo.collab.doc_store import apply_flat_snapshot, extract_flat_snapshot
from bionodulo.collab.yjs_native_handler import _replace_flat_snapshot, publish_flat_snapshot_to_room

WORKFLOW_ID = "wf-snapshot-content"


def _workflow(**changes: Any) -> dict[str, Any]:
    workflow: dict[str, Any] = {
        "id": WORKFLOW_ID,
        "version": "2.0",
        "name": "Trim and align",
        "nodes": [{"id": "trim", "type": "fastp", "position": [0, 0], "params": {"threads": "${threads}"}}],
        "edges": [],
        "groups": [],
        "parameters": [{"name": "threads", "type": "INT", "value": 8}],
        "comments": [
            {
                "id": "c-1",
                "workflow_id": WORKFLOW_ID,
                "content": "check adapter content before the run",
                "replies": [{"id": "c-2"}],
            },
            {"id": "c-2", "workflow_id": WORKFLOW_ID, "content": "done", "parent_id": "c-1", "replies": []},
        ],
    }
    workflow.update(changes)
    return workflow


def _room(doc: pycrdt.Doc) -> dict[str, Any]:
    return extract_flat_snapshot(doc)


@pytest.fixture
def stored_rooms(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A private pycrdt-store file, and no room left running from another test."""
    path = tmp_path / "crdt_ystore.db"
    monkeypatch.setattr(doc_store, "_YSTORE_DB_PATH", path)
    monkeypatch.setattr(doc_store, "_LEGACY_DB_PATH", tmp_path / "crdt_docs.db")
    monkeypatch.setattr(yjs_native_handler, "_room_cache", {})
    monkeypatch.setattr(yjs_native_handler, "_room_teardowns", {})
    return path


def test_the_snapshot_of_a_workflow_keeps_its_parameters_and_comments() -> None:
    snapshot = workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": _workflow()})

    assert snapshot["meta"]["parameters"] == [{"name": "threads", "type": "INT", "value": 8}]
    assert sorted(snapshot["comments"]) == ["c-1", "c-2"]
    assert snapshot["comments"]["c-1"]["content"] == "check adapter content before the run"
    assert snapshot["comments"]["c-2"]["parent_id"] == "c-1"
    # Replies are drawn from the flat list: a stored copy would go stale.
    assert all("replies" not in comment for comment in snapshot["comments"].values())


def test_parameters_without_a_name_and_comments_without_an_id_are_left_out() -> None:
    snapshot = workflow_payload_to_flat_snapshot(
        WORKFLOW_ID,
        {
            "workflow": _workflow(
                parameters=[{"name": "threads", "type": "INT"}, {"name": "  ", "type": "INT"}, "threads", None],
                comments=[{"id": "c-1", "content": "kept"}, {"content": "no id"}, "text"],
            )
        },
    )

    assert snapshot["meta"]["parameters"] == [{"name": "threads", "type": "INT"}]
    assert list(snapshot["comments"]) == ["c-1"]


def test_a_room_filled_from_the_snapshot_holds_parameters_and_comments() -> None:
    doc = pycrdt.Doc()
    _replace_flat_snapshot(doc, workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": _workflow()}))

    room = _room(doc)
    assert room["meta"]["parameters"] == [{"name": "threads", "type": "INT", "value": 8}]
    assert room["comments"]["c-1"]["content"] == "check adapter content before the run"
    assert room["nodes"]["trim"]["params"] == {"threads": "${threads}"}


def test_a_second_snapshot_replaces_the_comments_and_parameters_of_the_first() -> None:
    doc = pycrdt.Doc()
    _replace_flat_snapshot(doc, workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": _workflow()}))
    newer = _workflow(
        parameters=[{"name": "threads", "type": "INT", "value": 16}, {"name": "genome", "type": "STRING"}],
        comments=[{"id": "c-9", "workflow_id": WORKFLOW_ID, "content": "second day"}],
    )
    _replace_flat_snapshot(doc, workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": newer}))

    room = _room(doc)
    assert [parameter["name"] for parameter in room["meta"]["parameters"]] == ["threads", "genome"]
    assert room["meta"]["parameters"][0]["value"] == 16
    assert list(room["comments"]) == ["c-9"]


def test_a_workflow_with_no_parameters_and_no_comments_empties_both() -> None:
    doc = pycrdt.Doc()
    _replace_flat_snapshot(doc, workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": _workflow()}))
    _replace_flat_snapshot(
        doc,
        workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": _workflow(parameters=[], comments=[])}),
    )

    room = _room(doc)
    assert room["meta"]["parameters"] == []
    assert room["comments"] == {}


def test_a_snapshot_that_names_neither_leaves_the_room_s_parameters_and_comments() -> None:
    """An editor that never sent them says nothing about them: left out is not "none"."""
    doc = pycrdt.Doc()
    _replace_flat_snapshot(doc, workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": _workflow()}))
    older_editor = _workflow(name="Renamed", nodes=[{"id": "align", "type": "bwa_mem"}])
    del older_editor["parameters"]
    del older_editor["comments"]
    snapshot = workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": older_editor})
    assert "parameters" not in snapshot["meta"]
    assert "comments" not in snapshot

    _replace_flat_snapshot(doc, snapshot)

    room = _room(doc)
    assert room["meta"]["name"] == "Renamed"
    assert list(room["nodes"]) == ["align"]
    assert room["meta"]["parameters"] == [{"name": "threads", "type": "INT", "value": 8}]
    assert sorted(room["comments"]) == ["c-1", "c-2"]


def test_a_flat_snapshot_is_extracted_and_applied_with_its_comments() -> None:
    source = pycrdt.Doc()
    _replace_flat_snapshot(source, workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": _workflow()}))
    target = pycrdt.Doc()

    apply_flat_snapshot(target, extract_flat_snapshot(source))

    assert _room(target)["comments"] == _room(source)["comments"]
    assert _room(target)["meta"]["parameters"] == _room(source)["meta"]["parameters"]


def test_a_new_room_document_has_a_comments_map(stored_rooms: Path) -> None:
    assert _room(doc_store._fresh_doc(WORKFLOW_ID))["comments"] == {}
    assert _room(asyncio.run(yjs_native_handler._new_doc(WORKFLOW_ID)))["comments"] == {}


def test_create_link_again_over_a_stored_room_keeps_the_host_s_parameters_and_comments(stored_rooms: Path) -> None:
    """The room an earlier session left on disk must not hand its comments back to the host."""

    async def scenario() -> dict[str, Any]:
        # Day 1: what an editor wrote into the room, kept by the store.
        earlier = pycrdt.Doc()
        with earlier.transaction():
            meta = earlier.get("meta", type=pycrdt.Map)
            meta["id"] = WORKFLOW_ID
            meta["name"] = "Day 1 name"
            meta["parameters"] = [{"name": "threads", "type": "INT", "value": 4}]
            earlier.get("nodes", type=pycrdt.Map)["old"] = {"id": "old", "type": "fastqc"}
            earlier.get("comments", type=pycrdt.Map)["c-old"] = {"id": "c-old", "content": "day 1 comment"}
        await doc_store.persist_doc_update_async(WORKFLOW_ID, earlier.get_update())

        # Day 3: the host presses Create link; its editor posts the tab.
        tab = _workflow(
            name="Day 3 name",
            nodes=[{"id": "new", "type": "fastqc", "position": [0, 0], "params": {}}],
            parameters=[{"name": "threads", "type": "INT", "value": 8}],
            comments=[{"id": "c-new", "workflow_id": WORKFLOW_ID, "content": "day 3 comment"}],
        )
        await publish_flat_snapshot_to_room(
            WORKFLOW_ID, workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": tab})
        )
        stored = await doc_store.load_doc_from_db_async(WORKFLOW_ID)
        assert stored is not None
        return _room(stored)

    room = asyncio.run(scenario())

    assert list(room["nodes"]) == ["new"]
    assert room["meta"]["name"] == "Day 3 name"
    assert room["meta"]["parameters"] == [{"name": "threads", "type": "INT", "value": 8}]
    assert list(room["comments"]) == ["c-new"]
    assert room["comments"]["c-new"]["content"] == "day 3 comment"


def test_a_starting_point_fills_an_empty_room(stored_rooms: Path) -> None:
    async def scenario() -> dict[str, Any]:
        published = await publish_flat_snapshot_to_room(
            WORKFLOW_ID, workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": _workflow()}), only_if_empty=True
        )
        assert published is not None
        stored = await doc_store.load_doc_from_db_async(WORKFLOW_ID)
        assert stored is not None
        return _room(stored)

    room = asyncio.run(scenario())
    assert list(room["nodes"]) == ["trim"]
    assert room["meta"]["parameters"] == [{"name": "threads", "type": "INT", "value": 8}]


def test_a_starting_point_does_not_replace_a_stored_room_people_worked_in(stored_rooms: Path) -> None:
    """Create link again after guests went on editing: their work is not replaced by the host's tab."""

    async def scenario() -> tuple[Any, dict[str, Any]]:
        await publish_flat_snapshot_to_room(
            WORKFLOW_ID, workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": _workflow()})
        )
        later = _workflow(name="Host's tab", nodes=[{"id": "host-only", "type": "fastqc"}], comments=[])
        published = await publish_flat_snapshot_to_room(
            WORKFLOW_ID, workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": later}), only_if_empty=True
        )
        stored = await doc_store.load_doc_from_db_async(WORKFLOW_ID)
        assert stored is not None
        return published, _room(stored)

    published, room = asyncio.run(scenario())
    assert published is None
    assert list(room["nodes"]) == ["trim"]
    assert room["meta"]["name"] == "Trim and align"
    assert sorted(room["comments"]) == ["c-1", "c-2"]


def test_a_starting_point_does_not_replace_a_room_that_is_live(
    stored_rooms: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = pycrdt.Doc()
    live.get("nodes", type=pycrdt.Map)["guest-added"] = {"id": "guest-added", "type": "fastqc"}
    monkeypatch.setattr(yjs_native_handler, "_room_cache", {WORKFLOW_ID: SimpleNamespace(ydoc=live)})

    published = asyncio.run(
        publish_flat_snapshot_to_room(
            WORKFLOW_ID, workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": _workflow()}), only_if_empty=True
        )
    )

    assert published is None
    assert list(_room(live)["nodes"]) == ["guest-added"]
    # Without the condition a snapshot replaces the room, as a restored version does.
    asyncio.run(
        publish_flat_snapshot_to_room(
            WORKFLOW_ID, workflow_payload_to_flat_snapshot(WORKFLOW_ID, {"workflow": _workflow()})
        )
    )
    assert list(_room(live)["nodes"]) == ["trim"]


def test_the_snapshot_route_says_whether_it_replaced_the_room(stored_rooms: Path) -> None:
    from server import create_app

    # The app keeps who owns a workflow between runs: a room nobody owns yet.
    workflow_id = f"wf-snapshot-route-{uuid.uuid4().hex}"
    with TestClient(create_app()) as client:
        token = client.post("/api/auth/token", json={"name": "Host"}).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        client.post("/api/collab/rooms", json={"workflow_id": workflow_id, "role": "editor"}, headers=headers)
        first = client.post(
            f"/api/collab/workflows/{workflow_id}/snapshot",
            json={"workflow": _workflow(id=workflow_id), "only_if_empty": True},
            headers=headers,
        )
        second = client.post(
            f"/api/collab/workflows/{workflow_id}/snapshot",
            json={"workflow": _workflow(id=workflow_id, nodes=[{"id": "other", "type": "fastqc"}]), "only_if_empty": True},
            headers=headers,
        )
        held = client.get(f"/api/collab/workflows/{workflow_id}/snapshot", headers=headers)

    assert first.status_code == 200
    assert first.json()["replaced"] is True
    assert first.json()["nodes"] == 1
    assert second.status_code == 200
    assert second.json()["replaced"] is False
    assert list(second.json()["snapshot"]["nodes"]) == ["trim"]
    assert list(held.json()["snapshot"]["nodes"]) == ["trim"]
    assert held.json()["snapshot"]["meta"]["parameters"] == [{"name": "threads", "type": "INT", "value": 8}]
    assert sorted(held.json()["snapshot"]["comments"]) == ["c-1", "c-2"]
