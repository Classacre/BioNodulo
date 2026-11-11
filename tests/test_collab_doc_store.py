"""Collaboration documents load from pycrdt-store, then from the old update log.

Rooms created before pycrdt-store kept their Yjs updates in ``crdt_docs.db``.
That file is only ever read: an install that never had one must not get one.
"""

from __future__ import annotations

import asyncio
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
