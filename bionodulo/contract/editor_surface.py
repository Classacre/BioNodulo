"""The routes of the shared cloud editor: the one list both repositories derive their checks from.

The website serves the editor's API at ``/api/editor/<path>`` through a proxy
to one backend process that serves every tenant (``BIONODULO_EDITOR_MODE``).
That backend answers only these routes; the proxy forwards only these routes,
lets signed-out visitors reach only the ``anonymous`` ones and lets an MCP
connection reach a route only with the ``mcp_scope`` it names.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import ConfigDict, Field

from bionodulo.contract._base import ContractModel


class EditorMethod(StrEnum):
    """An HTTP method of the editor surface. A GET route answers HEAD too."""

    GET = "GET"
    POST = "POST"


class RouteMatch(StrEnum):
    """``exact``: the path only. ``prefix``: the path and every path below it."""

    EXACT = "exact"
    PREFIX = "prefix"


class McpScope(StrEnum):
    """An OAuth scope of a website MCP connection."""

    READ = "bionodulo:read"
    WRITE = "bionodulo:write"
    RUN = "bionodulo:run"


class EditorRoute(ContractModel):
    """One route of the shared editor."""

    model_config = ConfigDict(
        frozen=True,
        json_schema_extra={"examples": [{
            "method": "POST", "path": "/api/workflow/validate", "match": "exact", "anonymous": False,
            "mcp_scope": "bionodulo:read",
        }]},
    )

    method: EditorMethod
    path: str
    match: RouteMatch
    anonymous: bool = Field(
        description="A signed-out visitor may make this request (share links and DOI pages open the editor signed out).",
    )
    mcp_scope: McpScope | None = Field(description="The scope an MCP connection needs; null when MCP may not use it.")


def _route(method: str, path: str, match: str, *, anonymous: bool = False, mcp: McpScope | None = None) -> EditorRoute:
    return EditorRoute(method=EditorMethod(method), path=path, match=RouteMatch(match), anonymous=anonymous, mcp_scope=mcp)


_READ = McpScope.READ

# Only stateless editing belongs here: the process is shared between tenants,
# so a route that reads or writes a workspace, settings, runs or collaboration
# state would expose one caller's data to another.
EDITOR_SURFACE: tuple[EditorRoute, ...] = (
    # The built editor itself; served only when the image contains web/dist.
    _route("GET", "/", "exact"),
    _route("GET", "/assets", "prefix"),
    _route("GET", "/api/health", "exact", mcp=_READ),
    _route("GET", "/api/config", "exact", anonymous=True),
    _route("GET", "/api/ai/skills", "exact"),
    # Read-only generated definitions from the packaged registry snapshot.
    _route("GET", "/api/registry/nodes", "exact", anonymous=True, mcp=_READ),
    # The catalogue is public; one node's details need sign-in (the website
    # opens the generated registry nodes to signed-out visitors on its side).
    _route("GET", "/api/object_info", "exact", anonymous=True, mcp=_READ),
    _route("GET", "/api/object_info", "prefix", mcp=_READ),
    _route("GET", "/api/workflow_templates", "prefix", anonymous=True, mcp=_READ),
    _route("POST", "/api/workflow/validate", "exact", mcp=_READ),
    _route("POST", "/api/workflow/import", "exact", mcp=_READ),
    _route("POST", "/api/workflow/export", "exact", mcp=_READ),
    _route("POST", "/api/manager/diagnose", "exact", mcp=_READ),
    _route("POST", "/api/manager/resolve", "exact", mcp=_READ),
    _route("POST", "/api/ai/chat/stream", "exact"),
)
"""Every route of the shared editor; a route not listed is refused (403). The first row that matches a request decides."""
