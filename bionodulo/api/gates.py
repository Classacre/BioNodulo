"""ASGI request gates applied by ``create_app`` before any route runs.

Each gate reads the request path after :class:`ProxyPrefixMiddleware` has
normalised it, except :class:`HostGuard` and :class:`OriginGuard`, which only
look at request headers.
The route allowlists the gates enforce live in :mod:`bionodulo.api.editor_policy`.
"""

from __future__ import annotations

import os
import re
import secrets
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import urlsplit

from starlette.requests import HTTPConnection
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from bionodulo.api.editor_policy import TUNNEL_ALLOWED, is_editor_allowed

_PREFIX_ROUTE_MARKERS = ("/api/", "/assets/", "/ws/")
_PREFIX_EXACT_ROUTES = frozenset({"/api", "/assets", "/ws"})
_POLICY_VIOLATION = 1008
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_DEFAULT_PORTS = {"http": ":80", "https": ":443"}


async def _close_websocket(send: Send) -> None:
    # Closing before accept makes the server refuse the handshake.
    await send({"type": "websocket.close", "code": _POLICY_VIOLATION})


def _raw_header(scope: Scope, name: bytes) -> bytes | None:
    for key, value in scope.get("headers") or ():
        if key == name:
            return bytes(value)
    return None


def _header(scope: Scope, name: bytes) -> str | None:
    value = _raw_header(scope, name)
    return None if value is None else value.decode("latin-1")


def _split_host(value: str) -> tuple[str, str]:
    """Return ``(host_with_port, host_without_port)``, lower-cased."""
    value = value.split(",", 1)[0].strip().lower()
    if value.startswith("["):
        end = value.find("]")
        return value, value[: end + 1] if end != -1 else value
    if value.count(":") == 1:
        return value, value.split(":", 1)[0]
    return value, value


def _url_hosts(url: str | None) -> tuple[str, ...]:
    if not url:
        return ()
    netloc = urlsplit(str(url).strip()).netloc.rsplit("@", 1)[-1]
    if not netloc:
        return ()
    return tuple(dict.fromkeys(_split_host(netloc)))


def _url_origin(url: str | None) -> str | None:
    """``scheme://host[:port]`` of a URL, lower-cased; ``None`` when it names no host."""
    if not url:
        return None
    parts = urlsplit(str(url).strip())
    netloc = parts.netloc.rsplit("@", 1)[-1]
    if not parts.scheme or not netloc:
        return None
    return f"{parts.scheme}://{netloc}".lower()


def _app_state(scope: Scope) -> Any:
    return getattr(scope.get("app"), "state", None)


