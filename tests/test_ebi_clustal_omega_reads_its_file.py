"""EBI Clustal Omega sends the sequences of the file it is given, never the path of the file."""

from __future__ import annotations

import bz2
import gzip
import json
import lzma
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from bionodulo.execution.executor import WorkflowExecutor
from tests.execution.test_stored_results_keep_their_files import edge, node, step
from tests.support.builtin_registry import builtin_node_class
from tests.support.executor_doubles import StubRegistry, execution_settings

pytestmark = pytest.mark.asyncio

THREE = ">a one\nMKTAYIAK\n>b\nMKTAYIAR\n>c\nMKTAYIAQ\n"
TWO = ">a\nMKTAYIAK\n>b\nMKTAYIAR\n"
ALIGNED = ">a\nMKTAYIAK\n>b\nMKTAYIAR\n>c\nMKTAYIAQ\n"
TREE = "(a:0.1,(b:0.2,c:0.3):0.4);\n"


class Service:
    """Stands in for the service: takes a job, ends it at once and hands out its results."""

    def __init__(self) -> None:
        self.results = {"out": "log", "aln-fasta": ALIGNED, "phylotree": TREE}
        self.jobs: list[dict[str, str]] = []
        self.asked: list[str] = []

    async def answer(self, _client: Any, method: str, url: str, **request: Any) -> httpx.Response:
        place = url.split("/rest/clustalo/")[1]
        asked = httpx.Request(method, url, data=request.get("data"))
        self.asked.append(place)
        if place == "run":
            form = parse_qs(asked.content.decode(), keep_blank_values=True, strict_parsing=True)
            self.jobs.append({name: value for name, (value,) in form.items()})
            text = "JOB1"
        elif place == "status/JOB1":
            text = "FINISHED"
        elif place == "resulttypes/JOB1":
            types = "".join(f"<type><identifier>{name}</identifier></type>" for name in self.results)
            text = f"<types>{types}</types>"
        else:
            text = self.results.get(place.removeprefix("result/JOB1/"), "")
            if not text:
                return httpx.Response(400, text="no such result", request=asked)
        return httpx.Response(200, text=text, request=asked)


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> Service:
    builtin_node_class("ebi_clustal_omega")  # Loads the modules.
    stand_in = Service()

    async def answer(client: Any, method: str, url: str, **request: Any) -> httpx.Response:
        return await stand_in.answer(client, method, url, **request)

    monkeypatch.setattr(sys.modules["bionodulo.nodes.builtin.api.http"].APIHttpClient, "_dispatch", answer)
    limiter = _module().EBI_CLUSTALO_RATE_LIMITER
    monkeypatch.setattr(type(limiter), "acquire", _at_once)
    return stand_in


async def _at_once(*_: Any, **__: Any) -> None:
    return None


def _module() -> Any:
    return sys.modules[builtin_node_class("ebi_clustal_omega").__module__]


async def _run(sequences: Any, folder: Path, **settings: Any) -> dict[str, Any]:
    values = {"sequences": sequences, "email": "a@example.org", **settings}
    context = SimpleNamespace(node_dir=folder / "step")
    result = await builtin_node_class("ebi_clustal_omega")().run(**values, context=context)
    return result["outputs"]


def _file(folder: Path, content: str | bytes, name: str = "proteins.fasta") -> Path:
    path = folder / name
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    return path


async def test_the_sequences_of_a_file_are_sent_and_not_its_path(service: Service, tmp_path: Path) -> None:
    path = _file(tmp_path, THREE)
    outputs = await _run(str(path), tmp_path)

    (job,) = service.jobs
    assert job["sequence"] == THREE
    assert path.name not in json.dumps(job)
    # Byte for byte: a tool in Linux reads them, and Windows would write other line ends.
    assert Path(outputs["alignment"]).read_bytes() == ALIGNED.encode()
    assert Path(outputs["tree"]).read_bytes() == TREE.encode()


async def test_a_link_and_a_path_in_the_workspace_both_bring_the_sequences(service: Service, tmp_path: Path) -> None:
    def sequences(folder: Path, **_: Any) -> str:
        folder.mkdir(parents=True, exist_ok=True)
        return str(_file(folder, THREE))

    (tmp_path / "in").mkdir()
    _file(tmp_path / "in", THREE.replace("MK", "WK"))
    classes = {"sequences": step(sequences), "ebi_clustal_omega": builtin_node_class("ebi_clustal_omega")}
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry(classes),
        settings=execution_settings(),
    )
    linked = node("linked", "ebi_clustal_omega", email="a@example.org")
    typed = node("typed", "ebi_clustal_omega", email="a@example.org", sequences="in/proteins.fasta")
    workflow = {"nodes": [node("sequences"), linked, typed], "edges": [edge("sequences", "linked", "sequences")]}
    result = await executor.execute("run", workflow)

    assert {result["node_results"][name]["status"] for name in ("linked", "typed")} == {"completed"}, result
    assert sorted(job["sequence"] for job in service.jobs) == [THREE, THREE.replace("MK", "WK")]


