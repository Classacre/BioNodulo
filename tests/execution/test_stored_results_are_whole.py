"""A stored result is used only while its files are what the step left, and a step that was cut off starts clean.

A person deletes or changes files of an older run, or a cloud machine is taken
away while it saves them. The steps behind such a result would calculate with
the half and end green.
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import struct
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution import cache as cache_module
from bionodulo.execution.cache import CacheStore, files_of_result, why_not_whole
from bionodulo.execution.executor import WorkflowExecutor
from tests.support.executor_doubles import StubRegistry


def step(work: Callable[..., Any], *, stored: bool = True, **more: Any) -> type:
    """A node class around *work*, which gets the step's folder and its inputs and gives its outputs by name."""

    class Step:
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            optional = {"value": ("ANY", {}), "file": ("FILE", {}), "folder": ("DIRECTORY", {}), "after": ("ANY", {})}
            return {"required": {}, "optional": optional, "hidden": {}}

        def run(self, context: Any, **inputs: Any) -> dict[str, Any]:
            made = work(Path(context.node_dir), **inputs)
            return {"outputs": made if isinstance(made, dict) else {"out": made}}

    more = more if stored else {"EXECUTOR_CACHE_POLICY": "always_run", **more}
    return type(work.__name__, (Step,), more)


def node(node_id: str, **params: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_id, "params": params, "outputs": {"out": {}}}


def edge(source: str, target: str, port: str = "value", out: str = "out") -> dict[str, Any]:
    return {"source_node": source, "target_node": target, "source_output": out, "target_input": port}


class Runs:
    """Runs of one workflow in one workspace: what each step did, what it handed on and what the log said."""

    def __init__(self, tmp_path: Path, classes: dict[str, Any], *, takes_over: bool = False) -> None:
        self.workspace = tmp_path
        self.executor = WorkflowExecutor(
            workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=StubRegistry(classes), takes_over=takes_over
        )
        self.log: list[str] = []

    async def run(self, run_id: str, workflow: dict[str, Any], status: str = "completed") -> dict[str, Any]:
        self.log = []

        def emit(event: str, data: dict[str, Any]) -> None:
            if event == "log":
                self.log.append(f"{data['node_id']}: {data['message']}")

        result = await self.executor.execute(run_id, copy.deepcopy(workflow), emit=emit)
        assert result["status"] == status, result["node_results"]
        return result

    def folder(self, run_id: str, *parts: str) -> Path:
        return self.workspace.joinpath("runs", run_id, *parts)


def statuses(result: dict[str, Any]) -> dict[str, str]:
    return {node_id: entry["status"] for node_id, entry in result["node_results"].items()}


def split(folder: Path, **_: Any) -> str:
    for number in range(4):
        part = folder / "samples" / f"lane{number // 2}" / f"s{number}.txt"
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_text(f"{number + 1}0", encoding="utf-8")
    return str(folder / "samples")


def table(folder: Path, **_: Any) -> str:
    (folder / "table.tsv").write_text("a\t1\nb\t2\n", encoding="utf-8")
    return str(folder / "table.tsv")


def total(_folder: Path, folder: str = "", file: str = "", **_: Any) -> int:
    if folder:
        return sum(int(path.read_text(encoding="utf-8")) for path in Path(folder).rglob("*.txt"))
    return sum(int(line.split("\t")[1]) for line in Path(file).read_text(encoding="utf-8").splitlines())


FOLDER = {"nodes": [node("split"), node("total")], "edges": [edge("split", "total", "folder")]}
TABLE = {"nodes": [node("table"), node("total")], "edges": [edge("table", "total", "file")]}
CLASSES = {"split": step(split), "table": step(table), "total": step(total)}


def delete_two(samples: Path) -> str:
    (samples / "lane0" / "s1.txt").unlink()
    (samples / "lane1" / "s2.txt").unlink()
    return f"{samples / 'lane0' / 's1.txt'}, {samples / 'lane1' / 's2.txt'} are gone"


