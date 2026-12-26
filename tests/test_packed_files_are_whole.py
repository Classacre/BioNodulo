"""A packed file that breaks off stops the run where it enters the workflow, and a whole one is read once.

bwa mem 0.7.19, minimap2 2.30, kallisto 0.52.0, hisat2 2.2.2 and seqtk 1.4 end with exit code 0 where such a file
breaks off, so nothing behind the check would notice it.
"""

from __future__ import annotations

import asyncio
import bz2
import gzip
import io
import json
import lzma
import os
import struct
import tarfile
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.core.files_read import listed_in
from bionodulo.execution.cache import CacheStore
from bionodulo.execution.engine import node_runner
from bionodulo.execution.errors import NodeCancelledError
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.manager import example_data
from bionodulo.nodes import packed_files
from bionodulo.nodes.builtin.input_family import adapter as input_adapter
from bionodulo.nodes.command_node import CommandNode
from bionodulo.nodes.packed_files import Finding, Reading, look_into, reading_for, require_whole
from tests.execution.test_stored_results_keep_their_files import Step, edge, executor_for, node, step
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry

READS = "".join(f"@r{number}\n{'ACGT'[number % 4] * 9}{number * 7919 % 1000}\n+\nFFFF\n" for number in range(600)).encode()
END_OF_BGZIP = bytes.fromhex("1f8b08040000000000ff0600424302001b0003000000000000000000")


def _block(data: bytes) -> bytes:
    """One block as bgzip writes it (SAM/BAM specification, 4.1)."""
    pack = zlib.compressobj(6, zlib.DEFLATED, -15)
    packed = pack.compress(data) + pack.flush()
    head = b"\x1f\x8b\x08\x04\0\0\0\0\0\xff\x06\0BC\x02\0" + struct.pack("<H", len(packed) + 25)
    return head + packed + struct.pack("<II", zlib.crc32(data), len(data))


BLOCKS = [_block(READS[start : start + 5000]) for start in range(0, len(READS), 5000)]
PACK: dict[str, Callable[[bytes], bytes]] = {
    "gz": gzip.compress,
    "bz2": bz2.compress,
    "xz": lzma.compress,
    "parts.gz": lambda data: b"".join(gzip.compress(data[start : start + 5000]) for start in range(0, len(data), 5000)),
    "bgz": lambda _data: b"".join(BLOCKS) + END_OF_BGZIP,
}


@pytest.fixture(autouse=True)
def _nothing_is_known() -> Iterator[None]:
    packed_files._FINDINGS.forget_all()
    yield
    packed_files._FINDINGS.forget_all()


