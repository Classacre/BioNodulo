"""A step runs again after its file changed, whatever folder the app was started in and however the path is written.

The desktop app starts the engine in the folder of its own program files, a
cloud worker in the folder of the run. Neither is the workspace, where a step
looks for a relative path first. The key of a step must hold the file the step
opens, in the run and in the dry run.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.cache import CacheStore
from bionodulo.execution.engine.node_policy import node_cache_key
from bionodulo.execution.executor import WorkflowExecutor
from tests.support.executor_doubles import StubRegistry

WINDOWS = os.name == "nt"


class ReadsFiles:
    """Opens what it is given in the app's own Python, as the table steps do, and hands on what it read."""

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("text",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {},
            "optional": {
                "table": ("FILE", {}),
                "reads": ("FASTQ_LIST", {}),
                "index": ("INDEX_DIR", {}),
                "database": ("DIRECTORY", {}),
                "tmp_dir": ("DIR", {}),
                "matrix": ("FILE", {"default": "BLOSUM62"}),
                "note": ("STRING", {}),
            },
            "hidden": {},
        }

    async def run(self, context: Any, **given: Any) -> dict[str, Any]:
        texts = []
        for name in ("table", "reads", "index", "database"):
            value = given.get(name) or []
            for text in value if isinstance(value, list) else [value]:
                place = Path(text).expanduser()
                files = [
                    Path(folder, file) for folder, _, names in os.walk(place, followlinks=True) for file in names
                ]
                texts += [path.read_text(encoding="utf-8") for path in files or [place]]
        return {"outputs": {"text": " ".join(texts)}}


class SucceedsWithoutItsFile(ReadsFiles):
    """Says that the file is missing instead of failing, as a step with an optional file may."""

    async def run(self, context: Any, **given: Any) -> dict[str, Any]:
        table = Path(given["table"])
        return {"outputs": {"text": table.read_text(encoding="utf-8") if table.is_file() else "no table"}}


