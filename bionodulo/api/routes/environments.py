"""A workflow's tool environments: resolving, installing and managing them, and installing pixi itself."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from bionodulo.api.deps import State
from bionodulo.api.rate_limits import limiter
from bionodulo.api.schemas import DependencyTreeRequest, ManagerDiagnoseRequest
from bionodulo.core.config import Settings
from bionodulo.environments.store import (
    delete_env_dir,
    duplicate_env_dir,
    get_env_dir,
    list_all_envs,
    set_env_meta,
)
from bionodulo.execution.events import INSTALL_LOG
from bionodulo.manager.diagnostics import invalidate_host_diagnostics
from bionodulo.manager.resolver import resolve_workflow_async
from bionodulo.workflow.validation import validate_workflow

router = APIRouter()


@router.post("/host_status/install-pixi")
async def api_install_pixi(state: State) -> dict[str, Any]:
    """Trigger automatic installation of pixi.

    Downloads and installs pixi to the managed location
    (~/.bionodulo/pixi by default), also beside a pixi of another version.
    Emits progress events via the WebSocket event hub so the
    frontend can stream logs in real-time.
    """
    from bionodulo.environments.pixi import (
        has_pinned_pixi,
        install_managed_pixi,
    )

    if await asyncio.to_thread(has_pinned_pixi):
        # A cached diagnosis may predate a pixi installed outside the app.
        invalidate_host_diagnostics()
        return {"success": True, "message": "pixi is already installed", "already_installed": True}

    event_hub = state.event_hub

    def emit(level: str, data: dict[str, Any]) -> None:
        # Called on the installer's worker thread; the hub hands it to the loop.
        payload = {**data, "level": level, "timestamp": datetime.now().isoformat()}
        event_hub.publish(INSTALL_LOG, payload, source="pixi-installer")

    success = await asyncio.to_thread(install_managed_pixi, emit=emit)
    if success:
        invalidate_host_diagnostics()
        return {"success": True, "message": "pixi installed successfully", "already_installed": False}
    return {"success": False, "message": "pixi installation failed. Check server logs for details.", "already_installed": False}


@router.post("/manager/diagnose")
async def manager_diagnose(state: State, body: ManagerDiagnoseRequest) -> dict[str, Any]:
    """Diagnose a workflow (find missing tools, type mismatches)."""
    registry = state.registry
    settings = state.settings
    # Validation may import node modules: it stays off the event loop.
    result = await asyncio.to_thread(validate_workflow, body.workflow, registry)
    report = await resolve_workflow_async(
        body.workflow, registry, settings.project_root,
        env_isolation=settings.execution.env_isolation,
    )

    return {
        "valid": result.valid,
        "errors": result.errors,
        "warnings": result.warnings,
        "missing_nodes": [n.node_type for n in report.missing_nodes],
        "missing_tools": [e.name for e in report.missing_executables],
        "missing_packages": [p.name for p in report.missing_packages],
        "compatibility_issues": [],
        "resolution": report.to_dict(),
    }


@router.get("/manager/status/{job_id}")
async def manager_job_status(state: State, job_id: str) -> dict[str, Any]:
    """Get the status of an async install job."""
    job = state.dependency_installer.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return job.progress.to_dict()


@router.post("/manager/resolve")
@limiter.limit("120/minute")
async def manager_resolve(request: Request, state: State, body: DependencyTreeRequest) -> dict[str, Any]:
    """Resolve dependencies for a workflow.

    Returns required packages, environment status, and any missing nodes.
    """
    settings = state.settings
    report = await resolve_workflow_async(
        body.workflow, state.registry, settings.project_root,
        env_isolation=settings.execution.env_isolation,
    )
    return report.to_dict()


@router.post("/manager/ensure-workflow-env")
async def manager_ensure_workflow_env(state: State, body: DependencyTreeRequest) -> dict[str, Any]:
    """Generate manifest, lock, and install a workflow's environment.

    Starts a background job and returns immediately with a job_id.
    Poll GET /manager/status/{job_id} for progress.
    """
    event_hub = state.event_hub

    def emit(event_type: str, data: dict[str, Any]) -> None:
        payload = {**data, "level": data.get("level", "info"), "timestamp": datetime.now().isoformat()}
        event_hub.publish(event_type, payload, source="dependency-installer")

    job_id = await state.dependency_installer.install_workflow_env(
        body.workflow,
        state.registry,
        state.settings.project_root,
        emit=emit,
    )
    return {"job_id": job_id, "status": "started"}


@router.get("/manager/environments")
async def list_environments(state: State) -> dict[str, Any]:
    """List all workflow environments."""
    envs = await asyncio.to_thread(list_all_envs, state.settings.project_root)
    return {"environments": envs, "count": len(envs)}


# Environment ids are always 16 lowercase hex characters (a manifest hash or a
# uuid4 prefix for duplicates); anything else cannot name an environment.
_ENV_ID_RE = re.compile(r"[0-9a-f]{16}")


def _env_dir_or_404(settings: Settings, env_id: str) -> Path:
    """Return an existing environment directory, or 404 for any other id."""
    not_found = f"Environment '{env_id}' not found"
    if not _ENV_ID_RE.fullmatch(env_id):
        raise HTTPException(status_code=404, detail=not_found)
    try:
        env_dir = get_env_dir(env_id, settings.project_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=not_found) from exc
    if not env_dir.exists():
        raise HTTPException(status_code=404, detail=not_found)
    return env_dir


@router.post("/manager/environments/{env_id}/rename")
async def rename_environment(env_id: str, state: State, body: dict[str, Any]) -> dict[str, Any]:
    """Rename an environment (display name only — ID cannot change)."""
    env_dir = _env_dir_or_404(state.settings, env_id)
    new_name = body.get("name", "").strip()
    if not new_name:
        raise HTTPException(status_code=400, detail="Name is required")
    await asyncio.to_thread(set_env_meta, env_dir, name=new_name)
    return {"success": True, "id": env_id, "name": new_name}


@router.post("/manager/environments/{env_id}/duplicate")
async def duplicate_environment(env_id: str, state: State) -> dict[str, Any]:
    """Duplicate an environment."""
    settings = state.settings
    env_dir = _env_dir_or_404(settings, env_id)
    success, message, new_id = await asyncio.to_thread(duplicate_env_dir, env_dir, settings.project_root)
    if not success:
        raise HTTPException(status_code=500, detail=message)
    return {"success": True, "message": message, "new_id": new_id}


@router.delete("/manager/environments/{env_id}")
async def delete_environment(env_id: str, state: State) -> dict[str, Any]:
    """Remove an environment directory."""
    env_dir = _env_dir_or_404(state.settings, env_id)
    success, message = await asyncio.to_thread(delete_env_dir, env_dir)
    if not success:
        raise HTTPException(status_code=500, detail=message)
    return {"success": True, "message": message}
