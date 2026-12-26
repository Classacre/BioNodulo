"""Keeps every test on this machine: Python code can neither look up a host name elsewhere nor connect to one.

``tests/conftest.py`` installs the guard before anything is collected, so it
also holds while test modules are imported and fixtures of any scope run. A
test marked ``optin`` is let out. A program that a test starts is not covered.

A plain address is answered at the look-up, which asks nobody, and refused
when something connects to it. A name that nobody can register (``.test``,
``.example``, ``.invalid``) is unknown, as a name server would say.
"""

from __future__ import annotations

import ipaddress
import socket
import sys
from typing import Any

_NOBODY_HAS = (".test", ".example", ".invalid")


def _as_text(host: Any) -> str:
    return host.decode("ascii", "replace") if isinstance(host, bytes) else str(host)


def _address(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


class NetworkGuard:
    """What was refused since the last :meth:`start`, and whether anything is refused at all."""

    def __init__(self) -> None:
        self.open = False
        self.tried: list[str] = []
        self._own_names = {"localhost", socket.gethostname().lower()}

    def start(self, *, open_: bool) -> None:
        """Begin a test: forget what the one before it tried."""
        self.open = open_
        self.tried = []

    def _refusal(self, target: Any) -> OSError:
        self.tried.append(str(target))
        return OSError(f"tests may not use the network: {target}")

    def _is_here(self, host: Any) -> bool:
        if host in (None, "", b"") or _as_text(host).lower() in self._own_names:
            return True
        address = _address(_as_text(host))
        return address is not None and (address.is_loopback or address.is_unspecified)

    def check_connection(self, address: Any) -> None:
        """Raise unless *address* is one of this machine, or no internet address at all."""
        if not self.open and isinstance(address, tuple) and address and not self._is_here(address[0]):
            raise self._refusal(address)

    def check_look_up(self, host: Any) -> None:
        """Raise unless *host* can be answered without asking another machine."""
        if self.open or self._is_here(host) or _address(_as_text(host)) is not None:
            return
        if _as_text(host).lower().rstrip(".").endswith(_NOBODY_HAS):
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        raise self._refusal(host)

    def install(self) -> None:
        """Put the checks in front of every way the standard library has to look a name up or to send something."""

        def before(owner: Any, name: str, check: Any) -> None:
            original = getattr(owner, name)

            def guarded(*args: Any, **kwargs: Any) -> Any:
                check(*args, **kwargs)
                return original(*args, **kwargs)

            setattr(owner, name, guarded)

        before(socket, "getaddrinfo", lambda host, *_args, **_kwargs: self.check_look_up(host))
        for name in ("gethostbyname", "gethostbyname_ex", "gethostbyaddr"):
            before(socket, name, self.check_look_up)
        before(socket, "getnameinfo", lambda address, _flags: self.check_connection(address))
        for name in ("connect", "connect_ex"):
            before(socket.socket, name, lambda _socket, address: self.check_connection(address))
        for name in ("sendto", "sendmsg"):
            if hasattr(socket.socket, name):
                before(socket.socket, name, lambda _socket, *args: self.check_connection(args[-1]))
        if sys.platform == "win32":
            # The event loop of Windows hands the socket to the system itself.
            from asyncio.windows_events import IocpProactor

            before(IocpProactor, "connect", lambda _proactor, _socket, address: self.check_connection(address))
            before(
                IocpProactor, "sendto", lambda _proactor, _socket, _data, _flags=0, addr=None: self.check_connection(addr)
            )


NETWORK = NetworkGuard()
