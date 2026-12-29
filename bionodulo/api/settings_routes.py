"""User settings REST routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from bionodulo.api.app_state import app_state
from bionodulo.api.gates import is_tunnel_request, opened_on_this_computer
from bionodulo.api.schemas import SettingsSaveRequest
from bionodulo.core.config import apply_execution_settings
from bionodulo.core.credentials import redact_tree
from bionodulo.execution.events import PROTOCOL_VERSION

settings_router = APIRouter()


@settings_router.get("/config")
async def get_runtime_config(request: Request) -> dict[str, Any]:
    """Frontend boot config: editor mode, public sign-in settings and what this backend offers.

    Unauthenticated by design: the SPA reads it before anything else, and the
    shared-secret gate exempts it. ``user`` and ``team`` are always null here.
    ``accountUrl`` is the website that holds the cloud accounts, for a page
    that can use it (``CloudSettings.public_config``); a guest who came
    through the collaboration tunnel is not told.
    ``apiVersion`` is the run event protocol version; ``capabilities`` says
    whether this backend executes runs and serves collaboration and custom
    nodes (the shared editor does none of them). ``tunnelGuest`` says that the
    caller came through this app's collaboration tunnel, where only the guest
    surface answers: the editor then asks for nothing else, also after a
    reload of a page that no longer carries its invitation.
    """
    state = app_state(request)
    local = not state.cloud_settings.editor_mode
    tunnel_guest = is_tunnel_request(request)
    config = state.cloud_settings.public_config(on_this_computer=opened_on_this_computer(request))
    if tunnel_guest:
        config["accountUrl"] = None
    return {
        **config,
        "apiVersion": PROTOCOL_VERSION,
        "capabilities": {
            "runs": state.run_queue is not None,
            "collab": local,
            "customNodes": local,
        },
        "tunnelGuest": tunnel_guest,
    }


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
    """Save multiple user settings at once; execution settings take effect immediately."""
    state = app_state(request)
    state.settings_manager.set_many(body.settings)
    run_queue = state.run_queue
    if run_queue is not None:
        apply_execution_settings(state.settings, state.settings_manager, run_queue)
    return {"status": "saved"}
