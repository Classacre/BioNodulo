"""REST API endpoints for BioNodulo collaboration features.

Provides routes for:
- Workflow versions of a shared workflow, for the people in its session: save,
  list, read, name, restore, delete, and a comparison of two (the editor
  compares by itself; a guest whose app is older asks here)
- The audit log of a shared workflow, for the people in its session (query, export CSV)

All endpoints require JWT authentication.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import PlainTextResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from bionodulo.api.app_state import app_state
from bionodulo.api.collab_dependencies import require_workflow_role, session_of
from bionodulo.api.schemas import CreateVersionRequest, RenameVersionRequest
from bionodulo.collab.audit import AuditLogger
from bionodulo.collab.auth import validate_token
from bionodulo.collab.doc_store import extract_flat_snapshot, get_or_create_doc_async, load_doc_from_db_async
from bionodulo.workflow import versions as workflow_versions

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Auth dependency
# ---------------------------------------------------------------------------

security_scheme = HTTPBearer(auto_error=False)


async def get_token_from_header_or_query(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security_scheme),
) -> dict[str, Any]:
    """Extract and validate a JWT from the Authorization header or ?token= query param.

    Returns the decoded payload dict, or raises HTTPException(401).
    """
    token: str | None = None

    # Try Authorization header first
    if credentials is not None:
        token = credentials.credentials
    else:
        # Fall back to query parameter
        token = request.query_params.get("token")

    if not token:
        raise HTTPException(status_code=401, detail="Missing authentication token")

    payload = validate_token(token)
    if payload is None:
        raise HTTPException(status_code=401, detail="Invalid or expired authentication token")

    return payload


# ---------------------------------------------------------------------------
# Dependency helpers — resolved per-request via Request.app.state
# ---------------------------------------------------------------------------


def _get_collab_store(request: Request) -> Any:
    """Get or create the shared CollabStore instance."""
    return app_state(request).collab_store


def _get_audit_logger(request: Request) -> AuditLogger:
    """Get or create the AuditLogger instance."""
    return app_state(request).audit_logger


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

collab_api_router = APIRouter(prefix="/collab", tags=["collaboration"])


# ============================================================================
# Versions
# ============================================================================


def _is_host(request: Request, workflow_id: str, user_id: str) -> bool:
    return bool(app_state(request).permission_checker.can_share(workflow_id, user_id))


def _session_shown(request: Request, workflow_id: str, user_id: str) -> str | None:
    """The one session a person sees the versions and the log of; None for the host, who sees all."""
    return None if _is_host(request, workflow_id, user_id) else session_of(request, workflow_id)


def _version_of_session(request: Request, version_id: str, user_id: str, role: str) -> Any:
    """A version the caller may see, and the role it takes to do so.

    The host sees all. To everybody else there are only those made in this
    session, and not by the host's own editor: an earlier state can hold what
    the host took out before sharing the workflow, or before sharing it again.
    """
    version = _get_collab_store(request).get_version(version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Version not found")
    require_workflow_role(request, version.workflow_id, user_id, role)
    of_this_session = version.in_session and version.session_id == session_of(request, version.workflow_id)
    if not of_this_session and not _is_host(request, version.workflow_id, user_id):
        raise HTTPException(status_code=404, detail="Version not found")
    return version


@collab_api_router.post("/workflows/{workflow_id}/versions", status_code=201)
async def create_version(
    workflow_id: str,
    body: CreateVersionRequest,
    request: Request,
    token_payload: dict[str, Any] = Depends(get_token_from_header_or_query),
) -> dict[str, Any]:
    """Save the shared workflow as it is now, under a name or as the state a restore is about to replace."""
    store = _get_collab_store(request)
    user_id = token_payload.get("sub", "")
    require_workflow_role(request, workflow_id, user_id, "write")

    doc = await load_doc_from_db_async(workflow_id)
    if doc is None:
        doc = await get_or_create_doc_async(workflow_id)

    snapshot = extract_flat_snapshot(doc)

    person = {
        "user_id": user_id, "user_name": token_payload.get("name", ""), "session_id": session_of(request, workflow_id),
    }
    if body.before_restore:
        version = workflow_versions.keep_before_restore(store, workflow_id, snapshot, **person)
    else:
        version_name = body.name or f"Version {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')}"
        try:
            version = workflow_versions.save_named(store, workflow_id, snapshot, version_name, **person)
        except workflow_versions.TooManyNamedVersions as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    await _get_audit_logger(request).log(
        workflow_id=workflow_id,
        user_id=user_id,
        user_name=token_payload.get("name", ""),
        action="version_save",
        target_type="workflow",
        target_id=workflow_id,
        payload={"version_id": version.id, "version_name": version.name, "session": person["session_id"]},
    )

    return version.to_dict()


@collab_api_router.get("/workflows/{workflow_id}/versions")
async def list_versions(
    workflow_id: str,
    request: Request,
    limit: int = 2 * workflow_versions.AUTOMATIC_KEPT + workflow_versions.NAMED_KEPT,
    token_payload: dict[str, Any] = Depends(get_token_from_header_or_query),
) -> dict[str, Any]:
    """List version history."""
    store = _get_collab_store(request)
    user_id = token_payload.get("sub", "")
    require_workflow_role(request, workflow_id, user_id, "read")

    versions = store.list_versions(workflow_id, limit=limit, of_session=_session_shown(request, workflow_id, user_id))
    return {"versions": [v.to_dict() for v in versions], "count": len(versions)}


@collab_api_router.get("/versions/{version_id}")
async def read_version(
    version_id: str,
    request: Request,
    token_payload: dict[str, Any] = Depends(get_token_from_header_or_query),
) -> dict[str, Any]:
    """One version with the workflow document it holds."""
    version = _version_of_session(request, version_id, token_payload.get("sub", ""), "read")
    return {**version.to_dict(), "definition": workflow_versions.document_of(version.snapshot)}


@collab_api_router.put("/versions/{version_id}")
async def rename_version(
    version_id: str,
    body: RenameVersionRequest,
    request: Request,
    token_payload: dict[str, Any] = Depends(get_token_from_header_or_query),
) -> dict[str, Any]:
    """Give a version a name, or another one."""
    version = _version_of_session(request, version_id, token_payload.get("sub", ""), "write")
    try:
        renamed: dict[str, Any] = workflow_versions.rename(_get_collab_store(request), version, body.name).to_dict()
    except workflow_versions.TooManyNamedVersions as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return renamed


@collab_api_router.post("/versions/{version_id}/restore")
async def restore_version(
    version_id: str,
    request: Request,
    token_payload: dict[str, Any] = Depends(get_token_from_header_or_query),
) -> dict[str, Any]:
    """Restore a version — returns snapshot JSON for the client to load."""
    user_id = token_payload.get("sub", "")
    version = _version_of_session(request, version_id, user_id, "write")

    await _get_audit_logger(request).log(
        workflow_id=version.workflow_id,
        user_id=user_id,
        user_name=token_payload.get("name", ""),
        action="version_restore",
        target_type="workflow",
        target_id=version.workflow_id,
        payload={
            "version_id": version_id, "version_name": version.name, "session": session_of(request, version.workflow_id),
        },
    )

    return {
        "version_id": version.id,
        "name": version.name,
        "snapshot": version.snapshot,
        "restored_at": datetime.now(timezone.utc).isoformat(),
    }


@collab_api_router.get("/versions/{version_id_a}/diff/{version_id_b}")
async def diff_versions(
    version_id_a: str,
    version_id_b: str,
    request: Request,
    token_payload: dict[str, Any] = Depends(get_token_from_header_or_query),
) -> dict[str, Any]:
    """Compare two version snapshots."""
    user_id = token_payload.get("sub", "")
    v_a = _version_of_session(request, version_id_a, user_id, "read")
    v_b = _version_of_session(request, version_id_b, user_id, "read")
    if v_a.workflow_id != v_b.workflow_id:
        raise HTTPException(status_code=400, detail="Versions belong to different workflows")

    snap_a = v_a.snapshot if isinstance(v_a.snapshot, dict) else {}
    snap_b = v_b.snapshot if isinstance(v_b.snapshot, dict) else {}
    return _diff_snapshots(snap_a, snap_b)


def _by_id(entries: Any) -> dict[str, Any]:
    """A room keeps nodes and links by id; the version of a workflow kept on this computer has them as a list."""
    if isinstance(entries, dict):
        return entries
    if not isinstance(entries, list):
        return {}
    return {str(entry["id"]): entry for entry in entries if isinstance(entry, dict) and "id" in entry}


def _diff_map_ids(snap_a: dict[str, Any], snap_b: dict[str, Any], key: str) -> dict[str, list[str]]:
    before = _by_id(snap_a.get(key))
    after = _by_id(snap_b.get(key))

    before_ids = set(before.keys())
    after_ids = set(after.keys())
    common_ids = before_ids & after_ids
    return {
        "added": sorted(after_ids - before_ids),
        "removed": sorted(before_ids - after_ids),
        "modified": sorted(item_id for item_id in common_ids if before[item_id] != after[item_id]),
        "common": sorted(item_id for item_id in common_ids if before[item_id] == after[item_id]),
    }


def _diff_snapshots(snap_a: dict[str, Any], snap_b: dict[str, Any]) -> dict[str, Any]:
    """What was added, removed and changed between two versions, by id."""
    result: dict[str, Any] = {
        "nodes": _diff_map_ids(snap_a, snap_b, "nodes"),
        "edges": _diff_map_ids(snap_a, snap_b, "edges"),
        "groups": _diff_map_ids(snap_a, snap_b, "groups"),
        "meta_changes": {},
    }

    for key in ("meta", "viewport"):
        before = snap_a.get(key, {})
        after = snap_b.get(key, {})
        if before != after:
            result["meta_changes"][key] = {"before": before, "after": after}
    return result


@collab_api_router.delete("/versions/{version_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_version(
    version_id: str,
    request: Request,
    token_payload: dict[str, Any] = Depends(get_token_from_header_or_query),
) -> None:
    """Delete a version."""
    user_id = token_payload.get("sub", "")
    version = _version_of_session(request, version_id, user_id, "write")

    _get_collab_store(request).delete_version(version_id)

    await _get_audit_logger(request).log(
        workflow_id=version.workflow_id,
        user_id=user_id,
        user_name=token_payload.get("name", ""),
        action="version_delete",
        target_type="workflow",
        target_id=version.workflow_id,
        payload={"version_id": version_id, "session": session_of(request, version.workflow_id)},
    )


# ============================================================================
# Audit
# ============================================================================


@collab_api_router.get("/workflows/{workflow_id}/audit")
async def query_audit(
    workflow_id: str,
    request: Request,
    user_id: str | None = None,
    action: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    limit: int = 100,
    token_payload: dict[str, Any] = Depends(get_token_from_header_or_query),
) -> dict[str, Any]:
    """Query audit log with filters."""
    caller_id = token_payload.get("sub", "")
    require_workflow_role(request, workflow_id, caller_id, "read")

    entries = await _get_audit_logger(request).query(
        workflow_id,
        user_id=user_id,
        action=action,
        from_date=from_date,
        to_date=to_date,
        of_session=_session_shown(request, workflow_id, caller_id),
        limit=limit,
    )
    return {"entries": [e.to_dict() for e in entries], "count": len(entries)}


@collab_api_router.get("/workflows/{workflow_id}/audit/export")
async def export_audit_csv(
    workflow_id: str,
    request: Request,
    token_payload: dict[str, Any] = Depends(get_token_from_header_or_query),
) -> PlainTextResponse:
    """Export audit log as CSV."""
    caller_id = token_payload.get("sub", "")
    require_workflow_role(request, workflow_id, caller_id, "read")

    csv_data = await _get_audit_logger(request).export_csv(
        workflow_id, of_session=_session_shown(request, workflow_id, caller_id),
    )
    return PlainTextResponse(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="audit_{workflow_id}.csv"'},
    )