def delete_a_folder(samples: Path) -> str:
    for path in (samples / "lane1").iterdir():
        path.unlink()
    (samples / "lane1").rmdir()
    return f"{samples / 'lane1' / 's2.txt'}, {samples / 'lane1' / 's3.txt'} are gone"


def cut_one_short(samples: Path) -> str:
    (samples / "lane0" / "s0.txt").write_text("1", encoding="utf-8")
    return f"{samples / 'lane0' / 's0.txt'} is not as the step left it"


def rewrite_one_at_its_size(samples: Path) -> str:
    (samples / "lane0" / "s0.txt").write_text("99", encoding="utf-8")
    os.utime(samples / "lane0" / "s0.txt", (1_000_000_000, 1_000_000_000))
    return f"{samples / 'lane0' / 's0.txt'} is not as the step left it"


def add_one(samples: Path) -> str:
    (samples / "lane1" / "s9.txt").write_text("90", encoding="utf-8")
    return f"{samples / 'lane1' / 's9.txt'} was added since"


def put_a_file_in_the_place_of_the_folder(samples: Path) -> str:
    for path in sorted(samples.rglob("*"), reverse=True):
        path.rmdir() if path.is_dir() else path.unlink()
    samples.rmdir()
    samples.write_text("0", encoding="utf-8")
    return "are gone"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "damage",
    [
        delete_two, delete_a_folder, cut_one_short, rewrite_one_at_its_size, add_one,
        put_a_file_in_the_place_of_the_folder,
    ],
)
async def test_a_stored_folder_somebody_changed_is_made_again_and_the_log_says_why(
    tmp_path: Path, damage: Callable[[Path], str]
) -> None:
    runs = Runs(tmp_path, CLASSES)
    first = await runs.run("first", FOLDER)
    assert first["outputs"]["total"]["out"] == 100
    reason = damage(runs.folder("first", "split", "samples"))

    second = await runs.run("second", FOLDER)
    assert statuses(second)["split"] == "completed" and second["outputs"]["total"]["out"] == 100
    said = [line for line in runs.log if "stored result" in line]
    assert len(said) == 1 and said[0].startswith("split: Runs again, because its stored result is not whole: ")
    assert reason in said[0]
    record = json.loads(runs.folder("second", "run_metadata.json").read_text(encoding="utf-8"))
    assert [f"{note['node_id']}: {note['message']}" for note in record["made_again"]] == said
    assert second["node_results"]["split"]["cache_key"] == first["node_results"]["split"]["cache_key"]

    third = await runs.run("third", FOLDER)
    assert set(statuses(third).values()) == {"cached"} and third["outputs"]["total"]["out"] == 100
    assert not [line for line in runs.log if "stored result" in line]


@pytest.mark.asyncio
async def test_a_stored_table_somebody_saved_again_is_made_again(tmp_path: Path) -> None:
    runs = Runs(tmp_path, CLASSES)
    await runs.run("first", TABLE)
    stored = runs.folder("first", "table", "table.tsv")
    stored.write_text("a\t1\nb\t9\n", encoding="utf-8")
    os.utime(stored, (1_000_000_000, 1_000_000_000))  # Linux gives two writes in quick succession one time.

    second = await runs.run("second", TABLE)
    assert second["outputs"]["total"]["out"] == 3 and statuses(second)["table"] == "completed"
    assert any(f"{stored} is not as the step left it" in line for line in runs.log)


@pytest.mark.asyncio
async def test_a_dry_run_says_what_the_run_will_do_and_leaves_the_reason_to_it(tmp_path: Path) -> None:
    runs = Runs(tmp_path, CLASSES)
    await runs.run("first", FOLDER)
    delete_two(runs.folder("first", "split", "samples"))

    plan = await runs.executor.dry_run("preview", copy.deepcopy(FOLDER))
    assert {entry["node_id"]: entry["cache"]["hit"] for entry in plan["nodes"]}["split"] is False
    await runs.run("second", FOLDER)
    assert any("stored result is not whole" in line for line in runs.log)


