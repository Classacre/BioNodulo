"""What one part of the engine knows reaches the others: a cut file, a wish to run again, and what a run hands on.

A packed file that breaks off is noticed wherever the step stands that is given
it. Whoever switches the cache off, forces a step or clears the cache gets a new
download and no older checkpoint, a step that asks a server asks it in every
run, and the record of a run names every file that came out.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import urllib.request
from collections.abc import AsyncIterator, Iterator
from email.message import Message
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio

from bionodulo.core import netguard
from bionodulo.execution.cache import CacheStore
from bionodulo.execution.engine.made_from import FilesRead
from bionodulo.execution.errors import NodeCancelledError
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue, RunStatus
from bionodulo.manager import example_data
from bionodulo.nodes.builtin.api.http import APICache, APIHttpClient
from bionodulo.nodes.builtin.cloud_storage_family import s3_download
from bionodulo.nodes.builtin.http_request_family import http_request
from bionodulo.nodes.builtin.input_family import adapter
from bionodulo.nodes.stored_answers import Asking, asking_for, may_use
from bionodulo.provenance import rocrate_export
from tests.execution.test_run_again_means_run_again import group
from tests.execution.test_stored_results_keep_their_files import edge, executor_for, node, step
from tests.support.builtin_registry import builtin_node_class
from tests.test_packed_files_are_whole import Tool, _broken, _nothing_is_known, _whole  # noqa: F401

CONTROL = ("foreach", "parallel_for", "while_loop", "try_catch", "checkpoint", "sub_workflow")


def engine_with(folder: Path, classes: dict[str, Any], *builtin: str) -> WorkflowExecutor:
    return executor_for(folder, {**{name: builtin_node_class(name) for name in (*CONTROL, *builtin)}, **classes})


def run(engine: WorkflowExecutor, run_id: str, workflow: dict[str, Any], log: list[str] | None = None, **how: Any) -> dict[str, Any]:
    def emit(event: str, data: dict[str, Any]) -> None:
        if event == "log" and log is not None:
            log.append(data["message"])

    return asyncio.run(engine.execute(run_id, workflow, emit=emit, **how))


def states(result: dict[str, Any]) -> dict[str, str]:
    return {name: found["status"] for name, found in result["node_results"].items()}


# A packed file that breaks off, in a body


@pytest.fixture
def tools(tmp_path: Path) -> Iterator[WorkflowExecutor]:
    Tool.ran.clear()
    cut, whole = str(_broken(tmp_path / "data")), str(_whole(tmp_path / "data"))
    engine = engine_with(tmp_path / "ws", {"tool": Tool, "sheet": step(lambda folder, **_: [whole, cut])})
    yield engine
    engine.cache.close()


LOOPS = {"foreach": "iteration", "parallel_for": "iteration"}


@pytest.mark.parametrize("kind", LOOPS)
@pytest.mark.parametrize("come", ["typed", "from a step"])
def test_a_loop_hands_no_cut_file_to_a_step_in_its_body(tools: WorkflowExecutor, tmp_path: Path, kind: str, come: str) -> None:
    items = [str(tmp_path / "data" / name) for name in ("whole_1.fq.gz", "cut_2.fq.gz")]
    linked = come == "from a step"
    workflow = {
        "nodes": [*([node("sheet")] if linked else []), node("loop", kind, **({} if linked else {"items": items})), node("align", "tool")],
        "edges": [*([edge("sheet", "loop", "items")] if linked else []), edge("loop", "align", "file", LOOPS[kind])],
    }
    result = run(tools, "r", workflow)

    assert Tool.ran == ["align"], "the tool ran for the whole file only"
    if kind == "foreach":
        assert result["status"] == "failed"
        assert "cut_2.fq.gz could not be read to its end" in result["node_results"]["loop"]["error"]
    else:
        # A failed pass is a failed chunk, and the others go on.
        assert result["node_results"]["loop"]["outputs"]["all_succeeded"] is False


def test_a_try_branch_that_is_given_a_cut_file_has_failed(tools: WorkflowExecutor, tmp_path: Path) -> None:
    given = node("guard", "try_catch", try_input=str(tmp_path / "data" / "cut_2.fq.gz"), max_retries=0)
    result = run(tools, "r", {"nodes": [given, node("align", "tool")], "edges": [edge("guard", "align", "file", "try")]})

    assert Tool.ran == []
    assert "cut_2.fq.gz could not be read to its end" in result["node_results"]["guard"]["outputs"]["error_info"]


def test_a_cut_file_typed_into_a_step_of_a_body_is_noticed(tools: WorkflowExecutor, tmp_path: Path) -> None:
    typed = node("align", "tool", reads=[str(tmp_path / "data" / "cut_2.fq.gz")])
    workflow = {"nodes": [node("loop", "foreach", items=["a"]), typed], "edges": [edge("loop", "align", "value", "iteration")]}

    assert run(tools, "r", workflow)["status"] == "failed"
    assert Tool.ran == []


def test_a_file_of_a_stopped_run_that_is_typed_into_a_loop_is_no_finished_work_of_a_step(tools: WorkflowExecutor) -> None:
    left = str(_broken(tools.workspace_dir / "runs" / "stopped" / "trim"))
    workflow = {"nodes": [node("loop", "foreach", items=[left]), node("align", "tool")], "edges": [edge("loop", "align", "file", "iteration")]}

    assert run(tools, "typed", workflow)["status"] == "failed"
    assert Tool.ran == []

    # What a step of this run handed to the loop is taken as it is, as without a loop.
    tools.registry._classes["trim"] = step(lambda folder, **_: [str(_broken(folder))])
    workflow = {
        "nodes": [node("trim"), node("loop", "foreach"), node("align", "tool")],
        "edges": [edge("trim", "loop", "items"), edge("loop", "align", "file", "iteration")],
    }
    assert run(tools, "made", workflow)["status"] == "completed"


def test_a_step_of_a_body_that_says_it_was_cancelled_in_a_run_nobody_stopped_has_failed(tmp_path: Path) -> None:
    """As a step outside a body: its pass has failed, and the loop goes on when it may."""

    def work(folder: Path, value: Any = None, **_: Any) -> Any:
        if value == "b":
            raise NodeCancelledError("its own time is up")
        return value

    engine = engine_with(tmp_path, {"work": step(work)})
    workflow = {
        "nodes": [node("loop", "foreach", items=["a", "b", "c"], stop_on_error=False), node("work")],
        "edges": [edge("loop", "work", "value", "iteration")],
    }
    result = run(engine, "r", workflow)
    engine.cache.close()

    assert result["status"] == "completed"
    assert result["node_results"]["loop"]["outputs"]["results"] == ["a", {"iteration": 2, "error": "its own time is up"}, "c"]


# A download


def _tar(text: bytes) -> bytes:
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as archive:
        for name, held in (("counts.tsv", text), ("readme.txt", b"about")):
            member = tarfile.TarInfo(name)
            member.size = len(held)
            archive.addfile(member, io.BytesIO(held))
    return packed.getvalue()


class Server:
    """Stands in for the network: what it holds can change, and it counts who asks."""

    def __init__(self) -> None:
        self.holds = b"1"
        self.asked: list[str] = []
        self.gone = False

    def open(self, request: urllib.request.Request | str, *, timeout: float) -> Any:
        url = request if isinstance(request, str) else request.full_url
        self.asked.append(url)
        if self.gone:
            raise OSError("no route to the server")
        body = _tar(self.holds) if url.endswith(".tar.gz") else b">x\n" + self.holds + b"\n" if "efetch" in url else self.holds
        answer = io.BytesIO(body)
        answer.headers = {"Content-Length": str(len(body))}  # type: ignore[attr-defined]
        return answer


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Server:
    made = Server()
    monkeypatch.setattr(adapter, "_urlopen", made.open)
    monkeypatch.setattr(example_data.urllib.request, "urlopen", made.open)
    return made


def read(folder: Path, file: Any = None, **_: Any) -> str:
    path = Path(file)
    return (path / "counts.tsv" if path.is_dir() else path).read_text(encoding="utf-8").replace(">x", "").strip()


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[WorkflowExecutor]:
    made = engine_with(tmp_path / "ws", {"read": step(read)}, "input_file", "input_fasta", "input_directory")
    yield made
    made.cache.close()


URL = "https://example.org/latest/counts.tsv"
SOURCES: dict[str, tuple[dict[str, Any], str]] = {
    "a file": (node("in", "input_file", file=URL), "file"),
    "an archive": (node("in", "input_directory", directory="https://example.org/latest/all.tar.gz"), "directory"),
    "NCBI": (node("in", "input_fasta", reference="NC_1", source="ncbi", email="a@example.org"), "reference"),
}
ASKS_AGAIN: dict[str, dict[str, Any]] = {"cache off": {"force": True}, "a forced step": {"force_nodes": {"in"}}, "cleared": {}}


@pytest.mark.parametrize("kind", SOURCES)
@pytest.mark.parametrize("how", ASKS_AGAIN)
def test_whoever_asks_for_a_new_result_gets_a_new_download(engine: WorkflowExecutor, server: Server, kind: str, how: str) -> None:
    source, port = SOURCES[kind]
    workflow = {"nodes": [source, node("read")], "edges": [edge("in", "read", "file", port)]}
    assert run(engine, "first", workflow)["outputs"]["read"]["out"] == "1"
    server.holds = b"99"

    log: list[str] = []
    assert run(engine, "ordinary", workflow, log)["outputs"]["read"]["out"] == "1"
    assert len(server.asked) == 1
    assert any(re.match(r"Uses the download of \S+ from \d{4}-\d\d-\d\d \d\d:\d\d UTC\.", line) for line in log)

    if how == "cleared":
        engine.cache.clear()
    log.clear()
    assert run(engine, "again", workflow, log, **ASKS_AGAIN[how])["outputs"]["read"]["out"] == "99"
    assert len(server.asked) == 2
    assert not [line for line in log if line.startswith("Uses the download")]

    # From then on the new one is the stored one.
    assert run(engine, "after", workflow)["outputs"]["read"]["out"] == "99"
    assert len(server.asked) == 2


def test_an_address_is_asked_once_in_a_run_however_many_steps_want_it(
    engine: WorkflowExecutor, server: Server, tmp_path: Path
) -> None:
    source = node("in", "input_file", file=URL)
    inner = tmp_path / "ws" / "inner.json"
    inner.parent.mkdir(exist_ok=True)
    inner.write_text(json.dumps({"nodes": [source], "edges": []}), encoding="utf-8")
    workflow = {
        "nodes": [
            source, node("beside", "input_file", file=URL), node("loop", "foreach", items=["a", "b"]),
            node("each", "input_file", file=URL), group("g", [source], [], gives={"out": ("in", "file")}),
            node("sub", "sub_workflow", workflow_path=str(inner)),
        ],
        "edges": [edge("loop", "each", "after", "iteration")],
    }  # fmt: skip
    assert run(engine, "first", workflow)["status"] == "completed"
    assert run(engine, "again", workflow, force=True)["status"] == "completed"
    assert run(engine, "once more", workflow, force=True)["status"] == "completed"
    assert len(server.asked) == 3


def test_a_new_download_that_fails_leaves_the_stored_one_for_ordinary_runs(engine: WorkflowExecutor, server: Server) -> None:
    workflow = {"nodes": [SOURCES["a file"][0], node("read")], "edges": [edge("in", "read", "file", "file")]}
    run(engine, "first", workflow)
    server.gone = True
    failed = run(engine, "again", workflow, force=True)
    assert "no route to the server" in failed["node_results"]["in"]["error"]
    assert run(engine, "ordinary", workflow)["outputs"]["read"]["out"] == "1"


def test_example_data_is_fetched_again_too_and_is_not_lost_when_that_fails(
    engine: WorkflowExecutor, server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = example_data.DataFile(category="demo", filename="counts.tsv", description="", url=URL)
    monkeypatch.setattr(example_data, "EXAMPLE_DATA_MANIFEST", [entry])
    workflow = {"nodes": [node("in", "input_file", file="examples/data/demo/counts.tsv"), node("read")], "edges": [edge("in", "read", "file", "file")]}
    assert run(engine, "first", workflow)["outputs"]["read"]["out"] == "1"
    server.holds = b"99"
    assert run(engine, "again", workflow, force=True)["outputs"]["read"]["out"] == "99"

    server.gone = True
    log: list[str] = []
    assert run(engine, "gone", workflow, log, force=True)["status"] == "failed"
    assert "Failed to download example data demo/counts.tsv: no route to the server" in log
    assert run(engine, "ordinary", workflow)["outputs"]["read"]["out"] == "99"


def test_a_download_of_an_older_version_counts_until_the_store_is_cleared(engine: WorkflowExecutor, server: Server) -> None:
    workflow = {"nodes": [SOURCES["a file"][0], node("read")], "edges": [edge("in", "read", "file", "file")]}
    run(engine, "first", workflow)
    record = next((engine.workspace_dir / ".bionodulo" / "url_cache").rglob("*bionodulo-download.json"))
    held = json.loads(record.read_text(encoding="utf-8"))
    del held["fetched_at"], held["cleared"]
    record.write_text(json.dumps(held), encoding="utf-8")

    run(engine, "ordinary", workflow)
    assert len(server.asked) == 1
    engine.cache.clear()
    run(engine, "cleared", workflow)
    assert len(server.asked) == 2


# An answer of a web service that is kept for minutes


def test_the_answers_kept_for_web_services_make_way_as_well() -> None:
    asked: list[str] = []

    async def send(method: str, url: str, **_: Any) -> httpx.Response:
        asked.append(url)
        return httpx.Response(200, text=str(len(asked)), request=httpx.Request(method, url))

    client = APIHttpClient(send=send, cache=APICache())

    def ask() -> str:
        return asyncio.run(client.request("GET", "https://example.org/x", cache_ttl=60)).text

    assert [ask(), ask()] == ["1", "1"]
    with asking_for(Asking(again=True)):
        assert [ask(), ask()] == ["2", "2"], "asked once in the run"
    assert ask() == "2"
    with asking_for(Asking(cleared="now")):
        assert [ask(), ask()] == ["3", "3"]


def test_what_is_kept_counts_for_the_step_it_is_asked_for() -> None:
    assert may_use("x", None)
    with asking_for(Asking(again=True, asked={"x"})):
        assert may_use("x", None) and not may_use("y", None)
        with asking_for(Asking(cleared="b")):
            assert may_use("y", "b") and not may_use("y", "a") and not may_use("y", None)
        assert not may_use("y", None)


# Steps that ask a server


@pytest.fixture
def net(monkeypatch: pytest.MonkeyPatch) -> Any:
    """A web server and a bucket. The answer is what ``net.says`` holds."""

    class Net:
        says = "one"
        asked: list[str] = []
        etag: str | None = "a"

    made = Net()
    made.asked = []

    async def safe(_url: str) -> None:
        return None

    async def dispatch(_client: Any, method: str, url: str, **_: Any) -> httpx.Response:
        made.asked.append(method)
        return httpx.Response(200, text=made.says, request=httpx.Request(method, url))

    def bucket(request: urllib.request.Request, *, timeout: float) -> Any:
        method = request.get_method()
        if method == "GET":
            made.asked.append("S3")
        if made.etag is None and method == "HEAD" and timeout == s3_download.ASK_TIMEOUT_S:
            raise OSError("no answer")
        answer = io.BytesIO(made.says.encode() if method == "GET" else b"")
        answer.status = 200  # type: ignore[attr-defined]
        answer.headers = Message()  # type: ignore[attr-defined]
        answer.headers["Content-Length"] = str(len(made.says))  # type: ignore[attr-defined]
        if made.etag:
            answer.headers["ETag"] = f'"{made.etag}"'  # type: ignore[attr-defined]
        return answer

    monkeypatch.setattr(netguard, "assert_safe_url_async", safe)
    monkeypatch.setattr(APIHttpClient, "_dispatch", dispatch)
    monkeypatch.setattr(http_request, "HTTP_API_CACHE", APICache())
    monkeypatch.setattr(s3_download.urllib.request, "urlopen", bucket)
    monkeypatch.setattr(s3_download.shutil, "which", lambda _name: None)
    return made


def _ask(**settings: Any) -> dict[str, Any]:
    return {"nodes": [node("ask", "http_request", url="https://example.org/state", **settings), node("read")], "edges": [edge("ask", "read", "file", "response_body")]}


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE"])
def test_a_request_is_sent_in_every_run(tmp_path: Path, net: Any, method: str) -> None:
    engine = engine_with(tmp_path, {"read": step(read)}, "http_request")
    assert run(engine, "first", _ask(method=method))["outputs"]["read"]["out"] == "one"
    same = run(engine, "same", _ask(method=method))
    # The steps behind it keep their results while the answer is the same.
    assert net.asked == [method, method] and states(same) == {"ask": "completed", "read": "cached"}
    net.says = "two"
    assert run(engine, "second", _ask(method=method))["outputs"]["read"]["out"] == "two"
    engine.cache.close()


def test_an_answer_that_may_be_used_for_some_seconds_is(tmp_path: Path, net: Any) -> None:
    engine = engine_with(tmp_path, {"read": step(read)}, "http_request")
    kept = _ask(cache_ttl=60)
    run(engine, "first", kept)
    net.says = "two"
    assert run(engine, "within", kept)["outputs"]["read"]["out"] == "one"
    assert run(engine, "forced", kept, force_nodes={"ask"})["outputs"]["read"]["out"] == "two"
    net.says = "three"
    assert run(engine, "within again", kept)["outputs"]["read"]["out"] == "two"
    engine.cache.clear()
    assert run(engine, "cleared", kept)["outputs"]["read"]["out"] == "three"
    assert net.asked == ["GET"] * 3
    engine.cache.close()


OBJECT = {"nodes": [node("get", "s3_download", bucket="a-bucket", key="latest.tsv", local_path="latest.tsv"), node("read")], "edges": [edge("get", "read", "file", "local_path")]}


def test_a_download_from_a_bucket_counts_for_the_object_that_is_there_now(tmp_path: Path, net: Any) -> None:
    engine = engine_with(tmp_path, {"read": step(read)}, "s3_download")
    run(engine, "first", OBJECT)
    assert states(run(engine, "same", OBJECT)) == {"get": "cached", "read": "cached"}
    assert net.asked == ["S3"]

    net.says, net.etag = "two", "b"
    assert run(engine, "replaced", OBJECT)["outputs"]["read"]["out"] == "two"
    assert states(run(engine, "same again", OBJECT))["get"] == "cached"

    net.etag = None
    assert states(run(engine, "nobody says", OBJECT)) == {"get": "completed", "read": "completed"}
    engine.cache.close()


def test_the_aws_program_is_asked_for_the_version_when_it_is_there(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[list[str]] = []
    says = {"returncode": 0, "stdout": b'{"ETag": "\\"v1\\"", "ContentLength": 3}'}

    def ran(command: list[str], **how: Any) -> subprocess.CompletedProcess[bytes]:
        called.append(command)
        assert how["env"] is not None and "AWS_SECRET_ACCESS_KEY" not in how["env"] and how["timeout"]
        return subprocess.CompletedProcess(command, says["returncode"], says["stdout"], b"")  # type: ignore[arg-type]

    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "not for a program")
    monkeypatch.setattr(s3_download.shutil, "which", lambda _name: "/usr/bin/aws")
    monkeypatch.setattr(s3_download.subprocess, "run", ran)
    s3 = builtin_node_class("s3_download")
    given = {"bucket": "a-bucket", "key": "/data/x.tsv", "profile": "lab", "region": "eu-west-1", "extra_args": "--no-progress"}

    assert s3.IS_CHANGED(given) == '"v1"'
    assert called == [[
        "aws", "s3api", "head-object", "--bucket=a-bucket", "--key=data/x.tsv", "--output=json",
        "--profile", "lab", "--region", "eu-west-1",
    ]]  # fmt: skip
    nobody_says = [
        {**given, "key": ""}, {**given, "bucket": "evil.example/x"}, {**given, "extra_args": "--endpoint-url=https://x"},
        # The program would read these from a file or a page.
        {**given, "key": "file:///etc/passwd"}, {**given, "key": "FILEB://c:/x"}, {**given, "key": "https://example.org"},
    ]  # fmt: skip
    assert all(s3.IS_CHANGED(each) != s3.IS_CHANGED(each) for each in nobody_says)
    assert len(called) == 1
    for says["returncode"], says["stdout"] in ((255, b""), (0, b"no json"), (0, b"{}"), (0, b"[]")):
        assert s3.IS_CHANGED(given) != s3.IS_CHANGED(given)


def test_an_upload_is_made_in_every_run() -> None:
    from bionodulo.execution.engine.node_policy import cache_policy

    assert cache_policy(builtin_node_class("s3_upload")) == "always_run"


# A checkpoint

HIDDEN: dict[str, str] = {}


def _script(folder: Path, **_: Any) -> str:
    """Reads something that no input names."""
    return HIDDEN["holds"]


def _analyse(folder: Path, value: Any = None, **_: Any) -> str:
    if HIDDEN["broken"]:
        raise RuntimeError("disk full")
    return f"analysed {value}"


ALIGNED: list[str] = []


def _align(folder: Path, value: Any = None, **_: Any) -> Any:
    ALIGNED.append(value)
    return HIDDEN["holds"]


@pytest_asyncio.fixture()
async def queue(tmp_path: Path) -> AsyncIterator[RunQueue]:
    HIDDEN.update(holds="OLD", broken="yes")
    ALIGNED.clear()
    engine = engine_with(tmp_path, {"script": step(_script), "align": step(_align), "analyse": step(_analyse)})
    made = RunQueue(executor=engine)
    yield made
    await made.shutdown()
    engine.cache.close()


async def _finish(queue: RunQueue, run_id: str) -> dict[str, Any]:
    await asyncio.wait_for(queue.drain(), 60)
    done = queue.get_run(run_id)
    assert done is not None
    return done["result"]


def _log(result: dict[str, Any]) -> str:
    return "\n".join(note["message"] for note in result["metadata"].get("start_notes") or [])


def _checkpoint_of(queue: RunQueue, run_id: str) -> dict[str, Any]:
    """What the step "cp" of the run *run_id* saved, as a person chooses it."""
    manifest = json.loads((queue.executor.workspace_dir / "checkpoints" / "checkpoint_manifest.json").read_text(encoding="utf-8"))
    return manifest["latest_by_run_node"][f"{run_id}:cp"]


def _before(place: str) -> dict[str, Any]:
    """The step that reads what nobody names, in *place*, -> cp -> analyse."""
    behind = [edge("cp", "analyse", "value", "passthrough")]
    ends = [node("cp", "checkpoint"), node("analyse")]
    if place == "a step":
        return {"nodes": [node("script"), *ends], "edges": [edge("script", "cp", "input"), *behind]}
    if place == "a group":
        inner = group("g", [node("script")], [], gives={"out": ("script", "out")})
        return {"nodes": [inner, *ends], "edges": [edge("g", "cp", "input"), *behind]}
    if place == "beside it":
        return {
            # The one in front of the script lets the checkpoint be written before the script begins.
            "nodes": [node("first", "align"), node("other", "align"), node("script"), *ends],
            "edges": [edge("first", "cp", "input"), edge("other", "script", "after"), *behind],
        }
    body = node("align") if place == "a loop" else group("align", [node("script")], [], takes={"at": ("script", "after")}, gives={"out": ("script", "out")})
    into = "value" if place == "a loop" else "at"
    return {
        "nodes": [node("loop", "foreach", items=["s1", "s2"]), body, *ends],
        "edges": [edge("loop", "align", into, "iteration"), edge("loop", "cp", "input", "results"), *behind],
    }


PLACES = ("a step", "a group", "a loop", "a group in a loop")


@pytest.mark.asyncio
@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("remedy", ["cleared", "cache off"])
async def test_a_retry_does_not_go_back_to_a_value_from_before_a_person_asked_for_new_ones(
    queue: RunQueue, place: str, remedy: str
) -> None:
    workflow = _before(place)
    await queue.submit(workflow, "orig")
    assert (await _finish(queue, "orig"))["status"] == "failed"
    HIDDEN["holds"] = "NEW"
    if remedy == "cleared":
        queue.executor.cache.clear()
    else:
        await queue.submit(workflow, "again", force=True)
        await _finish(queue, "again")
    HIDDEN["broken"] = ""
    await queue.retry("orig", "retry")
    result = await _finish(queue, "retry")

    assert result["node_results"]["cp"]["status"] == "completed"
    said = result["outputs"]["analyse"]["out"]
    assert "NEW" in said and "OLD" not in said
    assert ("the execution cache was cleared since then" if remedy == "cleared" else "was run again on request since then") in _log(result)
    assert "Starts from the beginning" in _log(result)


@pytest.mark.asyncio
async def test_a_forced_step_of_a_loop_alone_counts_too(queue: RunQueue) -> None:
    workflow = _before("a loop")
    await queue.submit(workflow, "orig")
    await _finish(queue, "orig")
    HIDDEN["holds"] = "NEW"
    await queue.submit(workflow, "again", force_nodes={"align"})
    await _finish(queue, "again")
    HIDDEN["broken"] = ""
    await queue.retry("orig", "retry")
    assert (await _finish(queue, "retry"))["outputs"]["analyse"]["out"] == "analysed ['NEW', 'NEW']"


@pytest.mark.asyncio
@pytest.mark.parametrize("place", PLACES)
async def test_a_retry_of_the_run_that_was_forced_goes_on_from_its_own_checkpoint(queue: RunQueue, place: str) -> None:
    """The new results are the ones in it. The retry of that retry goes on from it as well."""
    workflow = _before(place)
    await queue.submit(workflow, "orig")
    await _finish(queue, "orig")
    await queue.submit(workflow, "again", force=True)
    await _finish(queue, "again")
    await queue.retry("again", "retry")
    assert (await _finish(queue, "retry"))["node_results"]["cp"]["status"] == "resumed"
    HIDDEN["broken"] = ""
    await queue.retry("retry", "retry-2")
    result = await _finish(queue, "retry-2")
    assert result["status"] == "completed" and result["node_results"]["cp"]["status"] == "resumed", _log(result)


@pytest.mark.asyncio
async def test_a_checkpoint_of_a_resumed_run_knows_the_steps_before_the_one_it_went_on_from(queue: RunQueue) -> None:
    def last(folder: Path, value: Any = None, **_: Any) -> str:
        if HIDDEN["holds"] != "NEW" or HIDDEN["broken"]:
            raise RuntimeError("disk full")
        return str(value)

    queue.executor.registry._classes["last"] = step(last)
    workflow = _before("a step")
    workflow["nodes"] += [node("cp2", "checkpoint"), node("last")]
    workflow["edges"] += [edge("analyse", "cp2", "input"), edge("cp2", "last", "value", "passthrough")]
    await queue.submit(workflow, "orig")
    await _finish(queue, "orig")
    HIDDEN["broken"] = ""
    await queue.retry("orig", "resumed")
    assert {"cp": "resumed", "cp2": "completed", "last": "failed"}.items() <= states(await _finish(queue, "resumed")).items()

    HIDDEN.update(holds="NEW", broken="yes")
    await queue.submit(workflow, "again", force_nodes={"script"})
    await _finish(queue, "again")
    HIDDEN["broken"] = ""
    await queue.retry("resumed", "retry")
    result = await _finish(queue, "retry")
    assert result["outputs"]["last"]["out"] == "analysed NEW", _log(result)


@pytest.mark.asyncio
async def test_a_checkpoint_written_after_the_store_was_cleared_counts_by_when_its_run_began(queue: RunQueue) -> None:
    """The value in it is older than the clearing, although the checkpoint itself is not."""
    waits, cleared = asyncio.Event(), asyncio.Event()

    class Hold(step(_analyse)):  # type: ignore[misc]
        async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
            waits.set()
            await cleared.wait()
            return {"outputs": {"out": value}}

    queue.executor.registry._classes["hold"] = Hold
    workflow = {
        "nodes": [node("script"), node("hold"), node("cp", "checkpoint"), node("analyse")],
        "edges": [edge("script", "hold", "value"), edge("hold", "cp", "input"), edge("cp", "analyse", "value", "passthrough")],
    }
    await queue.submit(workflow, "orig")
    await asyncio.wait_for(waits.wait(), 30)
    HIDDEN["holds"] = "NEW"
    queue.executor.cache.clear()
    cleared.set()
    assert {"cp": "completed", "analyse": "failed"}.items() <= states(await _finish(queue, "orig")).items()

    HIDDEN["broken"] = ""
    await queue.retry("orig", "retry")
    result = await _finish(queue, "retry")
    assert result["outputs"]["analyse"]["out"] == "analysed NEW", _log(result)
    assert "the execution cache was cleared since then" in _log(result) and "Starts from the beginning" in _log(result)


@pytest.mark.asyncio
async def test_a_checkpoint_of_a_run_that_went_on_from_one_before_the_clearing_is_no_newer(queue: RunQueue) -> None:
    def last(folder: Path, value: Any = None, **_: Any) -> str:
        if HIDDEN["last"]:
            raise RuntimeError("disk full")
        return str(value)

    HIDDEN["last"] = "yes"
    queue.executor.registry._classes["last"] = step(last)
    workflow = _before("a step")
    workflow["nodes"] += [node("cp2", "checkpoint"), node("last")]
    workflow["edges"] += [edge("analyse", "cp2", "input"), edge("cp2", "last", "value", "passthrough")]
    await queue.submit(workflow, "orig")
    await _finish(queue, "orig")
    HIDDEN.update(holds="NEW", broken="")
    queue.executor.cache.clear()
    await queue.submit(workflow, "by-hand", options={"resume_checkpoint": _checkpoint_of(queue, "orig")})
    assert {"cp": "resumed", "cp2": "completed", "last": "failed"}.items() <= states(await _finish(queue, "by-hand")).items()

    HIDDEN["last"] = ""
    await queue.retry("by-hand", "retry")
    result = await _finish(queue, "retry")
    assert result["outputs"]["last"]["out"] == "analysed NEW", _log(result)
    assert _log(result).count("the execution cache was cleared since then") == 2, "neither checkpoint serves"
    assert "Starts from the beginning" in _log(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("remedy", ["cleared", "cache off", "nothing"])
async def test_a_checkpoint_that_a_person_chooses_stays_usable_with_a_warning(queue: RunQueue, remedy: str) -> None:
    workflow = _before("a step")
    await queue.submit(workflow, "orig")
    await _finish(queue, "orig")
    if remedy == "cleared":
        queue.executor.cache.clear()
    elif remedy == "cache off":
        await queue.submit(workflow, "again", force=True)
        await _finish(queue, "again")
    HIDDEN.update(holds="NEW", broken="")
    chosen = {"resume_checkpoint": _checkpoint_of(queue, "orig")}
    result = await queue.executor.execute("by-hand", workflow, options=chosen)

    assert result["node_results"]["cp"]["status"] == "resumed" and result["outputs"]["analyse"]["out"] == "analysed OLD"
    (note,) = result["metadata"]["start_notes"]
    assert (note["level"] == "warn") is (remedy != "nothing")
    assert ("because it was chosen, although" in note["message"]) is (remedy != "nothing")


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [RunStatus.FAILED, RunStatus.INTERRUPTED, RunStatus.CANCELLED])
@pytest.mark.parametrize("recorded", [True, False])
async def test_a_retry_of_a_run_without_an_end_does_not_repeat_a_finished_loop(
    queue: RunQueue, status: RunStatus, recorded: bool
) -> None:
    await queue.submit(_before("a loop"), "orig")
    await _finish(queue, "orig")
    assert ALIGNED == ["s1", "s2"]
    original = queue._find("orig")
    assert original is not None
    original.status = status
    if not recorded:  # The app was closed before the run could say anything.
        original.result = None
    ALIGNED.clear()
    HIDDEN["broken"] = ""
    await queue.retry("orig", "retry")
    result = await _finish(queue, "retry")
    assert result["status"] == "completed" and ALIGNED == []


@pytest.mark.asyncio
async def test_a_run_that_was_really_stopped_goes_on_beside_the_checkpoint_too(
    queue: RunQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The step beside the checkpoint began after it was written; the stopped run says what that step had read."""
    monkeypatch.setenv("BIONODULO_MAX_WORKERS", "1")
    started = asyncio.Event()

    class Waits(step(_analyse)):  # type: ignore[misc]
        async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
            if HIDDEN["broken"]:
                started.set()
                await asyncio.sleep(30)
            return {"outputs": {"out": f"analysed {value}"}}

    queue.executor.registry._classes["analyse"] = Waits
    await queue.submit(_before("beside it"), "orig")
    await asyncio.wait_for(started.wait(), 30)
    await queue.cancel("orig")
    assert (await _finish(queue, "orig"))["status"] == "cancelled"
    ALIGNED.clear()
    HIDDEN["broken"] = ""
    await queue.retry("orig", "retry")
    result = await _finish(queue, "retry")
    assert states(result)["cp"] == "resumed" and ALIGNED == [], _log(result)


