"""A run changes its own files only, and a person's file never.

At the end of a run every result gets the workflow: a picture inside it, any
other file in a file beside it. A step may hand on a file it did not make (the
path it was given, a link to it, a second name of it), and a result taken from
the cache lies in the folder of an earlier run. Each test here compares the
whole folder that must stay as it was, so one more file in it fails too.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import struct
import sys
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from bionodulo.core.paths import own_run_file
from bionodulo.execution.engine import run_state
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.provenance import workflow_embed
from bionodulo.provenance.workflow_embed import embed_workflow_in_outputs, extract_workflow
from tests.support.builtin_registry import builtin_node_class

WINDOWS = sys.platform == "win32"

WAYS = ("path", "folder_link", "file_link", "second_name", "copy")
FILES = ("red.png", "t.csv", "n.txt")
NO_WORKFLOW = {"embed_provenance": False}


def _png(shade: int = 255) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    pixel = zlib.compress(bytes([0, shade, 0, 0]))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixel) + chunk(b"IEND", b"")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _workflows_in(picture: Path) -> list[dict[str, Any]]:
    """Every workflow *picture* carries."""
    _head, *texts = picture.read_bytes().split(b"tEXtBioNodulo\x00")
    return [json.JSONDecoder().raw_decode(text.decode("latin-1"))[0]["workflow"] for text in texts]


def _contents(folder: Path) -> dict[str, str]:
    """Every file and folder under *folder* by name, a file with the sha256 of its bytes."""
    return {
        path.relative_to(folder).as_posix(): _sha256(path) if path.is_file() else "folder" for path in folder.rglob("*")
    }


@dataclass
class Scene:
    """A workspace, a person's folder beside it, and the links the steps made."""

    ws: Path
    mine: Path
    links: list[Path] = field(default_factory=list)

    def symbolic_link(self, target: Path, link: Path) -> Path:
        try:
            os.symlink(target, link, target_is_directory=target.is_dir())
        except (OSError, NotImplementedError) as exc:
            pytest.skip(f"this account may not create symbolic links ({getattr(exc, 'strerror', None) or exc})")
        self.links.append(link)
        return link

    def folder_link(self, target: Path, link: Path) -> Path:
        """A link to a folder that every account may make: a junction on Windows, a symbolic link elsewhere."""
        if not WINDOWS:
            return self.symbolic_link(target, link)
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
        self.links.append(link)
        return link

    def second_name(self, target: Path, link: Path) -> Path:
        try:
            os.link(target, link)
        except (OSError, NotImplementedError) as exc:
            pytest.skip(f"this file system gives a file no second name ({getattr(exc, 'strerror', None) or exc})")
        return link

    def hand_on(self, source: Path, way: str, node_dir: Path) -> Path:
        """What a step in *node_dir* returns for *source* when it hands it on this *way*."""
        if way == "path":
            return source
        if way == "folder_link":
            return self.folder_link(source.parent, node_dir / "j") / source.name
        if way == "file_link":
            return self.symbolic_link(source, node_dir / source.name)
        if way == "second_name":
            return self.second_name(source, node_dir / source.name)
        assert way == "copy"
        return Path(shutil.copyfile(source, node_dir / source.name))

    def run_dir(self, run_id: str) -> Path:
        return self.ws / "runs" / run_id

    async def run(
        self,
        run_id: str,
        workflow: dict[str, Any],
        options: dict[str, Any] | None = None,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        executor = WorkflowExecutor(workspace_dir=self.ws, cache_dir=self.ws / "cache", registry=_Registry(self))
        try:
            return await executor.execute(run_id, workflow, options=options or {}, emit=emit)
        finally:
            executor.cache.close()


class _Step:
    RETURN_TYPES: tuple[str, ...] = ("FILE",)
    RETURN_NAMES: tuple[str, ...] = ("out",)
    FIELDS: tuple[str, ...] = ()

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {name: ("ANY", {}) for name in cls.FIELDS}}


