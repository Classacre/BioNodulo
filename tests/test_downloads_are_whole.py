"""A download that ends early is not taken for the whole file, wherever the app fetches one.

``urllib`` ends without an error when a connection breaks off. The servers here are real ones on this computer, so what
the libraries themselves notice is asked too.
"""

from __future__ import annotations

import asyncio
import gzip
import io
import json
import socket
import tarfile
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.ai import tools as ai_tools
from bionodulo.api.services import cloud_transfer
from bionodulo.core import netguard
from bionodulo.core.downloads import BrokenDownload, announced_length, broke_off, pieces
from bionodulo.execution import external_binary
from bionodulo.execution.events import LOG
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.manager import example_data
from bionodulo.nodes import packed_files
from bionodulo.nodes.builtin.cloud_storage_family import s3_download
from bionodulo.nodes.builtin.input_family import adapter
from bionodulo.nodes.generation import source_links
from bionodulo.nodes.packed_files import Reading, reading_for, require_whole
from tests.execution.test_stored_results_keep_their_files import executor_for, node
from tests.support.builtin_registry import builtin_node_class

GFF = b"chr1\tx\tgene\t1\t2\t.\t+\t.\tID=g\n" * 2000
CUT = len(GFF) * 6 // 10
SIZES = f"{CUT:,} of {len(GFF):,} bytes"


def answer(body: bytes, *headers: str, status: str = "200 OK") -> bytes:
    return "\r\n".join((f"HTTP/1.1 {status}", "Connection: close", *headers, "", "")).encode() + body


def whole(body: bytes = GFF, *headers: str) -> bytes:
    return answer(body, f"Content-Length: {len(body)}", *headers)


