"""A page a step wrote is shown on an origin of its own, never on the engine's.

Every preview answer except a PDF, and the run report, carries a sandbox
policy without ``allow-same-origin``. The browser then gives the page the
origin ``null``: CORS hides every answer of the API from it, and OriginGuard
refuses what it sends.
"""

from __future__ import annotations

import json
import mimetypes
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Response

HTML = "<!doctype html><title>r</title><script>document.title = self.origin</script>"
FILES: dict[str, bytes] = {
    "report.html": HTML.encode(),
    "page.xhtml": b'<html xmlns="http://www.w3.org/1999/xhtml"><body/></html>',
    "drawing.svg": b'<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>',
    "data.xml": b"<rows/>",
    "plot.png": b"\x89PNG\r\n\x1a\n0000",
    "table.csv": b"a,b\n1,2\n",
    "notes.txt": b"<script>1</script>",
    "unknown.zzz": b"<script>1</script>",
    "paper.pdf": b"%PDF-1.4\n%%EOF\n",
}
GRANTED = {
    "allow-scripts",
    "allow-forms",
    "allow-modals",
    "allow-popups",
    "allow-popups-to-escape-sandbox",
    "allow-downloads",
}


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    from server import create_app

    workspace = tmp_path / "ws"
    folder = workspace / "runs" / "r" / "n"
    folder.mkdir(parents=True)
    for name, content in FILES.items():
        (folder / name).write_bytes(content)
    metadata = {
        "run_id": "r",
        "status": "completed",
        "nodes": {"n": {"type": "debug", "status": "completed", "cache_key": "abc"}},
        "artifacts": [{"node_id": "n", "port": "out", "path": "x", "size": "<script>1</script>"}],
    }
    (workspace / "runs" / "r" / "run_metadata.json").write_text(json.dumps(metadata), encoding="utf-8")

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("BIONODULO_ROOT", str(workspace))
        for name in ("BIONODULO_CONFIG", "BIONODULO_CORS_ORIGINS", "BIONODULO_EDITOR_MODE"):
            patch.delenv(name, raising=False)
        with TestClient(create_app()) as made:
            yield made


def _preview(client: TestClient, name: str, headers: dict[str, str] | None = None) -> Response:
    return client.get("/api/previews/r/n", params={"path": f"runs/r/n/{name}"}, headers=headers or {})


def _assert_sandboxed(response: Response) -> None:
    assert response.headers["x-content-type-options"] == "nosniff"
    directive, *tokens = response.headers["content-security-policy"].split(" ")
    assert directive == "sandbox"
    assert set(tokens) == GRANTED
    assert "allow-same-origin" not in tokens
    assert not [token for token in tokens if token.startswith("allow-top-navigation")]


@pytest.mark.parametrize("name", [name for name in FILES if name != "paper.pdf"])
def test_a_preview_runs_on_an_origin_of_its_own(client: TestClient, name: str) -> None:
    response = _preview(client, name)

    assert response.status_code == 200
    _assert_sandboxed(response)
    assert response.content == FILES[name]
    # Any text that is no page is sent as plain text (test_results_are_visible.py). Windows
    # reads some of the other types from the registry, so none is written out here.
    expected = "text/plain" if name in {"table.csv", "notes.txt", "unknown.zzz"} else mimetypes.guess_type(name)[0]
    assert expected is not None
    assert response.headers["content-type"].startswith(expected)


def test_a_pdf_keeps_its_viewer(client: TestClient) -> None:
    response = _preview(client, "paper.pdf")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" not in response.headers
    assert response.content == FILES["paper.pdf"]


def test_a_part_of_a_preview_carries_the_same_headers(client: TestClient) -> None:
    response = _preview(client, "report.html", {"Range": "bytes=0-3"})

    assert response.status_code == 206
    assert response.content == HTML.encode()[:4]
    _assert_sandboxed(response)


@pytest.mark.parametrize("path", ["/api/settings", "/api/runs"])
def test_what_a_sandboxed_page_sends_is_refused(client: TestClient, path: str) -> None:
    response = client.post(path, json={}, headers={"Origin": "null"})

    assert response.status_code == 403


def test_a_sandboxed_page_cannot_read_an_answer(client: TestClient) -> None:
    response = client.get("/api/settings", headers={"Origin": "null"})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


def test_the_run_report_is_sandboxed_and_shows_a_size_as_text(client: TestClient) -> None:
    response = client.get("/api/runs/r/report")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    _assert_sandboxed(response)
    assert "<script>" not in response.text
    assert "&lt;script&gt;1&lt;/script&gt;" in response.text
