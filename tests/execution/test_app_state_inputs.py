"""A step never runs on the app's own stores or settings file.

A file input (by its declared type or an input node's source alias) that
points at one of them, or a folder input that holds one, fails the step
before its ``run()`` with a message naming the file. Files of the same names
in a sub-folder are the person's and run as before.

The second half of this file is the whole rule as one table: every way to
spell a store or a folder that holds one, asked of the predicates in
bionodulo/core/paths.py and run through the engine, with the counter-cases
that must keep running.
"""

from __future__ import annotations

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
from bionodulo.execution.engine import node_runner
from bionodulo.execution.engine.inputs import file_parameter_names
from bionodulo.execution.executor import WorkflowExecutor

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


class Registry:
    CLASSES = {"takes_file": TakesFile, "takes_folder": TakesFolder}

    def get(self, node_type: str) -> type | None:
        return self.CLASSES.get(node_type)


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "ws"
    (root / "data").mkdir(parents=True)
    for name in ("audit.db", "collab.db", "crdt_ystore.db"):
        connection = sqlite3.connect(root / name)
        connection.execute("create table t(x)")
        connection.commit()
        connection.close()
    (root / "permissions.json").write_text('{"permissions": {}}', encoding="utf-8")
    (root / "bionodulo.settings.json").write_text("{}", encoding="utf-8")
    (root / "data" / "collab.db").write_bytes(b"mine")
    (root / "data" / "reads.fq").write_text("@r\nACGT\n+\n!!!!\n", encoding="utf-8")
    monkeypatch.setenv("BIONODULO_ROOT", str(root))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    TakesFile.calls = []
    TakesFile.folders = []
    TakesFolder.calls = []
    return root


def _executor(workspace: Path, settings: Any = None) -> WorkflowExecutor:
    return WorkflowExecutor(
        workspace_dir=workspace, cache_dir=workspace.parent / "cache", registry=Registry(), settings=settings,
    )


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

    def recording(*args: Any) -> None:
        threads.append(threading.get_ident())
        real(*args)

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
    # process works; Python reads it as a path without a drive and resolves it
    # to a place counted from the working folder. A typed input of that form
    # reaches the step as it was written.
    monkeypatch.chdir(workspace.parent)
    target = str(workspace.resolve()) + tail
    value = "\\??\\" + target
    settings = SimpleNamespace(project_root=workspace)
    assert os.path.samefile(value, target)
    assert not Path(value).resolve().exists()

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

FILE_REFUSED: list[Case] = [
    *_bound(BOTH, STORE_TAIL),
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
    *_bound(BOTH, FOLDER_TAIL),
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
        ("a file: address without a slash", partial(_file_address("file:"), tail=STORE_TAIL)),
        ("a file: address with a bar for the drive", partial(_file_address_with_a_bar, tail=STORE_TAIL)),
    ]
    if WINDOWS
    else [
        ("a file: address, three slashes", partial(_file_address("file://"), tail=STORE_TAIL)),
        ("a file: address, one slash", partial(_file_address("file:"), tail=STORE_TAIL)),
    ]
)

FOLDER_NAMES_NOTHING: list[Case] = (
    [
        ("the folder's data stream", lambda s: s.target("::$DATA")),
        ("a file: address without a slash", partial(_file_address("file:"), tail=FOLDER_TAIL)),
        ("a file: address with a bar for the drive", partial(_file_address_with_a_bar, tail=FOLDER_TAIL)),
    ]
    if WINDOWS
    else [
        ("a file: address, three slashes", partial(_file_address("file://"), tail=FOLDER_TAIL)),
        ("a file: address, one slash", partial(_file_address("file:"), tail=FOLDER_TAIL)),
    ]
)


def _cases(table: list[Case]) -> list[Any]:
    return [pytest.param(spelled, id=name) for name, spelled in table]


def _place(s: Scene, value: str) -> Path:
    """The place the readers and the engine ask the predicates about: a relative value counts from the workspace."""
    place = Path(value)
    return place if place.is_absolute() else s.ws / place


def _is_app_file(s: Scene, value: str) -> bool:
    settings = SimpleNamespace(project_root=s.ws)
    by_check = app_file_check(settings, root=s.ws)(_place(s, value))
    assert is_sensitive_workspace_path(_place(s, value), settings) is by_check, value
    return by_check


def _holds_an_app_file(s: Scene, value: str) -> bool:
    return app_file_holder_check(SimpleNamespace(project_root=s.ws), root=s.ws)(_place(s, value)) is not None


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