class AsksForItself(ReadsFiles):
    asked: list[Any] = []

    @classmethod
    def IS_CHANGED(cls, inputs: dict[str, Any]) -> str:
        cls.asked.append(inputs["table"])
        return "the same"


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace, with the app started in another folder."""
    started_in = tmp_path / "program"
    started_in.mkdir()
    monkeypatch.chdir(started_in)
    (tmp_path / "ws").mkdir()
    return tmp_path / "ws"


@pytest.fixture
def executor(workspace: Path) -> Any:
    registry = StubRegistry({"reads": ReadsFiles, "forgiving": SucceedsWithoutItsFile, "asks": AsksForItself})
    executor = WorkflowExecutor(workspace_dir=workspace, cache_dir=workspace.parent / "cache", registry=registry)
    yield executor
    executor.cache.close()


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def step(node_type: str = "reads", **params: Any) -> dict[str, Any]:
    return {"nodes": [{"id": "n", "type": node_type, "params": params}], "edges": []}


async def ran(executor: WorkflowExecutor, workflow: dict[str, Any]) -> tuple[str, Any]:
    """How the step ended and what it read; the dry run just before must have foretold it, with the same key."""
    planned = (await executor.dry_run("plan", workflow))["nodes"][0]["cache"]
    result = await executor.execute("run", workflow, options={"embed_provenance": False})
    done = result["node_results"]["n"]
    assert (planned["hit"], planned["key"]) == (done["status"] == "cached", done["cache_key"])
    return done["status"], done["outputs"]["text"]


def key(executor: WorkflowExecutor, node_class: type = ReadsFiles, **values: Any) -> str | None:
    return node_cache_key(
        executor, node_type="reads", node_class=node_class, params=dict(values), inputs=dict(values), upstream_keys={}
    )


def key_of_the_text(executor: WorkflowExecutor, **values: Any) -> str:
    """The key a value has when every path in it is read as it is written."""
    return executor.cache.compute_key(
        node_type="reads", params=dict(values), inputs=dict(values), upstream_keys={}, node_class=ReadsFiles
    )


SPELLINGS = [
    pytest.param("data/t.csv", id="relative"),
    pytest.param("./data//t.csv", id="relative, with a dot"),
    pytest.param("{ws}/data/t.csv", id="in full"),
    pytest.param("~/data/t.csv", id="from the home folder"),
    *(
        pytest.param(text, id=name, marks=pytest.mark.skipif(not WINDOWS, reason="a spelling of Windows"))
        for name, text in (("backslashes", "data\\t.csv"), ("other case", "Data/T.CSV"))
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("started_in_the_workspace", [False, True])
@pytest.mark.parametrize("written", SPELLINGS)
async def test_a_step_runs_again_after_its_file_changed(
    executor: WorkflowExecutor, workspace: Path, monkeypatch: pytest.MonkeyPatch, written: str, started_in_the_workspace: bool
) -> None:
    monkeypatch.setenv("USERPROFILE" if WINDOWS else "HOME", str(workspace))
    if started_in_the_workspace:
        monkeypatch.chdir(workspace)
    table = write(workspace / "data" / "t.csv", "one")
    before = table.stat()
    workflow = step(table=written.format(ws=workspace.as_posix()))

    assert await ran(executor, workflow) == ("completed", "one")
    assert await ran(executor, workflow) == ("cached", "one")
    # The same size and the same time as before: only the content says that it changed.
    write(table, "two")
    os.utime(table, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert await ran(executor, workflow) == ("completed", "two")
    assert await ran(executor, workflow) == ("cached", "two")


@pytest.mark.asyncio
@pytest.mark.parametrize(("values", "changed"), [
    pytest.param({"reads": ["{ws}/data/b.fq", "data/a.fq"]}, "{ws}/data/a.fq", id="a list of files"),
    pytest.param({"index": "refs/index"}, "{ws}/refs/index/sub/x.bin", id="a folder"),
    # A bare name is read from the folder the app was started in: that is where the step opens it.
    pytest.param({"database": "db"}, "db/sub/x.bin", id="a folder beside the program"),
])
async def test_so_does_one_that_reads_a_list_or_a_folder(
    executor: WorkflowExecutor, workspace: Path, values: dict[str, Any], changed: str
) -> None:
    write(workspace / "data" / "b.fq", "b")
    file = write(Path(changed.format(ws=workspace.as_posix())), "one")
    workflow = step(**{
        name: [item.format(ws=workspace.as_posix()) for item in value] if isinstance(value, list) else value
        for name, value in values.items()
    })

    status, first = await ran(executor, workflow)
    assert status == "completed" and "one" in first
    assert await ran(executor, workflow) == ("cached", first)
    write(file, "two")
    assert await ran(executor, workflow) == ("completed", first.replace("one", "two"))


@pytest.mark.asyncio
async def test_so_does_one_inside_a_subgraph(executor: WorkflowExecutor, workspace: Path) -> None:
    table = write(workspace / "data" / "t.csv", "one")
    workflow = {
        "nodes": [{
            "id": "group",
            "type": "subgraph",
            "params": {
                "workflow": step(table="data/t.csv"),
                "input_ports": [],
                "output_ports": [{"name": "text", "inner_node_id": "n", "inner_slot": "text"}],
            },
        }],
        "edges": [],
    }

    async def outcome(run: str) -> tuple[bool, Any]:
        plan = await executor.dry_run("plan", workflow)
        inner = next(entry for entry in plan["nodes"] if entry["node_id"] == "group/n")
        result = await executor.execute(run, workflow, options={"embed_provenance": False})
        return inner["cache"]["hit"], result["node_results"]["group"]["outputs"]["text"]

    assert await outcome("first") == (False, "one")
    assert await outcome("again") == (True, "one")
    write(table, "two")
    assert await outcome("changed") == (False, "two")


def test_every_way_to_write_a_path_gives_one_key(executor: WorkflowExecutor, workspace: Path) -> None:
    table = write(workspace / "data" / "t.csv", "one")
    in_full = key(executor, table=str(table))

    assert in_full is not None
    assert key(executor, table="data/t.csv") == key(executor, table="data/../data/t.csv") == in_full
    # The key of the full path is the one it has always been.
    assert in_full == key_of_the_text(executor, table=str(table))
    if WINDOWS:
        assert key(executor, table="data\\t.csv") == key(executor, table="DATA/T.csv") == in_full


def test_the_file_of_the_workspace_counts_before_one_beside_the_program(
    executor: WorkflowExecutor, workspace: Path
) -> None:
    write(Path("data") / "t.csv", "beside the program")
    # Not in the workspace: the step gets the other one, so that is the one that counts.
    beside = key(executor, table="data/t.csv")
    assert beside == key(executor, table=str(Path("data/t.csv").resolve()))

    table = write(workspace / "data" / "t.csv", "one")
    assert key(executor, table="data/t.csv") == key(executor, table=str(table)) != beside


@pytest.mark.asyncio
async def test_a_step_whose_file_is_not_there_always_runs(executor: WorkflowExecutor, workspace: Path) -> None:
    """The key could only hold the name, and a result under that would say nothing about the file."""
    workflow = step("forgiving", table="data/t.csv")
    # As an engine that looked for the file beside the program stored it.
    executor.cache.write_marker(
        executor.cache.compute_key(
            node_type="forgiving",
            params={"table": "data/t.csv", "matrix": "BLOSUM62", "_node_type": "forgiving", "_output_ports": ["default"]},
            inputs={"table": "data/t.csv"},
            upstream_keys={},
            node_class=SucceedsWithoutItsFile,
        ),
        outputs={"text": "of a file that is gone"},
    )

    assert await ran(executor, workflow) == ("completed", "no table")
    assert await ran(executor, workflow) == ("completed", "no table")
    table = write(workspace / "data" / "t.csv", "one")
    assert await ran(executor, workflow) == ("completed", "one")
    assert await ran(executor, workflow) == ("cached", "one")
    table.unlink()
    assert await ran(executor, workflow) == ("completed", "no table")
    assert key(executor, database="data/none") is None
    # Back with the content it had: that result is good.
    write(table, "one")
    assert await ran(executor, workflow) == ("cached", "one")


@pytest.mark.parametrize("values", [
    {"table": "/nowhere/t.csv"},
    {"table": "https://example.org/data/t.csv"},
    {"table": "s3://bucket/data/t.csv"},
    {"table": "https://example.org/a,b/t.csv"},
    {"table": "/nowhere/a,b/t.csv"},
    {"table": "t.csv"},
    {"table": '{"rate": "1/2"}'},
    {"table": "name\tshare\na\t1/2\n"},
    {"matrix": "BLOSUM62"},
    {"table": ""},
    {"table": None},
    {"reads": []},
    {"note": "data/t.csv"},
    {"note": "~ batch + condition/time"},
    {"tmp_dir": "scratch/there"},
    {"tmp_dir": "scratch/not/there"},
    {"tmp_dir": "scratch"},
], ids=str)
def test_any_other_value_keeps_its_key(executor: WorkflowExecutor, workspace: Path, values: dict[str, Any]) -> None:
    write(workspace / "t.csv", "a bare name is handed to the tool, which finds its own file of that name")
    write(workspace / "BLOSUM62", "not the matrix the tool brings")
    write(workspace / "data" / "t.csv", "a text field is no file")
    write(workspace / "scratch" / "there" / "left.over", "changes with every run")

    assert key(executor, **values) == key_of_the_text(executor, **values)


def test_a_value_no_path_can_hold_stops_the_step_and_not_the_key(executor: WorkflowExecutor) -> None:
    assert key(executor, table="data/\0") is None


def test_a_node_that_judges_a_change_itself_is_asked_about_the_file_the_step_reads(
    executor: WorkflowExecutor, workspace: Path
) -> None:
    table = write(workspace / "data" / "t.csv", "one")
    AsksForItself.asked.clear()
    key(executor, AsksForItself, table="data/t.csv")
    assert [Path(asked) for asked in AsksForItself.asked] == [table.resolve()]


def link_to_folder(target: Path, link: Path) -> None:
    """A link to a folder that every account may make: a junction on Windows, a symbolic link elsewhere."""
    link.parent.mkdir(parents=True, exist_ok=True)
    if WINDOWS:
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "written"), [
    ("table", "linked/t.csv"), ("table", "{ws}/linked/t.csv"),
    ("index", "./linked"), ("index", "{ws}/linked"), ("index", "whole/db"), ("index", "{ws}/whole/db"),
])
async def test_a_change_behind_a_link_is_seen(
    executor: WorkflowExecutor, workspace: Path, tmp_path: Path, name: str, written: str
) -> None:
    table = write(tmp_path / "elsewhere" / "t.csv", "one")
    link_to_folder(table.parent, workspace / "linked")
    # A database whose parts lie on another disk.
    link_to_folder(table.parent, workspace / "whole" / "db" / "part")
    workflow = step(**{name: written.format(ws=workspace.as_posix())})

    assert (await ran(executor, workflow))[0] == "completed"
    assert (await ran(executor, workflow))[0] == "cached"
    write(table, "two")
    assert (await ran(executor, workflow))[0] == "completed"


@pytest.mark.skipif(WINDOWS, reason="a junction is walked like a folder, and an account may not make symbolic links")
def test_a_link_that_leads_in_a_circle_is_not_followed(tmp_path: Path) -> None:
    database = tmp_path / "db"
    write(database / "part" / "x.bin", "x")
    (database / "part" / "up").symlink_to(database, target_is_directory=True)
    (database / "part" / "root").symlink_to("/", target_is_directory=True)
    beside = write(tmp_path / "beside" / "y.bin", "y").parent
    (database / "beside").symlink_to(beside, target_is_directory=True)
    (beside / "back").symlink_to(database, target_is_directory=True)

    def fingerprint() -> str:
        return CacheStore.fingerprint_inputs({"db": str(database)})["db"]

    before = fingerprint()
    assert before == fingerprint()
    write(beside / "y.bin", "z")
    assert fingerprint() != before
