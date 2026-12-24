"""The routes an app serves, listed the same way under every FastAPI version.

Up to FastAPI 0.136 ``include_router`` copied each route of a router into
``app.routes``. Since 0.137 that list holds the included router as one entry
without a path, and ``iter_route_contexts`` walks into it. A test that reads
``app.routes`` itself then finds almost nothing, and one that checks for the
absence of a route passes for nothing.
"""

from __future__ import annotations

from typing import Any


def served_routes(app: Any) -> list[Any]:
    """Every route of *app* with its full path, name, methods and dependencies."""
    try:
        from fastapi.routing import iter_route_contexts
    except ImportError:
        return list(app.routes)
    return list(iter_route_contexts(app.routes))


def served_paths(app: Any) -> set[str]:
    return {getattr(route, "path", None) or "" for route in served_routes(app)}
