"""CRDT workflow document persistence through pycrdt-store.

Every collaboration room persists its document as Yjs updates in
``crdt_ystore.db`` (:class:`BioNoduloSQLiteYStore`). Rooms created before
pycrdt-store was adopted kept their updates in ``crdt_docs.db``; that file is
still read, never written. Such a document is copied into the new store the
first time it loads.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from types import TracebackType
from typing import Any

import pycrdt
from pycrdt.store import SQLiteYStore, YDocNotFound

from bionodulo.core.workspace import resolve_workspace_root

logger = logging.getLogger(__name__)


# Both store paths are resolved on first use and then kept, so both stores
# read the same workspace for the life of the process, and importing this
# module touches no file system.
_YSTORE_DB_PATH: Path | None = None
_LEGACY_DB_PATH: Path | None = None


def _ystore_db_path() -> Path:
    """Resolve the pycrdt-store SQLite database path."""
    global _YSTORE_DB_PATH
    if _YSTORE_DB_PATH is None:
        path = resolve_workspace_root() / "crdt_ystore.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        _YSTORE_DB_PATH = path
    return _YSTORE_DB_PATH


def _legacy_db_path() -> Path:
    global _LEGACY_DB_PATH
    if _LEGACY_DB_PATH is None:
        _LEGACY_DB_PATH = resolve_workspace_root() / "crdt_docs.db"
    return _LEGACY_DB_PATH


class BioNoduloSQLiteYStore(SQLiteYStore):
    """pycrdt-store SQLite backend scoped to BioNodulo's workspace."""

    def __init__(self, path: str, *args: Any, **kwargs: Any) -> None:
        super().__init__(path, *args, **kwargs)
        self.db_path = str(_ystore_db_path())

    # The store runs in a task group that pycrdt-store leaves open when the
    # task that reads is cancelled while the store starts or closes its
    # connection. The scope of that group then stays the innermost one of the
    # task, and the next scope around it that ends fails with "Attempted to
    # exit a cancel scope that isn't the current task's current cancel scope".

    async def __aenter__(self) -> BioNoduloSQLiteYStore:
        before = self._task_group
        try:
            await super().__aenter__()
        except BaseException as exc:
            if self._task_group is not before:
                await self._exit_stack.__aexit__(type(exc), exc, exc.__traceback__)
            raise
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool | None:
        try:
            await self.stop()
        finally:
            handled = await self._exit_stack.__aexit__(exc_type, exc_value, exc_tb)
        return handled


CRDT_TOP_LEVEL_MAPS = ("meta", "nodes", "edges", "groups", "comments", "viewport")


def _jsonable_crdt_value(value: Any) -> Any:
    """Convert pycrdt values into plain JSON-compatible containers."""
    if isinstance(value, pycrdt.Map):
        return {str(k): _jsonable_crdt_value(v) for k, v in dict(value).items()}
    if isinstance(value, dict):
        return {str(k): _jsonable_crdt_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable_crdt_value(v) for v in value]
    return value


def extract_flat_snapshot(doc: pycrdt.Doc) -> dict[str, Any]:
    """Extract the frontend CRDT schema as flat top-level maps.

    The collaborative document contract stores ``meta``, ``nodes``,
    ``edges``, ``groups``, ``comments`` and ``viewport`` directly on the Y/CRDT
    doc. Workflow parameters are the list ``meta.parameters``.
    Snapshots intentionally do not read or write a nested ``workflow`` root.
    """
    snapshot: dict[str, Any] = {}
    for map_name in CRDT_TOP_LEVEL_MAPS:
        try:
            snapshot[map_name] = _jsonable_crdt_value(
                doc.get(map_name, type=pycrdt.Map)
            )
        except Exception:
            snapshot[map_name] = {}
    return snapshot


def apply_flat_snapshot(doc: pycrdt.Doc, snapshot: dict[str, Any]) -> None:
    """Apply a flat JSON snapshot into top-level CRDT maps."""
    for map_name in CRDT_TOP_LEVEL_MAPS:
        target = doc.get(map_name, type=pycrdt.Map)
        values = snapshot.get(map_name, {})
        if isinstance(values, dict):
            for key, value in values.items():
                target[key] = value