@pytest.mark.asyncio
async def test_the_log_says_when_no_checkpoint_of_the_run_serves(queue: RunQueue) -> None:
    await queue.submit(_before("beside it"), "orig")
    result = await _finish(queue, "orig")
    # The step beside the checkpoint did not finish, so going on would leave it out.
    result["node_results"]["script"]["status"] = result["metadata"]["nodes"]["script"]["status"] = "cancelled"
    HIDDEN["broken"] = ""
    await queue.retry("orig", "retry")
    retried = await _finish(queue, "retry")
    assert "Starts from the beginning: no checkpoint of the run it repeats covers" in _log(retried)
    await queue.retry("retry", "twice")
    assert _log(await _finish(queue, "twice")) == "", "a run that completed is simply run again"


def test_a_cleared_store_has_another_name_each_time_and_counts_only_results(tmp_path: Path) -> None:
    store = CacheStore(tmp_path / "cache")
    assert store.last_cleared() is None
    store.write_marker("k", {})
    assert store.clear() == 1
    first = store.last_cleared()
    assert first and store.clear() == 0 and store.last_cleared() not in (None, first)
    store.close()


def test_what_the_steps_of_an_inner_run_are_called_reaches_the_step_around_it(tmp_path: Path) -> None:
    outer = FilesRead(tmp_path)
    FilesRead(tmp_path, outer).note_called("k", "k+1")
    assert outer.called == {"k": "k+1"}


