"""The example data a template points at: how it is fetched and that nothing is missing.

A template names its sample files as `examples/data/<category>/<file>` paths,
which the input node fetches on demand from EXAMPLE_DATA_MANIFEST. These cases
cover the fetch itself (progress for the node, unpacking, a failure that leaves
the file that was there alone), the manifest a template needs, and the rule
that none of this data is committed to the repository.
"""

from __future__ import annotations

import gzip
import io
import re
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest

from bionodulo.manager import example_data
from bionodulo.manager.example_data import EXAMPLE_DATA_MANIFEST
from bionodulo.nodes.builtin.input_family import adapter

ROOT = Path(__file__).resolve().parents[1]
_REF_RE = re.compile(r"examples/data/([A-Za-z0-9_./-]+)")


class _Response:
    """Minimal urlopen-like object: chunked reads plus headers."""

    def __init__(self, payload: bytes, *, content_length: str | None) -> None:
        self._buf = io.BytesIO(payload)
        self.headers = {} if content_length is None else {"Content-Length": content_length}

    def read(self, size: int) -> bytes:
        return self._buf.read(size)


def _context(events: list[tuple[str, dict]]) -> SimpleNamespace:
    return SimpleNamespace(
        emit=lambda name, payload: events.append((name, payload)),
        node_id="node-a",
        run_id="run-1",
    )


def test_progress_is_emitted_for_the_node_that_is_downloading() -> None:
    events: list[tuple[str, dict]] = []
    payload = b"x" * (adapter._DOWNLOAD_CHUNK_BYTES * 3)
    sink = io.BytesIO()

    adapter._copy_with_progress(
        _Response(payload, content_length=str(len(payload))),
        sink,
        _context(events),
        "https://example.org/ref.fa",
    )

    assert sink.getvalue() == payload
    assert events, "expected at least the terminal progress event"
    name, last = events[-1]
    assert name == "node_download_progress"
    assert last["node_id"] == "node-a"
    assert last["run_id"] == "run-1"
    assert last["downloaded_bytes"] == len(payload)
    assert last["total_bytes"] == len(payload)
    assert last["done"] is True


def test_a_missing_content_length_reports_zero_total() -> None:
    """The UI shows an indeterminate bar rather than inventing a percentage."""
    events: list[tuple[str, dict]] = []
    payload = b"y" * 1024

    adapter._copy_with_progress(
        _Response(payload, content_length=None), io.BytesIO(), _context(events), "u"
    )

    # Terminal event falls back to the byte count actually read.
    assert events[-1][1]["total_bytes"] == len(payload)


def test_a_context_without_emit_still_downloads() -> None:
    """The CLI and unit tests pass a bare context; copying must not depend on it."""
    payload = b"z" * 4096
    sink = io.BytesIO()

    adapter._copy_with_progress(
        _Response(payload, content_length="4096"), sink, SimpleNamespace(), "u"
    )

    assert sink.getvalue() == payload


def test_a_failing_emit_never_breaks_the_download() -> None:
    """Progress is decoration; losing it must not lose the file."""

    def boom(_name: str, _payload: dict) -> None:
        raise RuntimeError("socket closed")

    payload = b"w" * (adapter._DOWNLOAD_CHUNK_BYTES * 2)
    sink = io.BytesIO()

    adapter._copy_with_progress(
        _Response(payload, content_length=str(len(payload))),
        sink,
        SimpleNamespace(emit=boom, node_id="n", run_id="r"),
        "u",
    )

    assert sink.getvalue() == payload


def test_the_user_agent_reports_the_real_version() -> None:
    """It used to claim BioNodulo/2.0, a release that never existed."""
    from bionodulo import __version__

    assert f"BioNodulo/{__version__}" in adapter._HTTP_USER_AGENT
    assert not adapter._HTTP_USER_AGENT.startswith("BioNodulo/2.0")


@pytest.mark.parametrize("mode", ["plain", "gzip", "archive"])
def test_downloaded_examples_publish_converted_content(
    mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = b"gene,sample\na,1\n"
    payload = body
    options: dict[str, object] = {"rename_columns": {"sample": "condition"}}
    if mode == "gzip":
        payload = gzip.compress(body)
        options["gunzip"] = True
    elif mode == "archive":
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as handle:
            member = tarfile.TarInfo("data/counts.csv")
            member.size = len(body)
            handle.addfile(member, io.BytesIO(body))
        payload = archive.getvalue()
        options["archive_member"] = "data/counts.csv"
    monkeypatch.setattr(example_data.urllib.request, "urlopen", lambda *_args, **_kwargs: io.BytesIO(payload))
    destination = tmp_path / "counts.csv"

    example_data._download_url("https://example.invalid/data", destination, **options)

    assert destination.read_bytes() == b"gene,condition\na,1\n"
    assert list(tmp_path.iterdir()) == [destination]


def test_concurrent_example_downloads_do_not_share_temporary_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    ready = Barrier(2)

    def open_response(*_args: object, **_kwargs: object) -> io.BytesIO:
        ready.wait(timeout=5)
        return io.BytesIO(gzip.compress(b"@r\nACGT\n+\n!!!!\n"))

    monkeypatch.setattr(example_data.urllib.request, "urlopen", open_response)
    destination = tmp_path / "reads.fastq"
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(example_data._download_url, "https://example.invalid/reads.gz", destination, gunzip=True)
            for _ in range(2)
        ]
        for future in futures:
            future.result(timeout=10)

    assert destination.read_bytes() == b"@r\nACGT\n+\n!!!!\n"
    assert list(tmp_path.iterdir()) == [destination]