@pytest.fixture
def read(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The names of the files that are read to their end, one for each reading."""
    names: list[str] = []
    really = packed_files._read_to_end

    def noted(path: Path, packing: str, tell: Callable[[int], None]) -> Finding:
        names.append(path.name)
        return really(path, packing, tell)

    monkeypatch.setattr(packed_files, "_read_to_end", noted)
    return names


def _file(folder: Path, name: str, content: bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(content)
    return folder / name


def _whole(folder: Path, name: str = "whole_1.fq.gz") -> Path:
    return _file(folder, name, gzip.compress(READS))


def _broken(folder: Path, name: str = "cut_2.fq.gz") -> Path:
    packed = gzip.compress(READS)
    return _file(folder, name, packed[: len(packed) * 6 // 10])


class Log:
    """A reading that keeps what it tells."""

    def __init__(self, **more: Any) -> None:
        self.lines: list[tuple[str, str]] = []
        self.bar: list[tuple[str, int, int, bool]] = []
        self.reading = Reading(
            log=lambda level, message: self.lines.append((level, message)),
            progress=lambda *told: self.bar.append(told),
            **more,
        )


# What the file holds


@pytest.mark.parametrize("ending", PACK)
def test_a_whole_file_passes_and_one_cut_anywhere_does_not(ending: str, tmp_path: Path) -> None:
    packed = PACK[ending](READS)
    whole = _file(tmp_path, f"whole.{ending}", packed)
    assert gzip.decompress(packed) == READS if ending.endswith("gz") else True
    require_whole([whole])
    between = {sum(map(len, BLOCKS[:number])) for number in range(1, len(BLOCKS) + 1)} if ending == "bgz" else set()
    if ending == "parts.gz":
        # Between two parts nothing says that another one should follow.
        between = {sum(len(gzip.compress(READS[s : s + 5000])) for s in range(0, end, 5000)) for end in range(5000, len(READS), 5000)}
    head = 7 if ending == "xz" else 5 if ending == "bz2" else 1
    size = len(packed)
    cuts = {*range(head, head + 12), size // 3, size // 2, size * 9 // 10, *range(size - 9, size)} - between
    for cut in sorted(cuts):
        with pytest.raises(ValueError, match=r"^cut\..* could not be read to its end: .* is not complete, or damaged\. Copy or"):
            require_whole([_file(tmp_path, f"cut.{ending}", packed[:cut])])


@pytest.mark.parametrize("content", [b"", b"@r1\nACGT\n+\nFFFF\n", b"BZh is how this text begins\n", b"\x28\xb5\x2f\xfd\x04\x58"])
def test_what_is_not_packed_or_cannot_be_unpacked_here_is_left_alone(content: bytes, tmp_path: Path, read: list[str]) -> None:
    require_whole([_file(tmp_path, "reads.fq.gz", content), tmp_path / "missing.gz"])
    assert read == []


def test_the_first_bytes_decide_and_not_the_name(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="reads.fq could not be read"):
        require_whole([_broken(tmp_path, "reads.fq")])


def test_a_damaged_byte_in_the_middle_is_found(tmp_path: Path) -> None:
    packed = bytearray(gzip.compress(READS))
    packed[len(packed) // 2] ^= 0xFF
    with pytest.raises(ValueError, match="is not complete, or damaged"):
        require_whole([_file(tmp_path, "reads.gz", bytes(packed))])


def test_a_file_much_larger_unpacked_does_not_fill_the_memory(tmp_path: Path) -> None:
    zeros = gzip.compress(bytes(30_000_000))
    require_whole([_file(tmp_path, "zeros.gz", zeros)])
    with pytest.raises(ValueError, match="breaks off"):
        require_whole([_file(tmp_path, "cut.gz", zeros[:-9])])


def test_zeros_behind_the_last_part_are_nothing_and_anything_else_gets_a_word(tmp_path: Path) -> None:
    log = Log()
    with reading_for(log.reading):
        require_whole([_file(tmp_path, "tape.gz", gzip.compress(READS) + bytes(1000))])
        assert log.lines == []
        more = _file(tmp_path, "more.gz", gzip.compress(READS) + READS)
        require_whole([more])
        assert log.lines == [("warn", f"In more.gz something follows that is not packed. Most programs leave it out: {more}")]
        with pytest.raises(ValueError, match="more.gz could not be read to its end: what follows"):
            require_whole([more], nothing_behind=True)


def test_a_file_as_bgzip_ends_it_is_not_read(tmp_path: Path, read: list[str]) -> None:
    require_whole([_file(tmp_path, "whole.bgz", PACK["bgz"](READS))])
    assert read == []


def test_a_bgzip_file_without_its_last_block_gets_one_warning_each_time(tmp_path: Path, read: list[str]) -> None:
    path = _file(tmp_path, "sensor.fq.gz", b"".join(BLOCKS))
    for _again in range(2):
        log = Log()
        with reading_for(log.reading):
            require_whole([path])
        assert len(log.lines) == 1 and log.lines[0][0] == "warn"
        assert "sensor.fq.gz was made by bgzip and lacks the block that ends such a file" in log.lines[0][1]
    assert read == ["sensor.fq.gz"]


def test_an_error_of_the_computer_is_not_called_a_broken_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def gone(_file: object, _size: int) -> bytes:
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(packed_files._Told, "read", gone)
    with pytest.raises(ValueError, match="could not be read to its end: .*Input/output error$"):
        require_whole([_whole(tmp_path)])


# Once for each file


def test_a_file_is_read_again_only_when_it_changed(tmp_path: Path, read: list[str]) -> None:
    path = _whole(tmp_path)
    require_whole([path, str(path)])
    require_whole([path])
    assert read == [path.name]
    path.write_bytes(gzip.compress(READS * 2))
    require_whole([path])
    assert read == [path.name] * 2
    before = path.stat()
    path.write_bytes(path.read_bytes()[:-20] + bytes(20))  # The same size, another time.
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 10**9))
    with pytest.raises(ValueError, match="is not complete"):
        require_whole([path])


def test_a_restart_does_not_read_a_large_file_again(tmp_path: Path, read: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(packed_files, "_WORTH_A_NOTE", 1000)
    path, small = _whole(tmp_path), _file(tmp_path, "small.gz", gzip.compress(b"x"))
    for _start in range(2):
        packed_files._FINDINGS.forget_all()
        store = CacheStore(tmp_path / "cache")
        with reading_for(Reading(notes=store)):
            require_whole([path, small])
        assert store.folders_in_use(tmp_path) == frozenset()
        store.close()
    assert sorted(read) == ["small.gz", "small.gz", path.name]
    store = CacheStore(tmp_path / "cache")
    assert store.clear() == 0  # It counts results, and these are none.
    assert store.whole_file(packed_files._name_of(path)) is None
    store.close()


def _held_reading(monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], threading.Event, threading.Event]:
    """Readings that go on until they are let go."""
    names: list[str] = []
    started, go = threading.Event(), threading.Event()

    def slow(path: Path, _packing: str, tell: Callable[[int], None]) -> Finding:
        names.append(path.name)
        started.set()
        while not go.wait(0.01):
            tell(0)
        return Finding()

    monkeypatch.setattr(packed_files, "_read_to_end", slow)
    return names, started, go


def test_two_steps_that_need_a_file_at_the_same_time_wait_for_one_reading(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    names, started, go = _held_reading(monkeypatch)
    path = _whole(tmp_path)
    steps = [threading.Thread(target=require_whole, args=([path],)) for _ in range(3)]
    for one in steps:
        one.start()
    assert started.wait(20)
    go.set()
    for one in steps:
        one.join(20)
    assert names == [path.name]


def test_who_waits_reads_on_when_the_reader_is_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    names, started, go = _held_reading(monkeypatch)
    path, stop, ends = _whole(tmp_path), threading.Event(), []

    def one(reading: Reading) -> None:
        try:
            with reading_for(reading):
                ends.append(look_into([path]))
        except NodeCancelledError:
            ends.append("stopped")

    first = threading.Thread(target=one, args=(Reading(stopped=stop.is_set),))
    first.start()
    assert started.wait(20)
    started.clear()
    second = threading.Thread(target=one, args=(Reading(),))
    second.start()
    stop.set()
    first.join(20)
    assert started.wait(20), "the second one took over"
    go.set()
    second.join(20)
    assert ends == ["stopped", {path: Finding()}]
    assert names == [path.name] * 2


def test_files_are_read_side_by_side_on_the_cores_of_the_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now, most, lock = 0, 0, threading.Lock()

    def one(_path: Path, _packing: str, _tell: Callable[[int], None]) -> Finding:
        nonlocal now, most
        with lock:
            now += 1
            most = max(most, now)
        time.sleep(0.05)
        with lock:
            now -= 1
        return Finding()

    monkeypatch.setattr(packed_files, "_read_to_end", one)
    files = [_whole(tmp_path, f"r{number}.gz") for number in range(6)]
    for cores in (1, 3):
        packed_files._FINDINGS.forget_all()
        most = 0
        with reading_for(Reading(cores=cores)):
            require_whole(files)
        assert most == cores


def test_the_others_are_not_read_on_when_one_is_broken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def one(path: Path, _packing: str, tell: Callable[[int], None]) -> Finding:
        if path.name == "cut.gz":
            return Finding(broken="it breaks off")
        while True:  # It would be read for ever.
            tell(1)
            time.sleep(0.005)

    monkeypatch.setattr(packed_files, "_read_to_end", one)
    with reading_for(Reading(cores=2)), pytest.raises(ValueError, match="cut.gz could not be read to its end: it breaks off"):
        require_whole([_whole(tmp_path, "long.gz"), _whole(tmp_path, "cut.gz")])


def test_a_person_sees_that_a_large_file_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _whole(tmp_path)
    log = Log()
    with reading_for(log.reading):
        require_whole([path])
    assert log.lines == log.bar == [], "a small one needs no word"
    packed_files._FINDINGS.forget_all()
    monkeypatch.setattr(packed_files, "_WORTH_A_WORD", 1000)
    log = Log()
    with reading_for(log.reading):
        require_whole([path])
    assert [level for level, _ in log.lines] == ["info"] and f"Reads {path.name}, " in log.lines[0][1]
    size = path.stat().st_size
    assert log.bar[0][0] == f"Reading {path.name} to the end" and log.bar[-1][1:] == (size, size, True)


# In a run


class Tool(Step):
    """A step of a program that would not notice."""

    ran: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {},
            "optional": {
                "reads": ("FASTQ_LIST", {}), "file": ("FILE", {}), "folder": ("DIRECTORY", {}), "out_dir": ("DIRECTORY", {}),
                "sheet": ("FILE", {}), "text": ("STRING", {}), "command": ("STRING", {}), "value": ("ANY", {}),
                "results": ("STRING", {}), "output_file": ("STRING", {}),
            },
            "hidden": {},
        }

    FILES_IN_TEXT = {"command": "words"}

    @classmethod
    def OTHER_FILES_READ(cls, inputs: dict[str, Any]) -> list[str]:
        return listed_in(inputs.get("sheet"))

    def run(self, context: Any, **_: Any) -> dict[str, Any]:
        Tool.ran.append(context.node_id)
        (context.node_dir / "made.txt").write_text("aligned", encoding="utf-8")
        return {"outputs": {"out": str(context.node_dir / "made.txt")}}


INPUTS = ("input_fastq", "input_file", "input_fasta", "input_directory", "input_vcf", "input_gff", "cwl_file_input")


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[WorkflowExecutor]:
    Tool.ran = []
    classes = {name: builtin_node_class(name) for name in (*INPUTS, "checkpoint")}
    made = executor_for(tmp_path / "ws", {**classes, "tool": Tool})
    yield made
    made.cache.close()


def _run(engine: WorkflowExecutor, *nodes: dict[str, Any], edges: Any = (), run_id: str = "r", **more: Any) -> dict[str, Any]:
    return asyncio.run(engine.execute(run_id, {"nodes": list(nodes), "edges": list(edges)}, **more))


def _unchecked(engine: WorkflowExecutor, monkeypatch: pytest.MonkeyPatch, *nodes: Any, **more: Any) -> dict[str, Any]:
    """A run of the app as it was before anybody looked."""

    async def nobody_looks(*_args: object) -> None:
        return None

    with monkeypatch.context() as before:
        before.setattr(node_runner, "check_files_brought_in", nobody_looks)
        before.setattr(input_adapter, "require_whole", lambda _files: None)
        result = _run(engine, *nodes, **more)
    packed_files._FINDINGS.forget_all()
    assert result["status"] == "completed", result
    return result


PAIR = (edge("in", "align", "reads", "reads"),)


def test_a_broken_mate_stops_the_run_at_the_input_step(engine: WorkflowExecutor, tmp_path: Path) -> None:
    data = tmp_path / "data"
    reads = [str(_whole(data)), str(_broken(data))]
    result = _run(engine, node("in", "input_fastq", reads=reads), node("align", "tool"), edges=PAIR)
    assert result["status"] == "failed"
    assert Tool.ran == []
    said = result["node_results"]["in"]["error"]
    assert "cut_2.fq.gz could not be read to its end" in said and "Copy or download it again" in said and str(data) in said


@pytest.mark.parametrize(("kind", "port"), [
    ("input_file", "file"), ("input_fasta", "reference"), ("input_vcf", "vcf"), ("input_gff", "annotation"), ("cwl_file_input", "file"),
])
@pytest.mark.parametrize("bare", [False, True])
def test_every_input_step_looks(kind: str, port: str, bare: bool, engine: WorkflowExecutor, tmp_path: Path) -> None:
    """A bare name is a file of the workspace for these steps, and only they know that."""
    broken = _broken(tmp_path / "ws", "cut.gz")
    result = _run(engine, node("in", kind, **{port: broken.name if bare else str(broken)}))
    assert "cut.gz could not be read to its end" in str(result["node_results"]["in"].get("error"))


def test_the_index_and_the_secondary_files_are_looked_at_too(engine: WorkflowExecutor, tmp_path: Path) -> None:
    whole = _file(tmp_path, "v.vcf.gz", gzip.compress(READS))
    index = _broken(tmp_path, "v.vcf.gz.tbi")
    beside = f'[{{"class": "File", "path": "{index.as_posix()}"}}]'
    for step_node in (
        node("in", "input_vcf", vcf=str(whole), vcf_index=str(index)),
        node("in", "cwl_file_input", file=str(whole), secondary_files=beside),
    ):
        result = _run(engine, step_node)
        assert "v.vcf.gz.tbi could not be read" in str(result["node_results"]["in"].get("error"))


def test_a_folder_is_looked_through(engine: WorkflowExecutor, tmp_path: Path) -> None:
    folder = tmp_path / "data"
    _whole(folder)
    _broken(folder / "lane2", "s_2.fastq.gz")
    for step_node in (node("a", "input_directory", directory=str(folder)), node("a", "tool", folder=str(folder))):
        result = _run(engine, step_node)
        said = str(result["node_results"]["a"].get("error"))
        assert "s_2.fastq.gz could not be read" in said and "can be taken out" in said
    # What a step writes to is not what it is given.
    assert _run(engine, node("a", "tool", out_dir=str(folder)))["status"] == "completed"


@pytest.mark.parametrize("given", ["list", "commas", "text", "sheet", "command", "nested"])
def test_a_path_that_is_typed_into_a_step(given: str, engine: WorkflowExecutor, tmp_path: Path) -> None:
    whole, broken = _whole(tmp_path), _broken(tmp_path)
    sheet = _file(tmp_path, "sheet.csv", f"sample,fastq_1,fastq_2\ns1,{whole.as_posix()},{broken.as_posix()}\n".encode())
    params: dict[str, Any] = {
        "list": {"reads": [str(whole), str(broken)]},
        "commas": {"reads": f"{whole},{broken}"},
        "text": {"text": f" {broken} "},
        "sheet": {"sheet": str(sheet)},
        "command": {"command": f"bwa mem ref.fa '{broken.as_posix()}'"},
        "nested": {"value": {"sample": [str(broken)]}},
    }[given]
    result = _run(engine, node("align", "tool", **params))
    assert result["status"] == "failed" and Tool.ran == []
    said = result["node_results"]["align"]["error"]
    assert "cut_2.fq.gz could not be read to its end" in said
    assert ("If the command only writes this file, delete it first" in said) == (given == "command")


def test_a_text_that_names_a_file_the_step_writes_is_none_it_is_given(engine: WorkflowExecutor, tmp_path: Path) -> None:
    left = _broken(tmp_path, "left_by_a_stopped_run.gz")
    assert _run(engine, node("a", "tool", output_file=str(left)))["status"] == "completed"


CUT = "the path of the cut file"


@pytest.mark.parametrize(("kind", "params"), [
    ("wait_for", {"condition": "file_not_exists", "path": CUT, "poll_interval": 0.1, "timeout": 20.0}),
    ("wait_for", {"condition": "elapsed_time", "seconds": 0.0, "value": CUT}),
    ("delay_wait", {"mode": "process_complete", "watch_path": CUT, "poll_interval": 0.1, "max_wait": 20.0}),
    ("delay_wait", {"mode": "delay", "delay_seconds": 0.0, "value": CUT}),
    ("sleep", {"seconds": 0.0, "value": CUT}),
    ("path_operations", {"operation": "basename", "path": CUT}),
    ("path_operations", {"operation": "join", "path": "folder", "path_b": CUT}),
    ("workflow_trigger", {"trigger_type": "file_watch", "watch_path": CUT, "watch_event": "modify"}),
])
def test_a_step_that_only_names_a_file_is_not_stopped_by_it(
    kind: str, params: dict[str, Any], engine: WorkflowExecutor, tmp_path: Path, read: list[str]
) -> None:
    """A file under transfer is one that breaks off, and two of these steps wait until it is gone."""
    engine.registry._classes[kind] = builtin_node_class(kind)  # type: ignore[union-attr]
    path = _broken(tmp_path, "incoming.fq.gz")
    waits = CUT in (params.get("watch_path"), params.get("path")) and kind in ("wait_for", "delay_wait")
    ended = threading.Timer(0.5, path.unlink)
    if waits:
        ended.start()
    result = _run(engine, node("a", kind, **{name: str(path) if value == CUT else value for name, value in params.items()}))
    ended.cancel()
    assert result["status"] == "completed", result
    assert read == [] and path.exists() is not waits


def test_what_waited_is_looked_at_by_the_step_that_reads_it(engine: WorkflowExecutor, tmp_path: Path) -> None:
    engine.registry._classes["sleep"] = builtin_node_class("sleep")  # type: ignore[union-attr]
    flow = [node("wait", "sleep", seconds=0.0, value=str(_broken(tmp_path))), node("align", "tool")]
    result = _run(engine, *flow, edges=[edge("wait", "align", "file", "value")])
    assert result["node_results"]["wait"]["status"] == "completed" and Tool.ran == []
    assert "cut_2.fq.gz could not be read to its end" in result["node_results"]["align"]["error"]


def test_every_input_that_is_only_named_is_an_input() -> None:
    for node_type, node_class in shared_builtin_registry().all().items():
        inputs = {name for section in node_class.INPUT_TYPES().values() for name in section}
        assert isinstance(node_class.FILES_ONLY_NAMED, tuple) and set(node_class.FILES_ONLY_NAMED) <= inputs, node_type


def test_a_file_that_a_step_made_is_not_read_and_one_from_elsewhere_is(
    engine: WorkflowExecutor, tmp_path: Path, read: list[str]
) -> None:
    """The rule: it lies in the folder of a step, and it came through a link."""

    def pack(folder: Path, **_: Any) -> str:
        return str(_whole(folder, "trimmed.fq.gz"))

    outside = _whole(tmp_path, "outside.fq.gz")
    engine.registry._classes |= {"pack": step(pack), "hand_on": step(lambda _folder, **_: str(outside))}  # type: ignore[union-attr]
    result = _run(engine, node("pack"), node("align", "tool"), edges=[edge("pack", "align", "file")])
    assert result["status"] == "completed" and read == []
    made = result["node_results"]["pack"]["outputs"]["out"]
    assert _run(engine, node("hand_on"), node("align", "tool"), edges=[edge("hand_on", "align", "file")], run_id="s")["status"] == "completed"
    assert read == ["outside.fq.gz"]
    # A person typed the path: the run it is from may have been stopped half way.
    assert _run(engine, node("align", "tool", file=made), run_id="t")["status"] == "completed"
    assert read == ["outside.fq.gz", "trimmed.fq.gz"]


def test_a_whole_pair_is_read_once_in_all_runs_and_its_copy_never(
    engine: WorkflowExecutor, tmp_path: Path, read: list[str]
) -> None:
    pair = [str(_whole(tmp_path, f"r_{mate}.fq.gz")) for mate in (1, 2)]
    nodes = [node("in", "input_fastq", reads=pair), node("align", "tool"), node("too", "tool", reads=pair)]
    for run_id in ("one", "two"):
        assert _run(engine, *nodes, edges=PAIR, run_id=run_id)["status"] == "completed"
    assert sorted(read) == ["r_1.fq.gz", "r_2.fq.gz"]


def test_the_copy_of_an_input_step_is_not_read_inside_a_group_either(
    engine: WorkflowExecutor, tmp_path: Path, read: list[str]
) -> None:
    """There it comes in through a port, as what a person typed on the port does."""
    group = {
        "id": "g", "type": "subgraph", "outputs": {}, "params": {
            "workflow": {"nodes": [node("align", "tool")], "edges": []}, "output_ports": [],
            "input_ports": [
                {"name": name, "innerNodeId": "align", "innerSlot": name} for name in ("reads", "folder", "file")
            ],
        },
    }
    path = _whole(tmp_path / "data")
    nodes = [node("in", "input_fastq", reads=[str(path)]), node("dir", "input_directory", directory=str(path.parent)), group]
    links = [edge("in", "g", "reads", "reads"), edge("dir", "g", "folder", "directory")]
    result = _run(engine, *nodes, edges=links)
    assert result["status"] == "completed" and Tool.ran == ["align"], result
    assert read == [path.name]
    group["params"]["file"] = str(_broken(tmp_path))
    assert "cut_2.fq.gz could not be read" in str(_run(engine, *nodes, edges=links, run_id="s")["node_results"]["g"])


def test_a_file_that_changed_between_two_runs(engine: WorkflowExecutor, tmp_path: Path) -> None:
    path = _whole(tmp_path)
    flow = [node("in", "input_fastq", reads=[str(path)]), node("align", "tool")]
    assert _run(engine, *flow, edges=PAIR)["status"] == "completed"
    _broken(tmp_path, path.name)
    assert _run(engine, *flow, edges=PAIR, run_id="s")["status"] == "failed"
    assert Tool.ran == ["align"]


@pytest.mark.parametrize("typed", [False, True])
def test_a_result_from_before_is_used_only_when_its_file_is_whole(
    typed: bool, engine: WorkflowExecutor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for path, comes_back in ((_whole(tmp_path), True), (_broken(tmp_path), False)):
        nodes = [node("align", "tool", file=str(path))] if typed else [
            node("in", "input_fastq", reads=[str(path)]), node("align", "tool")
        ]
        edges = () if typed else PAIR
        Tool.ran.clear()
        _unchecked(engine, monkeypatch, *nodes, edges=edges, run_id=f"before-{path.stem}")
        assert Tool.ran == ["align"]
        result = _run(engine, *nodes, edges=edges, run_id=f"after-{path.stem}")
        assert Tool.ran == ["align"], "nothing was calculated again"
        if comes_back:
            assert result["node_results"]["align"]["status"] == "cached"
        else:
            assert result["status"] == "failed"
            assert result["node_results"].get("align", {}).get("status") != "cached"


def test_a_checkpoint_from_before_is_used_only_when_the_file_is_whole(
    engine: WorkflowExecutor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, read: list[str]
) -> None:
    links = [*PAIR, edge("align", "cp", "input"), edge("cp", "last", "file", "output")]
    for path, fits in ((_whole(tmp_path), True), (_broken(tmp_path), False)):
        flow = [
            node("in", "input_fastq", reads=[str(path)]), node("align", "tool"),
            {**node("cp", "checkpoint", checkpoint_name="cp"), "outputs": {}}, node("last", "tool"),
        ]
        run_id = f"before-{path.stem}"
        _unchecked(engine, monkeypatch, *flow, edges=links, run_id=run_id)
        manifest = json.loads((engine.workspace_dir / "checkpoints" / "checkpoint_manifest.json").read_text(encoding="utf-8"))
        entry = manifest["latest_by_run_node"][f"{run_id}:cp"]
        read.clear()
        result = _run(engine, *flow, edges=links, run_id=f"after-{path.stem}", options={"resume_checkpoint": entry})
        assert read == [path.name]
        if fits:
            assert result["status"] == "completed", result
        else:
            assert result["status"] == "failed" and f"{path}, which step 'in' reads, is not complete" in result["error"]


def test_a_checkpoint_fits_when_a_step_before_it_only_names_a_broken_file(
    engine: WorkflowExecutor, tmp_path: Path, read: list[str]
) -> None:
    engine.registry._classes["path_operations"] = builtin_node_class("path_operations")  # type: ignore[union-attr]
    flow = [
        node("name", "path_operations", operation="stem", path=str(_broken(tmp_path))),
        {**node("cp", "checkpoint", checkpoint_name="cp"), "outputs": {}}, node("last", "tool"),
    ]
    links = [edge("name", "cp", "input", "result"), edge("cp", "last", "text", "output")]
    assert _run(engine, *flow, edges=links)["status"] == "completed"
    manifest = json.loads((engine.workspace_dir / "checkpoints" / "checkpoint_manifest.json").read_text(encoding="utf-8"))
    entry = manifest["latest_by_run_node"]["r:cp"]
    result = _run(engine, *flow, edges=links, run_id="s", options={"resume_checkpoint": entry})
    assert result["status"] == "completed", result
    assert read == []


def test_stop_ends_the_reading_of_a_large_file(engine: WorkflowExecutor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _names, started, _go = _held_reading(monkeypatch)
    before = {thread.name for thread in threading.enumerate()}

    async def main() -> dict[str, Any]:
        cancel = asyncio.Event()
        run = asyncio.create_task(engine.execute(
            "r", {"nodes": [node("in", "input_fastq", reads=[str(_whole(tmp_path))]), node("align", "tool")], "edges": list(PAIR)},
            cancel_event=cancel,
        ))
        assert await asyncio.to_thread(started.wait, 20)
        cancel.set()
        return await asyncio.wait_for(run, 10)

    assert asyncio.run(main())["status"] == "cancelled"
    assert Tool.ran == []
    assert not [thread.name for thread in threading.enumerate() if thread.name.startswith("packed-file") and thread.name not in before]


def test_stop_ends_the_walk_through_a_folder(tmp_path: Path) -> None:
    _whole(tmp_path / "a" / "b")
    asked = iter([False, False, True])
    with reading_for(Reading(stopped=lambda: next(asked))), pytest.raises(NodeCancelledError):
        packed_files.packed_files_in(tmp_path)


def test_stop_also_ends_the_check_a_step_makes_by_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CHECK_FILES is given no context, so the reading of the step reaches it another way."""
    _names, started, _go = _held_reading(monkeypatch)

    class Checks(CommandNode):
        NODE_ID = "checks"
        RETURN_TYPES = ("FILE",)
        RETURN_NAMES = ("out",)
        COMMAND = ["never", "{table}"]

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"table": ("FILE", {})}, "optional": {}, "hidden": {}}

        @classmethod
        def CHECK_FILES(cls, inputs: dict[str, Any]) -> None:
            require_whole([inputs["table"]])

    def pack(folder: Path, **_: Any) -> str:
        return str(_whole(folder, "made.gz"))

    engine = executor_for(tmp_path, {"checks": Checks, "pack": step(pack)})

    async def main() -> dict[str, Any]:
        cancel = asyncio.Event()
        run = asyncio.create_task(engine.execute(
            "r", {"nodes": [node("pack"), node("checks")], "edges": [edge("pack", "checks", "table")]}, cancel_event=cancel,
        ))
        assert await asyncio.to_thread(started.wait, 20)
        cancel.set()
        return await asyncio.wait_for(run, 10)

    try:
        assert asyncio.run(main())["status"] == "cancelled"
    finally:
        engine.cache.close()