# The record of a run


def _file(folder: Path, name: str) -> str:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(name, encoding="utf-8")
    return str(path)


def _link_folder(link: Path, to: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(to), str(link))
    else:
        os.symlink(to, link, target_is_directory=True)


def _record(engine: WorkflowExecutor, run_id: str) -> dict[str, dict[str, Any]]:
    path = engine.workspace_dir / "runs" / run_id / "ro-crate" / "ro-crate-metadata.json"
    return {entity["@id"]: entity for entity in json.loads(path.read_text(encoding="utf-8"))["@graph"]}


def _hashed(record: dict[str, dict[str, Any]]) -> list[str]:
    return sorted(entity["name"] for entity in record.values() if re.fullmatch("[0-9a-f]{64}", entity.get("bionodulo:sha256", "")))


def test_every_file_that_came_out_is_in_the_record_with_its_hash(tmp_path: Path) -> None:
    def pair(folder: Path, **_: Any) -> list[str]:
        return [_file(folder, f"t_R{number}.fq") for number in (1, 2)]

    def report(folder: Path, **_: Any) -> str:
        _file(folder, "qc/a.html")
        return str(Path(_file(folder, "qc/images/plot.svg")).parent.parent)

    def named(folder: Path, value: Any = None, **_: Any) -> dict[str, Any]:
        return {"table": _file(folder, f"{value}.tsv"), "rows": 3}

    engine = engine_with(tmp_path, {"pair": step(pair), "report": step(report), "one": step(lambda folder, **_: _file(folder, "one.txt")), "named": step(named)})
    workflow = {
        "nodes": [node("pair"), node("report"), node("one"), node("loop", "foreach", items=["x", "y"]), node("named")],
        "edges": [edge("loop", "named", "value", "iteration")],
    }
    result = run(engine, "r", workflow)
    record = _record(engine, "r")

    assert _hashed(record) == ["a.html", "one.txt", "plot.svg", "t_R1.fq", "t_R2.fq", "x.tsv", "y.tsv"]
    folder_id = Path(result["outputs"]["report"]["out"]).resolve().as_uri() + "/"
    assert record[folder_id]["@type"] == "Dataset"
    assert [record[part["@id"]]["name"] for part in record[folder_id]["hasPart"]] == ["a.html", "plot.svg"]
    assert record["#run-report"]["result"] == [{"@id": folder_id}]
    assert len(record["#run-pair"]["result"]) == 2
    root = record["./"]
    assert {"@id": folder_id} in root["hasPart"] and root["bionodulo:folderFilesLimit"] == 10_000
    assert "bionodulo:filesLeftOut" not in root
    linked = {ref["@id"] for entity in record.values() for name in ("hasPart", "result") for ref in entity.get(name, [])}
    assert linked <= set(record), "every reference leads to an entity"

    # A run that takes everything from the store has the same record.
    run(engine, "s", workflow)
    assert _hashed(_record(engine, "s")) == _hashed(record)
    engine.cache.close()