class _Registry:
    """The step classes of these tests, made for one scene."""

    def __init__(self, scene: Scene) -> None:
        class HandOn(_Step):
            FIELDS = ("file", "way")

            def run(self, context: Any, file: str, way: str) -> dict[str, Any]:
                handed_on = scene.hand_on(Path(file), way, context.node_dir)
                (context.node_dir / "handed_on").touch()
                return {"outputs": {"out": str(handed_on)}}

        class Plot(_Step):
            FIELDS = ("shade",)

            def run(self, context: Any, shade: int) -> dict[str, Any]:
                picture = context.node_dir / "plot.png"
                picture.write_bytes(_png(shade))
                return {"outputs": {"out": str(picture)}}

        class Results(_Step):
            RETURN_TYPES = ("DIRECTORY", "FILE")
            RETURN_NAMES = ("out", "result")
            FIELDS = ("name",)

            def run(self, context: Any, name: str) -> dict[str, Any]:
                folder = context.node_dir / "results"
                folder.mkdir()
                (folder / name).write_bytes(_png(5) if name.endswith("png") else b"gene\tcount\n")
                return {"outputs": {"out": str(folder), "result": str(folder / name)}}

        class Read(_Step):
            FIELDS = ("file",)

            def run(self, context: Any, file: str) -> dict[str, Any]:
                size = context.node_dir / "size.tsv"
                size.write_text(f"{Path(file).stat().st_size}\n", encoding="utf-8")
                return {"outputs": {"out": str(size)}}

        class Cancel(_Step):
            FIELDS = ("after", "wait_for", "cancel_in")

            async def run(
                self, context: Any, after: Any = None, wait_for: str = "", cancel_in: str = ""
            ) -> dict[str, Any]:
                if context.run_id == cancel_in:
                    while wait_for and not (scene.run_dir(context.run_id) / wait_for).is_file():
                        await asyncio.sleep(0.01)
                    context.cancel_event.set()
                return {"outputs": {"out": "done"}}

        class Fail(_Step):
            FIELDS = ("after", "fail_in")

            def run(self, context: Any, after: Any = None, fail_in: str = "") -> dict[str, Any]:
                if context.run_id == fail_in:
                    raise RuntimeError("this step fails in this run")
                return {"outputs": {"out": "done"}}

        self._classes: dict[str, Any] = {
            "hand_on": HandOn, "plot": Plot, "results": Results, "read": Read, "cancel": Cancel, "fail": Fail,
        }

    def get(self, node_type: str) -> Any:
        return builtin_node_class(node_type) if node_type in ("foreach", "gate") else self._classes.get(node_type)


@pytest.fixture()
def scene(tmp_path: Path) -> Iterator[Scene]:
    root = tmp_path.resolve()
    made = Scene(ws=root / "ws", mine=root / "mine")
    made.ws.mkdir()
    _fill(made.mine)
    yield made
    # Links are taken away before pytest clears the folder, so nothing is ever removed through one.
    for link in reversed(made.links):
        try:
            os.unlink(link)
        except OSError:
            os.rmdir(link)


def _fill(folder: Path) -> None:
    folder.mkdir(parents=True)
    (folder / "red.png").write_bytes(_png())
    (folder / "t.csv").write_text("gene,count\nBRCA1,3\n", encoding="utf-8")
    (folder / "n.txt").write_text("a note\n", encoding="utf-8")


def _edge(source: str, target: str, port: str, source_port: str = "out") -> dict[str, str]:
    return {"source_node": source, "source_output": source_port, "target_node": target, "target_input": port}


def _hands_on(source: Path, way: str, *, inside: bool = False) -> dict[str, Any]:
    node = {"id": "hand", "type": "hand_on", "params": {"file": str(source), "way": way}}
    workflow = {"nodes": [node], "edges": []}
    return _in_a_subgraph(workflow, "hand") if inside else workflow


def _in_a_subgraph(inner: dict[str, Any], result: str) -> dict[str, Any]:
    ports = [{"name": "out", "innerNodeId": result, "innerSlot": "out"}]
    node = {"id": "sg", "type": "subgraph", "params": {"workflow": inner, "output_ports": ports}}
    return {"nodes": [node], "edges": []}


def _node_dir(scene: Scene, inside: bool, run_id: str = "r1") -> Path:
    return scene.run_dir(run_id) / ("sg/hand" if inside else "hand")


