"""Shared collaboration auth and permission helpers for REST and WebSockets."""

from __future__ import annotations

import os
from typing import Any

from fastapi import HTTPException, Request
from starlette.requests import HTTPConnection

from bionodulo.api.app_state import app_state
from bionodulo.api.gates import is_tunnel_request


def open_collab_rooms_enabled(connection: HTTPConnection) -> bool:
    """Whether this caller is let into any room without an invite.

    BIONODULO_COLLAB_OPEN_ROOMS trusts everyone who reaches the app directly.
    It never extends to a guest arriving through the app's collaboration
    tunnel: that would make whoever holds the tunnel address owner of every
    workflow id nobody owns yet, and an editor of every room.
    """
    enabled = os.environ.get("BIONODULO_COLLAB_OPEN_ROOMS", "").lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    return enabled and not is_tunnel_request(connection)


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
        )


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
