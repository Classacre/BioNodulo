"""Which release this backend is, the host's prerequisites, and clearing the result cache."""

from __future__ import annotations

import asyncio
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Response

from bionodulo import __version__
from bionodulo.api.deps import RunQueueDep
from bionodulo.contract.release import CONTRACT_VERSION, HealthInfo
from bionodulo.manager.diagnostics import host_diagnostics

router = APIRouter()

_CATALOG_LOCK = Path(__file__).resolve().parents[2] / "nodes" / "generated" / "catalog.lock.json"


@lru_cache(maxsize=1)
def _catalog_digest() -> str | None:
    """The digest the shipped catalogue lock records, read once; null when the lock is missing or unreadable."""
    try:
        digest = json.loads(_CATALOG_LOCK.read_text(encoding="utf-8")).get("catalog_digest")
    except (OSError, ValueError, AttributeError):
        return None
    return digest if isinstance(digest, str) else None


@router.get("/health", response_model=HealthInfo)
async def health_check(response: Response) -> HealthInfo:
    """Liveness probe, and which release this backend is: the website compares the commit with its pin.

    A backend the desktop app started also names that start (BIONODULO_LAUNCH_ID) in a header, so the app
    takes this backend for its own and not another program that answers on the same port. The id is no
    credential; the body, which the contract describes, stays the same everywhere.
    """
    launch = os.environ.get("BIONODULO_LAUNCH_ID", "").strip()
    if launch:
        response.headers["X-BioNodulo-Launch"] = launch
    return HealthInfo(
        status="ok",
        version=__version__,
        commit=os.environ.get("BIONODULO_APP_COMMIT", "").strip() or None,
        catalog_digest=_catalog_digest(),
        contract_version=CONTRACT_VERSION,
    )


@router.post("/cache/clear")
async def clear_cache(queue: RunQueueDep) -> dict[str, Any]:
    """Clear all cached workflow node execution results."""
    count = queue.executor.cache.clear()
    return {"status": "cleared", "entries_deleted": count}


@router.get("/host_status")
async def api_host_status(refresh: bool = False) -> dict[str, Any]:
    """Return host-level prerequisite diagnostics.

    Checks for python3, pixi, node/npm, and Rscript.
    Pixi can be auto-installed; everything else must be
    present on the host PATH. The result is cached for a minute;
    ``refresh=true`` recomputes it (the Issues panel rechecks after an install).
    """
    return await asyncio.to_thread(host_diagnostics, refresh=refresh)
