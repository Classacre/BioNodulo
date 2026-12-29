"""WebSocket endpoint for real-time execution updates.

A client receives ``connected``, then a ``snapshot`` of the run queue (waiting
runs, and running runs with their nodes' live statuses), then every event the
server publishes. A client too slow to keep up is sent a fresh snapshot in
place of the events it missed.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from bionodulo.collab.auth import get_auth_ws
from bionodulo.core.events import EventHub, EventQueue
from bionodulo.execution.events import CONNECTED, PING, PROTOCOL_VERSION, RESYNC, SNAPSHOT

logger = logging.getLogger(__name__)

websocket_router = APIRouter()

# An idle connection gets a ping message this often, so proxies keep it open.
KEEPALIVE_SECONDS = 30.0


def _snapshot(websocket: WebSocket) -> dict[str, Any]:
    run_queue = getattr(websocket.app.state, "run_queue", None)
    # Taken before the queue is read: an event stamped earlier is in the
    # state, so a client that still receives one knows it is old news.
    taken_at = datetime.now(timezone.utc).isoformat()
    return {
        "type": SNAPSHOT,
        "v": PROTOCOL_VERSION,
        "data": {
            "timestamp": taken_at,
            "queue": run_queue.queue_state() if run_queue is not None else None,
        },
    }


async def _send_events(websocket: WebSocket, queue: EventQueue) -> None:
    await websocket.send_json({"type": CONNECTED, "data": {}})
    await websocket.send_json(_snapshot(websocket))
    while True:
        try:
            event = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)
        except asyncio.TimeoutError:
            await websocket.send_json({"type": PING, "data": {}})
            continue
        if event.type == RESYNC:
            await websocket.send_json(_snapshot(websocket))
            continue
        await websocket.send_json(
            {"type": event.type, "data": event.data, "source": event.source, "event_id": event.event_id}
        )


async def _until_closed(websocket: WebSocket) -> None:
    """Read (and ignore) what the client sends until it closes the connection."""
    while True:
        message = await websocket.receive()
        if message["type"] == "websocket.disconnect":
            return


@websocket_router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """Stream run, node, log and install events to one client.

    The server sends a ``ping`` message after an idle interval and ignores
    anything the client sends; the connection ends when the client closes it
    or a send fails.
    """
    # The event stream (run logs, install progress) is core single-user
    # functionality. Only require a JWT when collaboration mode is on; in local
    # mode the whole app is unauthenticated by design, so a tokenless connection
    # is accepted. Matches deps.require_execute_permission's collab gating.
    collab_enabled = False
    try:
        settings_manager = getattr(websocket.app.state, "settings_manager", None)
        if settings_manager is not None:
            collab_enabled = bool(settings_manager.get("bionodulo.collab.enabled"))
    except Exception:
        collab_enabled = False

    if collab_enabled:
        auth_payload = get_auth_ws(dict(websocket.query_params))
        if auth_payload is None:
            await websocket.accept()
            await websocket.close(code=4401, reason="Unauthorized")
            return

    await websocket.accept()

    event_hub: EventHub = websocket.app.state.event_hub
    # Subscribed before the snapshot is taken, so nothing published after it
    # is missed.
    queue = event_hub.subscribe()
    # Watching for the client's close as well as sending lets the handler end
    # as soon as the client leaves, not at its next send.
    tasks = {
        asyncio.create_task(_send_events(websocket, queue)),
        asyncio.create_task(_until_closed(websocket)),
    }
    try:
        done, _pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            error = None if task.cancelled() else task.exception()
            if error is not None and not isinstance(error, WebSocketDisconnect):
                logger.warning("WebSocket error: %s", error)
    finally:
        event_hub.unsubscribe(queue)
        for task in tasks:
            task.cancel()
        # asyncio.wait, unlike gather, raises a cancellation of this handler
        # as its own, so the server's cancel scope recognises and absorbs it.
        await asyncio.wait(tasks)
        try:
            await websocket.close()
        except Exception:
            pass
