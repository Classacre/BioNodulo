"""Which website the editor asks for a person's cloud account, and which pages are told."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.ai import hosted
from bionodulo.core.config import CloudSettings, website_address

DEFAULT = "https://bionodulo.com"
PREVIEW = "https://preview.example"
OWN_PAGES = ("http://127.0.0.1:8300", "http://localhost:8000", "http://localhost")
OTHER_PAGES = ("http://192.168.1.5:8000", "https://lab.example", "http://[::1]:8000", "http://testserver")
TUNNEL_URL = "https://quiet-river.trycloudflare.com"

REFUSED = (
    "http://preview.example",
    "ftp://x",
    "preview.example",
    "https://",
    "https://user:pw@preview.example",
    "https://user@preview.example",
    "https://preview.example/path",
    "https://preview.example?x=1",
    "https://preview.example?",
    "https://preview.example#x",
    "https://preview.example#",
    "https://preview .example",
    "https://pre\nview.example",
    "https://pre\tview.example",
    "https://preview.example\\@other.example",
    "https://preview.example:99999",
    "https://preview.example:0",
    "https://preview.example:x",
    "https://preview..example",
    "https://.example",
    "https://prevıew.example",
    "https://[::2]",
    "https://[::1]x",
    "http://localhost.example",
    "http://127.0.0.1.example",
    "//preview.example",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in (
        "EDITOR_MODE", "PROXY_SECRET", "PUBLIC_URL", "ALLOWED_HOSTS", "ACCOUNT_URL", "CLOUD_API_URL", "HOSTED_AI",
        "CLERK_PUBLISHABLE_KEY", "OAUTH_CLIENT_ID", "OAUTH_AUTHORIZE_URL", "OAUTH_TOKEN_URL",
    ):
        monkeypatch.delenv(f"BIONODULO_{name}", raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))


def _app() -> Any:
    import server

    return server.create_app()


def _account_url(app: Any, page: str, headers: dict[str, str] | None = None) -> Any:
    # The name goes in as a header: the test client cannot take an IPv6 address apart.
    host = {"Host": page.partition("://")[2]}
    response = TestClient(app).get("/api/config", headers={**host, **(headers or {})})
    assert response.status_code == 200, response.text
    return response.json()["accountUrl"]


def test_a_page_opened_on_this_computer_is_told_the_website() -> None:
    app = _app()
    assert {page: _account_url(app, page) for page in OWN_PAGES} == dict.fromkeys(OWN_PAGES, DEFAULT)


def test_a_page_opened_under_another_name_is_not() -> None:
    app = _app()
    assert {page: _account_url(app, page) for page in OTHER_PAGES} == dict.fromkeys(OTHER_PAGES)


def test_a_proxy_that_rewrites_the_host_does_not_make_the_page_local() -> None:
    app = _app()
    page = "http://127.0.0.1:8300"
    assert _account_url(app, page, {"X-Forwarded-Host": "lab.example"}) is None
    assert _account_url(app, page, {"X-Forwarded-Host": "localhost:8300"}) == DEFAULT


@pytest.mark.parametrize("configured", [None, PREVIEW])
def test_a_guest_who_came_through_the_tunnel_is_never_told(
    monkeypatch: pytest.MonkeyPatch, configured: str | None,
) -> None:
    if configured:
        monkeypatch.setenv("BIONODULO_ACCOUNT_URL", configured)
    app = _app()
    app.state.collab_tunnel_process = object()
    app.state.collab_tunnel_url = TUNNEL_URL
    assert _account_url(app, TUNNEL_URL) is None
    assert _account_url(app, "http://127.0.0.1:8300", {"cf-connecting-ip": "203.0.113.7"}) is None
    # The host's own page is told, also while the tunnel is open.
    assert _account_url(app, "http://127.0.0.1:8300") == (configured or DEFAULT)


@pytest.mark.parametrize("configured", [None, PREVIEW, "http://preview.example"])
def test_the_hosted_editor_never_gets_one(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, configured: str | None,
) -> None:
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_PROXY_SECRET", "proxy-secret-of-this-test")
    if configured:
        monkeypatch.setenv("BIONODULO_ACCOUNT_URL", configured)
    with caplog.at_level(logging.ERROR):
        app = _app()
    assert [_account_url(app, page) for page in OWN_PAGES + OTHER_PAGES] == [None] * 7
    assert "BIONODULO_ACCOUNT_URL" not in caplog.text


def test_a_named_website_is_told_to_every_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_ACCOUNT_URL", f"{PREVIEW}/")
    app = _app()
    assert {_account_url(app, page) for page in OWN_PAGES + OTHER_PAGES} == {PREVIEW}


@pytest.mark.parametrize(("text", "address"), [
    ("https://preview.example", PREVIEW),
    ("  https://Preview.Example:443/ \n", PREVIEW),
    ("HTTPS://preview.example:8443", "https://preview.example:8443"),
    ("http://localhost:3000", "http://localhost:3000"),
    ("http://127.0.0.1:3000/", "http://127.0.0.1:3000"),
    ("http://[::1]:3000", "http://[::1]:3000"),
    ("http://localhost:80", "http://localhost"),
])
def test_an_accepted_address_is_rebuilt_from_its_parts(text: str, address: str) -> None:
    assert website_address(text) == address


@pytest.mark.parametrize("text", REFUSED)
def test_anything_else_is_refused(text: str) -> None:
    assert website_address(text) is None


@pytest.mark.parametrize("text", ["https://user:hunter2@preview.example", "http://preview.example"])
def test_a_refused_address_turns_the_cloud_part_off_and_is_not_repeated(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, text: str,
) -> None:
    monkeypatch.setenv("BIONODULO_ACCOUNT_URL", text)
    with caplog.at_level(logging.DEBUG):
        app = _app()
        assert {_account_url(app, page) for page in OWN_PAGES + OTHER_PAGES} == {None}
        assert not hosted.is_hosted_enabled()
    errors = [record.getMessage() for record in caplog.records if "BIONODULO_ACCOUNT_URL" in record.getMessage()]
    assert errors == [
        "BIONODULO_ACCOUNT_URL is not used: it has to be an https address without a path, such as "
        "https://bionodulo.com, or http://localhost:<port> for a test. Cloud accounts are off."
    ]
    assert text not in caplog.text and "hunter2" not in caplog.text


@pytest.mark.parametrize(("name", "value"), [
    ("BIONODULO_CLERK_PUBLISHABLE_KEY", "pk_test_x"),
    ("BIONODULO_OAUTH_TOKEN_URL", "https://other.clerk.accounts.dev/oauth/token"),
])
def test_another_sign_in_provider_needs_an_address_of_its_own(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str,
) -> None:
    monkeypatch.setenv(name, value)
    assert _account_url(_app(), OWN_PAGES[0]) is None
    monkeypatch.setenv("BIONODULO_ACCOUNT_URL", PREVIEW)
    assert _account_url(_app(), OWN_PAGES[0]) == PREVIEW


def test_settings_made_without_the_environment_name_no_website() -> None:
    assert CloudSettings().public_config(on_this_computer=True)["accountUrl"] is None


# --------------------------------------------------------------------------
# The assistant asks the same website
# --------------------------------------------------------------------------


@pytest.fixture
def assistant(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    def ask(account: str | None = None, cloud: str | None = None, editor: bool = False) -> tuple[str, bool]:
        for name, value in (
            ("BIONODULO_ACCOUNT_URL", account), ("BIONODULO_CLOUD_API_URL", cloud),
            ("BIONODULO_EDITOR_MODE", "1" if editor else None),
        ):
            if value is None:
                monkeypatch.delenv(name, raising=False)
            else:
                monkeypatch.setenv(name, value)
        return hosted.cloud_api_base(), hosted.is_hosted_enabled()

    yield ask


def test_the_assistant_asks_the_website_that_is_named(assistant: Any) -> None:
    assert assistant() == (hosted.DEFAULT_CLOUD_API, True)
    assert assistant(account=f"{PREVIEW}/") == (PREVIEW, True)
    assert assistant(account=PREVIEW, cloud="https://staging.example.com/") == ("https://staging.example.com", True)


def test_a_refused_address_never_sends_a_test_account_to_the_real_assistant(assistant: Any) -> None:
    assert assistant(account="http://preview.example")[1] is False
    assert assistant(account="http://preview.example", cloud="https://staging.example.com") == (
        "https://staging.example.com", True,
    )


@pytest.mark.parametrize("account", [PREVIEW, "http://preview.example"])
def test_the_hosted_editors_assistant_does_not_read_the_address(assistant: Any, account: str) -> None:
    assert assistant(account=account, editor=True) == (hosted.DEFAULT_CLOUD_API, True)
