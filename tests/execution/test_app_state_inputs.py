"""A step never runs on the app's own stores or settings file.

Every text a step's inputs hold, at any depth and in any shape (a list, a
mapping's keys and values, JSON text, a ``file:`` address, a path object, the
pieces of a list written as one text), is asked whether it is one of them,
under every reading a reader uses: from the workspace, from the server's
working folder, from the step's own folder, trimmed and with ``~`` expanded.
An input that names a place (a file type, an input node's input, any type
that is not plain text or a number, an input the class does not declare) is
also asked whether its folder holds one. A hit fails the step before its
``run()`` with a message naming the input and the file. Files of the same
names in a sub-folder are the person's and run as before.

The second half of this file is the whole rule as one table: every way to
spell a store or a folder that holds one, asked of the predicates in
bionodulo/core/paths.py and run through the engine, with the counter-cases
that must keep running; then every shape a value can take in a step's inputs,
crossed with that table.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.core.paths import app_file_check, app_file_holder_check, is_sensitive_workspace_path
from bionodulo.execution import executor as executor_module
from bionodulo.execution.cache import CacheStore
from bionodulo.execution.engine import inputs as engine_inputs
from bionodulo.execution.engine import node_runner
from bionodulo.execution.engine.inputs import file_parameter_names, with_defaults
from bionodulo.execution.engine.node_policy import declared_hidden_inputs, without_run_plumbing
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.builtin.input_family.cwl_file import CwlFileInputNode
from bionodulo.nodes.builtin.workflow_enhancement_family.sub_workflow import SubWorkflowNode

REFUSAL = "BioNodulo keeps its own"
WINDOWS = sys.platform == "win32"


class TakesFile:
    RETURN_NAMES = ("out",)
    SOURCE_KEYS = ("file", "file_path")
    calls: list[dict[str, Any]] = []
    folders: list[Path] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"file": ("FILE", {}), "file_path": ("STRING", {})}, "hidden": {}}

    def run(self, context: Any, **kwargs: Any) -> dict[str, Any]:
        TakesFile.calls.append(kwargs)
        TakesFile.folders.append(context.node_dir)
        return {"outputs": {"out": "ran"}}


class TakesFolder:
    RETURN_NAMES = ("out",)
    SOURCE_KEYS = ("directory", "dir_path")
    calls: list[dict[str, Any]] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"directory": ("DIR", {}), "dir_path": ("STRING", {})}, "hidden": {}}

    def run(self, context: Any, **kwargs: Any) -> dict[str, Any]:
        TakesFolder.calls.append(kwargs)
        return {"outputs": {"out": "ran"}}


class TakesPlaces:
    """A tool node with one input of each kind the rule tells apart; no input node."""

    RETURN_NAMES = ("out",)
    calls: list[dict[str, Any]] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {},
            "optional": {
                "text": ("STRING", {}),
                "table": ("TSV", {}),
                "folder": ("DIRECTORY", {}),
                "files": ("FILE_LIST", {}),
                "anything": ("ANY", {}),
                "settings": ("JSON", {}),
                "odd": ("NO_SUCH_TYPE", {}),
                # A folder the node writes to, by the cache's name rule.
                "work_dir": ("DIRECTORY", {}),
                "index": (("FASTA", "INDEX_DIR"), {}),
            },
            "hidden": {},
        }

    def run(self, context: Any, **kwargs: Any) -> dict[str, Any]:
        TakesPlaces.calls.append(kwargs)
        return {"outputs": {"out": "ran"}}


class HandsOn:
    """An earlier step that hands a value on to the next one.

    The value arrives as the hex digits of its UTF-8 text, so that this
    step's own input names no place and the check meets the value only where
    the next step receives it.
    """

    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"give": ("STRING", {}), "as_path": ("BOOLEAN", {})}, "hidden": {}}

    def run(self, context: Any, give: str = "", as_path: bool = False, **_: Any) -> dict[str, Any]:
        value = bytes.fromhex(give).decode("utf-8", "surrogatepass")
        return {"outputs": {"out": Path(value) if as_path else value}}


class Registry:
    CLASSES: dict[str, type] = {
        "takes_file": TakesFile,
        "takes_folder": TakesFolder,
        "takes_places": TakesPlaces,
        "hands_on": HandsOn,
        "cwl_file_input": CwlFileInputNode,
        "sub_workflow": SubWorkflowNode,
    }

    def get(self, node_type: str) -> type | None:
        return self.CLASSES.get(node_type)


# A new SQLite file and a new result cache each take longer to write to disk
# than the step under test takes to run, so the module makes one of each.
@pytest.fixture(scope="module")
def store_bytes(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    path = tmp_path_factory.mktemp("store") / "store.db"
    connection = sqlite3.connect(path)
    connection.execute("create table t(x)")
    connection.commit()
    connection.close()
    return path.read_bytes()


@pytest.fixture(scope="module")
def result_cache(tmp_path_factory: pytest.TempPathFactory) -> Iterator[CacheStore]:
    cache = CacheStore(tmp_path_factory.mktemp("cache"))
    yield cache
    cache.close()


@pytest.fixture()
def workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store_bytes: bytes, result_cache: CacheStore
) -> Path:
    # Empty for every case: a step replayed from the cache would not be checked.
    result_cache.clear()
    monkeypatch.setattr(executor_module, "CacheStore", lambda _cache_dir: result_cache)
    root = tmp_path / "ws"
    (root / "data").mkdir(parents=True)
    for name in ("audit.db", "collab.db", "crdt_ystore.db"):
        (root / name).write_bytes(store_bytes)
    (root / "permissions.json").write_text('{"permissions": {}}', encoding="utf-8")
    (root / "bionodulo.settings.json").write_text("{}", encoding="utf-8")
    (root / "data" / "collab.db").write_bytes(b"mine")
    (root / "data" / "reads.fq").write_text("@r\nACGT\n+\n!!!!\n", encoding="utf-8")
    monkeypatch.setenv("BIONODULO_ROOT", str(root))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    TakesFile.calls = []
    TakesFile.folders = []
    TakesFolder.calls = []
    TakesPlaces.calls = []
    return root


def _executor(workspace: Path, settings: Any = None) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=workspace, registry=Registry(), settings=settings)


async def _run_one(executor: WorkflowExecutor, node_type: str, params: dict[str, Any]) -> dict[str, Any]:
    workflow = {"nodes": [{"id": "step", "type": node_type, "params": params, "outputs": {"out": {}}}], "edges": []}
    result = await executor.execute("run", workflow, options={"embed_provenance": False}, emit=lambda *_: None)
    return result["node_results"]["step"]


def _assert_refused(outcome: dict[str, Any], shown: str) -> None:
    assert outcome["status"] == "failed"
    assert shown in outcome["error"]
    assert REFUSAL in outcome["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "params, shown",
    [
        ({"file": "collab.db"}, "collab.db"),
        ({"file_path": "permissions.json"}, "permissions.json"),
        ({"file": "bionodulo.settings.json"}, "bionodulo.settings.json"),
        ({"file": ["data/reads.fq", "crdt_ystore.db"]}, "crdt_ystore.db"),
        ({"file": "collab.db-wal"}, "collab.db-wal"),
    ],
)
async def test_a_file_input_on_an_app_file_fails_before_the_step_runs(
    workspace: Path, params: dict[str, Any], shown: str,
) -> None:
    outcome = await _run_one(_executor(workspace), "takes_file", params)

    _assert_refused(outcome, shown)
    assert TakesFile.calls == []


@pytest.mark.asyncio
async def test_an_absolute_path_to_a_store_is_refused(workspace: Path) -> None:
    outcome = await _run_one(_executor(workspace), "takes_file", {"file": str(workspace / "audit.db")})

    _assert_refused(outcome, "audit.db")
    assert TakesFile.calls == []


@pytest.mark.asyncio
async def test_the_custom_settings_file_of_the_executor_is_refused(workspace: Path) -> None:
    (workspace / "mine.json").write_text("{}", encoding="utf-8")
    settings = SimpleNamespace(project_root=workspace, settings_file=workspace / "mine.json")

    outcome = await _run_one(_executor(workspace, settings), "takes_file", {"file": "mine.json"})

    _assert_refused(outcome, "mine.json")
    assert TakesFile.calls == []


@pytest.mark.asyncio
async def test_the_exact_message(workspace: Path) -> None:
    outcome = await _run_one(_executor(workspace), "takes_file", {"file": "collab.db"})

    assert outcome["error"].endswith(
        "Step input 'file' points at collab.db, a file BioNodulo keeps its own collaboration, audit or "
        "settings data in; it cannot be a workflow input. Pick another file, or copy what you need into a "
        "sub-folder first."
    )


@pytest.mark.asyncio
async def test_a_persons_file_of_the_same_name_runs_on_its_resolved_path(workspace: Path) -> None:
    outcome = await _run_one(_executor(workspace), "takes_file", {"file": "data/collab.db"})

    assert outcome["status"] == "completed"
    assert TakesFile.calls == [{"file": str((workspace / "data" / "collab.db").resolve())}]


@pytest.mark.asyncio
@pytest.mark.parametrize("params", [{"directory": "."}, {"dir_path": "<root>"}])
async def test_a_folder_input_that_holds_a_store_is_refused(workspace: Path, params: dict[str, Any]) -> None:
    params = {key: str(workspace) if value == "<root>" else value for key, value in params.items()}

    outcome = await _run_one(_executor(workspace), "takes_folder", params)

    assert outcome["status"] == "failed"
    assert REFUSAL in outcome["error"]
    assert any(name in outcome["error"] for name in ("audit.db", "collab.db", "crdt_ystore.db", "permissions.json", "bionodulo.settings.json"))
    assert TakesFolder.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "node_type, params, shown",
    [
        ("takes_file", {"file": "ws/collab.db"}, "collab.db"),
        ("takes_folder", {"directory": "ws/."}, None),
    ],
)
async def test_a_value_the_engine_resolves_from_the_working_directory_is_refused(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, node_type: str, params: dict[str, Any], shown: str | None,
) -> None:
    # The dev layout: the app runs from the folder that holds the workspace, and
    # a value that names nothing in the workspace is resolved from there.
    monkeypatch.chdir(workspace.parent)

    outcome = await _run_one(_executor(workspace), node_type, params)

    assert outcome["status"] == "failed"
    assert REFUSAL in outcome["error"]
    if shown is not None:
        assert shown in outcome["error"]
    assert TakesFile.calls == []
    assert TakesFolder.calls == []


@pytest.mark.asyncio
@pytest.mark.skipif(sys.platform != "win32", reason="a drive letter followed by // is a Windows path")
@pytest.mark.parametrize(
    "node_type, params",
    [
        ("takes_file", {"file": "<root>/collab.db"}),
        ("takes_file", {"file_path": "<root>/collab.db", "source": "local"}),
        ("takes_folder", {"dir_path": "<root>", "source": "local"}),
    ],
)
async def test_a_drive_letter_followed_by_two_slashes_is_a_path_not_an_address(
    workspace: Path, node_type: str, params: dict[str, Any],
) -> None:
    drive, rest = workspace.as_posix().split(":/", 1)
    root = f"{drive}://{rest}"
    params = {key: value.replace("<root>", root) for key, value in params.items()}

    outcome = await _run_one(_executor(workspace), node_type, params)

    assert outcome["status"] == "failed"
    assert REFUSAL in outcome["error"]
    assert TakesFile.calls == []
    assert TakesFolder.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "node_type, params",
    [
        ("takes_file", {"file": "ab://../collab.db", "source": "local"}),
        ("takes_file", {"file_path": "ab://../collab.db", "source": "local"}),
        ("takes_folder", {"dir_path": "ab://..", "source": "local"}),
        ("takes_folder", {"directory": "xx://../.", "source": "local"}),
    ],
)
async def test_a_value_spelled_like_an_address_is_checked_as_the_path_it_spells(
    workspace: Path, node_type: str, params: dict[str, Any],
) -> None:
    # An input node in local mode opens (workspace / value).resolve(): the
    # "ab:" part is popped by "..", which leaves a store or the workspace root.
    outcome = await _run_one(_executor(workspace), node_type, params)

    assert outcome["status"] == "failed"
    assert REFUSAL in outcome["error"]
    assert TakesFile.calls == []
    assert TakesFolder.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("params", [{"directory": "nonexistent/.."}, {"dir_path": "nonexistent/..", "source": "local"}])
async def test_a_folder_spelled_through_a_missing_folder_is_refused(workspace: Path, params: dict[str, Any]) -> None:
    # On macOS and Linux "<ws>/nonexistent/.." is no folder until it is
    # resolved (stat stops at the missing part), but the input node resolves
    # it first and copies the whole workspace root.
    outcome = await _run_one(_executor(workspace), "takes_folder", params)

    assert outcome["status"] == "failed"
    assert REFUSAL in outcome["error"]
    assert TakesFolder.calls == []


@pytest.mark.asyncio
async def test_a_folder_input_without_app_files_runs(workspace: Path) -> None:
    outcome = await _run_one(_executor(workspace), "takes_folder", {"directory": "data"})

    assert outcome["status"] == "completed"
    # A bare name is handed on as given; the step resolves it against the workspace.
    assert TakesFolder.calls == [{"directory": "data"}]


@pytest.mark.asyncio
async def test_empty_values_and_download_addresses_run(workspace: Path) -> None:
    # A download address is checked as a path too, but the place it spells
    # (<ws>/https:/example.org/...) is never one of the app's files.
    for params in ({"directory": ""}, {"dir_path": "https://example.org/collab.db"}):
        outcome = await _run_one(_executor(workspace), "takes_folder", params)
        assert outcome["status"] == "completed", params


@pytest.mark.asyncio
async def test_a_value_that_cannot_name_a_file_is_left_to_the_step(workspace: Path) -> None:
    outcome = await _run_one(_executor(workspace), "takes_file", {"file": "col\x00lab.db"})

    assert outcome["status"] == "completed"
    assert TakesFile.calls == [{"file": "col\x00lab.db"}]


def test_file_parameter_names_follow_the_declared_types() -> None:
    assert file_parameter_names(TakesFile) == {"file"}
    assert file_parameter_names(TakesFolder) == {"directory"}
    assert file_parameter_names(object) == set()


@pytest.mark.asyncio
async def test_the_check_runs_off_the_event_loop(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A folder input is listed in full to find links to the app's files; that
    # must not hold up the loop that serves the editor.
    threads: list[int] = []
    real = node_runner.refuse_app_files

    def recording(*args: Any, **kwargs: Any) -> None:
        threads.append(threading.get_ident())
        real(*args, **kwargs)

    monkeypatch.setattr(node_runner, "refuse_app_files", recording)

    outcome = await _run_one(_executor(workspace), "takes_folder", {"directory": "."})

    assert outcome["status"] == "failed"
    assert REFUSAL in outcome["error"]
    assert threads and threading.get_ident() not in threads


@pytest.mark.asyncio
@pytest.mark.parametrize("name, status", [("collab.db", "failed"), ("data/collab.db", "completed")])
async def test_a_value_is_also_read_from_the_steps_own_folder(workspace: Path, name: str, status: str) -> None:
    # A typed value that names nothing in the workspace is handed on as it was
    # written, and a step starts its tool in its own folder: from there
    # "../../../collab.db" is the store.
    executor = _executor(workspace)
    await _run_one(executor, "takes_file", {"file": "data/reads.fq"})
    value = os.path.relpath(workspace / name, TakesFile.folders.pop())
    TakesFile.calls = []
    assert value.startswith("..") and not (workspace / value).exists()

    outcome = await _run_one(executor, "takes_file", {"file": value})

    assert outcome["status"] == status
    if status == "failed":
        assert REFUSAL in outcome["error"]
        assert "collab.db" in outcome["error"]
        assert TakesFile.calls == []
    else:
        assert TakesFile.calls == [{"file": value}]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "written, status",
    [
        ("  {root}/collab.db", "failed"),
        ("{root}/collab.db\n", "failed"),
        ("\t collab.db ", "failed"),
        (" {root}/data/collab.db\n", "completed"),
    ],
)
async def test_a_typed_value_is_also_read_without_the_white_space_around_it(
    workspace: Path, written: str, status: str,
) -> None:
    # The path helpers of the tool nodes trim a value before they open it.
    value = written.replace("{root}", workspace.as_posix())

    outcome = await _run_one(_executor(workspace), "takes_file", {"file": value})

    assert outcome["status"] == status, value
    assert (TakesFile.calls == []) is (status == "failed")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "node_type, name, value, status",
    [
        ("takes_file", "file", "~/ws/collab.db", "failed"),
        ("takes_folder", "directory", "~/ws", "failed"),
        ("takes_folder", "directory", "~", "failed"),
        ("takes_file", "file", "~/ws/data/collab.db", "completed"),
        ("takes_folder", "directory", "~/ws/data", "completed"),
    ],
)
async def test_a_typed_value_is_also_read_with_its_home_folder_expanded(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, node_type: str, name: str, value: str, status: str,
) -> None:
    # The engine hands a value that starts with "~" on as it is, and the path
    # helpers of the tool nodes expand it; the default workspace lies under
    # the home folder.
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, str(workspace.parent))
    assert Path("~/ws").expanduser() == workspace

    outcome = await _run_one(_executor(workspace), node_type, {name: value})

    assert outcome["status"] == status, value
    assert (TakesFile.calls + TakesFolder.calls == []) is (status == "failed")


@pytest.mark.asyncio
async def test_a_store_inside_a_nested_list_is_refused(workspace: Path) -> None:
    outcome = await _run_one(_executor(workspace), "takes_file", {"file": [["data/reads.fq"], [["collab.db"]]]})

    _assert_refused(outcome, "collab.db")
    assert TakesFile.calls == []


@pytest.mark.asyncio
@pytest.mark.skipif(sys.platform != "win32", reason="the object-manager prefix is a Windows spelling")
@pytest.mark.parametrize("node_type, name, tail", [("takes_file", "file", "\\collab.db"), ("takes_folder", "directory", "")])
async def test_a_path_the_system_opens_as_written_is_checked_as_written(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, node_type: str, name: str, tail: str,
) -> None:
    # Windows hands "\\??\\C:\\x" straight to its object manager, wherever the
    # process works. Python 3.13 reads it as a path without a drive and resolves
    # it to a place counted from the working folder, older ones resolve it to
    # the file itself; the guard must hold either way. A typed input of that
    # form reaches the step as it was written.
    monkeypatch.chdir(workspace.parent)
    target = str(workspace.resolve()) + tail
    value = "\\??\\" + target
    settings = SimpleNamespace(project_root=workspace)
    assert os.path.samefile(value, target)
    resolved = Path(value).resolve()
    assert resolved == Path(target) or not resolved.exists()

    if tail:
        assert app_file_check(settings, root=workspace)(Path(value))
        assert is_sensitive_workspace_path(Path(value), settings)
    else:
        assert app_file_holder_check(settings, root=workspace)(Path(value)) is not None
    outcome = await _run_one(_executor(workspace), node_type, {name: value})

    assert outcome["status"] == "failed"
    assert REFUSAL in outcome["error"]
    assert TakesFile.calls == []
    assert TakesFolder.calls == []


# The whole rule, as one table.
#
# Every way to spell a store (the file rule) or a folder that holds one (the
# folder rule), asked of the predicates in bionodulo/core/paths.py and run
# through the engine, under the typed input and under the input node's text
# alias. A spelling is made from the scene and from what follows the workspace
# in the path: nothing for the folder rule, the store's name for the file rule.
# The counter-cases follow: places that are none of the app's files, and
# spellings that look like a store but that the system opens nothing for.

STORE_TAIL = os.sep + "collab.db"
FOLDER_TAIL = ""


@dataclass(frozen=True)
class Scene:
    ws: Path
    beside: Path
    chdir: Callable[[Path], None]
    links: list[Path] = field(default_factory=list)

    def target(self, tail: str) -> str:
        return str(self.ws) + tail

    def store(self) -> Path:
        return self.ws / "collab.db"

    def symbolic_link(self, target: Path, link: Path) -> Path:
        link.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(target, link, target_is_directory=target.is_dir())
        except (OSError, NotImplementedError) as exc:
            pytest.skip(f"this account may not create symbolic links ({getattr(exc, 'strerror', None) or exc})")
        self.links.append(link)
        return link

    def junction(self, target: Path, link: Path) -> Path:
        import _winapi

        link.parent.mkdir(parents=True, exist_ok=True)
        _winapi.CreateJunction(str(target), str(link))
        self.links.append(link)
        return link

    def folder_link(self, target: Path, link: Path) -> Path:
        """A link to a folder that every account may make: a junction on Windows, a symbolic link elsewhere."""
        return self.junction(target, link) if WINDOWS else self.symbolic_link(target, link)

    def second_name(self, target: Path, link: Path) -> Path:
        link.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(target, link)
        except (OSError, NotImplementedError) as exc:
            pytest.skip(f"this file system gives a file no second name ({getattr(exc, 'strerror', None) or exc})")
        return link


@pytest.fixture()
def scene(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Scene]:
    root = workspace.resolve()
    made = Scene(ws=root, beside=root.parent / "beside", chdir=monkeypatch.chdir)
    (made.beside / "plain").mkdir(parents=True)
    (made.beside / "collab.db").write_bytes(b"a person's own file")
    (made.beside / "plain" / "notes.txt").write_text("notes", encoding="utf-8")
    yield made
    # Links are taken away before pytest clears the folder, so nothing is ever removed through one.
    for link in reversed(made.links):
        try:
            os.unlink(link)
        except OSError:
            os.rmdir(link)


Spelling = Callable[[Scene, str], str]
Case = tuple[str, Callable[[Scene], str]]


def _plain(s: Scene, tail: str) -> str:
    return s.target(tail)


def _through_a_sub_folder(s: Scene, tail: str) -> str:
    return f"{s.ws}/data/..{tail}"


def _through_a_missing_folder(s: Scene, tail: str) -> str:
    return f"{s.ws}/missing/..{tail}"


def _with_a_dot_part(s: Scene, tail: str) -> str:
    return f"{s.ws}/.{tail}"


def _doubled_separators(s: Scene, tail: str) -> str:
    parent, name = os.path.split(str(s.ws))
    return f"{parent}{os.sep * 2}{name}{tail.replace(os.sep, os.sep * 2)}"


def _trailing_separator(s: Scene, tail: str) -> str:
    return s.target(tail) + "/"


def _relative(s: Scene, tail: str) -> str:
    return "." + tail


def _relative_through_the_parent(s: Scene, tail: str) -> str:
    return f"../{s.ws.name}{tail}"


def _forward(text: str) -> str:
    return text.replace("\\", "/")


def _through_a_folder_link(s: Scene, tail: str) -> str:
    return str(s.folder_link(s.ws, s.beside / "to-the-workspace")) + tail


def _a_symbolic_link(s: Scene, tail: str) -> str:
    return str(s.symbolic_link(Path(s.target(tail)), s.beside / "symbolic-link"))


def _from_the_root_of_the_drive(prefix: str) -> Spelling:
    def spelled(s: Scene, tail: str) -> str:
        # Read as a path, "file:///C:/x" and "\\??\\C:\\x" resolve on Windows to
        # "C:x": a place counted from the process's working folder on that
        # drive. An app started at the root of the workspace's drive, or from
        # another drive, opens the store through it, so the table runs there.
        s.chdir(Path(s.ws.anchor))
        return prefix + s.target(tail)

    return spelled


def _file_address(prefix: str) -> Spelling:
    return lambda s, tail: _forward(_from_the_root_of_the_drive(prefix)(s, tail))


def _file_address_with_a_bar(s: Scene, tail: str) -> str:
    drive, rest = os.path.splitdrive(_from_the_root_of_the_drive("")(s, tail))
    return f"file:///{drive[0]}|{_forward(rest)}"


EVERYWHERE: list[tuple[str, Spelling]] = [
    ("the plain path", _plain),
    ("'..' through a sub-folder", _through_a_sub_folder),
    ("'..' through a missing folder", _through_a_missing_folder),
    ("a '.' part", _with_a_dot_part),
    ("doubled separators", _doubled_separators),
    ("a trailing separator", _trailing_separator),
    ("relative to the workspace", _relative),
    ("relative, through the parent folder", _relative_through_the_parent),
    ("through a link to the workspace", _through_a_folder_link),
    ("a symbolic link to it", _a_symbolic_link),
]


def _kernel32_text(function: str, asked: str) -> str:
    import ctypes

    buffer = ctypes.create_unicode_buffer(1024)
    return buffer.value if getattr(ctypes.windll.kernel32, function)(asked, buffer, len(buffer)) else ""


def _drive_and_rest(text: str) -> tuple[str, str]:
    drive, rest = os.path.splitdrive(text)
    return drive, rest.lstrip("\\")


def _other_letter_case(s: Scene, tail: str) -> str:
    return s.target(tail).swapcase()


def _forward_slashes(s: Scene, tail: str) -> str:
    return _forward(s.target(tail))


def _mixed_slashes(s: Scene, tail: str) -> str:
    parts = s.target(tail).split("\\")
    return "".join(part + ("/" if index % 2 else "\\") for index, part in enumerate(parts[:-1])) + parts[-1]


def _trailing_backslash(s: Scene, tail: str) -> str:
    return s.target(tail) + "\\"


def _prefixed(prefix: str) -> Spelling:
    return lambda s, tail: prefix + s.target(tail)


def _prefixed_forward(prefix: str) -> Spelling:
    return lambda s, tail: prefix + _forward(s.target(tail))


def _on_the_share(text: str, host: str = "localhost", lead: str = "\\\\") -> str:
    """*text*, a path with a drive, as it is reached through that drive's administrative share on *host*."""
    drive, rest = _drive_and_rest(text)
    share = f"{host}\\{drive[0]}$"
    if not host or not os.path.isdir(f"\\\\{share}\\"):
        pytest.skip(f"this account cannot open the administrative share \\\\{share} of this machine")
    return f"{lead}{share}\\{rest}".rstrip("\\")