# Downloads


class _Answer(io.BytesIO):
    headers: dict[str, str] = {}


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> list[bytes]:
    """What the server sends, one answer for each request. The connection ends early without an error."""
    answers: list[bytes] = []
    monkeypatch.setattr(input_adapter, "_urlopen", lambda _request, timeout: _Answer(answers.pop(0)))
    return answers


@pytest.mark.parametrize("name", ["reads.fq.gz", "genome.fa.gz"])
def test_a_download_that_breaks_off_is_made_again_once(name: str, engine: WorkflowExecutor, server: list[bytes]) -> None:
    packed = gzip.compress(READS if name.startswith("reads") else b">c\nACGT\n")
    kind, port = ("input_fastq", "reads") if name.startswith("reads") else ("input_fasta", "reference")
    url = f"https://example.org/{name}?token=geheim"
    get = node("in", kind, **{port: [url] if port == "reads" else url})
    server[:] = [packed[:-12], packed]
    assert _run(engine, get)["status"] == "completed" and server == []
    packed_files._FINDINGS.forget_all()
    assert _run(engine, get, run_id="s")["status"] == "completed", "it is in the download cache now"


def test_a_download_that_stays_broken_is_not_kept(engine: WorkflowExecutor, server: list[bytes]) -> None:
    packed = gzip.compress(READS)
    get = node("in", "input_fastq", reads=["https://example.org/reads.fq.gz?token=geheim"])
    server[:] = [packed[:-12], packed[:-12]]
    said = _run(engine, get)["node_results"]["in"]["error"]
    assert "The download of reads.fq.gz is not complete" in said and "geheim" not in said
    server[:] = [packed]
    assert _run(engine, get, run_id="s")["status"] == "completed"


