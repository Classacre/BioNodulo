"""Route allowlists for the two restricted ways the app is reached.

The shared editor (``BIONODULO_EDITOR_MODE``) serves many tenants from one
process, and a collaboration quick tunnel publishes a desktop backend to
whoever holds the invite link. Both answer only the routes listed here; every
other route is refused by the matching gate in :mod:`bionodulo.api.gates`.
"""

from __future__ import annotations

from dataclasses import dataclass

_READ_METHODS = frozenset({"GET", "HEAD"})

# The editor is shared between tenants. Only stateless editing endpoints belong
# here; a denylist left newly added workspace, settings and collaboration routes
# able to expose or mutate another caller's state. Keep methods explicit too.
EDITOR_GET_PATHS = frozenset({
    "/", "/api/health", "/api/config", "/api/i18n", "/api/host_status", "/api/ai/skills",
    "/api/registry/nodes",  # Read-only generated definitions from the packaged snapshot.
    "/api/workspace/download",  # Route enforces packaged fixtures only in editor mode.
})
EDITOR_GET_PREFIXES = (
    "/assets", "/api/object_info", "/api/workflow_templates", "/api/docs", "/api/examples/workflows",
)
EDITOR_POST_PATHS = frozenset({
    "/api/workflow/validate", "/api/workflow/import", "/api/workflow/export", "/api/workflow/extract",
    "/api/manager/diagnose", "/api/manager/resolve", "/api/ai/chat", "/api/ai/chat/stream",
})


def _canonical(path: str) -> str:
    return path.rstrip("/") or "/"


def _under(path: str, prefixes: tuple[str, ...]) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes)


def is_editor_allowed(path: str, method: str) -> bool:
    path = _canonical(path)
    if method in _READ_METHODS:
        return path in EDITOR_GET_PATHS or _under(path, EDITOR_GET_PREFIXES)
    return method == "POST" and path in EDITOR_POST_PATHS


@dataclass(frozen=True)
class TunnelAllowlist:
    """What a guest reaching the app through its collaboration tunnel may use."""

    read_paths: frozenset[str]
    read_prefixes: tuple[str, ...]
    any_method_prefixes: tuple[str, ...]
    post_paths: frozenset[str]
    websocket_prefixes: tuple[str, ...]
    get_paths: frozenset[str]  # GET only: HEAD and other methods stay refused.

    def allows(self, path: str, method: str) -> bool:
        path = _canonical(path)
        if _under(path, self.any_method_prefixes):
            return True
        if method == "GET" and path in self.get_paths:
            return True
        if method in _READ_METHODS:
            return path in self.read_paths or _under(path, self.read_prefixes)
        return method == "POST" and path in self.post_paths

    def allows_websocket(self, path: str) -> bool:
        return _under(_canonical(path), self.websocket_prefixes)


# A browser guest who opens an invite link is served the editor by the host's
# backend through the tunnel. It needs the editor shell, the read-only node
# catalogue to draw the room, the collaboration API and socket, and a guest
# token (the auth route only mints one for a live invite). After a reload the
# editor checks its stored token with GET /api/auth/me, which echoes only the
# identity that token carries; refusing it signed the guest in again as someone
# new on every reload. Settings, the workspace, runs, the run-event socket and
# every other route stay host-only.
TUNNEL_ALLOWED = TunnelAllowlist(
    read_paths=frozenset({"/", "/index.html", "/favicon.svg", "/api/health", "/api/config"}),
    read_prefixes=("/assets", "/api/object_info"),
    any_method_prefixes=("/api/collab",),
    post_paths=frozenset({"/api/auth/token"}),
    websocket_prefixes=("/ws/collab",),
    get_paths=frozenset({"/api/auth/me"}),
)