@pytest.mark.asyncio
async def test_a_step_inside_a_group_is_judged_like_any_other(tmp_path: Path) -> None:
    group = {
        "id": "g", "type": "subgraph", "outputs": {"sum": {}},
        "params": {
            "workflow": FOLDER, "input_ports": [],
            "output_ports": [{"name": "sum", "innerNodeId": "total", "innerSlot": "out"}],
        },
    }
    runs = Runs(tmp_path, CLASSES)
    await runs.run("first", {"nodes": [group], "edges": []})
    delete_two(runs.folder("first", "g", "split", "samples"))
    second = await runs.run("second", {"nodes": [group], "edges": []})
    assert second["outputs"]["g"]["sum"] == 100
    assert any(line.startswith("split: Runs again") for line in runs.log)
    notes = json.loads(runs.folder("second", "run_metadata.json").read_text(encoding="utf-8"))["subgraph_notes"]
    assert [(note["host"], note["node_id"]) for note in notes if "Runs again" in note["message"]] == [("g", "split")]


# ---------------------------------------------------------------------------
# What does not make a result less whole
# ---------------------------------------------------------------------------


def _picture(path: Path) -> None:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\0\0")) + chunk(b"IEND", b"")
    )


@pytest.mark.asyncio
async def test_what_a_run_writes_beside_and_into_its_results_changes_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The workflow in the picture, the one beside the table and the preview of its first lines come after the step."""

    def report(folder: Path, **_: Any) -> dict[str, Any]:
        made = folder / "report"
        made.mkdir()
        _picture(made / "plot.png")
        (made / "table.tsv").write_text("a\t1\n" * 50, encoding="utf-8")
        return {"out": str(made), "plot": str(made / "plot.png"), "table": str(made / "table.tsv")}

    def reads(folder: Path, **_: Any) -> dict[str, Any]:
        (folder / "reads.fa").write_text(">a\nACGT\n", encoding="utf-8")
        return {"out": str(folder), "reads": str(folder / "reads.fa")}

    # A picture is known by its content whatever its size.
    monkeypatch.setattr(cache_module, "WHOLE_FILE_LIMIT", 10)
    runs = Runs(tmp_path, {"report": step(report), "reads": step(reads)})
    workflow = {"nodes": [node("report"), node("reads")], "edges": []}
    await runs.run("first", workflow)
    made = runs.folder("first", "report", "report")
    assert b"BioNodulo" in (made / "plot.png").read_bytes()
    assert (made / "table.tsv.bionodulo.json").is_file()
    assert (runs.folder("first", "reads") / "_head_preview").is_dir()

    for run_id in ("second", "third"):
        assert set(statuses(await runs.run(run_id, workflow)).values()) == {"cached"}

    data = (made / "plot.png").read_bytes()
    (made / "plot.png").write_bytes(data.replace(b"IDAT", b"IDAX"))
    assert statuses(await runs.run("fourth", workflow)) == {"report": "completed", "reads": "cached"}


@pytest.mark.asyncio
async def test_a_copy_with_new_times_is_still_whole(tmp_path: Path) -> None:
    runs = Runs(tmp_path, CLASSES)
    await runs.run("first", FOLDER)
    for path in runs.folder("first", "split", "samples").rglob("*.txt"):
        os.utime(path, (1_000_000_000, 1_000_000_000))
    (runs.folder("first", "split", "samples") / "empty").mkdir()  # No checkpoint keeps one.
    assert set(statuses(await runs.run("second", FOLDER)).values()) == {"cached"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name",
    [".DS_Store", "Thumbs.db", "thumbs.DB", "Desktop.ini", "._s0.txt", "~$s0.xlsx", ".~lock.s0.txt#"],
)
async def test_looking_at_a_result_does_not_make_it_again(tmp_path: Path, name: str) -> None:
    """A file manager or an office program leaves its file there, and takes it away or writes it again."""
    runs = Runs(tmp_path, CLASSES)
    await runs.run("first", FOLDER)
    left = runs.folder("first", "split", "samples", "lane0", name)
    left.write_bytes(b"0")  # The reader behind it adds up every *.txt.
    assert statuses(await runs.run("second", FOLDER))["split"] == "cached"
    assert not [line for line in runs.log if "stored result" in line]

    # One that lay there when the files were noted may go as well.
    folder = str(runs.folder("first", "split", "samples"))
    marker = _marker(tmp_path, {"out": folder})
    left.unlink()
    assert why_not_whole(marker) is None


@pytest.mark.parametrize("name", [".hidden", ".~lock.s0.txt", "s0.txt~", "my_desktop.ini", "._folder/s0.txt"])
def test_any_other_added_file_counts_hidden_or_not(tmp_path: Path, made: Path, name: str) -> None:
    (made / "s0.txt").write_text("10", encoding="utf-8")
    marker = _marker(tmp_path, {"out": str(made)})
    added = made / name
    added.parent.mkdir(exist_ok=True)
    added.write_text("90", encoding="utf-8")
    assert why_not_whole(marker) == f"{added} was added since"


def _marker(tmp_path: Path, outputs: dict[str, Any]) -> dict[str, Any]:
    return {"outputs": outputs, "files": files_of_result(outputs, tmp_path / "runs")}


@pytest.fixture
def made(tmp_path: Path) -> Path:
    """The folder of a step in a run."""
    folder = tmp_path / "runs" / "run" / "step"
    folder.mkdir(parents=True)
    return folder


@pytest.mark.parametrize("limit", ["the size of a file", "the number of files", "the bytes of all files"])
def test_a_file_whose_content_is_not_noted_counts_with_its_time(
    tmp_path: Path, made: Path, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    folder = made / "out"
    folder.mkdir()
    for name in ("a.bam", "b.bam"):
        (folder / name).write_bytes(b"x" * 1000)
    if limit == "the size of a file":
        monkeypatch.setattr(cache_module, "WHOLE_FILE_LIMIT", 999)
    elif limit == "the number of files":
        monkeypatch.setattr(cache_module, "NOTED_CONTENT_FILES", 1)
    else:
        monkeypatch.setattr(cache_module, "NOTED_CONTENT_BYTES", 1500)
    marker = _marker(tmp_path, {"out": str(folder)})
    assert why_not_whole(marker) is None and why_not_whole(marker, trust_times=False) is None

    before = (folder / "b.bam").stat().st_mtime_ns
    (folder / "b.bam").write_bytes(b"x" * 500 + b"y" + b"x" * 499)
    os.utime(folder / "b.bam", ns=(before + 1_000_000_000, before + 1_000_000_000))
    assert why_not_whole(marker) == f"{folder / 'b.bam'} is not as the step left it"


def test_after_a_restore_the_content_decides_and_not_the_time(tmp_path: Path, made: Path) -> None:
    """The worker gives a restored file the time it had, so the time says nothing about its content."""
    path = made / "table.tsv"
    path.write_text("whole", encoding="utf-8")
    marker = _marker(tmp_path, {"out": str(path)})
    before = path.stat().st_mtime_ns
    path.write_text("other", encoding="utf-8")
    os.utime(path, ns=(before, before))
    assert why_not_whole(marker) is None
    assert why_not_whole(marker, trust_times=False) == f"{path} is not as the step left it"


def test_a_path_the_step_was_given_is_not_looked_into(
    tmp_path: Path, made: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An output can be any text: a person's data folder, the root of the disk, or the folder of the whole run."""
    data = tmp_path / "data"
    data.mkdir()
    (data / "reads.fq").write_text("reads", encoding="utf-8")
    (made / "out.txt").write_text("made", encoding="utf-8")
    walked: list[str] = []
    files_below = cache_module._files_below
    monkeypatch.setattr(cache_module, "_files_below", lambda folder, own: walked.append(folder) or files_below(folder, own))
    outputs = {
        "root": tmp_path.anchor, "home": str(Path.home()), "data": str(data), "reads": str(data / "reads.fq"),
        "runs": str(tmp_path / "runs"), "run": str(made.parent), "beside": str(tmp_path / "runs2" / "run" / "step"),
        "out": str(made), "file": str(made / "out.txt"),
    }
    Path(outputs["beside"]).mkdir(parents=True)
    marker = _marker(tmp_path, outputs)
    (data / "reads.fq").write_text("other reads", encoding="utf-8")
    assert why_not_whole(marker) is None
    assert walked == [str(made)] * 2

    (data / "reads.fq").unlink()
    assert why_not_whole(marker) == f"{data / 'reads.fq'} is gone"
    assert files_of_result(outputs, None) == files_of_result({}, None)