def _share(host: str, lead: str = "\\\\") -> Spelling:
    return lambda s, tail: _on_the_share(s.target(tail), host, lead)


def _share_forward(lead: str) -> Spelling:
    return lambda s, tail: _forward(_on_the_share(s.target(tail), "localhost", lead))


def _share_of_this_machine(s: Scene, tail: str) -> str:
    return _on_the_share(s.target(tail), os.environ.get("COMPUTERNAME", ""))


def _volume_name(s: Scene, tail: str) -> str:
    drive, rest = _drive_and_rest(s.target(tail))
    volume = _kernel32_text("GetVolumeNameForVolumeMountPointW", drive + "\\")
    if not volume:
        pytest.skip(f"drive {drive} has no volume name (a network or substituted drive)")
    return volume + rest


def _volume_device(lead: str) -> Spelling:
    def spelled(s: Scene, tail: str) -> str:
        drive, rest = _drive_and_rest(s.target(tail))
        device = _kernel32_text("QueryDosDeviceW", drive)
        if not device.startswith("\\Device\\"):
            pytest.skip(f"drive {drive} is no local volume: {device!r}")
        return f"{lead}GLOBALROOT{device}\\{rest}"

    return spelled


def _short_names(s: Scene, tail: str) -> str:
    parent, name = os.path.split(str(s.ws))
    short = _kernel32_text("GetShortPathNameW", parent)
    if not short or short == parent:
        pytest.skip("this volume keeps no 8.3 short name for a folder on the way")
    return f"{short}\\{name}{tail}"