def test_the_record_says_how_many_files_it_leaves_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rocrate_export, "FOLDER_FILES_LIMIT", 2)

    def many(folder: Path, **_: Any) -> list[str]:
        for number in range(5):
            _file(folder, f"out/{number}.txt")
        return [str(folder / "out"), str(folder / "out" / "4.txt")]

    engine = engine_with(tmp_path, {"many": step(many)})
    run(engine, "r", {"nodes": [node("many")], "edges": []})
    record = _record(engine, "r")
    engine.cache.close()

    # An output that is a file itself is listed whatever the limit.
    assert _hashed(record) == ["0.txt", "1.txt", "4.txt"]
    (folder,) = (entity for entity in record.values() if entity["@type"] == "Dataset" and entity["@id"] != "./")
    assert folder["bionodulo:filesLeftOut"] == record["./"]["bionodulo:filesLeftOut"] == 3
    assert folder["description"] == "Not listed here: 3 (a record lists at most 2 files of output folders)."
    assert record["./"]["bionodulo:folderFilesLimit"] == 2


def test_a_folder_the_run_was_given_is_named_and_not_read(tmp_path: Path) -> None:
    _file(tmp_path / "mine", "private.txt")
    engine = engine_with(tmp_path / "ws", {"hand_on": step(lambda folder, **_: str(tmp_path / "mine"))})
    run(engine, "r", {"nodes": [node("hand_on")], "edges": []})
    record = _record(engine, "r")
    engine.cache.close()
    (folder,) = (entity for entity in record.values() if entity.get("name") == "mine")
    assert folder["description"] == "A folder from outside the run. Its files are not listed."
    assert _hashed(record) == []


