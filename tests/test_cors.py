"""The CORS policy of the server and of the CLI, and how the CLI starts the server.

Who may call the API from a browser: the loopback address the desktop app uses,
the cloud origin, and whatever an operator configures or overrides on the
command line. The last two cases pin how the CLI reaches the server at all,
because the policy only holds if the CLI starts the one app the factory builds.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from server import create_app


def test_loopback_and_cloud_allowed(monkeypatch, tmp_path):
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_CORS_ORIGINS", "https://cloud.bionodulo.com")
    monkeypatch.setenv("BIONODULO_CORS_ALLOW_LOOPBACK", "1")
    app = create_app()
    client = TestClient(app)
    r = client.options("/api/config", headers={
        "Origin": "http://127.0.0.1:53211",
        "Access-Control-Request-Method": "GET",
    })
    assert r.headers.get("access-control-allow-origin") == "http://127.0.0.1:53211"


@pytest.mark.parametrize(
    ("configured_origins", "cli_origins", "allowed_origin"),
    [
        (None, None, "http://localhost:8000"),
        ("https://configured.example", None, "https://configured.example"),
        ("https://configured.example", "https://override.example", "https://override.example"),
        (None, "*", "https://untrusted.example"),
    ],
)
def test_cli_cors_policy(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    configured_origins: str | None,
    cli_origins: str | None,
    allowed_origin: str,
) -> None:
    from bionodulo import cli

    # Record the original value even when the CLI adds the variable itself.
    monkeypatch.setenv("BIONODULO_CORS_ORIGINS", "")
    if configured_origins is None:
        monkeypatch.delenv("BIONODULO_CORS_ORIGINS", raising=False)
    else:
        monkeypatch.setenv("BIONODULO_CORS_ORIGINS", configured_origins)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_HOST", "127.0.0.1")
    monkeypatch.setenv("BIONODULO_PORT", "8000")
    monkeypatch.delenv("BIONODULO_CORS_ALLOW_LOOPBACK", raising=False)
    arguments = ["main.py", "--project-root", str(tmp_path)]
    if cli_origins is not None:
        arguments.extend(["--cors-origins", cli_origins])
    monkeypatch.setattr(sys, "argv", arguments)

    def verify_server_policy(*args: object, **kwargs: object) -> None:
        from server import create_app

        with TestClient(create_app()) as client:
            allowed = client.options(
                "/api/config",
                headers={"Origin": allowed_origin, "Access-Control-Request-Method": "POST"},
            )
            assert allowed.status_code == 200
            if cli_origins == "*":
                assert allowed.headers["access-control-allow-origin"] == "*"
            else:
                blocked = client.options(
                    "/api/runs",
                    headers={"Origin": "https://untrusted.example", "Access-Control-Request-Method": "POST"},
                )
                assert blocked.status_code == 400
                assert "access-control-allow-origin" not in blocked.headers

    monkeypatch.setattr(cli.uvicorn, "run", verify_server_policy)
    cli.main()


def test_main_py_starts_the_cli() -> None:
    import main
    from bionodulo import cli

    assert main.main is cli.main


def test_cli_starts_one_app_through_the_factory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from bionodulo import cli

    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
    for name in ("BIONODULO_ROOT", "BIONODULO_HOST", "BIONODULO_PORT"):
        monkeypatch.setenv(name, "")  # restored after the CLI exports its own
    monkeypatch.setattr(sys, "argv", ["bionodulo", "--project-root", str(tmp_path), "--port", "8123"])
    monkeypatch.setattr(cli.uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))

    cli.main()

    [(args, kwargs)] = calls
    assert args == ("server:create_app",)
    assert kwargs["factory"] is True
    assert kwargs["port"] == 8123
    assert kwargs["reload"] is False
    assert os.environ["BIONODULO_ROOT"] == str(tmp_path.resolve())