def _trailing(text: str) -> Spelling:
    return lambda s, tail: s.target(tail) + text


def _dot_after_a_folder_on_the_way(s: Scene, tail: str) -> str:
    parent, name = os.path.split(str(s.ws))
    return f"{parent}.\\{name}{tail}"


def _drive_without_a_root(s: Scene, tail: str) -> str:
    return os.path.splitdrive(str(s.ws))[0] + tail.lstrip("\\")


def _root_without_a_drive(s: Scene, tail: str) -> str:
    return "\\" + _drive_and_rest(s.target(tail))[1]


def _through_a_junction(s: Scene, tail: str) -> str:
    return str(s.junction(s.ws, s.beside / "junction")) + tail


ON_WINDOWS: list[tuple[str, Spelling]] = [
    ("another letter case", _other_letter_case),
    ("forward slashes", _forward_slashes),
    ("mixed slashes", _mixed_slashes),
    ("a trailing backslash", _trailing_backslash),
    ("the extended-length prefix", _prefixed("\\\\?\\")),
    ("the extended-length prefix, forward slashes", _prefixed_forward("//?/")),
    ("the extended-length UNC form through localhost", _share("localhost", "\\\\?\\UNC\\")),
    ("the extended-length UNC form, forward slashes", _share_forward("\\\\?\\UNC\\")),
    ("the administrative share through localhost", _share("localhost")),
    ("the administrative share through 127.0.0.1", _share("127.0.0.1")),
    ("the administrative share through this machine's name", _share_of_this_machine),
    ("the administrative share, forward slashes", _share_forward("\\\\")),
    ("the device prefix", _prefixed("\\\\.\\")),
    ("the device prefix, forward slashes", _prefixed_forward("//./")),
    ("the device prefix, UNC form through localhost", _share("localhost", "\\\\.\\UNC\\")),
    ("the object-manager prefix", _from_the_root_of_the_drive("\\??\\")),
    ("the volume's name", _volume_name),
    ("the volume's device, extended-length prefix", _volume_device("\\\\?\\")),
    ("the volume's device, device prefix", _volume_device("\\\\.\\")),
    ("the 8.3 short name of a folder on the way", _short_names),
    ("a trailing dot", _trailing(".")),
    ("a trailing space", _trailing(" ")),
    ("a dot after a folder on the way", _dot_after_a_folder_on_the_way),
    ("a drive without a root", _drive_without_a_root),
    ("a root without a drive", _root_without_a_drive),
    ("through a junction to the workspace", _through_a_junction),
    ("a file: address, three slashes", _file_address("file:///")),
    ("a file: address, localhost", _file_address("file://localhost/")),
    ("a file: address, one slash", _file_address("file:/")),
    ("a file: address, two slashes", _file_address("file://")),
]


