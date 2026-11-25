"""Host prerequisite diagnostics for BioNodulo.

Reports whether the tools the app itself relies on (Python, Pixi, the
Python Code sandbox) are present on this machine.
"""
from __future__ import annotations

import copy
import logging
import shutil
import sys
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)

# The Python Code node runs user code under bubblewrap, which exists for Linux
# only. bwrap itself comes from the workflow's Pixi environment (the node lists
# it among its packages); the setuid helpers that map user ids into the sandbox
# do not, and must be installed on a Linux host (the uidmap package).
_SANDBOX_HELPERS = {
    "bwrap": "Bubblewrap sandbox for the Python Code node",
    "newuidmap": "User namespace UID mapping helper for bubblewrap",
    "newgidmap": "User namespace GID mapping helper for bubblewrap",
}
_HOST_SANDBOX_HELPERS = ("newuidmap", "newgidmap")

# About 300 ms of PATH probes per call, and the editor asks on every boot.
# The lock makes concurrent cold callers share one computation.
_HOST_DIAGNOSTICS_CACHE: dict[str, Any] | None = None
_HOST_DIAGNOSTICS_TIMESTAMP = 0.0
_HOST_DIAGNOSTICS_TTL = 60.0  # seconds
_HOST_DIAGNOSTICS_LOCK = threading.Lock()


def host_diagnostics(*, refresh: bool = False) -> dict[str, Any]:
    """Return host-level prerequisite diagnostics, cached for 60 seconds.

    Args:
        refresh: Recompute even when the cached result is still fresh.

    Returns data shaped for the frontend HostStatus, which the Issues panel lists.
    """
    global _HOST_DIAGNOSTICS_CACHE, _HOST_DIAGNOSTICS_TIMESTAMP

    with _HOST_DIAGNOSTICS_LOCK:
        if (
            refresh
            or _HOST_DIAGNOSTICS_CACHE is None
            or (time.monotonic() - _HOST_DIAGNOSTICS_TIMESTAMP) >= _HOST_DIAGNOSTICS_TTL
        ):
            _HOST_DIAGNOSTICS_CACHE = _compute_host_diagnostics()
            _HOST_DIAGNOSTICS_TIMESTAMP = time.monotonic()
        return copy.deepcopy(_HOST_DIAGNOSTICS_CACHE)


def invalidate_host_diagnostics() -> None:
    """Drop the cached host diagnostics after the host's tooling changed."""
    global _HOST_DIAGNOSTICS_CACHE

    with _HOST_DIAGNOSTICS_LOCK:
        _HOST_DIAGNOSTICS_CACHE = None


def _compute_host_diagnostics() -> dict[str, Any]:
    import platform

    import psutil

    from bionodulo.environments.pixi import PIXI_VERSION, get_pixi_path, warn_if_unpinned

    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")

    # Build prerequisite checks
    checks: dict[str, dict[str, Any]] = {}
    missing_required: list[str] = []
    missing_optional: list[str] = []

    # Python
    py_path = shutil.which("python3") or shutil.which("python")
    checks["python3"] = {
        "available": py_path is not None,
        "path": py_path,
        "required": True,
        "auto_installable": False,
        "description": "Python interpreter (>=3.11)",
    }
    if not checks["python3"]["available"]:
        missing_required.append("python3")

    # Pixi
    pixi_path = get_pixi_path()
    pixi_description = "Pixi package manager"
    if pixi_path is not None:
        version = warn_if_unpinned(pixi_path)
        if version is not None and version != PIXI_VERSION:
            pixi_description += f" ({version} found; environment locks are made with {PIXI_VERSION})"
    checks["pixi"] = {
        "available": pixi_path is not None,
        "path": str(pixi_path) if pixi_path else None,
        "required": True,
        "auto_installable": True,
        "description": pixi_description,
    }
    if not checks["pixi"]["available"]:
        missing_required.append("pixi")

    # Node / npm (optional, for frontend dev)
    node_path = shutil.which("node")
    checks["node"] = {
        "available": node_path is not None,
        "path": node_path,
        "required": False,
        "auto_installable": False,
        "description": "Node.js (optional, for frontend development)",
    }
    if not checks["node"]["available"]:
        missing_optional.append("node")

    # Rscript (optional, for R nodes)
    r_path = shutil.which("Rscript")
    checks["Rscript"] = {
        "available": r_path is not None,
        "path": r_path,
        "required": False,
        "auto_installable": False,
        "description": "R interpreter (optional, for R-based analysis nodes)",
    }
    if not checks["Rscript"]["available"]:
        missing_optional.append("Rscript")

    checks.update(_sandbox_helper_checks(sys.platform))
    for executable in _HOST_SANDBOX_HELPERS:
        if checks[executable]["required"] and not checks[executable]["available"]:
            missing_required.append(executable)

    all_ready = len(missing_required) == 0

    return {
        "ready": all_ready,
        "checks": checks,
        "missing_required": missing_required,
        "missing_optional": missing_optional,
        "message": (
            "All prerequisites satisfied"
            if all_ready
            else f"{len(missing_required)} required tool(s) missing"
        ),
        "_system": {
            "platform": platform.platform(),
            "cpu_count": psutil.cpu_count(),
            "memory": {
                "total_gb": round(mem.total / (1024 ** 3), 2),
                "available_gb": round(mem.available / (1024 ** 3), 2),
                "percent_used": mem.percent,
            },
            "disk": {
                "total_gb": round(disk.total / (1024 ** 3), 2),
                "free_gb": round(disk.free / (1024 ** 3), 2),
                "percent_used": round((disk.used / disk.total) * 100, 2),
            },
        },
    }


def _sandbox_helper_checks(host_platform: str) -> dict[str, dict[str, Any]]:
    """The Python Code sandbox's helpers, required only where the sandbox can run.

    On Linux the uid and gid mapping helpers must be on the host; bwrap is
    reported but not required, because the workflow environment provides it.
    Elsewhere the sandbox cannot run at all, so nothing is required and each
    row says why.
    """
    on_linux = host_platform.startswith("linux")
    checks: dict[str, dict[str, Any]] = {}
    for executable, description in _SANDBOX_HELPERS.items():
        path = shutil.which(executable)
        if not on_linux:
            description = f"{description}; not used here: the Python Code node runs only on Linux"
        elif executable not in _HOST_SANDBOX_HELPERS:
            description = f"{description}; installed with the workflow environment"
        checks[executable] = {
            "available": path is not None,
            "path": path,
            "required": on_linux and executable in _HOST_SANDBOX_HELPERS,
            "auto_installable": False,
            "description": description,
        }
    return checks