def _statuses(result: dict[str, Any]) -> dict[str, str]:
    return {node_id: node["status"] for node_id, node in result["node_results"].items()}


# A file a step only hands on.


@pytest.mark.asyncio
@pytest.mark.parametrize("inside", [False, True], ids=["top", "subgraph"])
@pytest.mark.parametrize("name", FILES)
@pytest.mark.parametrize("way", WAYS)
async def test_a_file_a_step_hands_on_stays_as_it_was(scene: Scene, way: str, name: str, inside: bool) -> None:
    before = _contents(scene.mine)

    result = await scene.run("r1", _hands_on(scene.mine / name, way, inside=inside))

    assert result["status"] == "completed", result
    assert _contents(scene.mine) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("name", FILES)
@pytest.mark.parametrize("way", WAYS)
async def test_a_file_inside_the_workspace_stays_as_it_was(scene: Scene, way: str, name: str) -> None:
    mine = scene.ws / "data"
    _fill(mine)
    before = _contents(mine)

    result = await scene.run("r1", _hands_on(mine / name, way))

    assert result["status"] == "completed", result
    assert _contents(mine) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("inside", [False, True], ids=["top", "subgraph"])
@pytest.mark.parametrize("name", FILES)
@pytest.mark.parametrize("way", WAYS)
async def test_a_replay_leaves_the_file_as_it_was(scene: Scene, way: str, name: str, inside: bool) -> None:
    workflow = _hands_on(scene.mine / name, way, inside=inside)
    # The first run writes no workflow, so the replay is the first that could.
    first = await scene.run("r1", workflow, NO_WORKFLOW)
    assert first["status"] == "completed", first
    before = _contents(scene.mine)

    again = await scene.run("r2", workflow)

    assert again["status"] == "completed", again
    if inside:
        inner = json.loads((scene.run_dir("r2") / "sg" / "run_metadata.json").read_text(encoding="utf-8"))
        assert inner["nodes"]["hand"]["status"] == "cached"
    else:
        assert _statuses(again) == {"hand": "cached"}
    assert _contents(scene.mine) == before


@pytest.mark.asyncio
async def test_a_file_handed_into_a_subgraph_stays_as_it_was(scene: Scene) -> None:
    # Of the inner run, the picture of an outer step is a file from elsewhere: only the outer run writes into it.
    inner = {"nodes": [{"id": "hand", "type": "hand_on", "params": {"way": "path"}}], "edges": []}
    workflow = _in_a_subgraph(inner, "hand")
    workflow["nodes"][0]["params"]["input_ports"] = [{"name": "file", "innerNodeId": "hand", "innerSlot": "file"}]
    workflow["nodes"].append({"id": "plot", "type": "plot", "params": {"shade": 9}})
    workflow["edges"].append(_edge("plot", "sg", "file"))

    result = await scene.run("r1", workflow)

    assert result["status"] == "completed", result
    carried = _workflows_in(scene.run_dir("r1") / "plot" / "plot.png")
    assert carried
    for each in carried:
        assert {node["id"] for node in each["nodes"]} == {"sg", "plot"}


# What a person still gets.


@pytest.mark.asyncio
@pytest.mark.parametrize("inside", [False, True], ids=["top", "subgraph"])
@pytest.mark.parametrize("way", ["copy", "second_name"])
async def test_a_file_of_the_run_carries_the_workflow(scene: Scene, way: str, inside: bool) -> None:
    for name in ("red.png", "t.csv"):
        run_id = f"r-{name[0]}"
        workflow = _hands_on(scene.mine / name, way, inside=inside)

        result = await scene.run(run_id, workflow)

        assert result["status"] == "completed", result
        made = _node_dir(scene, inside, run_id) / name
        found = extract_workflow(made)
        assert found is not None
        assert [node["id"] for node in found["workflow"]["nodes"]] == ["sg" if inside else "hand"]
        assert made.with_name(f"{name}.bionodulo.json").is_file() is (name == "t.csv")


