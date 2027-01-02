"""The engine's REST API, mounted under ``/api``: one router per domain, joined into ``router``.

The collaboration, sign-in, settings and assistant routes have routers of
their own, which ``create_app`` mounts next to this one.
"""

from fastapi import APIRouter

from bionodulo.api.routes import (
    audit,
    cloud_transfer,
    desktop_auth,
    environments,
    previews,
    registry,
    run_logs,
    runs,
    runtime_artifacts,
    system,
    system_stats,
    templates,
    versions,
    workflow,
    workspace,
)

router = APIRouter()
for _domain in (
    system_stats,
    previews,
    system,
    registry,
    workflow,
    runs,
    runtime_artifacts,
    run_logs,
    workspace,
    cloud_transfer,
    desktop_auth,
    environments,
    templates,
    versions,
    audit,
):
    router.include_router(_domain.router)
