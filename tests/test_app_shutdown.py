"""What the app cleans up when it stops, whatever fails on the way."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI

import server
from bionodulo.collab import yjs_native_handler


class _Tunnel:
    """A tunnel process; ``gone`` makes it one that ended without anybody collecting its exit code."""

    def __init__(self, stopped: list[str], *, gone: bool = False) -> None:
        self.returncode: int | None = None
        self._stopped = stopped
        self._gone = gone

    def terminate(self) -> None:
        if self._gone:
            raise ProcessLookupError()
        self._stopped.append("tunnel")
        self.returncode = 0

    def kill(self) -> None:
        if self._gone:
            raise ProcessLookupError()

    async def wait(self) -> int | None:
        return self.returncode


@pytest.fixture
def stopped(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The names of what was cleaned up, in order."""
    names: list[str] = []

    async def stop_rooms() -> None:
        names.append("shared rooms")

    monkeypatch.setattr(yjs_native_handler, "stop_room_cache_cleanup", stop_rooms)
    return names


def _app(stopped: list[str], **state: Any) -> FastAPI:
    async def installer_shutdown() -> None:
        stopped.append("installer")

    app = FastAPI()
    app.state.cloud_settings = SimpleNamespace(editor_mode=False)
    app.state.cloud_transfers = SimpleNamespace(shutdown=lambda: stopped.append("archives"))
    app.state.dependency_installer = SimpleNamespace(shutdown=installer_shutdown)
    app.state.collab_tunnel_output = SimpleNamespace(cancel=lambda: stopped.append("tunnel output"))
    app.state.collab_tunnel_process = _Tunnel(stopped)
    for name, value in state.items():
        setattr(app.state, name, value)
    return app


@pytest.mark.asyncio
async def test_a_run_queue_that_fails_to_stop_does_not_skip_the_rest(
    stopped: list[str], caplog: pytest.LogCaptureFixture,
) -> None:
    async def failing_shutdown() -> None:
        raise RuntimeError("the cache is locked")

    app = _app(stopped, run_queue=SimpleNamespace(shutdown=failing_shutdown))

    with caplog.at_level(logging.WARNING, logger=server.logger.name):
        async with server._app_lifespan(app):
            assert stopped == []

    assert stopped == ["archives", "installer", "tunnel output", "tunnel", "shared rooms"]
    assert [record.levelno for record in caplog.records] == [logging.ERROR]
    assert "run queue" in caplog.text and "the cache is locked" in caplog.text


@pytest.mark.asyncio
async def test_a_tunnel_that_is_already_gone_does_not_skip_the_shared_rooms(
    stopped: list[str], caplog: pytest.LogCaptureFixture,
) -> None:
    app = _app(stopped, collab_tunnel_process=_Tunnel(stopped, gone=True))

    with caplog.at_level(logging.WARNING, logger=server.logger.name):
        async with server._app_lifespan(app):
            pass

    assert stopped == ["archives", "installer", "tunnel output", "shared rooms"]
    assert "tunnel" in caplog.text