class ProxyPrefixMiddleware:
    """Strip notebook/proxy path prefixes before FastAPI routing.

    Colab-like hosted URLs can expose the app below a path such as
    /proxy/8000/. The browser must request assets, API calls, and WebSockets
    under that visible prefix, but BioNodulo's routers are mounted at /assets,
    /api, and /ws. Normalising the ASGI scope here keeps the public URL stable
    without duplicating every backend route.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in {"http", "websocket"}:
            path = str(scope.get("path", ""))
            normalised = self._normalise_path(path)
            if normalised != path:
                scope = dict(scope)
                scope["path"] = normalised
        await self.app(scope, receive, send)

    @staticmethod
    def _normalise_path(path: str) -> str:
        if path in _PREFIX_EXACT_ROUTES:
            return path
        for route in _PREFIX_EXACT_ROUTES:
            if path.endswith(route):
                prefix = path[: -len(route)]
                if prefix:
                    return route
        for marker in _PREFIX_ROUTE_MARKERS:
            index = path.find(marker)
            if index > 0:
                return path[index:]
        return path


class SharedSecretGate:
    """Admit only requests that carry ``X-Bionodulo-Session: <secret>``.

    The shared editor backend is reached legitimately only through the
    website's reverse proxy, which injects the header on every forwarded
    request. HTTP and WebSocket scopes are both gated: an ungated socket would
    let a direct connection bypass the proxy. ``exempt_http_paths`` stay open
    for health checks and for the config the SPA reads before anything else.
    """

    def __init__(self, app: ASGIApp, secret: str, exempt_http_paths: Iterable[str] = ()) -> None:
        if not secret:
            raise ValueError("SharedSecretGate needs a non-empty secret")
        self.app = app
        self.secret = secret.encode("utf-8")
        self.exempt_http_paths = frozenset(exempt_http_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "http" and str(scope.get("path", "")) in self.exempt_http_paths:
            await self.app(scope, receive, send)
            return
        provided = _raw_header(scope, b"x-bionodulo-session") or b""
        if not secrets.compare_digest(provided, self.secret):
            if scope["type"] == "websocket":
                await _close_websocket(send)
                return
            await PlainTextResponse("Unauthorized", status_code=401)(scope, receive, send)
            return
        await self.app(scope, receive, send)


class EditorLockdownMiddleware:
    """Allow only stateless HTTP editing routes in shared-editor mode.

    Sits inside ProxyPrefixMiddleware (added before it) so it reads the
    normalised path and can't be bypassed with a proxy prefix.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in {"http", "websocket"} and (
            scope["type"] == "websocket"
            or not is_editor_allowed(str(scope.get("path", "")), str(scope.get("method", "")))
        ):
            if scope["type"] == "websocket":
                await _close_websocket(send)
                return
            response = PlainTextResponse(
                "This endpoint is disabled in editor mode", status_code=403
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def configured_hosts() -> frozenset[str] | None:
    """The Host allowlist from ``BIONODULO_ALLOWED_HOSTS``; ``None`` disables the check.

    Unset or ``*`` means any Host. The literal ``localhost`` stands for the
    loopback names on the configured bind host and port. Anything else is a
    comma-separated list of host names, optionally with a port, or
    ``*.domain`` wildcards.
    """
    raw = os.environ.get("BIONODULO_ALLOWED_HOSTS", "").strip()
    if not raw or raw == "*":
        return None
    if raw.lower() == "localhost":
        bind_host = os.environ.get("BIONODULO_HOST", "127.0.0.1")
        port = os.environ.get("BIONODULO_PORT", "8000")
        hosts = [
            "localhost",
            "127.0.0.1",
            "[::1]",
            f"localhost:{port}",
            f"127.0.0.1:{port}",
            f"{bind_host}:{port}",
            bind_host,
            "testserver",  # Starlette TestClient default Host
        ]
    else:
        hosts = [host.strip() for host in raw.split(",") if host.strip()]
    if "*" in hosts:
        return None
    for pattern in hosts:
        if "*" in pattern[1:] or (pattern.startswith("*") and not pattern.startswith("*.")):
            raise ValueError(f"BIONODULO_ALLOWED_HOSTS: wildcards must look like '*.example.com', got {pattern!r}")
    return frozenset(host.lower() for host in hosts)


def _tunnel_url(scope: Scope) -> str | None:
    """Public URL of the quick tunnel this app started, if it owns one.

    Deliberately not ``collab_public_url``: the collaboration routes rewrite
    that from request headers (X-Forwarded-Host), which a tunnel guest controls.
    """
    state = _app_state(scope)
    if state is None or getattr(state, "collab_tunnel_process", None) is None:
        return None
    return getattr(state, "collab_tunnel_url", None)


def _public_urls(scope: Scope) -> tuple[str | None, str | None]:
    """URLs the app is published under right now: its own tunnel and ``BIONODULO_PUBLIC_URL``."""
    return _tunnel_url(scope), os.environ.get("BIONODULO_PUBLIC_URL")


def public_hosts(scope: Scope) -> tuple[str, ...]:
    """Hosts the app is published under right now."""
    return tuple(host for url in _public_urls(scope) for host in _url_hosts(url))


def public_origins(scope: Scope) -> tuple[str, ...]:
    """Browser origins of the URLs the app is published under right now."""
    return tuple(origin for origin in map(_url_origin, _public_urls(scope)) if origin)


class HostGuard:
    """Reject requests whose Host header is not an expected name (DNS rebinding).

    Without it a web page can rebind a hostname it controls to the loopback
    backend and drive the unauthenticated local API from the victim's browser,
    and submitting a workflow is local code execution. ``dynamic_hosts`` is
    asked on every request, so a collaboration tunnel started after launch is
    accepted as soon as its URL is known.
    """

    def __init__(
        self,
        app: ASGIApp,
        static_hosts: Iterable[str],
        dynamic_hosts: Callable[[Scope], Iterable[str]] = public_hosts,
    ) -> None:
        self.app = app
        self.static_hosts = frozenset(host.lower() for host in static_hosts)
        self.dynamic_hosts = dynamic_hosts

    def _allowed(self, scope: Scope) -> bool:
        full, bare = _split_host(_header(scope, b"host") or "")
        if not full:
            return False
        for pattern in self.static_hosts:
            if full == pattern or bare == pattern:
                return True
            if pattern.startswith("*.") and bare.endswith(pattern[1:]):
                return True
        dynamic = {host.lower() for host in self.dynamic_hosts(scope)}
        return full in dynamic or bare in dynamic

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket") and not self._allowed(scope):
            await PlainTextResponse("Invalid host header", status_code=400)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _names_request_host(origin: str, scope: Scope) -> bool:
    """Whether ``origin`` is the address this very request was sent to.

    Only host and port are compared. A TLS-terminating proxy or tunnel hands
    the request over as plain http, so the scheme the browser used is not
    known here, and a page on the other scheme of the same host and port is
    not a different site in any way that matters. X-Forwarded-Host counts for
    reverse proxies that rewrite Host: a page cannot set that header on a
    cross-site request without a preflight, which CORS refuses, and cannot set
    it on a WebSocket handshake at all.
    """
    scheme, separator, authority = origin.strip().lower().partition("://")
    default_port = _DEFAULT_PORTS.get(scheme)
    if not separator or default_port is None or not authority:
        return False
    authority = authority.removesuffix(default_port)
    for name in (b"host", b"x-forwarded-host"):
        value = _header(scope, name)
        if value and _split_host(value)[0].removesuffix(default_port) == authority:
            return True
    return False


class OriginGuard:
    """Refuse sockets and state-changing requests that another site's page sends.

    The local API has no login, so the browser is the only thing standing
    between it and every page the user visits, and the browser does not stand
    in the way of two things: a WebSocket handshake (CORS does not apply) and
    a "simple" POST (CORS hides the response but the handler still runs).
    Such a page could read the run event stream and clear the queue, the
    history and the cache. The Host allowlist does not help, because the
    browser sends the right Host.

    Browsers name the calling page in the Origin header of every WebSocket
    handshake and every request that is not GET or HEAD, and a page cannot
    forge it. An Origin is accepted when it is the address the request was
    sent to (the editor this backend serves), an origin CORS is configured to
    allow (``allowed_origins`` and ``allowed_origin_regex`` are the values the
    CORS middleware gets, so the two never disagree), or a URL the app is
    published under (``dynamic_origins``, asked on every request so a tunnel
    started later counts). ``Origin: null`` (sandboxed frames, local files) is
    foreign. Requests without an Origin come from programs, not pages (the
    command line, MCP tools, the desktop shell), and pass unless the browser
    marked them ``Sec-Fetch-Site: cross-site``. GET, HEAD and OPTIONS are left
    alone: they must not change state, and CORS preflights have to reach the
    CORS middleware.
    """

    def __init__(
        self,
        app: ASGIApp,
        allowed_origins: Iterable[str],
        allowed_origin_regex: str | None = None,
        dynamic_origins: Callable[[Scope], Iterable[str]] = public_origins,
    ) -> None:
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)
        # "*" is the operator's explicit choice of an API open to every site.
        self.allow_any_origin = "*" in self.allowed_origins
        self.allowed_origin_regex = re.compile(allowed_origin_regex) if allowed_origin_regex else None
        self.dynamic_origins = dynamic_origins

    def _guards(self, scope: Scope) -> bool:
        if scope["type"] == "websocket":
            return True
        return scope["type"] == "http" and str(scope.get("method", "")).upper() not in _SAFE_METHODS

    def _allowed(self, scope: Scope) -> bool:
        origin = _header(scope, b"origin")
        if origin is None:
            return (_header(scope, b"sec-fetch-site") or "").strip().lower() != "cross-site"
        if origin in self.allowed_origins:
            return True
        if self.allowed_origin_regex is not None and self.allowed_origin_regex.fullmatch(origin):
            return True
        if origin.strip().lower() in self.dynamic_origins(scope):
            return True
        return _names_request_host(origin, scope)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self.allow_any_origin or not self._guards(scope) or self._allowed(scope):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await _close_websocket(send)
            return
        response = PlainTextResponse(
            "Cross-origin request refused. If this app is served from another address, "
            "set BIONODULO_PUBLIC_URL to it or add it to BIONODULO_CORS_ORIGINS.",
            status_code=403,
        )
        await response(scope, receive, send)