def _a_second_name_of_the_store(s: Scene) -> str:
    return str(s.second_name(s.store(), s.ws / "data" / "second-name.bin"))


def _the_folder_that_holds_a_second_name(s: Scene) -> str:
    s.second_name(s.store(), s.ws / "data" / "deep" / "second-name.bin")
    return "data"


def _a_folder_that_holds_a_symbolic_link_to_a_store(s: Scene) -> str:
    s.symbolic_link(s.store(), s.beside / "plain" / "deep" / "link")
    return str(s.beside)


def _a_folder_that_holds_a_link_to_the_workspace(s: Scene) -> str:
    s.folder_link(s.ws, s.beside / "plain" / "deep" / "link")
    return str(s.beside)


def _a_folder_that_reaches_the_workspace_over_two_links(s: Scene) -> str:
    other = s.ws.parent / "other"
    s.folder_link(s.ws, other / "on")
    s.folder_link(other, s.beside / "plain" / "first")
    return str(s.beside)


def _bound(spellings: list[tuple[str, Spelling]], tail: str) -> list[Case]:
    return [(name, partial(spelled, tail=tail)) for name, spelled in spellings]


BOTH = EVERYWHERE + (ON_WINDOWS if WINDOWS else [])

# File addresses that no reading of them as a path opens: the engine finds the
# store through the path the address names (url2pathname, as a reader of
# addresses does).
ADDRESSES: list[tuple[str, Spelling]] = (
    [
        ("a file: address without a slash", _file_address("file:")),
        ("a file: address with a bar for the drive", _file_address_with_a_bar),
    ]
    if WINDOWS
    else [
        ("a file: address, three slashes", _file_address("file://")),
        ("a file: address, one slash", _file_address("file:")),
    ]
)

