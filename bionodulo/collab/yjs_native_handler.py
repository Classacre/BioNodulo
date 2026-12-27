"""Yjs collaboration endpoint backed by pycrdt-websocket primitives.

The browser speaks the standard Yjs binary protocol. BioNodulo owns
authentication, authorization, presence and rate limits, while
:class:`pycrdt.websocket.YRoom` handles sync, awareness relay, update
broadcasting, and persistence through :mod:`pycrdt.store`.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import pycrdt
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from pycrdt.websocket import YRoom, exception_logger
from pycrdt.websocket.yroom import read_message

from bionodulo.api.app_state import app_state_from_app
from bionodulo.api.collab_dependencies import open_collab_rooms_enabled
from bionodulo.collab.auth import generate_user_id, get_auth_ws
from bionodulo.collab.doc_store import (
    CRDT_TOP_LEVEL_MAPS,
    load_doc_from_db_async,
    load_doc_from_ystore,
    persist_doc_update_async,
    ystore_for_workflow,
)
from bionodulo.collab.permissions import PermissionChecker
from bionodulo.collab.presence import PresenceManager
from bionodulo.collab.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)

yjs_router = APIRouter()

MSG_SYNC = 0
MSG_AWARENESS = 1
SYNC_STEP1 = 0
SYNC_STEP2 = 1
SYNC_UPDATE = 2
# Outside the client's auth close codes, so y-websocket reconnects and the
# step 1 / step 2 handshake reconciles whatever the server did not apply.
RATE_LIMIT_CLOSE_CODE = 4429
# A Yjs v1 update with no structs and an empty delete set.
_EMPTY_UPDATE = b"\x00\x00"


class _UpdateRateLimited(Exception):
    """A document update exceeded the per-socket rate."""


def _read_length_prefixed_payload(payload: bytes) -> bytes | None:
    """Decode a pycrdt/y-websocket payload without mutating the room doc."""
    try:
        return read_message(payload)
    except Exception:
        return None


def _permissions_for_websocket(websocket: WebSocket) -> PermissionChecker:
    return app_state_from_app(websocket.app).permission_checker


def _rate_limiter_for_websocket(websocket: WebSocket) -> RateLimiter:
    return app_state_from_app(websocket.app).rate_limiter


def _presence_for_websocket(websocket: WebSocket) -> PresenceManager:
    return app_state_from_app(websocket.app).presence_manager


_room_cache: dict[str, YRoom] = {}
_room_locks: dict[str, asyncio.Lock] = {}
_room_tasks: dict[str, asyncio.Task[None]] = {}
_room_accessed_at: dict[str, float] = {}
# Sockets attached to each room, counted from before the room is fetched so a
# room is never torn down under a socket that is still joining it.
_room_connections: dict[str, int] = {}
# Rooms still saving their last edits; loading a document waits for them.
_room_teardowns: dict[str, asyncio.Task[None]] = {}
_room_cleanup_task: asyncio.Task[None] | None = None
_ROOM_STOP_TIMEOUT_SECONDS = 10.0


def _env_int(name: str, default: int, minimum: int) -> int:
    try:
        return max(minimum, int(os.environ.get(name, str(default))))
    except ValueError:
        return default


_ROOM_CACHE_TTL_SECONDS = _env_int("BIONODULO_YJS_ROOM_CACHE_TTL_SECONDS", 1800, 60)
_ROOM_CLEANUP_INTERVAL_SECONDS = _env_int("BIONODULO_YJS_ROOM_CLEANUP_INTERVAL_SECONDS", 300, 30)


def _touch_room(workflow_id: str) -> None:
    _room_accessed_at[workflow_id] = time.time()


class FastAPIYChannel:
    """Adapter from FastAPI's WebSocket object to pycrdt's Channel protocol."""

    def __init__(
        self,
        websocket: WebSocket,
        *,
        workflow_id: str,
        user_id: str,
        read_only: bool,
        rate_limiter: RateLimiter,
    ) -> None:
        self.websocket = websocket
        self.path = workflow_id
        self.user_id = user_id
        self.read_only = read_only
        self.rate_limiter = rate_limiter

    def __aiter__(self) -> FastAPIYChannel:
        return self

    async def __anext__(self) -> bytes:
        try:
            return await self.recv()
        except WebSocketDisconnect:
            raise StopAsyncIteration from None

    async def send(self, message: bytes) -> None:
        await self.websocket.send_bytes(message)

    async def recv(self) -> bytes:
        while True:
            data = await self.websocket.receive_bytes()
            if not data:
                continue
            try:
                allowed = self._allow_message(data)
            except _UpdateRateLimited:
                # y-websocket sends each local change exactly once, so dropping
                # an update would leave this client diverged until it
                # reconnects. Close now and let the reconnect resync.
                logger.info("Closing Yjs socket over update rate: workflow=%s user=%s", self.path, self.user_id)
                try:
                    await self.websocket.close(code=RATE_LIMIT_CLOSE_CODE, reason="Update rate limit exceeded")
                except Exception as exc:
                    logger.debug("Yjs socket already closed for %s: %s", self.path, exc)
                raise WebSocketDisconnect(code=RATE_LIMIT_CLOSE_CODE) from None
            if not allowed:
                continue
            return data

    def _allow_message(self, data: bytes) -> bool:
        """Decide whether a client frame may reach the room.

        Raises _UpdateRateLimited when a writer exceeds the update rate.
        """
        msg_type = data[0]
        if msg_type == MSG_SYNC:
            if len(data) < 2:
                logger.debug("Dropping truncated sync message for %s", self.path)
                return False
            sync_type = data[1]
            if sync_type not in {SYNC_STEP1, SYNC_STEP2, SYNC_UPDATE}:
                logger.debug("Dropping unknown sync message type %s for %s", sync_type, self.path)
                return False
            payload = _read_length_prefixed_payload(data[2:])
            if payload is None or payload == b"":
                logger.debug("Dropping malformed sync payload for %s", self.path)
                return False
            # pycrdt applies the payload of step 2 exactly like an update, so a
            # read-only client may only request state (step 1).
            if self.read_only and sync_type in {SYNC_STEP2, SYNC_UPDATE}:
                return False
            # For the same reason a writer's step 2 is a document change that
            # spends the update budget. An honest client sends one per
            # connection (its reply to the server's step 1).
            if sync_type in {SYNC_STEP2, SYNC_UPDATE}:
                if not self.rate_limiter.check(self.websocket, "update"):
                    raise _UpdateRateLimited
            elif sync_type == SYNC_STEP1:
                if not self.rate_limiter.check(self.websocket, "sync"):
                    return False
        elif msg_type == MSG_AWARENESS:
            if not _read_length_prefixed_payload(data[1:]):
                logger.debug("Dropping malformed awareness payload for %s", self.path)
                return False
            if not self.rate_limiter.check(self.websocket, "awareness"):
                return False
        return True


async def _new_doc(workflow_id: str) -> pycrdt.Doc:
    doc = await load_doc_from_db_async(workflow_id)
    if doc is not None:
        return doc

    doc = pycrdt.Doc()
    with doc.transaction():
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


async def _ensure_room_cleanup_task() -> None:
    global _room_cleanup_task
    if _room_cleanup_task is None or _room_cleanup_task.done():
        _room_cleanup_task = asyncio.create_task(
            _room_cache_cleanup_loop(),
            name="bionodulo-yroom-cache-cleanup",
        )


async def _room_cache_cleanup_loop() -> None:
    while True:
        await asyncio.sleep(_ROOM_CLEANUP_INTERVAL_SECONDS)
        await _cleanup_stale_rooms()


async def _cleanup_stale_rooms() -> None:
    now = time.time()
    for workflow_id, room in list(_room_cache.items()):
        if getattr(room, "clients", None):
            continue
        last_access = _room_accessed_at.get(workflow_id, now)
        if now - last_access >= _ROOM_CACHE_TTL_SECONDS:
            await _cleanup_doc_cache(workflow_id)


async def stop_room_cache_cleanup() -> None:
    """Stop background YRoom cache maintenance on application shutdown."""
    global _room_cleanup_task
    if _room_cleanup_task is not None and not _room_cleanup_task.done():
        _room_cleanup_task.cancel()
        try:
            await _room_cleanup_task
        except asyncio.CancelledError:
            pass
    _room_cleanup_task = None
    loop = asyncio.get_running_loop()
    saving = {teardown for teardown in _room_teardowns.values() if teardown.get_loop() is loop}
    if saving:
        await asyncio.wait(saving, timeout=_ROOM_STOP_TIMEOUT_SECONDS)


async def _get_room(workflow_id: str) -> YRoom:
    _touch_room(workflow_id)
    await _ensure_room_cleanup_task()
    if workflow_id in _room_cache:
        return _room_cache[workflow_id]

    lock = _room_locks.setdefault(workflow_id, asyncio.Lock())
    async with lock:
        if workflow_id in _room_cache:
            return _room_cache[workflow_id]

        await _wait_for_room_teardown(workflow_id)
        room = YRoom(
            ready=True,
            ystore=ystore_for_workflow(workflow_id),
            ydoc=await _new_doc(workflow_id),
            exception_handler=exception_logger,
            log=logger,
        )
        task = asyncio.create_task(room.start(), name=f"bionodulo-yroom-{workflow_id}")
        try:
            await room.started.wait()
        except asyncio.CancelledError:
            # Whoever opened the room left before anybody was in it. No handler
            # knows it yet, so none would stop it, and it holds no edit to save.
            task.cancel()
            raise
        _room_cache[workflow_id] = room
        _room_tasks[workflow_id] = task
        return room


async def _wait_for_room_teardown(workflow_id: str) -> None:
    """Let a stopping room finish saving before its document is read from the store."""
    teardown = _room_teardowns.get(workflow_id)
    if teardown is not None and teardown.get_loop() is asyncio.get_running_loop():
        await asyncio.wait({teardown})


async def _active_room(workflow_id: str) -> YRoom | None:
    """The running room, or None once any stopping room has saved its document."""
    room = _room_cache.get(workflow_id)
    if room is None:
        await _wait_for_room_teardown(workflow_id)
        room = _room_cache.get(workflow_id)
    return room


async def _persist_unsaved_edits(workflow_id: str, doc: pycrdt.Doc) -> None:
    """Write whatever part of ``doc`` pycrdt-store does not hold yet."""
    stored = await load_doc_from_ystore(workflow_id)
    missing = doc.get_update(stored.get_state()) if stored is not None else doc.get_update()
    if missing != _EMPTY_UPDATE:
        await persist_doc_update_async(workflow_id, missing)


async def _stop_room(workflow_id: str, room: YRoom, task: asyncio.Task[None] | None) -> None:
    # YRoom writes every update to its store in a separate background task,
    # one SQLite transaction each, and stopping the room cancels the writes
    # still waiting. A room left right after a burst of edits used to keep
    # only the first few. So: stop the room, let it unwind, close its store
    # connection (an interrupted write rolls back), then save what the store
    # still lacks in one update. Updates are idempotent, so overlap is harmless.
    try:
        await room.stop()
    except RuntimeError:
        pass
    except Exception as exc:
        logger.debug("Failed to stop YRoom %s: %s", workflow_id, exc)
    if task is not None:
        done, pending = await asyncio.wait({task}, timeout=_ROOM_STOP_TIMEOUT_SECONDS)
        for unfinished in pending:
            unfinished.cancel()
        for finished in done:
            if not finished.cancelled() and finished.exception() is not None:
                logger.debug("YRoom %s ended with %r", workflow_id, finished.exception())
    if room.ystore is not None:
        try:
            await room.ystore.stop()
        except Exception as exc:
            logger.debug("YStore for %s was not running: %s", workflow_id, exc)
    try:
        await _persist_unsaved_edits(workflow_id, room.ydoc)
    except Exception as exc:
        logger.warning("Could not save the last edits of collaboration room %s: %s", workflow_id, exc)


async def _release_room(
    workflow_id: str,
    room: YRoom | None,
    task: asyncio.Task[None] | None,
) -> None:
    if room is not None:
        await _stop_room(workflow_id, room, task)
    elif task is not None:
        task.cancel()


def _forget_teardown(workflow_id: str, teardown: asyncio.Task[None]) -> None:
    if _room_teardowns.get(workflow_id) is teardown:
        del _room_teardowns[workflow_id]


async def _cleanup_doc_cache(workflow_id: str) -> None:
    """Stop and drop an empty pycrdt room, keeping every edit it applied.

    The teardown runs as its own task: the socket handler that ends a room can
    itself be cancelled (a dropped connection, server shutdown), and the
    room's last edits must reach the store all the same.
    """
    room = _room_cache.pop(workflow_id, None)
    task = _room_tasks.pop(workflow_id, None)
    _room_locks.pop(workflow_id, None)
    _room_accessed_at.pop(workflow_id, None)
    teardown = asyncio.create_task(
        _release_room(workflow_id, room, task),
        name=f"bionodulo-yroom-stop-{workflow_id}",
    )
    if room is not None:
        _room_teardowns[workflow_id] = teardown
        teardown.add_done_callback(lambda done: _forget_teardown(workflow_id, done))
    await asyncio.shield(teardown)


async def _get_doc(workflow_id: str) -> pycrdt.Doc:
    """Return the active room document or load one from pycrdt-store."""
    room = await _active_room(workflow_id)
    if room is not None:
        return room.ydoc
    return await _new_doc(workflow_id)


# What a snapshot from an editor that never sent them leaves out. Left out
# means "not known", not "none": the room keeps what it holds.
_KEPT_WHEN_LEFT_OUT_MAPS = frozenset({"comments"})
_KEPT_WHEN_LEFT_OUT_META = ("parameters",)


def _replace_flat_snapshot(doc: pycrdt.Doc, snapshot: dict[str, Any]) -> None:
    """Make the room hold exactly the snapshot: entries it does not name are deleted."""
    with doc.transaction():
        for map_name in CRDT_TOP_LEVEL_MAPS:
            if map_name in _KEPT_WHEN_LEFT_OUT_MAPS and map_name not in snapshot:
                continue
            target = doc.get(map_name, type=pycrdt.Map)
            values = snapshot.get(map_name, {})
            if not isinstance(values, dict):
                values = {}
            current = dict(target)
            kept = (
                {key: current[key] for key in _KEPT_WHEN_LEFT_OUT_META if key in current and key not in values}
                if map_name == "meta"
                else {}
            )
            for key in list(current.keys()):
                if key not in kept:
                    del target[key]
            for key, value in values.items():
                target[str(key)] = value


def room_holds_workflow(doc: pycrdt.Doc) -> bool:
    """Whether anybody has put a node, a link, a frame or a comment into the room."""
    return any(len(doc.get(name, type=pycrdt.Map)) > 0 for name in ("nodes", "edges", "groups", "comments"))


async def publish_flat_snapshot_to_room(
    workflow_id: str,
    snapshot: dict[str, Any],
    *,
    only_if_empty: bool = False,
) -> dict[str, Any] | None:
    """Replace a room document with a flat snapshot.

    Active rooms broadcast through pycrdt-websocket's YRoom observer. Inactive
    rooms are persisted as a full update through pycrdt-store so the next
    collaborator hydrates the same instance.

    With ``only_if_empty`` a room that already holds a workflow is left as it
    is and None is returned: the snapshot is a starting point, and a room that
    people worked in is not replaced by what one of them has open.
    """
    if only_if_empty:
        existing = await _active_room(workflow_id)
        held = existing.ydoc if existing is not None else await load_doc_from_db_async(workflow_id)
        if held is not None and room_holds_workflow(held):
            return None
    snapshot = dict(snapshot)
    meta = dict(snapshot.get("meta") or {})
    meta["id"] = workflow_id
    meta.setdefault("version", "2.0")
    meta.setdefault("name", "Untitled")
    meta["lastModified"] = datetime.now(timezone.utc).isoformat()
    snapshot["meta"] = meta

    active_room = await _active_room(workflow_id)
    doc = active_room.ydoc if active_room is not None else await _new_doc(workflow_id)
    _replace_flat_snapshot(doc, snapshot)
    if active_room is None:
        await persist_doc_update_async(workflow_id, doc.get_update(b"\x00"))
    return snapshot


@yjs_router.websocket("/ws/collab/{workflow_id}")
async def yjs_websocket(
    websocket: WebSocket,
    workflow_id: str,
    color: str = Query(default="#3b82f6"),
    session_id: str = Query(default=""),
) -> None:
    query_params = dict(websocket.query_params)
    auth_payload = get_auth_ws(query_params)
    if auth_payload is None:
        await websocket.accept()
        await websocket.close(code=4401, reason="Unauthorized")
        return

    effective_user_id = auth_payload.get("sub", "") or generate_user_id()
    permissions = _permissions_for_websocket(websocket)
    if open_collab_rooms_enabled(websocket) and not permissions.can_read(workflow_id, effective_user_id):
        permissions.grant(
            workflow_id,
            effective_user_id,
            "editor",
            invited_by="open-room-link",
            by_link=True,
        )
    subprotocols = websocket.scope.get("subprotocols", [])
    await websocket.accept(subprotocol="b-yjs" if "b-yjs" in subprotocols else None)
    # Nothing is awaited from here until the socket is registered: a host who
    # ends the session finds it there to close, or has taken the role already.
    read_only = not permissions.can_write(workflow_id, effective_user_id)
    if not permissions.can_read(workflow_id, effective_user_id):
        await websocket.close(code=4403, reason="Forbidden")
        return

    rate_limiter = _rate_limiter_for_websocket(websocket)
    presence_manager = _presence_for_websocket(websocket)

    safe_session_id = session_id if session_id.replace("-", "").replace("_", "").isalnum() else ""
    websocket.state.yjs_presence = {
        "session_id": safe_session_id[:80] or uuid.uuid4().hex,
        "user_id": effective_user_id,
        "name": str(auth_payload.get("name", effective_user_id)),
        "color": str(auth_payload.get("color", color)),
        "role": permissions.get_role(workflow_id, effective_user_id) or "viewer",
        "workflow_id": workflow_id,
    }
    _room_connections[workflow_id] = _room_connections.get(workflow_id, 0) + 1
    presence_manager.register(workflow_id, websocket.state.yjs_presence, socket=websocket)

    try:
        room = await _get_room(workflow_id)
        channel = FastAPIYChannel(
            websocket,
            workflow_id=workflow_id,
            user_id=effective_user_id,
            read_only=read_only,
            rate_limiter=rate_limiter,
        )
        await room.serve(channel)
    except WebSocketDisconnect:
        logger.debug("Yjs WS disconnected: workflow=%s user=%s", workflow_id, effective_user_id)
    except Exception as exc:
        logger.warning("Yjs WS error: workflow=%s user=%s exc=%s", workflow_id, effective_user_id, exc)
    finally:
        rate_limiter.reset(websocket)
        presence_manager.unregister(
            workflow_id,
            str(getattr(websocket.state, "yjs_presence", {}).get("session_id", "")),
        )
        remaining = _room_connections.get(workflow_id, 1) - 1
        if remaining > 0:
            _room_connections[workflow_id] = remaining
        else:
            _room_connections.pop(workflow_id, None)
            await _cleanup_doc_cache(workflow_id)
        try:
            await websocket.close()
        except Exception:
            pass