@pytest.mark.parametrize("files", ["", "no base64!", "bm90IHBhY2tlZA==", 7])
def test_a_note_that_cannot_be_read_does_not_stop_the_run(files: Any) -> None:
    assert why_not_whole({"outputs": {}, "files": files}) == "the note of its files cannot be read"


def test_the_reason_names_a_few_files_and_counts_the_rest(tmp_path: Path, made: Path) -> None:
    for number in range(9):
        (made / f"{number}.txt").write_text("x", encoding="utf-8")
    marker = _marker(tmp_path, {"out": [str(made)]})
    for number in range(8):
        (made / f"{number}.txt").unlink()
    named = ", ".join(str(made / f"{number}.txt") for number in range(3))
    assert why_not_whole(marker) == f"{named} and 5 more are gone"


def test_a_link_in_a_folder_counts_with_where_it_leads(tmp_path: Path, made: Path) -> None:
    """A step links its input into its folder. The input comes down again on another machine, with another time."""
    given = tmp_path / "reads.fq"
    given.write_text("reads", encoding="utf-8")
    folder = made / "out"
    folder.mkdir()
    (folder / "made.txt").write_text("made", encoding="utf-8")
    try:
        (folder / "in.fq").symlink_to(given)
        (folder / "all").symlink_to(tmp_path, target_is_directory=True)
        (folder / "own.txt").symlink_to(folder / "made.txt")
    except OSError as exc:
        pytest.skip(f"symlinks unavailable on this platform: {exc}")
    marker = _marker(tmp_path, {"out": str(folder), "link": str(folder / "in.fq"), "own": str(folder / "own.txt")})
    os.utime(given, (1_000_000_000, 1_000_000_000))
    assert why_not_whole(marker) is None

    (folder / "all").unlink()
    (folder / "all").symlink_to(folder, target_is_directory=True)
    assert why_not_whole(marker) == f"{folder / 'all'} is not as the step left it"
    (folder / "all").unlink()
    assert why_not_whole(marker) == f"{folder / 'all'} is gone"


