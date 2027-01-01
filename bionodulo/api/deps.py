"""FastAPI dependencies of the API routes: the typed app state, the run queue and the execute gate."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request

from bionodulo.api.app_state import AppState, app_state, setting_literal
from bionodulo.api.gates import is_tunnel_request
from bionodulo.execution.queue import RunQueue

State = Annotated[AppState, Depends(app_state)]


def _run_queue(state: State) -> RunQueue:
    return state.require_run_queue()


RunQueueDep = Annotated[RunQueue, Depends(_run_queue)]
"""The run queue; a backend without one (the shared editor) answers 503."""


def setting_bool(request: Request, key: str, default: bool = False) -> bool:
    """A frontend-style dotted setting read as a flag; text such as "true" or "on" counts."""
    value = setting_literal(request, key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def require_execute_permission(request: Request, workflow_id: str | None) -> dict[str, Any] | None:
    """Gate run/queue mutations when collaborative permissions are enabled.

    In local (single-user) mode collaboration is off and the whole app is
    unauthenticated by design, so this is a no-op. When collaboration is on,
    a valid token is *always* required — a missing ``workflow_id`` no longer
    silently bypasses the check — and an execute role is additionally required
    on the specific workflow when one is identified. Guest tokens issued for a
    collaboration invite never run anything, and a request through the
    collaboration tunnel cannot skip the role check by omitting the workflow id.
    """
    if not setting_bool(request, "bionodulo.collab.enabled", False):
        return None
    # Collaboration is off unless the user turns it on, and never on in the
    # shared editor, so its auth stack loads only here.
    from bionodulo.api.auth_dependencies import require_auth_payload
    from bionodulo.api.collab_dependencies import require_workflow_role
    from bionodulo.collab.auth import COLLAB_GUEST_SCOPE

    payload = require_auth_payload(request)
    if payload.get("scope") == COLLAB_GUEST_SCOPE:
        raise HTTPException(status_code=403, detail="Collaboration guests cannot run workflows on this host")
    if workflow_id:
        user_id = payload.get("sub", "")
        require_workflow_role(request, workflow_id, user_id, "execute")
    elif is_tunnel_request(request):
        raise HTTPException(status_code=403, detail="A workflow id is required to run through a collaboration link")
    return payload


def _require_execute(request: Request) -> dict[str, Any] | None:
    return require_execute_permission(request, None)


RequireExecute = Depends(_require_execute)
"""The execute gate for a route that names no workflow (queue, history, retry); use as ``dependencies=[RequireExecute]``, or as a parameter for who it is."""
