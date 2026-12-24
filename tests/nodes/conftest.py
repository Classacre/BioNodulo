"""Tool node tests never reach the network: a tool that is not installed must not turn a test into a download."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterator
from typing import Any

import pytest


def _stays_here(host: Any) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if host in (None, "", "localhost"):
        return True
    try:
        return ipaddress.ip_address(str(host)).is_loopback
    except ValueError:
        return False


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Refuse every look-up and connection that leaves this machine, and fail the test that tried.

    The failure is reported at the end of the test as well, because a node
    may catch the refusal and report it as an error the test expects.
    """
    tried: list[str] = []

    def refuse(target: Any) -> OSError:
        tried.append(str(target))
        return OSError(f"tests under tests/nodes may not use the network: {target}")

    connect, connect_ex, look_up = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def guarded_connect(self: socket.socket, address: Any) -> None:
        if isinstance(address, tuple) and not _stays_here(address[0]):
            raise refuse(address)
        connect(self, address)

    def guarded_connect_ex(self: socket.socket, address: Any) -> int:
        if isinstance(address, tuple) and not _stays_here(address[0]):
            raise refuse(address)
        return connect_ex(self, address)

    def guarded_look_up(host: Any, *args: Any, **kwargs: Any) -> Any:
        # Names nobody can register: what a name server would answer, without asking one.
        if str(host).endswith((".test", ".example", ".invalid")):
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        if not _stays_here(host):
            raise refuse(host)
        return look_up(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_look_up)
    yield
    if tried:
        pytest.fail(f"the test tried to reach {', '.join(dict.fromkeys(tried))}; give the node a stand-in", pytrace=False)