def test_a_broken_download_from_before_is_fetched_again(
    engine: WorkflowExecutor, server: list[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    packed = gzip.compress(READS)
    get = node("in", "input_fastq", reads=["https://example.org/reads.fq.gz"])
    server[:] = [packed[:-12]]
    with monkeypatch.context() as before:
        before.setattr(input_adapter, "is_whole", lambda _path: True)
        _unchecked(engine, monkeypatch, get)
    server[:] = [packed]
    result = _run(engine, get, run_id="s")
    assert result["status"] == "completed" and server == []
    assert Path(result["node_results"]["in"]["outputs"]["read1"]).read_bytes() == packed


class _Slow(_Answer):
    """An answer that comes in small pieces, so that other steps ask while it does."""

    def read(self, size: int | None = -1) -> bytes:
        time.sleep(0.02)
        return super().read(min(size or 1, 1500) if size != -1 else 1500)


def _archive() -> bytes:
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as tar:
        entry = tarfile.TarInfo("db/reads.fq")
        entry.size = len(READS)
        tar.addfile(entry, io.BytesIO(READS))
    return packed.getvalue()


@pytest.mark.parametrize(("kind", "port", "name"), [
    ("input_fastq", "reads", "reads.fq.gz"), ("input_file", "file", "reads.fq.gz"),
    ("input_directory", "directory", "db.tar.gz"), ("input_directory", "directory", "reads.pod5"),
])
def test_steps_with_the_same_address_download_it_once(
    kind: str, port: str, name: str, engine: WorkflowExecutor, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = _archive() if name == "db.tar.gz" else gzip.compress(READS)
    asked: list[str] = []

    def answer(request: Any, timeout: float) -> _Slow:
        asked.append(request.full_url)
        return _Slow(content)

    monkeypatch.setattr(input_adapter, "_urlopen", answer)
    url = f"https://example.org/{name}"
    result = _run(engine, *(node(f"in{number}", kind, **{port: [url] if port == "reads" else url}) for number in range(3)))
    assert result["status"] == "completed", result
    assert asked == [url]


def test_steps_with_the_same_example_file_make_it_once(engine: WorkflowExecutor, monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[Path] = []

    def make(path: Path) -> None:
        made.append(path)
        with path.open("wb") as file:
            for start in range(0, len(READS), 5000):
                file.write(READS[start : start + 5000])
                time.sleep(0.02)

    entry = SimpleNamespace(category="fewreads", filename="r.fq", url=None, generator=make)
    monkeypatch.setattr(example_data, "EXAMPLE_DATA_MANIFEST", [entry])
    result = _run(engine, *(node(f"in{number}", "input_file", file="examples/data/fewreads/r.fq") for number in range(3)))
    assert result["status"] == "completed", result
    assert len(made) == 1
    for done in result["node_results"].values():
        assert Path(done["outputs"]["file"]).read_bytes() == READS


def test_stop_ends_a_download_and_the_steps_that_wait_for_it(engine: WorkflowExecutor, monkeypatch: pytest.MonkeyPatch) -> None:
    started = threading.Event()
    pieces: list[int] = []

    class Endless(_Answer):
        def read(self, size: int | None = -1) -> bytes:
            started.set()
            pieces.append(1)
            time.sleep(0.02)
            return b"A" if len(pieces) < 1500 else b""

    monkeypatch.setattr(input_adapter, "_urlopen", lambda _request, timeout: Endless())

    async def main() -> dict[str, Any]:
        cancel = asyncio.Event()
        flow = [node(f"in{number}", "input_file", file="https://example.org/reads.txt") for number in range(3)]
        run = asyncio.create_task(engine.execute("r", {"nodes": flow, "edges": []}, cancel_event=cancel))
        assert await asyncio.to_thread(started.wait, 20)
        cancel.set()
        return await asyncio.wait_for(run, 10)

    assert asyncio.run(main())["status"] == "cancelled"
    assert len(pieces) < 1000
    assert not [path for path in (engine.workspace_dir / ".bionodulo" / "url_cache").rglob("*") if path.is_file()]


def test_a_stopped_step_does_not_wait_for_a_download_that_goes_on(tmp_path: Path) -> None:
    with input_adapter._alone_at(tmp_path / "entry"):
        with reading_for(Reading(stopped=lambda: True)) as stopped, ThreadPoolExecutor(1) as pool:

            def wait() -> None:
                with reading_for(stopped), input_adapter._alone_at(tmp_path / "entry"):
                    pytest.fail("It was handed on while another step had it")

            with pytest.raises(NodeCancelledError):
                pool.submit(wait).result(10)


# Programs that take a packed file for text


@pytest.mark.parametrize(("step_type", "name", "program", "others"), [
    ("gffread", "input", "gffread", {}),
    ("bedtools_maskfastabed", "fasta", "bedtools", {"input": "x.bed"}),
])
@pytest.mark.parametrize("ending", ["gz", "bz2", "xz", "bgz"])
def test_a_program_that_reads_no_packed_file_is_not_given_one(
    step_type: str, name: str, program: str, others: dict[str, str], ending: str, tmp_path: Path
) -> None:
    served = builtin_node_class(step_type)
    plain, packed = _file(tmp_path, "genes.gff", READS), _file(tmp_path, f"genes.gff.{ending}", PACK[ending](READS))
    served.CHECK_FILES({**others, name: str(plain)})
    with pytest.raises(ValueError, match=f"is packed with .*, which {program} does not read. Unpack it first"):
        served.CHECK_FILES({**others, name: str(packed)})
    # An empty result that was stored for a packed file does not come back, and any other does.
    assert served.IS_CHANGED({name: str(plain)}) is None and served.IS_CHANGED({name: str(packed)})