@pytest.mark.asyncio
async def test_a_result_that_is_a_link_to_another_file_of_the_run_keeps_its_workflow_beside_it(scene: Scene) -> None:
    folder = scene.run_dir("r1") / "hand"
    (folder / "work").mkdir(parents=True)
    (folder / "work" / "0001.dat").write_text("gene,count\n", encoding="utf-8")
    table = scene.symbolic_link(folder / "work" / "0001.dat", folder / "t.csv")

    assert embed_workflow_in_outputs({"nodes": []}, [str(table)], run_dir=scene.run_dir("r1")) == [str(table)]

    assert extract_workflow(table) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("name", FILES)
async def test_a_file_handed_on_is_still_a_result(scene: Scene, name: str) -> None:
    source = scene.mine / name

    result = await scene.run("r1", _hands_on(source, "path"))

    assert [artifact["path"] for artifact in result["artifacts"]] == [str(source)]
    metadata = json.loads((scene.run_dir("r1") / "run_metadata.json").read_text(encoding="utf-8"))
    assert [artifact["path"] for artifact in metadata["artifacts"]] == [str(source)]
    crate = (scene.run_dir("r1") / "ro-crate" / "ro-crate-metadata.json").read_text(encoding="utf-8")
    assert _sha256(source) in crate
    assert name in crate


@pytest.mark.asyncio
@pytest.mark.parametrize("way", WAYS)
async def test_the_preview_of_a_text_file_lies_in_the_step_s_own_folder(scene: Scene, way: str) -> None:
    result = await scene.run("r1", _hands_on(scene.mine / "n.txt", way), NO_WORKFLOW)

    heads = [Path(preview["path"]) for preview in result["previews"] if preview["path"].endswith("head_preview.html")]
    assert heads == [scene.run_dir("r1") / "hand" / "_head_preview" / "head_preview.html"]
    assert "a note" in heads[0].read_text(encoding="utf-8")


# A replay and the run it takes its results from.


@pytest.mark.asyncio
async def test_a_replay_leaves_the_earlier_run_as_it_was(scene: Scene) -> None:
    workflow = {
        "nodes": [
            {"id": name.replace(".", "_"), "type": "hand_on", "params": {"file": str(scene.mine / name), "way": "copy"}}
            for name in FILES
        ],
        "edges": [],
    }
    await scene.run("r1", workflow)
    before = _contents(scene.run_dir("r1"))

    for run_id in ("r2", "r3"):
        again = await scene.run(run_id, workflow)
        assert set(_statuses(again).values()) == {"cached"}

    assert _contents(scene.run_dir("r1")) == before
    crate = (scene.run_dir("r1") / "ro-crate" / "ro-crate-metadata.json").read_text(encoding="utf-8")
    assert _sha256(scene.run_dir("r1") / "red_png" / "red.png") in crate


# The steps that read a file before its run wrote the workflow into it, or beside it.


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_in", ["", "r1"], ids=["completed", "failed"])
@pytest.mark.parametrize(
    ("maker", "result"),
    [
        ({"type": "plot", "params": {"shade": 3}}, "plot.png"),
        ({"type": "results", "params": {"name": "p.png"}}, "results/p.png"),
        ({"type": "results", "params": {"name": "t.tsv"}}, "results/t.tsv"),
    ],
    ids=["a picture", "a folder with a picture", "a folder with a table"],
)
async def test_the_next_run_takes_the_reader_of_a_result_from_the_cache(
    scene: Scene, maker: dict[str, Any], result: str, fail_in: str
) -> None:
    workflow = {
        "nodes": [
            {"id": "make", **maker}, {"id": "read", "type": "read"}, {"id": "again", "type": "read"},
            {"id": "last", "type": "fail", "params": {"fail_in": fail_in}},
        ],
        "edges": [_edge("make", "read", "file"), _edge("read", "again", "file"), _edge("again", "last", "after")],
    }

    first = await scene.run("r1", workflow)
    assert first["status"] == ("failed" if fail_in else "completed"), first
    found = extract_workflow(scene.run_dir("r1") / "make" / result)
    assert found is not None
    assert [node["id"] for node in found["workflow"]["nodes"]] == ["make", "read", "again", "last"]

    second = await scene.run("r2", workflow)

    assert second["status"] == "completed", second
    assert _statuses(second) == {
        "make": "cached", "read": "cached", "again": "cached", "last": "completed" if fail_in else "cached",
    }
    assert extract_workflow(scene.run_dir("r1") / "make" / result) == found


