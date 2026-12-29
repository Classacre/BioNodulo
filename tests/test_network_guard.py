"""No Python code of a test reaches another machine (tests/support/network_guard.py)."""

from __future__ import annotations

import asyncio
import socket
import urllib.request
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest

from tests.support.network_guard import NETWORK

# An address set aside for documentation: nothing is there.
ELSEWHERE = "192.0.2.1"


@pytest.fixture
def tried() -> Iterator[list[str]]:
    """What the guard refused; taken off its list, so that this test does not fail for it."""
    yield NETWORK.tried
    NETWORK.tried.clear()


def _udp() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.sendto(b"x", (ELSEWHERE, 9))


def _connect_ex() -> None:
    with socket.socket() as client:
        client.connect_ex((ELSEWHERE, 9))


async def _open(host: str, port: int = 9) -> None:
    _reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 20)
    writer.close()


def _urllib() -> None:
    urllib.request.build_opener(urllib.request.ProxyHandler({})).open("http://example.org/", timeout=5)


async def _httpx(url: str) -> None:
    async with httpx.AsyncClient(trust_env=False) as client:
        await client.get(url)


WAYS: dict[str, tuple[Callable[[], Any], str]] = {
    "look a name up": (lambda: socket.getaddrinfo("example.org", 80), "example.org"),
    "look a name up the old way": (lambda: socket.gethostbyname("example.org"), "example.org"),
    "ask for the name of an address": (lambda: socket.getnameinfo((ELSEWHERE, 9), 0), f"('{ELSEWHERE}', 9)"),
    "connect to an address": (lambda: socket.create_connection((ELSEWHERE, 9), 5), f"('{ELSEWHERE}', 9)"),
    "connect and ask for the error": (_connect_ex, f"('{ELSEWHERE}', 9)"),
    "send a packet": (_udp, f"('{ELSEWHERE}', 9)"),
    "urllib": (_urllib, "example.org"),
    "asyncio, a name": (lambda: asyncio.run(_open("example.org")), "example.org"),
    "asyncio, an address": (lambda: asyncio.run(_open(ELSEWHERE)), f"('{ELSEWHERE}', 9)"),
    "httpx": (lambda: asyncio.run(_httpx(f"http://{ELSEWHERE}:9/")), f"('{ELSEWHERE}', 9)"),
}


@pytest.mark.parametrize("way", WAYS)
def test_another_machine_is_refused_and_noted(way: str, tried: list[str]) -> None:
    reach, target = WAYS[way]

    # OSError itself, or what a client makes of it.
    with pytest.raises((OSError, httpx.ConnectError)):
        reach()

    assert tried == [target]


def test_this_machine_and_names_nobody_has_need_no_network() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        socket.create_connection(("localhost", port), 20).close()
        asyncio.run(_open("127.0.0.1", port))
    assert socket.getaddrinfo(ELSEWHERE, 9)[0][4][0] == ELSEWHERE
    with pytest.raises(socket.gaierror):
        socket.getaddrinfo("api.example.test", 443)

    assert NETWORK.tried == []


@pytest.mark.optin
def test_a_test_marked_optin_is_let_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing is asked here either: only what the guard would say is looked at."""
    NETWORK.check_connection((ELSEWHERE, 9))
    NETWORK.check_look_up("example.org")
    monkeypatch.setattr(NETWORK, "open", False)
    with pytest.raises(OSError, match="tests may not use the network: example.org"):
        NETWORK.check_look_up("example.org")
    NETWORK.tried.clear()
