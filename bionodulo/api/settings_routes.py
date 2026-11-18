"""User settings REST routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from bionodulo.api.app_state import app_state
from bionodulo.api.schemas import SettingsSaveRequest, SettingsSetRequest
from bionodulo.core.credentials import redact_tree

settings_router = APIRouter()


@settings_router.get("/config")
async def get_runtime_config(request: Request) -> dict[str, Any]:
    """Frontend boot config: editor mode and public sign-in settings.

    Unauthenticated by design: the SPA reads it before anything else, and the
    shared-secret gate exempts it. The identity keys are always null here.
    """
    return app_state(request).cloud_settings.public_config()


@settings_router.get("/settings")
async def get_all_settings(request: Request) -> dict[str, Any]:
    """Get all user settings, with secret values masked.

    An empty secret stays empty, so the editor can tell "not set" from "set"
    without ever receiving a stored value.
    """
    settings = app_state(request).settings_manager.get_all()
    return {key: "" if settings[key] == "" else value for key, value in redact_tree(settings).items()}


@settings_router.post("/settings")
async def save_settings(request: Request, body: SettingsSaveRequest) -> dict[str, str]:
    """Save multiple user settings at once."""
    sm = app_state(request).settings_manager
    sm.set_many(body.settings)
    return {"status": "saved"}


@settings_router.get("/settings/{setting_id}")
async def get_setting(request: Request, setting_id: str) -> Any:
    """Get a specific user setting by ID."""
    sm = app_state(request).settings_manager
    value = sm.get(setting_id)
    if value is None:
        raise HTTPException(status_code=404, detail=f"Setting '{setting_id}' not found")
    return {setting_id: redact_tree(value, parent_key=setting_id)}


@settings_router.post("/settings/{setting_id}")
async def set_setting(
    request: Request,
    setting_id: str,
    body: SettingsSetRequest,
) -> dict[str, str]:
    """Set a specific user setting by ID."""
    sm = app_state(request).settings_manager
    sm.set(setting_id, body.value)
    return {"status": "saved", "id": setting_id}
