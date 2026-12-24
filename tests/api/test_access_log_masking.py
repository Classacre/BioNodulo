"""uvicorn's request lines never carry a credential from the query string."""

from __future__ import annotations

import io
import logging
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import uvicorn
from uvicorn.logging import AccessFormatter, DefaultFormatter
from websockets.sync.client import connect

from bionodulo.api.log_masking import (
    REQUEST_LOGGERS,
    QuerySecretFilter,
    install_request_log_masking,
    mask_query_secrets,
)

TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyIn0.c2lnbmF0dXJl"


@pytest.fixture
def captured() -> Iterator[dict[str, io.StringIO]]:
    """uvicorn's own formatters on its request loggers, as its default log config sets them up."""
    streams: dict[str, io.StringIO] = {}
    handlers: list[tuple[logging.Logger, logging.Handler, int]] = []
    for name, formatter in (
        ("uvicorn.error", DefaultFormatter("%(levelprefix)s %(message)s", use_colors=False)),
        ("uvicorn.access", AccessFormatter('%(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False)),
    ):
        logger = logging.getLogger(name)
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(formatter)
        handlers.append((logger, handler, logger.level))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        streams[name] = stream
    try:
        yield streams
    finally:
        for logger, handler, level in handlers:
            logger.removeHandler(handler)
            logger.setLevel(level)


def test_masks_every_credential_parameter_and_keeps_the_rest() -> None:
    line = f"/api/auth/callback?state=s1&code=c0de&next=%2F&Access_Token={TOKEN}&refresh_token=r1&id_token=i1&sig=g1&signature=n1&page=2"
    masked = mask_query_secrets(line)
    for secret in ("c0de", TOKEN, "r1", "i1", "g1", "n1"):
        assert secret not in masked
    assert masked == (
        "/api/auth/callback?state=s1&code=***&next=%2F&Access_Token=***&refresh_token=***"
        "&id_token=***&sig=***&signature=***&page=2"
    )


def test_leaves_lines_without_a_credential_alone() -> None:
    for line in (
        '127.0.0.1:5000 - "GET /api/runs?status=running&limit=20 HTTP/1.1" 200',
        '127.0.0.1:5000 - "WebSocket /ws" [accepted]',
        "token_count=5 and /api/files?name=token.txt",
        "Uvicorn running on http://127.0.0.1:8188 (Press CTRL+C to quit)",
    ):
        assert mask_query_secrets(line) == line


def test_the_uvicorn_websocket_line_loses_its_token(captured: dict[str, io.StringIO]) -> None:
    install_request_log_masking()
    # websockets_impl.py, wsproto_impl.py and websockets_sansio_impl.py log
    # the handshake exactly like this, with the path and its query string.
    logging.getLogger("uvicorn.error").info(
        '%s - "WebSocket %s" [accepted]', "127.0.0.1:5000", f"/ws?token={TOKEN}"
    )
    logging.getLogger("uvicorn.error").info('%s - "WebSocket %s" 403', "127.0.0.1:5000", f"/ws?token={TOKEN}")

    text = captured["uvicorn.error"].getvalue()
    assert TOKEN not in text
    assert text.splitlines() == [
        'INFO:     127.0.0.1:5000 - "WebSocket /ws?token=***" [accepted]',
        'INFO:     127.0.0.1:5000 - "WebSocket /ws?token=***" 403',
    ]


def test_the_uvicorn_access_line_loses_its_token(captured: dict[str, io.StringIO]) -> None:
    install_request_log_masking()
    # h11_impl.py and httptools_impl.py: the access formatter builds the
    # request line from these arguments, not from the message.
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d', "127.0.0.1:5000", "GET", f"/api/collab/join?token={TOKEN}&room=r1", "1.1", 200
    )

    line = captured["uvicorn.access"].getvalue().strip()
    assert TOKEN not in line
    assert line.endswith('"GET /api/collab/join?token=***&room=r1 HTTP/1.1" 200 OK')


def test_installing_twice_adds_one_filter() -> None:
    install_request_log_masking()
    install_request_log_masking()
    for name in REQUEST_LOGGERS:
        assert sum(isinstance(f, QuerySecretFilter) for f in logging.getLogger(name).filters) == 1


def test_a_real_server_built_by_create_app_logs_no_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, captured: dict[str, io.StringIO]
) -> None:
    import server

    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_ALLOWED_HOSTS", "BIONODULO_CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    for name in REQUEST_LOGGERS:
        for existing in [f for f in logging.getLogger(name).filters if isinstance(f, QuerySecretFilter)]:
            logging.getLogger(name).removeFilter(existing)

    app = server.create_app()

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    # log_config=None keeps the test process's logging as it is; the levels
    # and the access log are set as a normal start sets them.
    uv = uvicorn.Server(uvicorn.Config(app, log_config=None, log_level="info"))
    thread = threading.Thread(target=uv.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 30
        while not uv.started:
            assert time.monotonic() < deadline, "uvicorn did not start"
            time.sleep(0.05)
        base = f"127.0.0.1:{port}"
        try:
            with connect(f"ws://{base}/ws?token={TOKEN}", open_timeout=10):
                pass
        except Exception:
            # Accepted or refused, the handshake is logged with its path.
            pass
        httpx.get(f"http://{base}/api/health?token={TOKEN}", timeout=10)
    finally:
        # The test needs the log lines, not a graceful shutdown, which waits
        # for the event socket's handler.
        uv.should_exit = True
        uv.force_exit = True
        thread.join(timeout=30)
        sock.close()

    error_log = captured["uvicorn.error"].getvalue()
    access_log = captured["uvicorn.access"].getvalue()
    assert '"WebSocket /ws?token=***"' in error_log, error_log
    assert '"GET /api/health?token=*** HTTP/1.1" 200' in access_log, access_log
    assert TOKEN not in error_log + access_log


def test_no_log_of_the_app_holds_the_authorization_header(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Every request of the editor carries the person's sign-in; the assistant's is passed on to the website."""
    from fastapi.testclient import TestClient

    import server
    from bionodulo.api import ai_routes

    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_ALLOWED_HOSTS", "BIONODULO_ACCOUNT_URL", "BIONODULO_CLOUD_API_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    passed_on: list[str] = []

    async def failing_chat(**kwargs: object) -> None:
        passed_on.append(str(kwargs["api_key"]))
        raise RuntimeError("the website is unreachable")

    monkeypatch.setattr(ai_routes, "chat_with_tools", failing_chat)
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with caplog.at_level(logging.DEBUG), TestClient(server.create_app()) as client:
        assert client.get("/api/config", headers=headers).status_code == 200
        answer = client.post("/api/ai/chat/stream", headers=headers, json={"message": "hello"})
        assert answer.status_code == 200 and '"type": "error"' in answer.text

    assert passed_on == [TOKEN]
    assert caplog.records and TOKEN not in caplog.text
    assert not any(TOKEN in str(record.args) for record in caplog.records)
