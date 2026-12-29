"""EDITOR_SURFACE is the shared editor's allowlist, and every row of it is a route the editor serves."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bionodulo.api.editor_policy import editor_route, is_editor_allowed
from bionodulo.contract.editor_surface import EDITOR_SURFACE, EditorMethod, RouteMatch

# The built editor's page: served only when web/dist exists.
SHELL = {"/"}


@pytest.fixture
def editor_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_PROXY_SECRET", "editor-test-secret")
    from server import create_app

    with TestClient(create_app(), headers={"X-Bionodulo-Session": "editor-test-secret"}) as client:
        yield client


def test_every_surface_row_is_a_route_the_editor_serves(editor_client: TestClient) -> None:
    from starlette.routing import Match

    # The editor's catch-all answers every path once it is built; it serves no API.
    routes = [route for route in editor_client.app.router.routes if getattr(route, "path", "") != "/{path:path}"]

    def served(method: str, path: str) -> bool:
        scope = {"type": "http", "method": method, "path": path, "root_path": ""}
        return any(route.matches(scope)[0] is Match.FULL for route in routes)

    for row in EDITOR_SURFACE:
        if row.path in SHELL:
            continue
        assert served(row.method.value, row.path), (row.method, row.path)


def test_surface_rows_are_unambiguous() -> None:
    keys = [(row.method, row.path, row.match) for row in EDITOR_SURFACE]
    assert len(keys) == len(set(keys))
    # The first matching row decides, so an exact row must come before the
    # prefix row of the same path that would also match it.
    for index, row in enumerate(EDITOR_SURFACE):
        if row.match is RouteMatch.EXACT:
            earlier_prefix = [
                other for other in EDITOR_SURFACE[:index]
                if other.method is row.method and other.match is RouteMatch.PREFIX and other.path == row.path
            ]
            assert not earlier_prefix, row
    for row in EDITOR_SURFACE:
        assert row.path.startswith("/") and (row.path == "/" or not row.path.endswith("/")), row.path
        # Signed-out visitors only read; writes and the assistant need an account.
        assert not row.anonymous or row.method is EditorMethod.GET, row
        assert row.match is RouteMatch.EXACT or row.method is EditorMethod.GET, row


# Requests the shared editor answered before its allowlist moved into the
# contract, and requests it refused; both lists must keep behaving that way.
# The editor's scripts are refused: the shared editor's image has no web build,
# and the hosted editor loads them from the website.
ALLOWED = [
    ("GET", "/"), ("HEAD", "/"), ("GET", "/api/health"),
    ("HEAD", "/api/health"), ("GET", "/api/health/"), ("GET", "/api/config"), ("GET", "/api/ai/skills"),
    ("GET", "/api/registry/nodes"), ("GET", "/api/object_info"), ("GET", "/api/object_info/fastqc"),
    ("GET", "/api/object_info/biotools_0123456789abcdef0123456789abcdef"), ("GET", "/api/workflow_templates"),
    ("GET", "/api/workflow_templates/rna_seq_pipeline.json"), ("POST", "/api/workflow/validate"),
    ("POST", "/api/workflow/import"), ("POST", "/api/workflow/export"), ("POST", "/api/manager/diagnose"),
    ("POST", "/api/manager/resolve"), ("POST", "/api/ai/chat/stream"),
]
REFUSED = [
    ("POST", "/"), ("GET", "/api/object_infox"), ("POST", "/api/object_info"), ("DELETE", "/api/object_info"),
    ("GET", "/api/workflow/validate"), ("PUT", "/api/workflow/validate"), ("GET", "/api/registry/nodes/private"),
    ("POST", "/api/registry/nodes"), ("GET", "/api/host_status"), ("GET", "/api/settings"), ("POST", "/api/runs"),
    ("GET", "/api/queue"), ("GET", "/api/workspace/files"), ("GET", "/api/workspace/download"),
    ("PUT", "/api/workspace/file"),
    ("POST", "/api/collab/rooms"), ("POST", "/api/ai/chat"), ("GET", "/api/i18n"), ("GET", "/api/docs/start"),
    ("GET", "/api/examples/workflows/example.json"), ("POST", "/api/workflow/extract"), ("OPTIONS", "/api/health"),
    ("GET", "/ws"), ("PATCH", "/api/config"), ("GET", "/assets/index-abc123.js"),
]


@pytest.mark.parametrize(("method", "path"), ALLOWED)
def test_allowed_requests_stay_allowed(method: str, path: str) -> None:
    assert is_editor_allowed(path, method)
    assert editor_route(path, method) is not None


@pytest.mark.parametrize(("method", "path"), REFUSED)
def test_refused_requests_stay_refused(method: str, path: str) -> None:
    assert not is_editor_allowed(path, method)


def test_the_running_editor_refuses_what_the_surface_does_not_list(editor_client: TestClient) -> None:
    for method, path in REFUSED:
        if path == "/ws":
            continue
        assert editor_client.request(method, path).status_code == 403, (method, path)
    for method, path in ALLOWED:
        if path == "/":
            continue
        assert editor_client.request(method, path, json={}).status_code != 403, (method, path)


def test_object_info_is_anonymous_only_as_the_whole_catalogue() -> None:
    assert editor_route("/api/object_info", "GET").anonymous  # type: ignore[union-attr]
    assert not editor_route("/api/object_info/fastqc", "GET").anonymous  # type: ignore[union-attr]
    assert editor_route("/api/workflow_templates/rna_seq_pipeline.json", "GET").anonymous  # type: ignore[union-attr]
    assert editor_route("/api/ai/chat/stream", "POST").mcp_scope is None  # type: ignore[union-attr]