# A cancelled run.


def _cancelled_after_a_reader() -> dict[str, Any]:
    return {
        "nodes": [
            {"id": "a", "type": "plot", "params": {"shade": 1}},
            {"id": "b", "type": "read"},
            {"id": "z", "type": "cancel", "params": {"wait_for": "leaf/plot.png", "cancel_in": "r1"}},
            {"id": "leaf", "type": "plot", "params": {"shade": 2}},
        ],
        "edges": [_edge("a", "b", "file"), _edge("b", "z", "after")],
    }


@pytest.mark.asyncio
async def test_a_cancelled_run_writes_its_workflow_into_the_pictures_nobody_read(scene: Scene) -> None:
    workflow = _cancelled_after_a_reader()

    cancelled = await scene.run("r1", workflow)

    assert cancelled["status"] == "cancelled"
    leaf, read = scene.run_dir("r1") / "leaf" / "plot.png", scene.run_dir("r1") / "a" / "plot.png"
    found = extract_workflow(leaf)
    assert found is not None
    assert [node["id"] for node in found["workflow"]["nodes"]] == ["a", "b", "z", "leaf"]
    # The next run finds "b" in the cache by the bytes it read.
    assert read.read_bytes() == _png(1)

    again = await scene.run("r2", workflow)

    assert again["status"] == "completed", again
    assert _statuses(again) == {"a": "cached", "b": "cached", "z": "cached", "leaf": "cached"}
    assert extract_workflow(leaf) == found


@pytest.mark.asyncio
async def test_a_cancelled_run_knows_its_picture_in_the_folder_beside_an_older_result(scene: Scene) -> None:
    """The run had begun on another machine, and its last step drew another picture there."""
    workflow = _cancelled_after_a_reader()
    workflow["nodes"][3]["params"]["shade"] = 9
    workflow["nodes"][2]["params"]["cancel_in"] = "another run"
    before = await scene.run("r1", workflow)
    assert before["status"] == "completed", before
    older = scene.run_dir("r1") / "leaf" / "plot.png"
    kept = older.read_bytes()

    workflow["nodes"][3]["params"]["shade"] = 2
    workflow["nodes"][2]["params"].update(cancel_in="r1", wait_for="leaf-run2/plot.png")
    cancelled = await scene.run("r1", workflow)

    assert cancelled["status"] == "cancelled"
    newer = scene.run_dir("r1") / "leaf-run2" / "plot.png"
    assert cancelled["node_results"]["leaf"]["outputs"]["out"] == str(newer)
    assert extract_workflow(newer) is not None
    assert older.read_bytes() == kept


@pytest.mark.asyncio
async def test_a_cancelled_run_told_to_write_no_workflow_writes_none(scene: Scene) -> None:
    cancelled = await scene.run("r1", _cancelled_after_a_reader(), NO_WORKFLOW)

    assert cancelled["status"] == "cancelled"
    assert (scene.run_dir("r1") / "leaf" / "plot.png").read_bytes() == _png(2)
    assert (scene.run_dir("r1") / "a" / "plot.png").read_bytes() == _png(1)


@pytest.mark.asyncio
async def test_a_cancelled_run_ends_also_when_its_files_cannot_be_chosen(
    scene: Scene, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_: Any) -> list[dict[str, Any]]:
        raise KeyError("no such step")

    monkeypatch.setattr(run_state, "_files_nobody_read", broken)
    ends: list[dict[str, Any]] = []

    cancelled = await scene.run(
        "r1", _cancelled_after_a_reader(), emit=lambda event, data: ends.append(data) if event == "complete" else None
    )

    assert cancelled["status"] == "cancelled"
    assert [data["status"] for data in ends] == ["cancelled"]
    assert (scene.run_dir("r1") / "leaf" / "plot.png").read_bytes() == _png(2)
    assert "no such step" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("way", ["path", "second_name"])
