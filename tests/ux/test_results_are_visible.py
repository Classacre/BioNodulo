"""What a run gives back can be seen: the engine's half.

The editor draws the start of a file on a step from the pages that the engine
makes of it, and opens a result through the preview route. Its own half is
tested in ``web/src/test/resultsAreVisible.test.tsx``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.execution.head_preview import write_head_preview

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "head_pages.json"
TABLE = "gene\tsample\tcount\n" + "".join(f"G{row}\ts<{row}>\t{row * 10}\n" for row in range(1, 9))
FASTA = "".join(f">seq{row} a & b\nACGT{'A' * row}\n" for row in range(1, 9))


def _run_step(registry: Any, node_id: str, folder: Path, **inputs: Any) -> str:
    """The page that a preview step registers."""
    folder.mkdir(parents=True)
    shown: list[Path] = []
    context = SimpleNamespace(node_dir=folder, register_preview=lambda path, label: shown.append(Path(path)))
    asyncio.run(registry.get(node_id)().run(context=context, **inputs))
    return shown[0].read_text(encoding="utf-8")


def _pages(registry: Any, folder: Path) -> dict[str, str]:
    table, text, packed = folder / "genes.tsv", folder / "genes.fasta", folder / "reads.bam"
    table.write_text(TABLE, encoding="utf-8", newline="\n")
    text.write_text(FASTA, encoding="utf-8", newline="\n")
    packed.write_bytes(b"\x1f\x8b\x08\x00" + b"\x00" * 60)

    def head(source: Path) -> str:
        page = write_head_preview(source, folder / f"head-{source.suffix[1:]}")
        assert page is not None
        return page.read_text(encoding="utf-8")

    return {
        "table": _run_step(registry, "table_preview", folder / "t", file=str(table)),
        "table, first rows": _run_step(registry, "table_preview", folder / "t1", file=str(table), rows=3),
        "text": _run_step(registry, "text_preview", folder / "x", file=str(text)),
        "text, first lines": _run_step(registry, "text_preview", folder / "x1", file=str(text), max_lines=3),
        "head of a text": head(text),
        "head of a packed file": head(packed),
    }


def test_the_pages_are_those_the_editor_reads(builtin_registry: Any, tmp_path: Path) -> None:
    """The editor takes rows and lines out of these pages (readHeadPage in web/src/utils/nodePreview.ts).

    After a change to a page write the fixture again with what this test
    compares, and see that the editor's test still finds the rows in it.
    """
    assert _pages(builtin_registry, tmp_path) == json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    from server import create_app

    folder = tmp_path / "ws" / "runs" / "r" / "n"
    (folder / "more").mkdir(parents=True)
    (folder / "genes.filtered.tsv").write_text(TABLE, encoding="utf-8", newline="\n")
    (folder / "small.csv").write_text("a,b\n1,2\n", encoding="utf-8", newline="\n")
    (folder / "tp53.fasta").write_text(FASTA, encoding="utf-8", newline="\n")
    (folder / "reads.tsv.gz").write_bytes(b"\x1f\x8b\x08\x00" + b"\x00" * 60)
    (folder / "empty.tsv").write_bytes(b"")
    # A character that lies across the end of what is looked at.
    (folder / "long.txt").write_bytes(b"a" * 8191 + "é".encode() + b"b" * 100)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("BIONODULO_ROOT", str(tmp_path / "ws"))
        for name in ("BIONODULO_CONFIG", "BIONODULO_CORS_ORIGINS", "BIONODULO_EDITOR_MODE"):
            patch.delenv(name, raising=False)
        with TestClient(create_app()) as made:
            yield made


def _get(client: TestClient, name: str, **headers: str) -> Any:
    return client.get("/api/previews/r/n", params={"path": f"runs/r/n/{name}"}, headers=headers)


@pytest.mark.parametrize("name", ["genes.filtered.tsv", "small.csv", "tp53.fasta", "empty.tsv", "long.txt"])
def test_a_text_opens_in_a_tab_and_keeps_its_name(client: TestClient, name: str) -> None:
    response = _get(client, name)

    assert response.status_code == 200
    # Its own type, on Windows that of Excel, makes the browser download it and leaves the page white.
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert response.headers["content-disposition"] == f'inline; filename="{name}"'


def test_a_packed_table_is_not_called_text(client: TestClient) -> None:
    response = _get(client, "reads.tsv.gz")

    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-disposition"] == 'inline; filename="reads.tsv.gz"'


def test_a_folder_is_told_from_a_file_that_is_gone(client: TestClient) -> None:
    assert _get(client, "more").status_code == 415
    assert _get(client, "gone.tsv").status_code == 404


def test_the_start_of_a_large_file_can_be_read_alone(client: TestClient) -> None:
    response = _get(client, "genes.filtered.tsv", Range="bytes=0-9")

    assert response.status_code == 206
    assert response.text == TABLE[:10]
    assert response.headers["content-range"] == f"bytes 0-9/{len(TABLE)}"


def test_a_picture_that_changes_while_it_is_sent_comes_whole(client: TestClient, tmp_path: Path) -> None:
    """A run writes its workflow into its pictures when it ends, which is when the editor asks for them."""
    picture = tmp_path / "ws" / "runs" / "r" / "n" / "plot.png"
    before, after = b"\x89PNG\r\n\x1a\n" + b"a" * 1000, b"\x89PNG\r\n\x1a\n" + b"b" * 3000
    picture.write_bytes(before)
    told: dict[str, str] = {}
    sent = bytearray()

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Any) -> None:
        if message["type"] == "http.response.start":
            told.update({name.decode().lower(): value.decode() for name, value in message["headers"]})
            replacement = picture.with_name("part")
            replacement.write_bytes(after)
            replacement.replace(picture)
        elif message["type"] == "http.response.body":
            sent.extend(message.get("body", b""))

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
        "path": "/api/previews/r/n", "raw_path": b"/api/previews/r/n", "query_string": b"path=runs/r/n/plot.png",
        "root_path": "", "headers": [(b"host", b"testserver")], "client": ("127.0.0.1", 1), "server": ("testserver", 80),
    }
    asyncio.run(client.app(scope, receive, send))

    assert picture.read_bytes() == after
    assert bytes(sent) == before
    assert told["content-length"] == str(len(before))
    assert told["content-disposition"] == 'inline; filename="plot.png"'


def test_a_wrong_column_names_the_columns_the_table_has(builtin_registry: Any, tmp_path: Path) -> None:
    table = tmp_path / "genes.tsv"
    table.write_text(TABLE, encoding="utf-8")
    fasta = tmp_path / "small.fasta"
    fasta.write_text(">seq1\nACGT\n", encoding="utf-8")
    wide = tmp_path / "wide.tsv"
    wide.write_text("\t".join(f"c{number}" for number in range(1, 16)) + "\n" + "\t".join("1" * 15) + "\n", encoding="utf-8")
    context = SimpleNamespace(node_dir=tmp_path / "out")
    context.node_dir.mkdir()

    def message(source: Path, wanted: str, **inputs: Any) -> str:
        with pytest.raises(ValueError) as raised:
            given = inputs or {"column": wanted, "operator": "equals", "value": "1"}
            asyncio.run(builtin_registry.get("filter_rows")().run(context=context, table=str(source), **given))
        return str(raised.value)

    assert message(table, "Count") == "Column 'Count' not found in table. The table has: gene, sample, count"
    # The header shows that the file is no table.
    assert message(fasta, "count").endswith("The table has: >seq1")
    assert message(wide, "x").endswith("c11, c12 and 3 more")
    second = {"column": "gene", "operator": "equals", "value": "1", "column_2": "Sample", "operator_2": "equals", "value_2": "1"}
    assert message(table, "", **second) == "Column 'Sample' not found in table. The table has: gene, sample, count"