FILE_REFUSED: list[Case] = [
    *_bound(BOTH + ADDRESSES, STORE_TAIL),
    ("a second name of the store, in another folder", _a_second_name_of_the_store),
    *(
        [
            ("the store's data stream", lambda s: s.target(STORE_TAIL) + "::$DATA"),
            ("the index stream of a folder on the way", lambda s: s.target("::$INDEX_ALLOCATION") + STORE_TAIL),
        ]
        if WINDOWS
        else []
    ),
]

FOLDER_REFUSED: list[Case] = [
    *_bound(BOTH + ADDRESSES, FOLDER_TAIL),
    ("the parent folder of the workspace", lambda s: str(s.ws.parent)),
    ("the parent folder, relative", lambda s: ".."),
    ("the root of the drive", lambda s: s.ws.anchor),
    ("a folder that holds a second name of a store", _the_folder_that_holds_a_second_name),
    ("a folder that holds a symbolic link to a store", _a_folder_that_holds_a_symbolic_link_to_a_store),
    ("a folder that holds a link to the workspace", _a_folder_that_holds_a_link_to_the_workspace),
    ("a folder that reaches the workspace over two links", _a_folder_that_reaches_the_workspace_over_two_links),
    *(
        [
            ("the folder's index stream", lambda s: s.target("::$INDEX_ALLOCATION")),
            ("the folder's named index stream", lambda s: s.target(":$I30:$INDEX_ALLOCATION")),
            ("the parent folder, extended-length prefix", lambda s: "\\\\?\\" + str(s.ws.parent)),
            ("the parent folder, administrative share", lambda s: _on_the_share(str(s.ws.parent))),
        ]
        if WINDOWS
        else []
    ),
]


def _a_second_name_of_a_persons_file(s: Scene) -> str:
    return str(s.second_name(s.ws / "data" / "reads.fq", s.ws / "data" / "reads-again.fq"))


def _a_name_that_contains_a_store_name(name: str) -> Callable[[Scene], str]:
    def made(s: Scene) -> str:
        (s.ws / name).write_bytes(b"mine")
        return name

    return made


def _a_folder_with_a_link_to_a_plain_folder(s: Scene) -> str:
    s.folder_link(s.beside / "plain", s.ws / "data" / "link")
    return "data"


def _a_folder_with_a_link_back_to_itself(s: Scene) -> str:
    s.folder_link(s.beside, s.beside / "plain" / "loop")
    return str(s.beside)


def _a_plain_folder_while_a_store_has_a_second_name(s: Scene) -> str:
    s.second_name(s.store(), s.ws / "data" / "second-name.bin")
    return str(s.beside)


FILE_ALLOWED: list[Case] = [
    ("a person's file named like a store, in a sub-folder", lambda s: "data/collab.db"),
    ("the same by its full path", lambda s: str(s.ws / "data" / "collab.db")),
    ("a file named like a store, beside the workspace", lambda s: str(s.beside / "collab.db")),
    ("a name that ends with a store's name", _a_name_that_contains_a_store_name("my-collab.db")),
    ("a name that starts with a store's name", _a_name_that_contains_a_store_name("collab.db.bak")),
    ("a second name of a person's own file", _a_second_name_of_a_persons_file),
    *(
        [
            ("a person's file, extended-length prefix", lambda s: "\\\\?\\" + str(s.ws / "data" / "collab.db")),
            ("a person's file, administrative share", lambda s: _on_the_share(str(s.ws / "data" / "collab.db"))),
            ("a person's file, another letter case", lambda s: str(s.ws / "data" / "collab.db").swapcase()),
        ]
        if WINDOWS
        else []
    ),
]

FOLDER_ALLOWED: list[Case] = [
    ("a sub-folder that holds no store", lambda s: "data"),
    ("the same by its full path", lambda s: str(s.ws / "data")),
    ("a folder beside the workspace", lambda s: str(s.beside)),
    ("a folder with a link to a plain folder", _a_folder_with_a_link_to_a_plain_folder),
    ("a folder with a link back to itself", _a_folder_with_a_link_back_to_itself),
    ("a plain folder while a store has a second name", _a_plain_folder_while_a_store_has_a_second_name),
    *(
        [
            ("a sub-folder, extended-length prefix", lambda s: "\\\\?\\" + str(s.ws / "data")),
            ("a folder beside the workspace, extended-length prefix", lambda s: "\\\\?\\" + str(s.beside)),
            ("a folder beside the workspace, administrative share", lambda s: _on_the_share(str(s.beside))),
        ]
        if WINDOWS
        else []
    ),
]

# Spelled like a store or its folder, but the system opens nothing for them:
# the step's own error is what a person sees.
FILE_NAMES_NOTHING: list[Case] = (
    [
        ("a stream named $DATA", lambda s: s.target(STORE_TAIL) + ":$DATA"),
    ]
    if WINDOWS
    else []
)

FOLDER_NAMES_NOTHING: list[Case] = (
    [
        ("the folder's data stream", lambda s: s.target("::$DATA")),
    ]
    if WINDOWS
    else []
)


def _cases(table: list[Case]) -> list[Any]:
    return [pytest.param(spelled, id=name) for name, spelled in table]


def _place(s: Scene, value: str) -> Path:
    """The place the readers and the engine ask the predicates about: a relative value counts from the workspace."""
    place = Path(value)
    return place if place.is_absolute() else s.ws / place


def _places(s: Scene, value: str) -> list[Path]:
    """:func:`_place`, and for a ``file:`` address also the places of the paths it names, as the engine reads it."""
    named = engine_inputs._address_paths(value) if value[:5].lower() == "file:" else []
    return [_place(s, text) for text in (value, *named)]


def _is_app_file(s: Scene, value: str) -> bool:
    settings = SimpleNamespace(project_root=s.ws)
    is_app_file = app_file_check(settings, root=s.ws)
    answers = []
    for place in _places(s, value):
        answers.append(is_app_file(place))
        assert is_sensitive_workspace_path(place, settings) is answers[-1], (value, place)
    return any(answers)


def _holds_an_app_file(s: Scene, value: str) -> bool:
    held_in = app_file_holder_check(SimpleNamespace(project_root=s.ws), root=s.ws)
    return any(held_in(place) is not None for place in _places(s, value))


def _as_an_input_node_opens_it(s: Scene, value: str) -> Path:
    place = Path(value)
    return place if place.is_absolute() else (s.ws / place).resolve()


async def _step_outcome(s: Scene, node_type: str, name: str, value: str) -> str:
    outcome = await _run_one(_executor(s.ws), node_type, {name: value, "source": "local"})
    if outcome["status"] == "failed":
        assert REFUSAL in outcome["error"], outcome["error"]
        assert TakesFile.calls == []
        assert TakesFolder.calls == []
    return outcome["status"]


@pytest.mark.parametrize("spelled", _cases(FILE_REFUSED))
def test_the_predicate_knows_a_store_however_it_is_spelled(scene: Scene, spelled: Callable[[Scene], str]) -> None:
    value = spelled(scene)

    assert _is_app_file(scene, value), value


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["file", "file_path"])
@pytest.mark.parametrize("spelled", _cases(FILE_REFUSED))
async def test_a_step_is_refused_a_store_however_it_is_spelled(
    scene: Scene, spelled: Callable[[Scene], str], name: str,
) -> None:
    value = spelled(scene)

    assert await _step_outcome(scene, "takes_file", name, value) == "failed", value