async def test_a_file_from_windows_or_with_a_byte_order_mark_is_read(service: Service, tmp_path: Path) -> None:
    await _run(str(_file(tmp_path, b"\xef\xbb\xbf" + THREE.replace("\n", "\r\n").encode())), tmp_path)
    assert service.jobs[0]["sequence"] == THREE


@pytest.mark.parametrize("text", [THREE, THREE.rstrip(), "\n" + THREE])
async def test_a_typed_text_still_works(service: Service, tmp_path: Path, text: str) -> None:
    await _run(text, tmp_path)
    assert service.jobs[0]["sequence"].strip() == THREE.strip()


def _folder(folder: Path) -> Path:
    path = folder / "proteins.fasta"
    path.mkdir()
    return path


REFUSED: dict[str, tuple[Callable[[Path], Path], str]] = {
    "two sequences": (lambda folder: _file(folder, TWO), "at least three FASTA records, but proteins.fasta holds 2"),
    "no FASTA": (lambda folder: _file(folder, "MKTAYIAK\n"), "at least three FASTA records, but proteins.fasta holds 0"),
    "missing": (lambda folder: folder / "proteins.fasta", "no file proteins.fasta"),
    "a folder": (_folder, "no file proteins.fasta"),
    "empty": (lambda folder: _file(folder, ""), "proteins.fasta is empty"),
    "blank": (lambda folder: _file(folder, " \n\n"), "proteins.fasta is empty"),
    "not text": (lambda folder: _file(folder, b">a\n\xff\xfe\x00"), "proteins.fasta is not a text file in UTF-8"),
    "utf-16": (lambda folder: _file(folder, THREE.encode("utf-16-le")), "proteins.fasta is not a text file in UTF-8"),
    # The first bytes say how a file is packed, not its name.
    "gzip": (lambda folder: _file(folder, gzip.compress(THREE.encode())), "proteins.fasta is packed with gzip"),
    "bzip2": (lambda folder: _file(folder, bz2.compress(THREE.encode())), "proteins.fasta is packed with bzip2"),
    "xz": (lambda folder: _file(folder, lzma.compress(THREE.encode())), "proteins.fasta is packed with xz"),
}


@pytest.mark.parametrize("case", REFUSED)
async def test_a_file_that_cannot_be_aligned_stops_with_its_name(service: Service, tmp_path: Path, case: str) -> None:
    make, sentence = REFUSED[case]
    with pytest.raises(ValueError) as stopped:
        await _run(str(make(tmp_path)), tmp_path)
    assert sentence in str(stopped.value)
    assert service.asked == []


async def test_a_file_that_may_not_be_read_stops_with_its_name(
    service: Service, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_path: Path) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(_module(), "packing_of", refuse)
    with pytest.raises(ValueError, match="proteins.fasta cannot be read: Permission denied"):
        await _run(str(_file(tmp_path, THREE)), tmp_path)
    assert service.asked == []


async def test_a_typed_text_that_is_no_fasta_is_not_sent(service: Service, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no file MKTAYIAK"):
        await _run("MKTAYIAK", tmp_path)
    with pytest.raises(ValueError, match="at least three FASTA records, but the text holds 2"):
        await _run(TWO, tmp_path)
    with pytest.raises(ValueError, match="needs a FASTA file"):
        await _run("", tmp_path)
    assert service.asked == []


async def test_the_limits_of_the_service_are_said_before_anything_is_sent(service: Service, tmp_path: Path) -> None:
    most = "".join(f">s{number}\nMK\n" for number in range(4000))
    await _run(str(_file(tmp_path, most)), tmp_path)
    assert len(service.jobs) == 1

    with pytest.raises(ValueError, match="at most 4,000 sequences, and proteins.fasta holds 4,001"):
        await _run(str(_file(tmp_path, most + ">one more\nMK\n")), tmp_path)
    large = THREE + "M" * (4 * 1024 * 1024)
    with pytest.raises(ValueError, match="at most 4 MB, and proteins.fasta is larger"):
        await _run(str(_file(tmp_path, large)), tmp_path)
    with pytest.raises(ValueError, match="at most 4 MB, and the text is larger"):
        await _run(large, tmp_path)
    assert len(service.jobs) == 1


async def test_a_file_is_read_beside_the_event_loop(
    service: Service, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    readers: list[threading.Thread] = []
    packing_of = _module().packing_of

    def watched(path: Path) -> str | None:
        readers.append(threading.current_thread())
        return packing_of(path)

    monkeypatch.setattr(_module(), "packing_of", watched)
    await _run(str(_file(tmp_path, THREE)), tmp_path)
    assert readers and threading.current_thread() not in readers


@pytest.mark.parametrize("listed", ["aln-fasta", "fa"])
async def test_the_alignment_is_taken_under_the_name_the_service_lists(
    service: Service, tmp_path: Path, listed: str
) -> None:
    # With more formats asked for, the one that was chosen is not the first.
    service.results = {"aln-clustal_num": "CLUSTAL", listed: ALIGNED, "phylotree": TREE}
    outputs = await _run(str(_file(tmp_path, THREE)), tmp_path, add_formats=True)
    assert Path(outputs["alignment"]).read_text(encoding="utf-8") == ALIGNED
    assert service.jobs[0]["addformats"] == "true"
