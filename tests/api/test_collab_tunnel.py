# tests/api/test_collab_tunnel.py
import asyncio
import os
import time
import queue
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.api import collab_runtime_routes
from bionodulo.api.collab_runtime_routes import _resolve_cloudflared

FIRST_URL = "https://first-light.trycloudflare.com"
SECOND_URL = "https://second-wind.trycloudflare.com"


def test_prefers_env_binary(tmp_path, monkeypatch):
    fake = tmp_path / "cloudflared"
    fake.write_text("#!/bin/sh\n")
    os.chmod(fake, 0o755)
    monkeypatch.setenv("BIONODULO_CLOUDFLARED", str(fake))
    assert _resolve_cloudflared() == str(fake)

def test_falls_back_to_path(monkeypatch):
    monkeypatch.delenv("BIONODULO_CLOUDFLARED", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/cloudflared" if name == "cloudflared" else None)
    assert _resolve_cloudflared() == "/usr/bin/cloudflared"


class _FakeCloudflared:
    """A cloudflared quick-tunnel process that reports its address when the test says so."""

    stdout = None

    def __init__(self) -> None:
        self.returncode: int | None = None
        self._loop = asyncio.get_running_loop()
        self.stderr = asyncio.StreamReader()

    def report(self, url: str) -> None:
        line = f"INF |  {url}  |\n".encode()
        self._loop.call_soon_threadsafe(self.stderr.feed_data, line)

    def die(self) -> None:
        self.returncode = 1

    def terminate(self) -> None:
        self.returncode = 0

    def kill(self) -> None:
        self.returncode = -9

    async def wait(self) -> int:
        return self.returncode or 0


@pytest.fixture
def app_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[tuple[Any, TestClient]]:
    import bionodulo.collab.auth as auth
    import server

    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_PUBLIC_URL", "BIONODULO_CLOUDFLARED"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-collab-tunnel-restart-32bytes")
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)
    app = server.create_app()
    with TestClient(app) as client:
        app.state.settings_manager.set("bionodulo.collab.enabled", True)
        yield app, client


@pytest.fixture
def spawned(monkeypatch: pytest.MonkeyPatch) -> "queue.Queue[_FakeCloudflared]":
    """Every cloudflared the app starts, as a fake; nothing real is launched."""
    processes: queue.Queue[_FakeCloudflared] = queue.Queue()

    async def start(*args: str, **_kwargs: Any) -> _FakeCloudflared:
        assert args[1:3] == ("tunnel", "--url")
        process = _FakeCloudflared()
        processes.put(process)
        return process

    monkeypatch.setattr(collab_runtime_routes, "_resolve_cloudflared", lambda: "cloudflared")
    monkeypatch.setattr(collab_runtime_routes.asyncio, "create_subprocess_exec", start)
    return processes