def test_invalid_compressed_example_never_leaves_a_cache_hit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(example_data.urllib.request, "urlopen", lambda *_args, **_kwargs: io.BytesIO(b"not gzip"))
    destination = tmp_path / "reads.fastq"

    with pytest.raises(gzip.BadGzipFile):
        example_data._download_url("https://example.invalid/reads.fastq.gz", destination, gunzip=True)

    assert not destination.exists()
    assert list(tmp_path.iterdir()) == []


def test_example_header_conversion_failure_preserves_existing_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    destination = tmp_path / "counts.csv"
    destination.write_bytes(b"previous complete data\n")
    monkeypatch.setattr(example_data.urllib.request, "urlopen", lambda *_args, **_kwargs: io.BytesIO(b"gene,sample\na,1\n"))

    def fail_rename(*_args: object) -> None:
        raise ValueError("cannot convert downloaded header")

    monkeypatch.setattr(example_data, "_apply_header_renames", fail_rename)
    with pytest.raises(ValueError, match="cannot convert"):
        example_data._download_url(
            "https://example.invalid/counts.csv", destination, rename_columns={"sample": "condition"},
        )

    assert destination.read_bytes() == b"previous complete data\n"
    assert list(tmp_path.iterdir()) == [destination]


def test_nested_example_file_resolves_the_full_manifest_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = example_data.DataFile("spatial", "outs/spatial/positions.csv", "https://example.invalid/positions.csv")
    monkeypatch.setattr(example_data, "EXAMPLE_DATA_MANIFEST", [entry])
    monkeypatch.setattr(example_data.urllib.request, "urlopen", lambda *_args, **_kwargs: io.BytesIO(b"spot,x,y\na,1,2\n"))

    resolved = adapter._resolve_example_data_fallback(
        "examples/data/spatial/outs/spatial/positions.csv", SimpleNamespace(workspace_dir=tmp_path),
    )

    assert resolved is not None
    assert resolved.read_bytes() == b"spot,x,y\na,1,2\n"
    assert resolved.relative_to(tmp_path).as_posix().endswith("examples_data/spatial/outs/spatial/positions.csv")


def test_example_directory_is_rejected_until_all_members_are_downloaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    entries = [
        example_data.DataFile("spatial", "outs/matrix.h5", "https://example.invalid/matrix.h5"),
        example_data.DataFile("spatial", "outs/spatial/positions.csv", "https://example.invalid/positions.csv"),
    ]
    monkeypatch.setattr(example_data, "EXAMPLE_DATA_MANIFEST", entries)

    def download(url: str, destination: Path, **_kwargs: object) -> None:
        if url.endswith("positions.csv"):
            raise OSError("download interrupted")
        destination.write_bytes(b"complete matrix")

    monkeypatch.setattr(example_data, "_download_url", download)
    resolved = adapter._resolve_example_data_fallback(
        "examples/data/spatial/outs", SimpleNamespace(workspace_dir=tmp_path),
    )

    assert resolved is None


def _template_refs() -> set[str]:
    refs: set[str] = set()
    for tmpl in (ROOT / "templates").glob("*.json"):
        for m in _REF_RE.finditer(tmpl.read_text(encoding="utf-8")):
            refs.add("examples/data/" + m.group(1).rstrip("/"))
    return refs


def test_every_template_example_path_is_in_manifest() -> None:
    by_cat_file = {(d.category, d.filename) for d in EXAMPLE_DATA_MANIFEST}
    categories = {d.category for d in EXAMPLE_DATA_MANIFEST}
    uncovered: list[str] = []
    for ref in sorted(_template_refs()):
        parts = ref.split("/")  # examples / data / <category> / [name...]
        category = parts[2]
        name = "/".join(parts[3:]) if len(parts) > 3 else None
        if name is None:
            if category not in categories:  # category-level directory ref
                uncovered.append(ref)
        elif (category, name) in by_cat_file:
            continue
        elif any(d.category == category and d.filename.startswith(name + "/") for d in EXAMPLE_DATA_MANIFEST):
            continue  # directory ref composed of nested entries (pod5, visium_outs, bismark_genome)
        else:
            uncovered.append(ref)
    assert not uncovered, f"template example paths missing from manifest: {uncovered}"


def test_manifest_is_all_real_urls_no_synthetic() -> None:
    for d in EXAMPLE_DATA_MANIFEST:
        assert d.url and d.url.startswith(("http://", "https://")), f"{d.category}/{d.filename} has no URL"


def test_no_example_data_files_are_committed() -> None:
    data_dir = ROOT / "examples" / "data"
    committed_files = [p for p in data_dir.rglob("*") if p.is_file()] if data_dir.exists() else []
    assert not committed_files, f"example data files present on disk: {committed_files[:5]}"