@pytest.mark.skipif(os.name != "nt", reason="junctions exist on Windows")
def test_a_junction_that_leads_back_is_not_walked(tmp_path: Path, made: Path) -> None:
    import _winapi

    folder = made / "out"
    folder.mkdir()
    (folder / "made.txt").write_text("made", encoding="utf-8")
    _winapi.CreateJunction(str(tmp_path), str(folder / "back"))
    marker = _marker(tmp_path, {"out": str(folder)})
    assert why_not_whole(marker) is None
    (folder / "back").rmdir()
    assert why_not_whole(marker) == f"{folder / 'back'} is gone"


# ---------------------------------------------------------------------------
# Results stored before their files were noted
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_older_result_counts_as_before_and_its_files_are_noted_when_it_is_used(tmp_path: Path) -> None:
    runs = Runs(tmp_path, CLASSES)
    first = await runs.run("first", FOLDER)
    key = first["node_results"]["split"]["cache_key"]
    cache = runs.executor.cache
    marker = cache.stored(key)
    assert marker is not None
    del marker["files"]
    cache._metadata.set(key, marker)

    assert statuses(await runs.run("second", FOLDER))["split"] == "cached"
    delete_two(runs.folder("first", "split", "samples"))
    third = await runs.run("third", FOLDER)
    assert statuses(third)["split"] == "completed" and third["outputs"]["total"]["out"] == 100


