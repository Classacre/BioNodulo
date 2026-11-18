"""User settings REST routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from bionodulo.api.app_state import app_state
from bionodulo.api.schemas import SettingsSaveRequest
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
    """Get all user settings."""
    sm = app_state(request).settings_manager
    return redact_tree(sm.get_all())


@settings_router.post("/settings")
async def save_settings(request: Request, body: SettingsSaveRequest) -> dict[str, str]:
    """Save multiple user settings at once."""
    sm = app_state(request).settings_manager
    sm.set_many(body.settings)
    return {"status": "saved"}
