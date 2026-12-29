"""Shared collaboration auth and permission helpers for REST and WebSockets."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException, Request
from starlette.requests import HTTPConnection

from bionodulo.api.app_state import app_state
from bionodulo.api.gates import is_tunnel_request
from bionodulo.core.config import env_flag


def open_collab_rooms_enabled(connection: HTTPConnection) -> bool:
    """Whether this caller is let into any room without an invite.

    BIONODULO_COLLAB_OPEN_ROOMS trusts everyone who reaches the app directly.
    It never extends to a guest arriving through the app's collaboration
    tunnel: that would make whoever holds the tunnel address owner of every
    workflow id nobody owns yet, and an editor of every room.
    """
    return env_flag("BIONODULO_COLLAB_OPEN_ROOMS") and not is_tunnel_request(connection)


def ensure_open_room_access(request: Request, workflow_id: str, user_id: str, role: str = "editor") -> None:
    """Grant trusted local/open-room visitors access before permission checks."""
    if not open_collab_rooms_enabled(request):
        return
    permissions = app_state(request).permission_checker
    permissions.ensure_owner(workflow_id, user_id)
    if not permissions.can_read(workflow_id, user_id):
        permissions.grant(
            workflow_id=workflow_id,
            user_id=user_id,
            role=role,
            invited_by="open-room-link",
            by_link=True,
        )


def _sessions(request: Request) -> dict[str, str]:
    sessions: dict[str, str] | None = getattr(request.app.state, "collab_sessions", None)
    if sessions is None:
        sessions = request.app.state.collab_sessions = {}
    return sessions


def session_of(request: Request, workflow_id: str) -> str:
    """The session a workflow is in: all its people but the host see only the versions made in this one.

    Kept in memory, as the invites are: a restart of the app ends every session.
    """
    return _sessions(request).setdefault(workflow_id, uuid.uuid4().hex)


def begin_new_session(request: Request, workflow_id: str) -> None:
    """What comes from here on is another session than what was before."""
    _sessions(request).pop(workflow_id, None)


def require_workflow_role(
    request: Request,
    workflow_id: str,
    user_id: str,
    role: str,
    *,
    open_room_role: str = "editor",
) -> Any:
    """Ensure a user has the requested role and return the permission checker."""
    permissions = app_state(request).permission_checker
    ensure_open_room_access(request, workflow_id, user_id, role=open_room_role)
    checks = {
        "read": permissions.can_read,
        "comment": permissions.can_comment,
        "write": permissions.can_write,
        "execute": permissions.can_execute,
        "share": permissions.can_share,
    }
    check = checks.get(role)
    if check is None:
        raise ValueError(f"Unknown workflow role check: {role}")
    if not check(workflow_id, user_id):
        detail = {
            "read": "Access denied",
            "comment": "Comment permission required",
            "write": "Editor access required",
            "execute": "Execute permission required",
            "share": "Only the owner can share workflows",
        }[role]
        raise HTTPException(status_code=403, detail=detail)
    return permissions