def test_an_older_result_whose_file_is_gone_is_forgotten_and_a_newer_one_waits_for_its_disk(
    tmp_path: Path, made: Path
) -> None:
    """A file written there later is something else to the older one, which cannot tell."""
    store = CacheStore(tmp_path / "cache")
    path = made / "out.txt"
    path.write_text("made", encoding="utf-8")
    store.write_marker("newer", {"out": str(path)}, files=files_of_result({"out": str(path)}, tmp_path / "runs"))
    store._metadata.set("older", {"outputs": {"out": str(path)}})
    away = path.rename(tmp_path / "away.txt")
    assert store.read_marker("older") is None and store.read_marker("newer") is None

    path.write_text("else", encoding="utf-8")
    os.utime(path, (1_000_000_000, 1_000_000_000))  # Linux gives two writes in quick succession one time.
    assert store.read_marker("older") is None and store.read_marker("newer") is None
    path.unlink()
    away.rename(path)
    assert store.read_marker("newer") is not None
    store.close()


# ---------------------------------------------------------------------------
# A step that was cut off when its machine was taken away
# ---------------------------------------------------------------------------


def assemble(folder: Path, **_: Any) -> str:
    """As BUSCO does without its option to overwrite."""
    out = folder / "assembly"
    if out.exists():
        raise RuntimeError(f"output folder already exists: {sorted(path.name for path in out.iterdir())}")
    out.mkdir()
    (out / "contigs.fa").write_text(">c\nA\n", encoding="utf-8")
    return str(out)


def leave_the_half(folder: Path) -> None:
    """What the machine before this one saved of a step at work."""
    (folder / "assembly").mkdir(parents=True)
    (folder / "assembly" / "tmp.part").write_text("half", encoding="utf-8")
    (folder / "stderr.log").write_text("how far it got", encoding="utf-8")


ASSEMBLE = {"nodes": [node("assemble")], "edges": []}


@pytest.mark.asyncio
async def test_a_step_that_was_cut_off_starts_in_a_clean_folder(tmp_path: Path) -> None:
    runs = Runs(tmp_path, {"assemble": step(assemble)}, takes_over=True)
    folder = runs.folder("run", "assemble")
    leave_the_half(folder)
    result = await runs.run("run", ASSEMBLE)

    assert [path.name for path in Path(result["outputs"]["assemble"]["out"]).iterdir()] == ["contigs.fa"]
    assert Path(result["outputs"]["assemble"]["out"]).parent == folder
    assert (folder / "attempt-1" / "stderr.log").read_text(encoding="utf-8") == "how far it got"
    assert any("Removed 2 item(s) an earlier attempt left" in line for line in runs.log)