def cut(body: bytes = GFF, *headers: str) -> bytes:
    return answer(body[: len(body) * 6 // 10], f"Content-Length: {len(body)}", *headers)


def chunked(body: bytes, *, ends: bool = True) -> bytes:
    parts = [body[start : start + 7000] for start in range(0, len(body), 7000)]
    sent = b"".join(b"%x\r\n%s\r\n" % (len(part), part) for part in parts) + b"0\r\n\r\n"
    return answer(sent if ends else sent[: len(sent) * 6 // 10], "Transfer-Encoding: chunked")


class Server:
    """Sends the next of its answers to each request, the last one again when none is left, and closes."""

    def __init__(self) -> None:
        self.answers: list[bytes | Callable[[str], bytes]] = []
        self.asked: list[str] = []
        self._socket = socket.create_server(("127.0.0.1", 0))
        self.base = f"http://127.0.0.1:{self._socket.getsockname()[1]}"
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                connection, _ = self._socket.accept()
            except OSError:
                return
            with connection:
                request = b""
                while b"\r\n\r\n" not in request and (more := connection.recv(65536)):
                    request += more
                head = request.decode("latin-1")
                self.asked.append(head.split(" ")[1] if " " in head else "")
                sent = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
                try:
                    connection.sendall(sent if isinstance(sent, bytes) else sent(head))
                    connection.shutdown(socket.SHUT_WR)
                    connection.recv(1)
                except OSError:  # Whoever asked has gone.
                    pass

    def close(self) -> None:
        self._socket.close()


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(adapter, "assert_safe_url", lambda _url, schemes: None)
    packed_files._FINDINGS.forget_all()
    made = Server()
    yield made
    made.close()


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[WorkflowExecutor]:
    names = ("input_file", "input_fastq", "input_fasta", "input_directory")
    made = executor_for(tmp_path / "ws", {name: builtin_node_class(name) for name in names})
    yield made
    made.cache.close()


def run(
    engine: WorkflowExecutor, *nodes: dict[str, Any], run_id: str = "r", log: list[str] | None = None
) -> dict[str, Any]:
    """A run of *nodes*. What the steps write into their log goes to *log*."""

    def emit(event: str, data: dict[str, Any]) -> None:
        if event == LOG and log is not None and data["node_id"] != "engine":
            log.append(data["message"])

    return asyncio.run(engine.execute(run_id, {"nodes": list(nodes), "edges": []}, emit=emit))


def get(url: str, name: str = "in") -> dict[str, Any]:
    return node(name, "input_file", file=url)


def content(result: dict[str, Any], name: str = "in", port: str = "file") -> bytes:
    assert result["status"] == "completed", result["node_results"]
    return Path(result["node_results"][name]["outputs"][port]).read_bytes()


def failure(result: dict[str, Any], name: str = "in") -> str:
    assert result["status"] != "completed"
    return result["node_results"][name]["error"]


def in_cache(engine: WorkflowExecutor) -> list[str]:
    cache = engine.workspace_dir / ".bionodulo" / "url_cache"
    return sorted(path.name for path in cache.rglob("*") if path.is_file())


# Input steps


@pytest.mark.parametrize(("sent", "arrives"), [
    (whole(), GFF),
    (answer(GFF), GFF),
    (answer(GFF, "Content-Length: many"), GFF),
    (chunked(GFF), GFF),
    # The end that was announced is the end of the answer; what follows belongs to no file.
    (answer(GFF, f"Content-Length: {CUT}"), GFF[:CUT]),
    # The length counts what is on the way, and nothing is unpacked here.
    (whole(gzip.compress(GFF), "Content-Encoding: gzip"), gzip.compress(GFF)),
    (whole(b""), b""),
], ids=["right", "missing", "unreadable", "chunked", "more than announced", "encoded", "empty"])
def test_a_download_that_came_whole_is_used_and_kept(
    sent: bytes, arrives: bytes, engine: WorkflowExecutor, server: Server
) -> None:
    server.answers = [sent]
    url = f"{server.base}/genes.gff"
    assert content(run(engine, get(url))) == arrives
    assert content(run(engine, get(url), run_id="s")) == arrives
    assert server.asked == ["/genes.gff"], "the second run takes it from the cache and asks nobody"


@pytest.mark.parametrize("broken", [
    cut(), cut(GFF, "Content-Encoding: gzip"), chunked(GFF, ends=False), answer(b"", f"Content-Length: {len(GFF)}"),
], ids=["plain", "encoded", "chunked", "nothing came"])
def test_a_download_that_ends_early_is_made_again_once(broken: bytes, engine: WorkflowExecutor, server: Server) -> None:
    server.answers = [broken, whole()]
    url = f"{server.base}/genes.gff?key=geheim"
    log: list[str] = []
    assert content(run(engine, get(url), log=log)) == GFF
    assert len(server.asked) == 2
    again = [line for line in log if "second time" in line]
    assert len(again) == 1 and "geheim" not in again[0] and "IncompleteRead" not in again[0]
    assert again[0].startswith("Downloads genes.gff a second time, because the first try failed: The download broke off after")
    assert content(run(engine, get(url), run_id="s")) == GFF and len(server.asked) == 2


def test_one_that_ends_early_twice_stops_the_step_and_leaves_nothing(engine: WorkflowExecutor, server: Server) -> None:
    server.answers = [cut()]
    said = failure(run(engine, get(f"{server.base}/genes.gff?key=geheim")))
    assert SIZES in said and f"{server.base}/genes.gff" in said and "Run the workflow again" in said
    assert "geheim" not in said
    assert len(server.asked) == 2 and in_cache(engine) == []
    server.answers = [whole()]
    assert content(run(engine, get(f"{server.base}/genes.gff?key=geheim"), run_id="s")) == GFF


def test_a_connection_that_is_reset_counts_as_broken_off() -> None:
    class Reset(io.BytesIO):
        headers = {"Content-Length": "1000"}

        def read(self, size: int | None = -1) -> bytes:
            if self.tell():
                raise ConnectionResetError("reset by peer")
            return super().read(size)

    with pytest.raises(BrokenDownload, match=r"after 600 of 1,000 bytes \(reset by peer\)"):
        list(pieces(Reset(b"x" * 600), "https://example.org/a"))


def _tar(mode: str) -> bytes:
    """Two files, so that a plain archive can end between them, where tarfile sees nothing wrong."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode=mode) as tar:
        for name in ("db/a.gff", "db/b.gff"):
            entry = tarfile.TarInfo(name)
            entry.size = len(GFF)
            tar.addfile(entry, io.BytesIO(GFF))
    return packed.getvalue()


def _between_the_files(packed: bytes) -> bytes:
    with tarfile.open(fileobj=io.BytesIO(packed)) as tar:
        return packed[: tar.getmembers()[1].offset]


@pytest.mark.parametrize("name", ["db.tar", "db.tar.gz"])
def test_an_archive_that_ends_early(name: str, engine: WorkflowExecutor, server: Server) -> None:
    packed = _tar("w:gz" if name.endswith("gz") else "w")
    part = _between_the_files(packed) if name == "db.tar" else packed[: len(packed) // 2]
    length = f"Content-Length: {len(packed)}"
    get_folder = node("in", "input_directory", directory=f"{server.base}/{name}")
    server.answers = [answer(part, length)]
    assert f"{len(part):,} of {len(packed):,} bytes" in failure(run(engine, get_folder))
    assert len(server.asked) == 2 and in_cache(engine) == []

    server.answers = [answer(part, length), answer(packed, length)]
    result = run(engine, get_folder, run_id="s")
    assert result["status"] == "completed", result
    folder = Path(result["node_results"]["in"]["outputs"]["directory"])
    assert sorted(path.name for path in folder.rglob("*.gff")) == ["a.gff", "b.gff"]


def test_a_packed_archive_without_a_length_is_made_again_too(engine: WorkflowExecutor, server: Server) -> None:
    packed = _tar("w:gz")
    server.answers = [answer(packed[:-30]), answer(packed)]
    assert run(engine, node("in", "input_directory", directory=f"{server.base}/db.tar.gz"))["status"] == "completed"
    assert len(server.asked) == 2


@pytest.mark.parametrize(("name", "kind", "port", "value"), [
    ("reads.fq.gz", "input_fastq", "read1", lambda url: {"reads": [url]}),
    ("genome.fa.gz", "input_fasta", "reference", lambda url: {"reference": url}),
])
def test_a_gz_file_that_ends_between_two_of_its_parts(
    name: str, kind: str, port: str, value: Callable[[str], dict[str, Any]], engine: WorkflowExecutor, server: Server
) -> None:
    """The file reads well to its end, so only the length shows it. Many servers name an encoding for a .gz file."""
    plain = [b"@r1\nACGT\n+\nFFFF\n", b"@r2\nACGT\n+\nFFFF\n"] if kind == "input_fastq" else [b">a\nACGT\n", b">b\nACGT\n"]
    first, second = map(gzip.compress, plain)
    length = (f"Content-Length: {len(first + second)}", "Content-Encoding: x-gzip")
    server.answers = [answer(first, *length), answer(first + second, *length)]
    result = run(engine, node("in", kind, **value(f"{server.base}/{name}")))
    came = content(result, port=port)
    assert (gzip.decompress(came) if kind == "input_fastq" else came) == b"".join(plain)
    assert len(server.asked) == 2


def test_two_steps_with_the_same_address_at_the_same_time(engine: WorkflowExecutor, server: Server) -> None:
    url = f"{server.base}/genes.gff"
    server.answers = [cut()]
    result = run(engine, get(url, "one"), get(url, "two"))
    assert SIZES in failure(result, "one") and SIZES in failure(result, "two")
    assert len(server.asked) == 4 and in_cache(engine) == []

    server.answers = [cut(), whole()]
    result = run(engine, get(url, "one"), get(url, "two"), run_id="s")
    assert content(result, "one") == content(result, "two") == GFF
    assert len(server.asked) == 6, "the second step finds what the first one fetched"


class Ftp:
    """An FTP server with one file. It names a size in its answer to RETR, as most servers do."""

    def __init__(self, sent: bytes, named: int) -> None:
        self._sent, self._named = sent, named
        self._socket = socket.create_server(("127.0.0.1", 0))
        self.url = f"ftp://127.0.0.1:{self._socket.getsockname()[1]}/pub/genes.gff"
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                connection, _ = self._socket.accept()
            except OSError:
                return
            threading.Thread(target=self._talk, args=(connection,), daemon=True).start()

    def _talk(self, connection: socket.socket) -> None:
        with connection, connection.makefile("rw", encoding="ascii", newline="\r\n") as lines:
            def say(line: str) -> None:
                lines.write(line + "\n")
                lines.flush()

            data = socket.create_server(("127.0.0.1", 0))
            say("220 ready")
            for line in lines:
                command = line.split()[0].upper()
                if command == "PASV":
                    port = data.getsockname()[1]
                    say(f"227 Entering Passive Mode (127,0,0,1,{port // 256},{port % 256})")
                elif command == "RETR":
                    say(f"150 Opening BINARY mode data connection for genes.gff ({self._named} bytes)")
                    with data.accept()[0] as channel:
                        channel.sendall(self._sent)
                    say("226 Transfer complete")
                elif command == "QUIT":
                    break
                else:
                    say({"USER": "331 password", "PASS": "230 in"}.get(command, "200 ok"))
            data.close()

    def close(self) -> None:
        self._socket.close()


def test_an_ftp_server_that_sends_less_than_it_named(engine: WorkflowExecutor, server: Server) -> None:
    ftp = Ftp(GFF[:CUT], len(GFF))
    try:
        assert SIZES in failure(run(engine, get(ftp.url)))
        assert in_cache(engine) == []
    finally:
        ftp.close()


def test_an_ftp_server_that_sends_more_than_it_named(engine: WorkflowExecutor, server: Server) -> None:
    """The size is a remark, and a file can grow while it is sent."""
    ftp = Ftp(GFF, CUT)
    try:
        assert content(run(engine, get(ftp.url))) == GFF
    finally:
        ftp.close()


def test_the_message_holds_no_password_and_says_the_sizes_first() -> None:
    said = str(broke_off("https://ann:geheim@example.org:8443/a/b.gff?token=geheim#geheim", 600_000, 1_000_000))
    assert "geheim" not in said and said.endswith("Address: https://example.org:8443/a/b.gff")
    assert said.startswith("The download broke off after 600,000 of 1,000,000 bytes.")


def test_a_length_beside_chunks_does_not_count() -> None:
    headers = {"Transfer-Encoding": "chunked", "Content-Length": "9"}
    assert announced_length(SimpleNamespace(headers=headers)) is None


# What an older version left in the cache


def _older(engine: WorkflowExecutor, url: str, held: bytes) -> Path:
    """The cache as an older version left it: *held* recorded as the whole file, without a word about the length."""
    entry = engine.workspace_dir / ".bionodulo" / "url_cache" / adapter._url_cache_key(url) / "genes.gff"
    entry.parent.mkdir(parents=True)
    entry.write_bytes(held)
    adapter._record_download(entry, url)
    record = json.loads(adapter._record_path(entry).read_text("utf-8"))
    del record[adapter._LENGTH_COMPARED]
    adapter._record_path(entry).write_text(json.dumps(record), "utf-8")
    return entry


def test_a_short_file_from_an_older_version_is_downloaded_again(engine: WorkflowExecutor, server: Server) -> None:
    url = f"{server.base}/genes.gff"
    _older(engine, url, GFF[:CUT])
    server.answers = [whole()]
    log: list[str] = []
    assert content(run(engine, get(url), log=log)) == GFF
    assert len(server.asked) == 2, "one question, one download"
    assert f"It holds {CUT:,} bytes, and the server names {len(GFF):,}. It is downloaded again" in "".join(log)
    run(engine, get(url), run_id="s")
    assert len(server.asked) == 2


def test_a_short_file_that_was_noticed_is_not_used_later_either(engine: WorkflowExecutor, server: Server) -> None:
    url = f"{server.base}/genes.gff"
    _older(engine, url, GFF[:CUT])
    server.answers = [cut()]
    assert SIZES in failure(run(engine, get(url)))
    server.close()
    assert run(engine, get(url), run_id="s")["status"] != "completed"


@pytest.mark.parametrize("sent", [
    whole(), answer(GFF), whole(GFF[:CUT]), answer(b"gone", "Content-Length: 4", status="404 Not Found"),
], ids=["the same length", "no length", "a shorter one", "the file is gone"])
def test_the_server_is_asked_once_about_a_file_from_an_older_version(
    sent: bytes, engine: WorkflowExecutor, server: Server
) -> None:
    url = f"{server.base}/genes.gff"
    _older(engine, url, GFF)
    server.answers = [sent]
    assert content(run(engine, get(url))) == GFF
    assert content(run(engine, get(url), run_id="s")) == GFF
    assert len(server.asked) == 1


def test_a_file_from_an_older_version_is_used_without_a_connection(engine: WorkflowExecutor, server: Server) -> None:
    url = f"{server.base}/genes.gff"
    record = adapter._record_path(_older(engine, url, GFF))
    server.close()
    log: list[str] = []
    assert content(run(engine, get(url), log=log)) == GFF
    assert "Its size could not be compared" in "".join(log)
    assert adapter._LENGTH_COMPARED not in json.loads(record.read_text("utf-8")), "it is asked again in the next run"


# Example data


@pytest.fixture
def example(monkeypatch: pytest.MonkeyPatch, server: Server) -> dict[str, Any]:
    entry = example_data.DataFile("few", "genes.gff", f"{server.base}/genes.gff")
    monkeypatch.setattr(example_data, "EXAMPLE_DATA_MANIFEST", [entry])
    return node("in", "input_file", file="examples/data/few/genes.gff")


def test_example_data_that_ends_early_is_fetched_again_and_then_reported(
    example: dict[str, Any], engine: WorkflowExecutor, server: Server
) -> None:
    server.answers = [cut()]
    assert SIZES in failure(run(engine, example))
    assert len(server.asked) == 2 and in_cache(engine) == []
    server.answers = [cut(), whole()]
    assert content(run(engine, example, run_id="s")) == GFF


def test_example_data_from_an_older_version_is_compared_once(
    example: dict[str, Any], engine: WorkflowExecutor, server: Server
) -> None:
    server.answers = [whole()]
    run(engine, example)
    root = engine.workspace_dir / ".bionodulo" / "url_cache" / "examples_data"
    kept = root / "few" / "genes.gff"
    kept.write_bytes(GFF[:CUT])
    record = adapter._example_record_path(kept, root)
    source = f"{server.base}/genes.gff"
    record.write_text(json.dumps({"source": source, "name": kept.name, "digest": adapter._content_digest(kept)}), "utf-8")
    assert content(run(engine, example, run_id="s")) == GFF
    assert len(server.asked) == 3


def test_packed_example_data_that_breaks_off_without_a_length(tmp_path: Path, server: Server) -> None:
    packed = gzip.compress(GFF)
    server.answers = [answer(packed[:-20]), answer(packed)]
    example_data._download_url(f"{server.base}/genes.gff.gz", tmp_path / "genes.gff", gunzip=True)
    assert (tmp_path / "genes.gff").read_bytes() == GFF and len(server.asked) == 2


# S3 Download without the AWS CLI


@pytest.fixture
def bucket(monkeypatch: pytest.MonkeyPatch, server: Server) -> Server:
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    return server


# No piece of it occurs twice, so a part in the wrong place shows. GFF would hide it.
OBJECT = b"".join(b"%07d\n" % number for number in range(12_500))
QUARTER = answer(OBJECT[: len(OBJECT) // 4], f"Content-Length: {len(OBJECT)}")


def _ranges(cut_first: int, told_by: tuple[str, ...] = ("HEAD", "GET")) -> Callable[[str], bytes]:
    """An S3 server that breaks off its first *cut_first* answers to GET. Answers to *told_by* name their length."""
    left = [cut_first]

    def reply(head: str) -> bytes:
        if head.startswith("HEAD"):
            return answer(b"", *([f"Content-Length: {len(OBJECT)}"] if "HEAD" in told_by else []))
        asked = next((line.partition("bytes=")[2] for line in head.split("\r\n") if line.lower().startswith("range:")), "")
        start, _, end = asked.partition("-")
        body = OBJECT[int(start or 0) : int(end) + 1 if end else None]
        length = [f"Content-Length: {len(body)}"] if "GET" in told_by else []
        left[0] -= 1
        status = "206 Partial Content" if asked else "200 OK"
        return answer(body[: len(body) // 2] if left[0] >= 0 else body, *length, status=status)

    return reply


def fetch_object(bucket: Server, tmp_path: Path) -> bytes:
    s3_download.S3DownloadNode._fetch_https_anonymous(f"{bucket.base}/reads.bin", tmp_path / "reads.bin")
    return (tmp_path / "reads.bin").read_bytes()


told_by = pytest.mark.parametrize("told_by", [("HEAD", "GET"), ("HEAD",), ("GET",)], ids=["both", "HEAD", "GET"])


@told_by
def test_s3_download_goes_on_where_the_connection_ended(told_by: tuple[str, ...], bucket: Server, tmp_path: Path) -> None:
    bucket.answers = [_ranges(2, told_by)]
    assert fetch_object(bucket, tmp_path) == OBJECT


def test_s3_download_in_parts_goes_on_where_the_connection_ended(
    bucket: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(s3_download, "PARALLEL_THRESHOLD_BYTES", 1)
    bucket.answers = [_ranges(2)]
    assert fetch_object(bucket, tmp_path) == OBJECT


@told_by
def test_s3_download_that_stays_short_is_an_error(told_by: tuple[str, ...], bucket: Server, tmp_path: Path) -> None:
    """One of the two answers names the length, and that is enough."""
    bucket.answers = [_ranges(99, told_by)]
    with pytest.raises(BrokenDownload, match=r"broke off after [\d,]+ of [\d,]+ bytes"):
        fetch_object(bucket, tmp_path)


def test_s3_download_begins_again_when_the_server_does_not_go_on(bucket: Server, tmp_path: Path) -> None:
    """The whole object instead of the rest is not put behind the first part, even where the total would fit."""
    bucket.answers = [answer(b"", f"Content-Length: {len(OBJECT)}"), QUARTER, QUARTER, _ranges(0)]
    assert fetch_object(bucket, tmp_path) == OBJECT


def test_s3_download_takes_no_start_of_the_object_for_a_later_part(bucket: Server, tmp_path: Path) -> None:
    middle, part = len(OBJECT) // 2, tmp_path / "part"
    bucket.answers = [QUARTER, _ranges(1), QUARTER, _ranges(0)]
    with pytest.raises(ValueError, match="from its start"):
        s3_download.S3DownloadNode._fetch_range_resumable(f"{bucket.base}/reads.bin", middle, len(OBJECT) - 1, part)
    s3_download.S3DownloadNode._fetch_range_resumable(f"{bucket.base}/reads.bin", middle, len(OBJECT) - 1, part)
    assert part.read_bytes() == OBJECT[middle:]


def test_s3_download_drops_an_object_that_was_replaced_by_a_longer_one(bucket: Server, tmp_path: Path) -> None:
    bucket.answers = [answer(b"", f"Content-Length: {len(OBJECT)}"), whole(OBJECT + b"more"), _ranges(0)]
    assert fetch_object(bucket, tmp_path) == OBJECT


# Programs, and the sources of tool descriptions


def test_a_program_that_is_downloaded_without_curl(server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(external_binary.shutil, "which", lambda _name: None)
    server.answers = [cut()]
    with pytest.raises(BrokenDownload, match=SIZES):
        external_binary._download(f"{server.base}/tool.tar.gz", tmp_path / "tool.tar.gz")


def test_curl_reports_an_error_page_as_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[list[str]] = []

    def fails(command: list[str], **_: Any) -> Any:
        commands.append(command)
        return SimpleNamespace(returncode=22, stderr="The requested URL returned error: 404")

    monkeypatch.setattr(external_binary.shutil, "which", lambda name: name)
    monkeypatch.setattr(external_binary.subprocess, "run", fails)
    with pytest.raises(RuntimeError, match="404"):
        external_binary._download("https://vendor.example/tool.tar.gz", tmp_path / "tool.tar.gz")
    assert "-fsSL" in commands[0]


def test_a_tool_description_that_breaks_off_is_not_read(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    import http.client

    def connect(_host: str, _address: str, timeout: float) -> http.client.HTTPConnection:
        return http.client.HTTPConnection(server.base.removeprefix("http://"), timeout=timeout)

    monkeypatch.setattr(source_links, "_source_url", lambda url: (url, None))
    monkeypatch.setattr(source_links, "public_address", lambda _host: "127.0.0.1")
    monkeypatch.setattr(source_links, "connect_pinned", connect)
    server.answers = [cut(), whole()]
    raw, receipt = source_links._retrieve("https://example.org/tool.cwl", timeout=5)
    assert raw is None and receipt["status"] == "network_error" and str(len(GFF)) in receipt["reason"]
    assert source_links._retrieve("https://example.org/tool.cwl", timeout=5)[0] == GFF


# Two places that leave it to httpx


def test_a_cloud_result_that_ends_early_is_not_saved(server: Server, tmp_path: Path) -> None:
    server.answers = [cut()]
    info: dict[str, Any] = {"loaded": 0, "total": 0, "status": "active", "error": None}
    cloud_transfer._sync_s3_get(info, f"{server.base}/genes.gff", tmp_path / "out" / "genes.gff")
    assert info["status"] == "error" and str(CUT) in info["error"] and str(len(GFF)) in info["error"]
    assert list((tmp_path / "out").iterdir()) == []


def test_a_data_set_of_the_assistant_that_ends_early_is_not_saved(
    server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def allowed(*_: Any, **__: Any) -> None:
        return None

    monkeypatch.setattr(ai_tools, "code_tools_allowed", lambda _ctx: True)
    monkeypatch.setattr(netguard, "assert_safe_url_async", allowed)
    monkeypatch.setattr(netguard, "safe_request_event_hook", lambda: allowed)
    server.answers = [cut()]
    monkeypatch.setattr(ai_tools, "_workspace_root", lambda _ctx: tmp_path)
    result = asyncio.run(ai_tools._download_dataset(SimpleNamespace(), f"{server.base}/genes.gff"))
    assert str(CUT) in result["error"] and str(len(GFF)) in result["error"]
    assert list((tmp_path / "data").iterdir()) == []


# An empty file with the name of a packed one


@pytest.mark.parametrize("ending", ["gz", "bz2", "xz", "zst"])
def test_an_empty_packed_file_passes_with_a_warning(ending: str, tmp_path: Path) -> None:
    """fastp writes one for the reads that lost their mate when there are none."""
    file = tmp_path / f"unpaired.fq.{ending}"
    file.touch()
    said: list[str] = []
    with reading_for(Reading(log=lambda level, message: said.append(f"{level} {message}"))):
        require_whole([file])
    assert len(said) == 1 and said[0].startswith(f"warn {file.name} is empty")


def test_the_warning_about_an_empty_file_stands_once_in_the_log(engine: WorkflowExecutor, tmp_path: Path) -> None:
    (tmp_path / "unpaired.fq.gz").touch()
    log: list[str] = []
    assert content(run(engine, get(str(tmp_path / "unpaired.fq.gz")), log=log)) == b""
    assert len([line for line in log if "is empty" in line]) == 1


def test_an_empty_file_that_is_not_packed_is_nothing_to_speak_of(tmp_path: Path) -> None:
    (tmp_path / "none.txt").touch()
    said: list[str] = []
    with reading_for(Reading(log=lambda _level, message: said.append(message))):
        require_whole([tmp_path / "none.txt"])
    assert said == []
