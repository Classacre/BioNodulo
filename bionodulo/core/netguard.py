"""Network egress guard to mitigate SSRF.

Used by nodes/tools that fetch user-supplied URLs (HTTP request node, dataset
downloads). Resolves the target host and connects only to a public address.
Loopback, link-local, multicast, reserved and unspecified addresses and the
cloud metadata addresses (169.254.169.254, AWS's fd00:ec2::254, Alibaba
Cloud's 100.100.100.200) are always refused; private addresses, the shared
address space 100.64.0.0/10 (carrier-grade NAT, Tailscale) and IPv6
site-local addresses are refused unless explicitly allowed.

Private-network egress is allowed only when ``BIONODULO_ALLOW_PRIVATE_EGRESS``
is truthy, so internal bioinformatics resources can still be reached when the
operator opts in.
"""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from typing import TYPE_CHECKING, Any, Callable, Coroutine
from urllib.parse import urlparse

from bionodulo.core.config import env_flag

if TYPE_CHECKING:
    import httpx


def _private_egress_allowed() -> bool:
    return env_flag("BIONODULO_ALLOW_PRIVATE_EGRESS")


_METADATA_ADDRESSES = frozenset(
    ipaddress.ip_address(address) for address in ("169.254.169.254", "fd00:ec2::254", "100.100.100.200")
)
_SHARED_ADDRESS_SPACE = ipaddress.ip_network("100.64.0.0/10")


def _non_public_kind(ip: str) -> tuple[str, bool] | None:
    """What kind of non-public address *ip* is and whether the setting may allow it; None for a public one.

    An address counts as public only when it is global. ``is_global`` alone
    is not enough: Python calls multicast and IPv6 site-local addresses
    global, so those kinds are named before it is asked.
    """
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return "not a valid IP address", False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if addr in _METADATA_ADDRESSES:
        return "a cloud metadata address", False
    for kind, is_kind in (
        ("a loopback address", addr.is_loopback),
        ("the unspecified address", addr.is_unspecified),
        ("a link-local address", addr.is_link_local),
        ("a multicast address", addr.is_multicast),
        ("a reserved address", addr.is_reserved),
    ):
        if is_kind:
            return kind, False
    if isinstance(addr, ipaddress.IPv6Address) and addr.is_site_local:
        return "a site-local address", True
    if addr in _SHARED_ADDRESS_SPACE:
        return "an address of the shared address space (carrier-grade NAT, Tailscale)", True
    if addr.is_private:
        return "a private address", True
    if addr.is_global:
        return None
    return "not a public address", False


def _ip_is_blocked(ip: str, allow_private: bool) -> bool:
    found = _non_public_kind(ip)
    return found is not None and not (allow_private and found[1])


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
        found = _non_public_kind(ip)
        if found is None:
            continue
        kind, allowable = found
        if allowable and allow_private:
            continue
        # Name the setting only where it would help.
        if allowable:
            remedy = f"It is {kind}. Set BIONODULO_ALLOW_PRIVATE_EGRESS=1 to allow private/internal hosts."
        else:
            remedy = f"It is {kind}, which is never allowed."
        raise ValueError(f"Refusing to connect to non-public address {ip} for host {host!r}. {remedy}")


_PUBLIC_NAME = re.compile(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*\.[a-z][a-z0-9-]*\.?")
_INSIDE_NAMES = ("localhost", "local", "internal", "lan", "home.arpa")


def reads_as_public(url: str) -> bool:
    """Whether the host of *url* is written like one of the internet, for who cannot ask :func:`assert_safe_url`.

    Nothing is looked up, so a name that leads inside passes. A host in any
    other writing does not, such as 127.1 or one with an escaped letter,
    because programs read these in different ways.
    """
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    if re.fullmatch(r"\d+(?:\.\d+){3}", host):
        return _non_public_kind(host) is None
    return _PUBLIC_NAME.fullmatch(host) is not None and not f".{host.rstrip('.')}".endswith(
        tuple(f".{name}" for name in _INSIDE_NAMES)
    )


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