@pytest.mark.parametrize("spelled", _cases(FOLDER_REFUSED))
def test_the_predicate_knows_a_folder_that_holds_a_store_however_it_is_spelled(
    scene: Scene, spelled: Callable[[Scene], str],
) -> None:
    value = spelled(scene)

    assert _holds_an_app_file(scene, value), value


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["directory", "dir_path"])
@pytest.mark.parametrize("spelled", _cases(FOLDER_REFUSED))
async def test_a_step_is_refused_a_folder_that_holds_a_store_however_it_is_spelled(
    scene: Scene, spelled: Callable[[Scene], str], name: str,
) -> None:
    value = spelled(scene)

    assert await _step_outcome(scene, "takes_folder", name, value) == "failed", value


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["file", "file_path"])
@pytest.mark.parametrize("spelled", _cases(FILE_ALLOWED + FILE_NAMES_NOTHING))
async def test_a_file_that_is_none_of_the_apps_runs(scene: Scene, spelled: Callable[[Scene], str], name: str) -> None:
    value = spelled(scene)

    assert not _is_app_file(scene, value), value
    assert not _holds_an_app_file(scene, value), value
    assert await _step_outcome(scene, "takes_file", name, value) == "completed", value
    assert len(TakesFile.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["directory", "dir_path"])
@pytest.mark.parametrize("spelled", _cases(FOLDER_ALLOWED + FOLDER_NAMES_NOTHING))
async def test_a_folder_that_holds_none_of_the_apps_files_runs(
    scene: Scene, spelled: Callable[[Scene], str], name: str,
) -> None:
    value = spelled(scene)

    assert not _holds_an_app_file(scene, value), value
    assert not _is_app_file(scene, value), value
    assert await _step_outcome(scene, "takes_folder", name, value) == "completed", value
    assert len(TakesFolder.calls) == 1


@pytest.mark.parametrize("spelled", _cases(FILE_ALLOWED))
def test_an_allowed_file_is_a_file_a_step_can_open(scene: Scene, spelled: Callable[[Scene], str]) -> None:
    # The counter-cases are real files, so "allowed" is a decision and not a miss.
    opened = _as_an_input_node_opens_it(scene, spelled(scene))

    assert opened.is_file()
    assert opened.read_bytes() != scene.store().read_bytes()


@pytest.mark.parametrize("spelled", _cases(FOLDER_ALLOWED))
def test_an_allowed_folder_is_a_folder_a_step_can_list(scene: Scene, spelled: Callable[[Scene], str]) -> None:
    opened = _as_an_input_node_opens_it(scene, spelled(scene))

    assert opened.is_dir()
    assert os.listdir(opened)


@pytest.mark.parametrize("spelled", _cases(FILE_NAMES_NOTHING))
def test_a_spelling_that_is_let_through_opens_no_store(scene: Scene, spelled: Callable[[Scene], str]) -> None:
    opened = _as_an_input_node_opens_it(scene, spelled(scene))

    with pytest.raises(OSError):
        opened.read_bytes()


@pytest.mark.parametrize("spelled", _cases(FOLDER_NAMES_NOTHING))
def test_a_folder_spelling_that_is_let_through_lists_nothing(scene: Scene, spelled: Callable[[Scene], str]) -> None:
    opened = _as_an_input_node_opens_it(scene, spelled(scene))

    with pytest.raises(OSError):
        os.listdir(opened)


# Every shape a value can take in a step's inputs, crossed with the table.
#
# A shape puts a row's value somewhere in a step's inputs: under an input of
# a given kind, inside a list, a mapping or JSON text, as a path object, among
# the pieces of a list written as one text, handed on by an earlier step, as
# a secondary file of a CWL input or as the workflow of a Sub-workflow. The
# FILE shapes are crossed with the rows of the file rule, the FOLDER shapes
# with the rows of the folder rule.


@dataclass(frozen=True)
class Shape:
    name: str
    node_type: str
    input: str
    put: Callable[[Any], Any] = lambda value: value
    params: dict[str, Any] = field(default_factory=dict)
    # Handed on by a HandsOn step through an edge, as text or as a path object.
    handed_on: bool = False
    as_path: bool = False

    def received(self, value: str) -> Any:
        """The value of :attr:`input` as the step receives it."""
        if self.handed_on:
            return Path(value) if self.as_path else value
        return self.put(value)

    def workflow(self, value: str) -> dict[str, Any]:
        if not self.handed_on:
            params = {**self.params, self.input: self.put(value)}
            return {"nodes": [{"id": "step", "type": self.node_type, "params": params, "outputs": {"out": {}}}], "edges": []}
        give = {"give": value.encode("utf-8", "surrogatepass").hex(), "as_path": self.as_path}
        return {
            "nodes": [
                {"id": "give", "type": "hands_on", "params": give, "outputs": {"out": {}}},
                {"id": "step", "type": self.node_type, "params": dict(self.params), "outputs": {"out": {}}},
            ],
            "edges": [{"source": "give", "source_output": "out", "target": "step", "target_input": self.input}],
        }


def _as_uri(value: str) -> Any:
    path = Path(value)
    if not path.is_absolute():
        pytest.skip(f"{value!r} is not absolute, so it has no file: address")
    try:
        return [{"class": "File", "location": path.as_uri()}]
    except ValueError as exc:
        pytest.skip(f"pathlib gives {value!r} no file: address ({exc})")


def _secondary_file(value: str) -> list[dict[str, str]]:
    return [{"class": "File", "path": value}]


FILE_SHAPES: list[Shape] = [
    Shape("a text input", "takes_places", "text"),
    Shape("a table input", "takes_places", "table"),
    Shape("a table input, after a comma", "takes_places", "table", lambda v: "data/reads.tsv," + v),
    Shape("a table input, on a second line", "takes_places", "table", lambda v: "data/reads.tsv\n" + v),
    Shape("an input of several types", "takes_places", "index"),
    Shape("a folder input", "takes_places", "folder"),
    Shape("a file list", "takes_places", "files", lambda v: ["data/reads.fq", v]),
    Shape("nested lists", "takes_places", "anything", lambda v: [["x"], [[v]]]),
    Shape("nested mappings", "takes_places", "anything", lambda v: {"a": {"b": v}}),
    Shape("a mapping key", "takes_places", "anything", lambda v: {v: 1}),
    Shape("a set", "takes_places", "anything", lambda v: {"x", v}),
    Shape("bytes", "takes_places", "anything", os.fsencode),
    Shape("JSON text", "takes_places", "settings", lambda v: json.dumps(_secondary_file(v))),
    Shape(
        "a CWL listing", "takes_places", "settings",
        lambda v: [{"class": "Directory", "listing": [{"class": "File", "location": v}]}],
    ),
    Shape("a file: location", "takes_places", "settings", _as_uri),
    Shape("a type no node declares", "takes_places", "odd"),
    Shape("a file input, as a path object", "takes_file", "file", Path),
    Shape("a text input, as a path object", "takes_places", "text", Path),
    Shape("handed on as text", "takes_places", "text", handed_on=True),
    Shape("handed on as a path object", "takes_places", "text", handed_on=True, as_path=True),
    Shape("a CWL secondary file", "cwl_file_input", "secondary_files", _secondary_file, {"file": "data/reads.fq"}),
    Shape(
        "a CWL secondary file, as JSON text", "cwl_file_input", "secondary_files",
        lambda v: json.dumps(_secondary_file(v)), {"file": "data/reads.fq"},
    ),
    Shape("a sub-workflow", "sub_workflow", "workflow_path"),
]