@pytest.mark.asyncio
async def test_so_does_one_in_a_loop_or_a_group_and_one_that_may_be_tried_again(tmp_path: Path) -> None:
    class Policy(step(lambda _folder, **_: "set", stored=False)):  # type: ignore[misc]
        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            policy = {"node_id": context.node_id, "max_retries": 2, "delay_seconds": 0.0, "retry_on": "all"}
            context.run_metadata.setdefault("retry_policies", []).append({**policy, "target_nodes": ["assemble"]})
            return {"outputs": {"out": "set"}}

    from tests.support.builtin_registry import builtin_node_class

    classes = {"assemble": step(assemble), "policy": Policy, "foreach": builtin_node_class("foreach")}
    group = {
        "id": "g", "type": "subgraph", "outputs": {},
        "params": {"workflow": ASSEMBLE, "input_ports": [], "output_ports": []},
    }
    loop = {
        "nodes": [node("foreach", items=["a", "b"]), node("assemble")],
        "edges": [edge("foreach", "assemble", "value", "iteration"), edge("assemble", "foreach", "body_result")],
    }
    for run_id, workflow, places in (
        ("retried", {"nodes": [node("policy"), node("assemble")], "edges": [edge("policy", "assemble", "after")]}, ["assemble"]),
        ("group", {"nodes": [group], "edges": []}, ["g/assemble"]),
        ("loop", loop, ["foreach/iterations/0001/assemble", "foreach/iterations/0002/assemble"]),
    ):
        runs = Runs(tmp_path / run_id, classes, takes_over=True)
        for place in places:
            leave_the_half(runs.folder("run", *place.split("/")))
        await runs.run("run", workflow)
        for place in places:
            made = runs.folder("run", *place.split("/"))
            assert [path.name for path in (made / "assembly").iterdir()] == ["contigs.fa"], (run_id, place)
            assert sorted(path.name for path in made.iterdir() if path.name.startswith("attempt")) == ["attempt-1"]


@pytest.mark.asyncio
async def test_a_step_that_can_go_on_from_its_own_files_keeps_them(tmp_path: Path) -> None:
    def goes_on(folder: Path, **_: Any) -> str:
        done = folder / "done.txt"
        return done.read_text(encoding="utf-8") if done.exists() else "from the beginning"

    runs = Runs(tmp_path, {"goes_on": step(goes_on, GOES_ON_FROM_OWN_FILES=True)}, takes_over=True)
    folder = runs.folder("run", "goes_on")
    folder.mkdir(parents=True)
    (folder / "done.txt").write_text("half of it", encoding="utf-8")
    result = await runs.run("run", {"nodes": [node("goes_on")], "edges": []})
    assert result["outputs"]["goes_on"]["out"] == "half of it"


@pytest.mark.asyncio
async def test_half_of_a_stored_result_is_never_handed_on_by_the_next_machine(tmp_path: Path) -> None:
    """The step works beside the half, because another stored result may lead to the files that are left."""
    await Runs(tmp_path, CLASSES).run("run", FOLDER)
    delete_two(tmp_path / "runs" / "run" / "split" / "samples")
    runs = Runs(tmp_path, CLASSES, takes_over=True)
    result = await runs.run("run", FOLDER)
    assert result["outputs"]["total"]["out"] == 100
    assert Path(result["outputs"]["split"]["out"]) == runs.folder("run", "split-run2", "samples")
    record = json.loads(runs.folder("run", "run_metadata.json").read_text(encoding="utf-8"))
    assert record["nodes"]["split"]["folder"] == "split-run2"


@pytest.mark.asyncio
async def test_the_files_are_looked_at_beside_the_event_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A folder of many files, or a file on a slow disk, must not hold up the server."""
    loops: list[bool] = []

    def asked(real: Callable[..., Any]) -> Callable[..., Any]:
        def ask(*args: Any, **kwargs: Any) -> Any:
            try:
                asyncio.get_running_loop()
                loops.append(True)
            except RuntimeError:
                loops.append(False)
            return real(*args, **kwargs)

        return ask

    from bionodulo.execution.engine import node_runner

    monkeypatch.setattr(cache_module, "why_not_whole", asked(why_not_whole))
    monkeypatch.setattr(node_runner, "files_of_result", asked(files_of_result))
    runs = Runs(tmp_path, CLASSES)
    await runs.run("first", FOLDER)
    await runs.run("second", FOLDER)
    assert loops == [False] * 4