def _is_tunnel_scope(scope: Scope) -> bool:
    state = _app_state(scope)
    if state is None or getattr(state, "collab_tunnel_process", None) is None:
        return False
    # cloudflared connects from 127.0.0.1, so the peer address says nothing;
    # Cloudflare's edge always sets cf-connecting-ip and clients cannot drop it.
    if _header(scope, b"cf-connecting-ip") is not None:
        return True
    tunnel_hosts = _url_hosts(_tunnel_url(scope))
    if not tunnel_hosts:
        return False
    for name in (b"host", b"x-forwarded-host"):
        value = _header(scope, name)
        if value and _split_host(value)[1] in tunnel_hosts:
            return True
    return False


def is_tunnel_request(connection: HTTPConnection) -> bool:
    """Whether this request arrived through the app's own collaboration quick tunnel."""
    return _is_tunnel_scope(connection.scope)


def opened_on_this_computer(connection: HTTPConnection) -> bool:
    """Whether the page was opened as localhost or 127.0.0.1, the names the website's CORS rule accepts.

    X-Forwarded-Host counts too: a reverse proxy that rewrites Host to the
    loopback name still says there which name the person opened.
    """
    host = _header(connection.scope, b"host")
    forwarded = _header(connection.scope, b"x-forwarded-host")
    names = [host or "", *([] if forwarded is None else [forwarded])]
    return all(_split_host(name)[1] in ("localhost", "127.0.0.1") for name in names)


class TunnelExposureGuard:
    """Limit requests from the app's collaboration quick tunnel to the guest surface.

    Starting a room publishes the local backend on a public URL that is shared
    in invite links. Tunnel requests may reach only ``TUNNEL_ALLOWED``; the
    rest of the local API (workspace files, settings, runs, the event socket)
    answers 403. Deployments the operator publishes on purpose (an external
    tunnel, a reverse proxy, Colab) own no quick tunnel and are not restricted.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket") and _is_tunnel_scope(scope):
            path = str(scope.get("path", ""))
            if scope["type"] == "websocket":
                if not TUNNEL_ALLOWED.allows_websocket(path):
                    await _close_websocket(send)
                    return
            elif not TUNNEL_ALLOWED.allows(path, str(scope.get("method", ""))):
                response = PlainTextResponse(
                    "This endpoint is not available through the collaboration link", status_code=403
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
