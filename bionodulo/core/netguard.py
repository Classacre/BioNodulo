"""Network egress guard to mitigate SSRF.

Used by nodes/tools that fetch user-supplied URLs (HTTP request node, dataset
downloads). Resolves the target host and refuses to connect to loopback,
link-local (incl. the cloud metadata endpoint 169.254.169.254), multicast,
reserved, or — unless explicitly allowed — private addresses.

Private-network egress is allowed only when ``BIONODULO_ALLOW_PRIVATE_EGRESS``
is truthy, so internal bioinformatics resources can still be reached when the
operator opts in.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import TYPE_CHECKING, Any, Callable, Coroutine
from urllib.parse import urlparse

from bionodulo.core.config import env_flag

if TYPE_CHECKING:
    import httpx


def _private_egress_allowed() -> bool:
    return env_flag("BIONODULO_ALLOW_PRIVATE_EGRESS")


def _ip_is_blocked(ip: str, allow_private: bool) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    if (
        addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    ):
        return True
    if not allow_private and addr.is_private:
        return True
    return False


#: Schemes a caller may let through besides http and https. FTP is checked by
#: the same address rule: Python's ftplib opens the data connection of a
#: passive transfer to the address of the control connection, never to the
#: address the server names.
HTTP_SCHEMES = frozenset({"http", "https"})
_DEFAULT_PORTS = {"http": 80, "https": 443, "ftp": 21}


def _target(url: str, schemes: frozenset[str] = HTTP_SCHEMES) -> tuple[str, int]:
    """The host and port *url* connects to; ``ValueError`` if its scheme is not one of *schemes*."""
    parsed = urlparse(url)
    if parsed.scheme not in schemes or parsed.scheme not in _DEFAULT_PORTS:
        if schemes == HTTP_SCHEMES:
            raise ValueError(f"Refusing non-http(s) URL: {url!r}")
        raise ValueError(f"Refusing a URL whose scheme is not one of {', '.join(sorted(schemes))}: {url!r}")
    host = parsed.hostname
    if not host:
        raise ValueError(f"URL has no host: {url!r}")
    return host, parsed.port or _DEFAULT_PORTS[parsed.scheme]


def _check_addresses(host: str, infos: list[Any], allow_private: bool | None) -> None:
    if allow_private is None:
        allow_private = _private_egress_allowed()
    for info in infos:
        ip = info[4][0]
        if _ip_is_blocked(ip, allow_private):
            # Name the setting only where it would help: it allows private
            # addresses, never loopback, link-local (the cloud metadata address
            # included), multicast, reserved or unspecified ones.
            if _ip_is_blocked(ip, True):
                remedy = "Loopback, link-local, multicast and reserved addresses are never allowed."
            else:
                remedy = "Set BIONODULO_ALLOW_PRIVATE_EGRESS=1 to allow private/internal hosts."
            raise ValueError(f"Refusing to connect to non-public address {ip} for host {host!r}. {remedy}")


def assert_safe_url(
    url: str, *, allow_private: bool | None = None, schemes: frozenset[str] = HTTP_SCHEMES,
) -> None:
    """Raise ``ValueError`` if *url* resolves to a non-public address.

    Validates the URL's immediate host. (httpx-followed redirects are not
    re-validated here; callers that follow untrusted redirects should disable
    auto-redirects or re-check each hop.) Resolving blocks, so code on an event
    loop uses :func:`assert_safe_url_async`. *schemes* names the schemes the
    caller fetches (http and https unless it also fetches ftp).
    """
    host, port = _target(url, schemes)
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        # A host that does not resolve cannot be an SSRF target — the real
        # connection would simply fail — so allow it through and let the actual
        # request surface the connection error.
        return
    _check_addresses(host, infos, allow_private)


async def assert_safe_url_async(url: str, *, allow_private: bool | None = None) -> None:
    """:func:`assert_safe_url` with the name lookup done by the running loop."""
    host, port = _target(url)
    await assert_safe_host_async(host, port, allow_private=allow_private)


async def assert_safe_host_async(host: str, port: int, *, allow_private: bool | None = None) -> None:
    """:func:`assert_safe_url_async` for a connection that has no URL, such as one to a mail server."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return
    _check_addresses(host, infos, allow_private)


def safe_request_event_hook(
    *, allow_private: bool | None = None
) -> Callable[["httpx.Request"], Coroutine[Any, Any, None]]:
    """Return an httpx 'request' event hook that validates EVERY outgoing
    request — including redirect hops — with :func:`assert_safe_url_async`.

    httpx fires request hooks for each redirect it follows, so attaching this
    closes the redirect-SSRF gap (an allowed first host that 30x-bounces to
    169.254.169.254 or an internal address) without disabling redirects.
    """

    async def _hook(request: "httpx.Request") -> None:
        await assert_safe_url_async(str(request.url), allow_private=allow_private)

    return _hook