def _host(client: TestClient) -> dict[str, str]:
    token = client.post("/api/auth/token", json={"name": "Host"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _room_url(client: TestClient, host: dict[str, str], workflow_id: str) -> str | None:
    response = client.post("/api/collab/rooms", headers=host, json={"workflow_id": workflow_id, "role": "editor"})
    assert response.status_code == 200, response.text
    return response.json()["public_url"]


def _start_tunnel(
    client: TestClient, host: dict[str, str], spawned: "queue.Queue[_FakeCloudflared]", url: str,
) -> tuple[Any, _FakeCloudflared]:
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(client.post, "/api/collab/tunnel", headers=host)
        process = spawned.get(timeout=10)
        process.report(url)
        return pending.result(timeout=30), process


def test_a_room_shared_while_the_tunnel_starts_does_not_hide_its_later_death(
    app_client: tuple[Any, TestClient], spawned: "queue.Queue[_FakeCloudflared]",
) -> None:
    app, client = app_client
    host = _host(client)

    with ThreadPoolExecutor(1) as pool:
        starting = pool.submit(client.post, "/api/collab/tunnel", headers=host)
        process = spawned.get(timeout=10)
        # The host shares another workflow before cloudflared has printed its address.
        assert _room_url(client, host, "wf-early") is None
        assert app.state.collab_tunnel_provider == "cloudflare"
        assert app.state.collab_tunnel_process is process
        process.report(FIRST_URL)
        first = starting.result(timeout=30)
    assert first.status_code == 200, first.text
    assert first.json()["public_url"] == FIRST_URL
    assert _room_url(client, host, "wf-live") == FIRST_URL

    process.die()
    assert _room_url(client, host, "wf-after") is None
    second, replacement = _start_tunnel(client, host, spawned, SECOND_URL)

    assert replacement is not process
    assert second.status_code == 200, second.text
    assert second.json()["public_url"] == SECOND_URL
    assert second.json()["provider"] == "cloudflare"
    assert _room_url(client, host, "wf-after") == SECOND_URL
    assert spawned.empty()


def test_a_live_tunnel_is_reused_instead_of_started_again(
    app_client: tuple[Any, TestClient], spawned: "queue.Queue[_FakeCloudflared]",
) -> None:
    _app, client = app_client
    host = _host(client)
    first, _process = _start_tunnel(client, host, spawned, FIRST_URL)
    assert first.json()["public_url"] == FIRST_URL

    again = client.post("/api/collab/tunnel", headers=host)

    assert again.status_code == 200
    assert again.json()["public_url"] == FIRST_URL
    assert again.json()["provider"] == "cloudflare"
    assert spawned.empty()


def test_two_starts_at_once_share_one_cloudflared(
    app_client: tuple[Any, TestClient], spawned: "queue.Queue[_FakeCloudflared]",
) -> None:
    app, client = app_client
    host = _host(client)

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(client.post, "/api/collab/tunnel", headers=host)
        process = spawned.get(timeout=10)
        # A second tab asks while the first start still waits for the address.
        second = pool.submit(client.post, "/api/collab/tunnel", headers=host)
        with pytest.raises(queue.Empty):
            spawned.get(timeout=1)
        process.report(FIRST_URL)
        answers = [first.result(timeout=30), second.result(timeout=30)]

    assert [answer.status_code for answer in answers] == [200, 200]
    assert [answer.json()["public_url"] for answer in answers] == [FIRST_URL, FIRST_URL]
    assert app.state.collab_tunnel_process is process
    assert spawned.empty()


def test_the_address_of_a_dead_tunnel_is_not_trusted_while_its_replacement_starts(
    app_client: tuple[Any, TestClient], spawned: "queue.Queue[_FakeCloudflared]",
) -> None:
    app, client = app_client
    host = _host(client)
    _start_tunnel(client, host, spawned, FIRST_URL)
    assert app.state.collab_tunnel_url == FIRST_URL
    app.state.collab_tunnel_process.die()

    with ThreadPoolExecutor(1) as pool:
        starting = pool.submit(client.post, "/api/collab/tunnel", headers=host)
        replacement = spawned.get(timeout=10)
        assert app.state.collab_tunnel_url is None
        replacement.report(SECOND_URL)
        assert starting.result(timeout=30).json()["public_url"] == SECOND_URL
    assert app.state.collab_tunnel_url == SECOND_URL


# A stand-in for cloudflared: it prints its address, then keeps logging far
# more than a pipe holds on both streams, and leaves a mark once all of it
# was written, which it can only do while someone reads its pipes.
_CHATTY_CLOUDFLARED = """
import pathlib, sys
sys.stderr.write("INF |  https://chatty-tunnel.trycloudflare.com  |\\n")
sys.stderr.flush()
line = "x" * 1023 + "\\n"
for _ in range(1024):
    sys.stderr.write(line)
    sys.stdout.write(line)
sys.stderr.flush()
sys.stdout.flush()
pathlib.Path(sys.argv[1]).write_text("written", encoding="utf-8")
"""


def test_cloudflared_can_keep_logging_after_it_reported_its_address(
    app_client: tuple[Any, TestClient], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    import sys

    _app, client = app_client
    script = tmp_path / "chatty_cloudflared.py"
    script.write_text(_CHATTY_CLOUDFLARED, encoding="utf-8")
    marker = tmp_path / "all-written"
    real_start = asyncio.create_subprocess_exec

    async def start(*args: str, **kwargs: Any) -> Any:
        assert args[1:3] == ("tunnel", "--url")
        return await real_start(sys.executable, str(script), str(marker), **kwargs)

    monkeypatch.setattr(collab_runtime_routes, "_resolve_cloudflared", lambda: "cloudflared")
    monkeypatch.setattr(collab_runtime_routes.asyncio, "create_subprocess_exec", start)

    response = client.post("/api/collab/tunnel", headers=_host(client))

    assert response.status_code == 200, response.text
    assert response.json()["public_url"] == "https://chatty-tunnel.trycloudflare.com"
    deadline = time.monotonic() + 20
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert marker.read_text(encoding="utf-8") == "written"
