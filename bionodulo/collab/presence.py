"""Presence state manager for live collaboration sessions."""

from __future__ import annotations

import time
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any


@dataclass
class LivePresence:
    """One open socket of a collaborator in a room."""

    workflow_id: str
    session_id: str
    user_id: str
    name: str
    color: str
    role: str
    connected_at: float
    updated_at: float
    socket: Any = field(repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "name": self.name,
            "color": self.color,
            "role": self.role,
            "workflow_id": self.workflow_id,
            "connected_at": self.connected_at,
            "updated_at": self.updated_at,
        }


class PresenceManager:
    """Single source of truth for live collaboration sessions.

    Native Yjs sockets, REST presence endpoints, and permission kick-outs all
    read from this manager so the UI cannot drift between competing rosters.

    It keeps every open socket, not one for each session id. The client chooses
    that id and keeps it when it connects again, so two sockets can have the
    same one: the roster shows the latest, and who is put out loses them all.
    """

    def __init__(self) -> None:
        self._connections: dict[str, list[LivePresence]] = {}

    def register(self, workflow_id: str, presence: dict[str, Any], *, socket: Any) -> LivePresence:
        """Add an open socket to a room."""
        now = time.time()
        session_id = str(presence.get("session_id") or "")
        if not session_id:
            raise ValueError("presence session_id is required")
        room = self._connections.setdefault(workflow_id, [])
        connection = LivePresence(
            workflow_id=workflow_id,
            session_id=session_id,
            user_id=str(presence.get("user_id") or ""),
            name=str(presence.get("name") or presence.get("user_id") or "Anonymous"),
            color=str(presence.get("color") or "#3b82f6"),
            role=str(presence.get("role") or "viewer"),
            connected_at=min((other.connected_at for other in room if other.session_id == session_id), default=now),
            updated_at=now,
            socket=socket,
        )
        room.append(connection)
        return connection

    def unregister(self, workflow_id: str, socket: Any) -> None:
        """Drop a socket that has closed, and no other one of the same session id."""
        room = [other for other in self._connections.get(workflow_id, ()) if other.socket is not socket]
        if room:
            self._connections[workflow_id] = room
        else:
            self._connections.pop(workflow_id, None)

    def users(self, workflow_id: str | None = None) -> list[dict[str, Any]]:
        """The roster: each live session once, optionally scoped to one workflow."""
        rooms = self._connections.values() if workflow_id is None else [self._connections.get(workflow_id, [])]
        return [
            connection.to_dict()
            for room in rooms
            for connection in {connection.session_id: connection for connection in room}.values()
        ]

    def user_ids(self, workflow_id: str) -> set[str]:
        """Everybody who has a socket open in a workflow, whatever session id it names."""
        return {connection.user_id for connection in self._connections.get(workflow_id, ())}

    def sockets_except_users(self, workflow_id: str, user_ids: Collection[str]) -> list[Any]:
        """Return the open sockets of everyone else in a workflow."""
        return [
            connection.socket
            for connection in self._connections.get(workflow_id, ())
            if connection.user_id not in user_ids
        ]

    def sockets_for_user(self, workflow_id: str, user_id: str) -> list[Any]:
        """Return the open sockets of a user in a workflow."""
        return [
            connection.socket
            for connection in self._connections.get(workflow_id, ())
            if connection.user_id == user_id
        ]