def test_a_link_that_is_an_output_counts_by_the_folder_it_leads_to(tmp_path: Path) -> None:
    _file(tmp_path / "disk", "private.txt")

    def links(folder: Path, value: Any = None, **_: Any) -> dict[str, Any]:
        folder.mkdir(parents=True, exist_ok=True)
        _link_folder(folder / "outside", tmp_path / "disk")
        _link_folder(folder / "of a step", Path(value))
        return {"outside": str(folder / "outside"), "of a step": str(folder / "of a step")}

    engine = engine_with(tmp_path / "ws", {"makes": step(lambda folder, **_: str(Path(_file(folder, "out/a.txt")).parent)), "links": step(links)})
    assert run(engine, "r", {"nodes": [node("makes"), node("links")], "edges": [edge("makes", "links", "value")]})["status"] == "completed"
    record = _record(engine, "r")
    engine.cache.close()
    outside = record[f"{(tmp_path / 'disk').resolve().as_uri()}/"]
    assert outside["description"] == "A folder from outside the run. Its files are not listed." and "hasPart" not in outside
    assert _hashed(record) == ["a.txt"]


def test_a_group_is_recorded_by_the_record_of_its_own(tmp_path: Path) -> None:
    engine = engine_with(tmp_path, {"one": step(lambda folder, **_: _file(folder, "one.txt"))})
    run(engine, "r", {"nodes": [group("g", [node("one")], [], gives={"out": ("one", "out")})], "edges": []})
    record = _record(engine, "r")
    engine.cache.close()
    assert _hashed(record) == ["one.txt", "ro-crate-metadata.json"]
    inner = tmp_path / "runs" / "r" / "g" / "ro-crate" / "ro-crate-metadata.json"
    assert inner.resolve().as_uri() in record