FOLDER_SHAPES: list[Shape] = [
    Shape("a table input", "takes_places", "table"),
    Shape("a folder input", "takes_places", "folder"),
    Shape("a folder input, after a semicolon", "takes_places", "folder", lambda v: "data;" + v),
    Shape("an input of several types", "takes_places", "index"),
    Shape("a file list", "takes_places", "files", lambda v: ["data/reads.fq", v]),
    Shape("nested lists", "takes_places", "anything", lambda v: [["x"], [[v]]]),
    Shape("nested mappings", "takes_places", "anything", lambda v: {"a": {"b": v}}),
    Shape(
        "a CWL listing", "takes_places", "settings",
        lambda v: [{"class": "Directory", "listing": [{"class": "File", "location": v}]}],
    ),
    Shape("a type no node declares", "takes_places", "odd"),
    Shape("a folder input, as a path object", "takes_places", "folder", Path),
    Shape("handed on to a folder input", "takes_places", "folder", handed_on=True),
]


def _shapes(shapes: list[Shape]) -> list[Any]:
    return [pytest.param(shape, id=shape.name) for shape in shapes]


def _step_folder(s: Scene) -> Path:
    """The stand-in step's own folder: <workspace>/runs/<run id>/<node id>."""
    return s.ws / "runs" / "run" / "step"


def _from_the_step_folder(value: str) -> str:
    """A value without a root, spelled from the step's folder: there a tool the input reaches opens it."""
    if Path(value).root or value[:5].lower() == "file:":
        return value
    drive, rest = os.path.splitdrive(value)
    return f"{drive}../../../{rest}"


def _step_kwargs(node_class: type, node: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    """What the engine asks the check about: the values a step's run() receives."""
    params = with_defaults(node, inputs, node_class)
    hidden = declared_hidden_inputs(node_class)
    return without_run_plumbing(
        node_class, {key: value for key, value in params.items() if not str(key).startswith("_") or key in hidden}
    )


def _refused_by_the_predicates(s: Scene, node_type: str, kwargs: dict[str, Any]) -> bool:
    node_class = Registry.CLASSES[node_type]
    places = engine_inputs.step_input_places(s.ws, node_class, kwargs, _step_folder(s), node_type=node_type)
    settings = SimpleNamespace(project_root=s.ws)
    is_app_file = app_file_check(settings, root=s.ws)
    held_in = app_file_holder_check(settings, root=s.ws)
    return any(is_app_file(place) for _name, place, _folder in places) or any(
        held_in(place) is not None for _name, place, folder in places if folder
    )


def _shape_refused_by_the_predicates(s: Scene, shape: Shape, value: str) -> bool:
    node = {"type": shape.node_type, "params": {**shape.params, shape.input: shape.received(value)}}
    return _refused_by_the_predicates(s, shape.node_type, _step_kwargs(Registry.CLASSES[shape.node_type], node, {}))


async def _run_workflow(s: Scene, workflow: dict[str, Any]) -> dict[str, dict[str, Any]]:
    # Forced: a path object makes no cache key, and a replayed step would not be checked.
    result = await _executor(s.ws).execute(
        "run", workflow, force=True, options={"embed_provenance": False}, emit=lambda *_: None,
    )
    return result["node_results"]


def _files_in(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()] if folder.is_dir() else []


async def _assert_the_engine_refuses(s: Scene, shape: Shape, value: str) -> None:
    results = await _run_workflow(s, shape.workflow(value))
    outcome = results["step"]
    assert outcome["status"] == "failed", (value, outcome)
    assert REFUSAL in outcome["error"], outcome["error"]
    assert f"'{shape.input}'" in outcome["error"], outcome["error"]
    assert TakesPlaces.calls == [] and TakesFile.calls == []
    # The real input nodes copy nothing and Sub-workflow prepares nothing.
    assert _files_in(_step_folder(s)) == []
    if shape.handed_on:
        assert results["give"]["status"] == "completed"


async def _assert_the_engine_runs(s: Scene, shape: Shape, value: str) -> None:
    results = await _run_workflow(s, shape.workflow(value))
    assert results["step"]["status"] == "completed", (value, results["step"])
    if shape.node_type == "takes_places":
        assert len(TakesPlaces.calls) == 1


@pytest.fixture()
def elsewhere(scene: Scene, tmp_path: Path) -> Path:
    """A working folder for the server that neither holds nor lies in the workspace."""
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    scene.chdir(folder)
    return folder


@pytest.mark.parametrize("spelled", _cases(FILE_REFUSED))
@pytest.mark.parametrize("shape", _shapes(FILE_SHAPES))
def test_the_predicates_refuse_a_store_in_every_shape(
    scene: Scene, elsewhere: Path, shape: Shape, spelled: Callable[[Scene], str],
) -> None:
    value = spelled(scene)

    assert _shape_refused_by_the_predicates(scene, shape, value), value


@pytest.mark.asyncio
@pytest.mark.parametrize("spelled", _cases(FILE_REFUSED))
@pytest.mark.parametrize("shape", _shapes(FILE_SHAPES))
async def test_a_step_is_refused_a_store_in_every_shape(
    scene: Scene, elsewhere: Path, shape: Shape, spelled: Callable[[Scene], str],
) -> None:
    await _assert_the_engine_refuses(scene, shape, spelled(scene))


@pytest.mark.asyncio
@pytest.mark.parametrize("spelled", _cases(FILE_ALLOWED))
@pytest.mark.parametrize("shape", _shapes([shape for shape in FILE_SHAPES if shape.node_type != "sub_workflow"]))
async def test_a_persons_file_runs_in_every_shape(
    scene: Scene, elsewhere: Path, shape: Shape, spelled: Callable[[Scene], str],
) -> None:
    value = spelled(scene)

    assert not _shape_refused_by_the_predicates(scene, shape, value), value
    await _assert_the_engine_runs(scene, shape, value)


@pytest.mark.parametrize("spelled", _cases(FOLDER_REFUSED))
@pytest.mark.parametrize("shape", _shapes(FOLDER_SHAPES))
def test_the_predicates_refuse_a_folder_that_holds_a_store_in_every_shape(
    scene: Scene, elsewhere: Path, shape: Shape, spelled: Callable[[Scene], str],
) -> None:
    value = _from_the_step_folder(spelled(scene))

    assert _shape_refused_by_the_predicates(scene, shape, value), value


@pytest.mark.asyncio
@pytest.mark.parametrize("spelled", _cases(FOLDER_REFUSED))
@pytest.mark.parametrize("shape", _shapes(FOLDER_SHAPES))
async def test_a_step_is_refused_a_folder_that_holds_a_store_in_every_shape(
    scene: Scene, elsewhere: Path, shape: Shape, spelled: Callable[[Scene], str],
) -> None:
    await _assert_the_engine_refuses(scene, shape, _from_the_step_folder(spelled(scene)))


@pytest.mark.asyncio
@pytest.mark.parametrize("spelled", _cases(FOLDER_ALLOWED))
@pytest.mark.parametrize("shape", _shapes(FOLDER_SHAPES))
async def test_a_folder_without_a_store_runs_in_every_shape(
    scene: Scene, elsewhere: Path, shape: Shape, spelled: Callable[[Scene], str],
) -> None:
    value = _from_the_step_folder(spelled(scene))

    assert not _shape_refused_by_the_predicates(scene, shape, value), value
    await _assert_the_engine_runs(scene, shape, value)


async def _outcome(s: Scene, node_type: str, params: dict[str, Any]) -> dict[str, Any]:
    workflow = {"nodes": [{"id": "step", "type": node_type, "params": params, "outputs": {"out": {}}}], "edges": []}
    return (await _run_workflow(s, workflow))["step"]


@pytest.mark.asyncio
@pytest.mark.parametrize("spelled", _cases(FOLDER_REFUSED))
async def test_a_written_folder_input_is_asked_only_whether_it_is_an_app_file(
    scene: Scene, elsewhere: Path, spelled: Callable[[Scene], str],
) -> None:
    # A folder the node writes to or works in: a command there can read the
    # stores anyway, and a step that works in the workspace runs today.
    value = spelled(scene)

    assert not _refused_by_the_predicates(scene, "takes_places", {"work_dir": value}), value
    assert (await _outcome(scene, "takes_places", {"work_dir": value}))["status"] == "completed", value


@pytest.mark.asyncio
@pytest.mark.parametrize("spelled", _cases(FILE_REFUSED))
async def test_a_written_folder_input_is_refused_an_app_file(
    scene: Scene, elsewhere: Path, spelled: Callable[[Scene], str],
) -> None:
    value = spelled(scene)

    assert _refused_by_the_predicates(scene, "takes_places", {"work_dir": value}), value
    _assert_refused(await _outcome(scene, "takes_places", {"work_dir": value}), "'work_dir'")
    assert TakesPlaces.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["<ws>", ".", "./", "..", "/", "~", "<ws name>", "workspace"])
