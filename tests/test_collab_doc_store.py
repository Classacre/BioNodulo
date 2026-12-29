"""Collaboration documents load from pycrdt-store, then from the old update log.

Rooms created before pycrdt-store kept their Yjs updates in ``crdt_docs.db``.
That file is only ever read: an install that never had one must not get one.
A document found there is copied into pycrdt-store on its first load.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pycrdt
import pytest

from bionodulo.collab import doc_store

REPO_ROOT = Path(__file__).resolve().parents[1]


def _legacy_db(path: Path, workflow_id: str, updates: list[bytes]) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE crdt_updates (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "workflow_id TEXT NOT NULL, update_data BLOB NOT NULL)"
    )
    conn.executemany(
        "INSERT INTO crdt_updates (workflow_id, update_data) VALUES (?, ?)",
        [(workflow_id, update) for update in updates],
    )
    conn.commit()
    conn.close()


def test_a_room_from_the_old_update_log_still_loads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    legacy = tmp_path / "crdt_docs.db"
    source = pycrdt.Doc()
    nodes = source.get("nodes", type=pycrdt.Map)
    updates = []
    for key in ("a", "b"):
        before = source.get_state()
        nodes[key] = {"id": key}
        updates.append(source.get_update(before))
    _legacy_db(legacy, "wf-legacy", updates)
    before_bytes = legacy.read_bytes()
    monkeypatch.setattr(doc_store, "_LEGACY_DB_PATH", legacy)

    doc = doc_store._load_doc_from_legacy_sqlite("wf-legacy")

    assert doc is not None
    assert set(doc.get("nodes", type=pycrdt.Map).keys()) == {"a", "b"}
    assert doc_store._load_doc_from_legacy_sqlite("wf-other") is None
    assert legacy.read_bytes() == before_bytes


def test_no_old_update_log_means_nothing_to_load_and_nothing_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    legacy = tmp_path / "crdt_docs.db"
    monkeypatch.setattr(doc_store, "_LEGACY_DB_PATH", legacy)

    assert doc_store._load_doc_from_legacy_sqlite("wf-new") is None
    assert not legacy.exists()


def test_an_old_file_without_the_update_table_loads_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    legacy = tmp_path / "crdt_docs.db"
    sqlite3.connect(legacy).close()
    monkeypatch.setattr(doc_store, "_LEGACY_DB_PATH", legacy)

    assert doc_store._load_doc_from_legacy_sqlite("wf-any") is None


def _nodes(doc: pycrdt.Doc | None) -> set[str]:
    assert doc is not None
    return set(doc.get("nodes", type=pycrdt.Map).keys())


def _single_node_update(node_id: str) -> bytes:
    doc = pycrdt.Doc()
    doc.get("nodes", type=pycrdt.Map)[node_id] = {"id": node_id}
    return doc.get_update()


def test_an_old_room_survives_a_crash_after_its_first_edit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    legacy = tmp_path / "crdt_docs.db"
    _legacy_db(legacy, "wf-old-room", [_single_node_update("legacy1")])
    before_bytes = legacy.read_bytes()
    monkeypatch.setattr(doc_store, "_LEGACY_DB_PATH", legacy)
    monkeypatch.setattr(doc_store, "_YSTORE_DB_PATH", tmp_path / "crdt_ystore.db")

    async def open_edit_crash_reopen() -> tuple[pycrdt.Doc | None, pycrdt.Doc | None, pycrdt.Doc | None]:
        opened = await doc_store.load_doc_from_db_async("wf-old-room")
        # A room stores only the edits it sees; the process dies before the room stops.
        await doc_store.persist_doc_update_async("wf-old-room", _single_node_update("new1"))
        return opened, await doc_store.load_doc_from_ystore("wf-old-room"), await doc_store.load_doc_from_db_async("wf-old-room")

    opened, stored, reopened = asyncio.run(open_edit_crash_reopen())

    assert _nodes(opened) == {"legacy1"}
    assert _nodes(stored) == {"legacy1", "new1"}
    assert _nodes(reopened) == {"legacy1", "new1"}
    assert legacy.read_bytes() == before_bytes


def test_an_old_room_still_opens_when_copying_it_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    legacy = tmp_path / "crdt_docs.db"
    _legacy_db(legacy, "wf-old-room", [_single_node_update("legacy1")])
    monkeypatch.setattr(doc_store, "_LEGACY_DB_PATH", legacy)
    monkeypatch.setattr(doc_store, "_YSTORE_DB_PATH", tmp_path / "crdt_ystore.db")

    async def _store_unavailable(workflow_id: str, update: bytes) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(doc_store, "persist_doc_update_async", _store_unavailable)

    with caplog.at_level(logging.WARNING, logger="bionodulo.collab.doc_store"):
        doc = asyncio.run(doc_store.load_doc_from_db_async("wf-old-room"))

    assert _nodes(doc) == {"legacy1"}
    assert "wf-old-room" in caplog.text
    assert "disk full" in caplog.text


def test_get_or_create_falls_back_to_a_fresh_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doc_store, "_LEGACY_DB_PATH", tmp_path / "crdt_docs.db")

    doc = asyncio.run(doc_store.get_or_create_doc_async("wf-fresh-doc-store-test"))

    assert doc.get("meta", type=pycrdt.Map)["id"] == "wf-fresh-doc-store-test"
    assert doc_store.extract_flat_snapshot(doc)["nodes"] == {}


def test_importing_the_store_creates_no_database(tmp_path: Path) -> None:
    env = {**os.environ, "BIONODULO_ROOT": str(tmp_path), "PYTHONPATH": str(REPO_ROOT)}
    subprocess.run(
        [sys.executable, "-c", "import bionodulo.collab.doc_store"],
        check=True,
        cwd=tmp_path,
        env=env,
        timeout=120,
    )

    assert not (tmp_path / "crdt_docs.db").exists()
    assert not (tmp_path / "crdt_ystore.db").exists()
