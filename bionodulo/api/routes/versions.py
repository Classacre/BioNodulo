"""Versions of the workflows the editor keeps on this computer (``bionodulo.workflow.versions``).

The answers have the shape of the website's for cloud workflows
(``bionodulo.contract.cloud_api.WorkflowVersion``), so the editor shows both
the same way. While a session is open these routes ask for the host's own
sign-in, as running does; a guest reaches the versions of the shared workflow
through ``/api/collab``, with the role they have in it. They reach the store in
the server's thread pool, because it reads and writes a database file.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, status

from bionodulo.api.app_state import AppState
from bionodulo.api.deps import RequireExecute, State
from bionodulo.api.schemas import KeepVersionRequest, RenameVersionRequest
from bionodulo.workflow import versions

router = APIRouter(prefix="/workflow_versions", dependencies=[RequireExecute])


def _listed(version: Any) -> dict[str, Any]:
    return {
        "id": version.id,
        "name": version.name,
        "automatic": version.auto_save,
        "savedAt": version.created_at,
        "savedBy": version.user_name or None,
        "nodeCount": version.node_count,
        "edgeCount": version.edge_count,
    }


def _version(state: AppState, version_id: str) -> Any:
    version = state.collab_store.get_version(version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Version not found")
    return version


@router.get("")
def list_workflow_versions(state: State, workflow_id: str) -> dict[str, Any]:
    """The versions of a workflow, newest first, without their content."""
    return {"versions": [_listed(version) for version in state.collab_store.list_versions(workflow_id)]}


@router.post("")
def keep_workflow_version(state: State, body: KeepVersionRequest) -> dict[str, Any]:
    """Keep a state of a workflow; ``version`` is null when a replaced one was not due.

    ``next_in`` is how many seconds it takes until a replaced state is due again.
    """
    store = state.collab_store
    version: Any
    if body.name is not None:
        try:
            version = versions.save_named(store, body.workflow_id, body.definition, body.name, user_name=body.saved_by)
        except versions.TooManyNamedVersions as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    elif body.kind == "before_restore":
        version = versions.keep_before_restore(
            store, body.workflow_id, body.definition, saved_at=body.saved_at, user_name=body.saved_by,
        )
    else:
        version = versions.keep_replaced(
            store, body.workflow_id, body.definition, saved_at=body.saved_at, user_name=body.saved_by,
            taken_by_others=body.taken_by_others,
        )
    wait = versions.next_due(store, body.workflow_id, datetime.now(timezone.utc))
    return {"version": _listed(version) if version else None, "next_in": wait.total_seconds()}


@router.delete("", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_workflow_versions(state: State, workflow_id: str) -> None:
    """Delete every version of a workflow: the person removed the workflow itself."""
    state.collab_store.delete_versions_of(workflow_id)


@router.get("/{version_id}")
def read_workflow_version(state: State, version_id: str) -> dict[str, Any]:
    """One version with the workflow document it holds."""
    version = _version(state, version_id)
    return {**_listed(version), "definition": versions.document_of(version.snapshot)}


@router.put("/{version_id}")
def rename_workflow_version(state: State, version_id: str, body: RenameVersionRequest) -> dict[str, Any]:
    """Give a version a name, or another one."""
    try:
        return _listed(versions.rename(state.collab_store, _version(state, version_id), body.name))
    except versions.TooManyNamedVersions as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/{version_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_workflow_version(state: State, version_id: str) -> None:
    """Delete one version."""
    if not state.collab_store.delete_version(version_id):
        raise HTTPException(status_code=404, detail="Version not found")
