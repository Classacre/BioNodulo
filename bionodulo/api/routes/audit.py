"""The audit log of the workflows the editor keeps on this computer (``bionodulo.collab.audit``).

The editor keeps these workflows itself, so it says what each of its writes
changed; the backend adds the runs it starts. An answer has the shape of the
website's for cloud workflows, so the editor shows both the same way. While a
session is open these routes ask for the host's own sign-in, as those of the
versions do; a guest reaches the log of the shared workflow through
``/api/collab``, and only what belongs to the session. They reach the file in
the server's thread pool.
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, status

from bionodulo.api.app_state import AppState
from bionodulo.api.collab_dependencies import session_of
from bionodulo.api.deps import RequireExecute, State, setting_bool
from bionodulo.api.schemas import AuditRequest
from bionodulo.collab.audit import OTHERS, AuditEntry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/workflow_audit", dependencies=[RequireExecute])


def _session(request: Request, workflow_id: str) -> dict[str, str]:
    """The shared session an entry belongs to. Outside of one it has none, so no later guest sees it."""
    shared = setting_bool(request, "bionodulo.collab.enabled", False)
    return {"session": session_of(request, workflow_id)} if shared else {}


def _listed(state: AppState, entry: AuditEntry) -> dict[str, Any]:
    mine = entry.user_id == "" or (
        entry.user_id != OTHERS and bool(state.permission_checker.can_share(entry.workflow_id, entry.user_id)))
    return {
        "id": entry.id,
        "at": entry.performed_at,
        "action": entry.action,
        "person": entry.user_name or None,
        "mine": mine,
        "app": entry.payload.get("app"),
        "assistant": bool(entry.payload.get("assistant")),
        "changes": entry.payload.get("changes"),
        "runId": entry.target_id if entry.target_type == "run" else None,
    }


@router.get("")
def list_workflow_audit(
    state: State, workflow_id: str, before: str | None = None, assistant: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    """What was done to a workflow, newest first; ``next`` is the ``before`` of the older ones, null at the end."""
    entries = state.audit_logger.read(workflow_id, before=before, assistant=assistant, limit=limit + 1)
    shown = entries[:limit]
    return {
        "entries": [_listed(state, entry) for entry in shown],
        "next": shown[-1].performed_at if len(entries) > limit else None,
    }


@router.post("", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def add_to_workflow_audit(request: Request, state: State, body: AuditRequest) -> None:
    """Add what the editor saw somebody do to a workflow."""
    state.audit_logger.write(AuditEntry(
        workflow_id=body.workflow_id,
        user_id=OTHERS if body.by_others else "",
        user_name="" if body.by_others else body.person,
        action=body.action,
        target_type="workflow",
        target_id=body.workflow_id,
        payload={
            **({"changes": body.changes.model_dump(exclude_none=True)} if body.changes else {}),
            **({"assistant": True} if body.assistant else {}),
            **_session(request, body.workflow_id),
        },
    ))


@router.delete("", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_workflow_audit(state: State, workflow_id: str) -> None:
    """Forget what was done to a workflow: the person removed the workflow itself."""
    state.audit_logger.delete_of(workflow_id)


def log_run(request: Request, state: AppState, workflow_id: str, run_id: str, person: dict[str, Any] | None) -> None:
    """Add a run that started. It is on its way: a log that cannot be opened does not take it back.

    An AI program starts runs on this computer through the MCP package, which
    names itself in every request.
    """
    by_program = "BioNodulo-MCP" in request.headers.get("user-agent", "")
    try:
        state.audit_logger.write(AuditEntry(
            workflow_id=workflow_id,
            user_id=str((person or {}).get("sub") or ""),
            user_name=str((person or {}).get("name") or ""),
            action="run_submit",
            target_type="run",
            target_id=run_id,
            payload={
                **({"assistant": True, "app": "AI app"} if by_program else {}),
                **_session(request, workflow_id),
            },
        ))
    except (OSError, sqlite3.Error):
        logger.exception("The run %s is not in the audit log", run_id)