def ystore_for_workflow(workflow_id: str) -> BioNoduloSQLiteYStore:
    """Return a pycrdt-store SQLite store for one workflow document."""
    return BioNoduloSQLiteYStore(workflow_id)


async def load_doc_from_ystore(workflow_id: str) -> pycrdt.Doc | None:
    """Load a workflow document from pycrdt-store."""
    doc = pycrdt.Doc()
    async with ystore_for_workflow(workflow_id) as ystore:
        try:
            await ystore.apply_updates(doc)
        except YDocNotFound:
            return None
    return doc


async def persist_doc_update_async(workflow_id: str, update: bytes) -> None:
    """Persist a CRDT update through pycrdt-store."""
    if not update:
        return
    async with ystore_for_workflow(workflow_id) as ystore:
        await ystore.write(update)


def _fresh_doc(workflow_id: str) -> pycrdt.Doc:
    """Create a fresh CRDT doc with BioNodulo's flat top-level maps."""
    doc = pycrdt.Doc()
    meta = doc.get("meta", type=pycrdt.Map)
    meta["id"] = workflow_id
    meta["version"] = 1
    meta["name"] = "Untitled"
    meta["createdAt"] = datetime.now(timezone.utc).isoformat()
    meta["lastModified"] = ""
    doc.get("nodes", type=pycrdt.Map)
    doc.get("edges", type=pycrdt.Map)
    doc.get("groups", type=pycrdt.Map)
    doc.get("comments", type=pycrdt.Map)
    viewport = doc.get("viewport", type=pycrdt.Map)
    viewport["x"] = 0
    viewport["y"] = 0
    viewport["scale"] = 1.0
    return doc


def _load_doc_from_legacy_sqlite(workflow_id: str) -> pycrdt.Doc | None:
    """Replay a document from the pre-pycrdt-store update log, if one exists.

    The file is opened read-only and never created: an install that never had
    it has nothing to load.
    """
    path = _legacy_db_path()
    if not path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        logger.warning("Could not open legacy CRDT store %s: %s", path, exc)
        return None
    try:
        rows = conn.execute(
            "SELECT update_data FROM crdt_updates WHERE workflow_id = ? ORDER BY id ASC",
            (workflow_id,),
        ).fetchall()
    except sqlite3.Error as exc:
        logger.debug("Legacy CRDT store %s has no readable update log: %s", path, exc)
        return None
    finally:
        conn.close()

    if not rows:
        return None

    doc = pycrdt.Doc()
    for (update_data,) in rows:
        if update_data:
            try:
                doc.apply_update(update_data)
            except Exception as exc:
                logger.warning(
                    "Failed to apply legacy update for %s (%d bytes): %s",
                    workflow_id,
                    len(update_data),
                    exc,
                )
    return doc


async def load_doc_from_db_async(workflow_id: str) -> pycrdt.Doc | None:
    """Load a workflow document without blocking the running event loop.

    A document found only in the old update log is copied into pycrdt-store
    before it is returned. A room writes just the edits it sees to the store,
    so without the copy a process that dies before the room stops would leave
    the store holding those edits alone, and every later load would read
    that instead of the old content.
    """
    doc = await load_doc_from_ystore(workflow_id)
    if doc is not None:
        return doc
    doc = await asyncio.to_thread(_load_doc_from_legacy_sqlite, workflow_id)
    if doc is not None:
        try:
            await persist_doc_update_async(workflow_id, doc.get_update())
        except Exception as exc:
            logger.warning("Could not copy collaboration document %s into the new store: %s", workflow_id, exc)
    return doc


async def get_or_create_doc_async(workflow_id: str) -> pycrdt.Doc:
    """Return the stored document for *workflow_id*, or a fresh empty one."""
    doc = await load_doc_from_db_async(workflow_id)
    if doc is not None:
        logger.debug("Loaded CRDT doc for %s from DB", workflow_id)
        return doc
    logger.debug("Created new CRDT doc for %s", workflow_id)
    return _fresh_doc(workflow_id)