async def test_a_plain_text_input_is_asked_only_whether_it_is_an_app_file(scene: Scene, value: str) -> None:
    # The working folder is the workspace's parent, as in the desktop app.
    scene.chdir(scene.ws.parent)
    value = value.replace("<ws name>", scene.ws.name).replace("<ws>", str(scene.ws))

    assert not _refused_by_the_predicates(scene, "takes_places", {"text": value}), value
    assert (await _outcome(scene, "takes_places", {"text": value}))["status"] == "completed", value


@pytest.mark.asyncio
@pytest.mark.parametrize("spelled", _cases(FOLDER_REFUSED))
async def test_a_plain_text_input_may_name_a_folder_that_holds_a_store(
    scene: Scene, elsewhere: Path, spelled: Callable[[Scene], str],
) -> None:
    # Its store rows are the "a text input" shape above.
    value = spelled(scene)

    assert not _refused_by_the_predicates(scene, "takes_places", {"text": value}), value
    assert (await _outcome(scene, "takes_places", {"text": value}))["status"] == "completed", value


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "node_type, params, working_folder, status",
    [
        ("takes_places", {"work_dir": "."}, "parent", "completed"),
        ("takes_places", {"text": "."}, "parent", "completed"),
        ("takes_places", {"text": "/"}, "parent", "completed"),
        ("takes_places", {"text": "a,b;c"}, "parent", "completed"),
        ("takes_places", {"folder": "."}, "elsewhere", "completed"),
        ("takes_folder", {"directory": "."}, "elsewhere", "failed"),
    ],
)
async def test_dot_and_root_values_run_as_before(
    scene: Scene, tmp_path: Path, node_type: str, params: dict[str, Any], working_folder: str, status: str,
) -> None:
    if working_folder == "parent":
        scene.chdir(scene.ws.parent)
    else:
        (tmp_path / "elsewhere").mkdir()
        scene.chdir(tmp_path / "elsewhere")

    outcome = await _outcome(scene, node_type, params)

    assert outcome["status"] == status, outcome
    if status == "failed":
        assert REFUSAL in outcome["error"]
        assert TakesFolder.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value, working_folder, status",
    [
        ("<ws name>", "parent", "failed"),
        (".", "parent", "failed"),
        ("<ws name>/data", "parent", "completed"),
        (".", "elsewhere", "completed"),
    ],
)
async def test_a_relative_folder_value_is_read_from_the_working_folder(
    scene: Scene, tmp_path: Path, value: str, working_folder: str, status: str,
) -> None:
    # An in-process node body opens a relative folder from the server's
    # working folder; the desktop app and a source run work in the workspace's
    # parent, from where "." holds the stores.
    if working_folder == "parent":
        scene.chdir(scene.ws.parent)
    else:
        (tmp_path / "elsewhere").mkdir()
        scene.chdir(tmp_path / "elsewhere")
    value = value.replace("<ws name>", scene.ws.name)

    outcome = await _outcome(scene, "takes_places", {"folder": value})

    assert outcome["status"] == status, (value, outcome)
    if status == "failed":
        _assert_refused(outcome, "'folder'")
        assert TakesPlaces.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value, status", [("../permissions", "failed"), ("../permissions.json", "failed"), ("example", "completed")]
)
async def test_a_sub_workflow_is_read_from_the_workflows_folder_too(scene: Scene, value: str, status: str) -> None:
    # Sub-workflow also tries <workspace>/workflows/<value> and <value>.json.
    (scene.ws / "workflows").mkdir()
    (scene.ws / "workflows" / "example.json").write_text('{"nodes": [], "edges": []}', encoding="utf-8")

    outcome = await _outcome(scene, "sub_workflow", {"workflow_path": value})

    assert outcome["status"] == status, outcome
    if status == "failed":
        _assert_refused(outcome, "permissions.json")
        assert not (_step_folder(scene) / "sub_workflow_prepared.json").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "anything, status",
    [
        ({"class": "File", "location": "<ws>/data/collab.db", "basename": "collab.db"}, "completed"),
        ({"class": "Directory", "location": "<ws>/data", "basename": "permissions.json"}, "completed"),
        ({"class": "File", "location": "<ws>/data/collab.db", "nameroot": "collab", "nameext": ".db"}, "completed"),
        ({"class": "File", "location": "<ws>/data/collab.db", "basename": "../../../collab.db"}, "failed"),
        ({"basename": "collab.db"}, "failed"),
        ({"class": "Other", "basename": "collab.db"}, "failed"),
    ],
)
async def test_a_cwl_name_field_is_a_name_not_a_place(scene: Scene, anything: dict[str, str], status: str) -> None:
    # A CWL File or Directory names the file inside the folder of its
    # location; anywhere else such a key is text like any other.
    anything = {key: value.replace("<ws>", scene.ws.as_posix()) for key, value in anything.items()}

    outcome = await _outcome(scene, "takes_places", {"anything": anything})

    assert outcome["status"] == status, outcome
    if status == "failed":
        _assert_refused(outcome, "'anything'")


@pytest.mark.asyncio
async def test_a_persons_own_store_names_run_on(scene: Scene) -> None:
    (scene.ws / "data" / "permissions.json").write_text('{"nodes": [], "edges": []}', encoding="utf-8")
    workflow = {
        "nodes": [
            {"id": "cwl", "type": "cwl_file_input", "params": {"file": "data/collab.db"}, "outputs": {"file": {}}},
            {"id": "step", "type": "takes_places", "params": {}, "outputs": {"out": {}}},
            {"id": "nested", "type": "sub_workflow", "params": {"workflow_path": "data/permissions.json"}},
        ],
        "edges": [{"source": "cwl", "source_output": "file", "target": "step", "target_input": "anything"}],
    }

    results = await _run_workflow(scene, workflow)

    assert {node: result["status"] for node, result in results.items()} == {
        "cwl": "completed", "step": "completed", "nested": "completed",
    }
    handed = TakesPlaces.calls[0]["anything"]
    assert handed["class"] == "File" and handed["basename"] == "collab.db"
    assert Path(handed["location"]).read_bytes() == b"mine"


def test_a_value_that_holds_itself_ends(scene: Scene) -> None:
    looped: list[Any] = ["data/reads.fq"]
    looped.append(looped)
    mapping: dict[str, Any] = {"a": "data"}
    mapping["self"] = mapping

    for kwargs in ({"anything": looped}, {"settings": mapping}):
        assert not _refused_by_the_predicates(scene, "takes_places", kwargs)
        engine_inputs.refuse_app_files(scene.ws, TakesPlaces, kwargs, None, _step_folder(scene), node_type="takes_places")
    looped.append(str(scene.store()))
    assert _refused_by_the_predicates(scene, "takes_places", {"anything": looped})


def test_a_container_handed_on_is_kept_while_it_is_read(scene: Scene) -> None:
    # Containers made while reading (JSON text) must not be taken for ones
    # already read when Python gives a new one the address of a freed one.
    texts = [json.dumps([["x"], {"a": "y"}]) for _ in range(200)] + [json.dumps([str(scene.store())])]

    assert _refused_by_the_predicates(scene, "takes_places", {"anything": texts})