def test_a_link_in_an_output_folder_is_not_followed_to_another_folder(tmp_path: Path) -> None:
    out, other = tmp_path / "out", tmp_path / "other"
    _file(out, "a.txt")
    _file(other, "b.txt")
    _link_folder(out / "link", other)
    crate = rocrate_export.build_run_crate({"nodes": [{"id": "x", "type": "x"}]}, run_summary={"nodes": {"x": {"status": "completed", "outputs": {"out": str(out)}}}})
    record = {entity["@id"]: entity for entity in crate["@graph"]}
    assert _hashed(record) == ["a.txt"]
    assert "1 (a link leads to another folder)" in record[f"{out.resolve().as_uri()}/"]["description"]


def test_a_run_that_is_stopped_while_the_hashes_are_worked_out_has_a_record_that_says_so(tmp_path: Path) -> None:
    summary = {"nodes": {"x": {"status": "completed", "outputs": {"out": _file(tmp_path, "slow.bin")}}}}
    crate = rocrate_export.build_run_crate({"nodes": [{"id": "x", "type": "x"}]}, run_summary=summary, stopped=lambda: True)
    (entity,) = (entity for entity in crate["@graph"] if entity.get("name") == "slow.bin")
    assert "bionodulo:sha256" not in entity and "the run was stopped" in entity["description"]


def test_a_file_that_changed_gets_another_hash(tmp_path: Path) -> None:
    path = Path(_file(tmp_path, "x.txt"))
    first = rocrate_export._sha256(path, lambda: False)
    path.write_text("something longer", encoding="utf-8")
    assert rocrate_export._sha256(path, lambda: False) not in (None, first)


def test_much_to_read_is_announced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rocrate_export, "_WORTH_A_WORD", 1)
    engine = engine_with(tmp_path, {"one": step(lambda folder, **_: _file(folder, "one.txt"))})
    log: list[str] = []
    run(engine, "r", {"nodes": [node("one")], "edges": []}, log)
    engine.cache.close()
    assert "Works out the checksums of 1 files, 0.0 GB, for the record of the run" in log