async def test_a_cancelled_run_does_not_take_a_step_that_hands_a_picture_on_for_its_maker(
    scene: Scene, way: str
) -> None:
    workflow = {
        "nodes": [
            {"id": "a", "type": "plot", "params": {"shade": 1}},
            {"id": "hand", "type": "hand_on", "params": {"way": way}},
            {"id": "z", "type": "cancel", "params": {"wait_for": "hand/handed_on", "cancel_in": "r1"}},
        ],
        "edges": [_edge("a", "hand", "file")],
    }

    cancelled = await scene.run("r1", workflow)

    assert cancelled["status"] == "cancelled"
    assert _statuses(cancelled)["hand"] == "completed"
    assert (scene.run_dir("r1") / "a" / "plot.png").read_bytes() == _png(1)


def _reader_then_cancel() -> dict[str, Any]:
    """An inner workflow that reads the file it is given, then cancels run r1."""
    return {
        "nodes": [
            {"id": "b", "type": "read"},
            {"id": "z", "type": "cancel", "params": {"cancel_in": "r1"}},
            {"id": "end", "type": "cancel"},
        ],
        "edges": [_edge("b", "z", "after"), _edge("z", "end", "after")],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("in_a_loop", [False, True], ids=["subgraph", "subgraph in a loop"])
async def test_a_picture_read_inside_a_subgraph_that_was_cancelled_stays_as_it_was(
    scene: Scene, in_a_loop: bool
) -> None:
    # The subgraph did not finish, but its inner reader did, and the cache holds it by the bytes it read.
    workflow = _in_a_subgraph(_reader_then_cancel(), "end")
    workflow["nodes"][0]["params"]["input_ports"] = [
        {"name": "file", "innerNodeId": "b", "innerSlot": "file"},
        {"name": "number", "innerNodeId": "end", "innerSlot": "wait_for"},
    ]
    workflow["nodes"].append({"id": "a", "type": "plot", "params": {"shade": 1}})
    workflow["edges"].append(_edge("a", "sg", "file"))
    if in_a_loop:
        workflow["nodes"].append({"id": "loop", "type": "foreach", "params": {"items": ["", ""]}})
        workflow["edges"] += [_edge("loop", "sg", "number", "iteration"), _edge("sg", "loop", "body_result")]
        # A step only the loop reads would run in its body: "late" keeps "a" outside, and never starts in r1.
        workflow["nodes"].append({"id": "late", "type": "cancel"})
        workflow["edges"] += [_edge("a", "late", "after"), _edge("loop", "late", "wait_for", "results")]

    cancelled = await scene.run("r1", workflow)

    assert cancelled["status"] == "cancelled"
    assert (scene.run_dir("r1") / "a" / "plot.png").read_bytes() == _png(1)

    again = await scene.run("r2", workflow)

    assert again["status"] == "completed", again
    inner = next(scene.run_dir("r2").rglob("sg/run_metadata.json"))
    assert json.loads(inner.read_text(encoding="utf-8"))["nodes"]["b"]["status"] == "cached"


@pytest.mark.asyncio
async def test_a_picture_read_beside_a_loop_that_never_began_stays_as_it_was(scene: Scene) -> None:
    # A gate sees the state of a loop, so the loop runs "gate" in every pass. "table" reads it too, so it also runs
    # once outside the loop. There it finishes, while the loop waits for "z" and is cancelled before it begins.
    workflow = {
        "nodes": [
            {"id": "a", "type": "plot", "params": {"shade": 1}},
            {"id": "gate", "type": "gate", "params": {"condition_mode": "file_exists"}},
            {"id": "table", "type": "read"},
            {"id": "z", "type": "cancel", "params": {"cancel_in": "r1"}},
            {"id": "loop", "type": "foreach", "params": {"items": ["", ""]}},
            {"id": "step", "type": "cancel"},
        ],
        "edges": [
            _edge("a", "gate", "value"),
            _edge("gate", "table", "file", "output"),
            _edge("table", "z", "after"),
            _edge("gate", "step", "after", "output"),
            _edge("loop", "step", "wait_for", "iteration"),
            _edge("z", "step", "cancel_in"),
            _edge("step", "loop", "body_result"),
        ],
    }
    finished = ("a", "gate", "table", "z")

    cancelled = await scene.run("r1", workflow)

    assert cancelled["status"] == "cancelled"
    statuses = _statuses(cancelled)
    assert {node_id: statuses[node_id] for node_id in finished} == dict.fromkeys(finished, "completed")
    assert statuses["loop"] == "skipped_cancelled"
    assert (scene.run_dir("r1") / "a" / "plot.png").read_bytes() == _png(1)

    again = await scene.run("r2", workflow)

    assert again["status"] == "completed", again
    statuses = _statuses(again)
    assert {node_id: statuses[node_id] for node_id in finished} == dict.fromkeys(finished, "cached")


# The rule by itself.


def test_only_a_file_whose_real_place_is_in_the_run_is_its_own(scene: Scene) -> None:
    run, sibling = scene.run_dir("r1"), scene.run_dir("r10")
    for folder in (run / "a", sibling):
        folder.mkdir(parents=True)
        (folder / "plot.png").write_bytes(_png())
    linked_run = scene.folder_link(run, scene.ws / "linked")

    assert own_run_file(run / "a" / "plot.png", run) == run / "a" / "plot.png"
    assert own_run_file(str(run / "a" / "plot.png"), str(linked_run)) == run / "a" / "plot.png"
    assert own_run_file(linked_run / "a" / "plot.png", run) == run / "a" / "plot.png"
    for elsewhere in (
        scene.mine / "red.png",
        run / ".." / "r10" / "plot.png",
        sibling / "plot.png",
        run / "a",
        run,
        run / "a" / "gone.png",
        f"{run}/a/plot.png\x00",
    ):
        assert own_run_file(elsewhere, run) is None, elsewhere


def test_a_file_that_cannot_be_looked_at_is_not_the_run_s_own(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(_path: Path) -> bool:
        raise PermissionError("no entry")

    monkeypatch.setattr(Path, "is_file", refuse)

    assert own_run_file(scene.ws / "plot.png", scene.ws) is None


# Writing by replacing.


@pytest.fixture()
def picture(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(workflow_embed.time, "sleep", lambda _seconds: None)
    path = scene.run_dir("r1") / "a" / "plot.png"
    path.parent.mkdir(parents=True)
    path.write_bytes(_png())
    return path


def _embed(scene: Scene, path: Path) -> list[str]:
    return embed_workflow_in_outputs({"nodes": []}, [str(path)], run_dir=scene.run_dir("r1"))


def _refusing(times: int) -> Callable[[Any, Any], None]:
    replace, refused = os.replace, []

    def refuse(source: Any, target: Any) -> None:
        if len(refused) < times:
            refused.append(target)
            raise PermissionError("somebody reads the file")
        replace(source, target)

    return refuse


def test_a_picture_somebody_is_reading_is_tried_again(
    scene: Scene, picture: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workflow_embed.os, "replace", _refusing(2))

    assert _embed(scene, picture) == [str(picture)]

    assert extract_workflow(picture) is not None
    assert os.listdir(picture.parent) == ["plot.png"]


def test_a_picture_that_cannot_be_replaced_stays_whole(
    scene: Scene, picture: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workflow_embed.os, "replace", _refusing(1000))

    assert _embed(scene, picture) == []

    assert picture.read_bytes() == _png()
    assert os.listdir(picture.parent) == ["plot.png"]


def test_a_read_only_picture_is_left_alone(scene: Scene, picture: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workflow_embed.os, "access", lambda _path, _mode: False)

    assert _embed(scene, picture) == []

    assert picture.read_bytes() == _png()
    assert os.listdir(picture.parent) == ["plot.png"]


def test_the_file_beside_a_result_never_writes_through_a_second_name(scene: Scene, picture: Path) -> None:
    table = picture.with_name("t.csv")
    table.write_text("gene,count\n", encoding="utf-8")
    scene.second_name(scene.mine / "n.txt", table.with_name("t.csv.bionodulo.json"))
    before = _contents(scene.mine)

    assert _embed(scene, table) == [str(table)]

    assert _contents(scene.mine) == before
    assert extract_workflow(table) is not None


def test_a_replaced_picture_keeps_who_may_read_it(scene: Scene, picture: Path) -> None:
    picture.chmod(0o640)

    assert _embed(scene, picture) == [str(picture)]

    if os.name == "posix":
        assert picture.stat().st_mode & 0o777 == 0o640
    assert extract_workflow(picture) is not None
