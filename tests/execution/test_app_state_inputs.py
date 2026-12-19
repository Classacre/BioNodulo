"""A step never runs on the app's own stores or settings file.

A file input (by its declared type or an input node's source alias) that
points at one of them, or a folder input that holds one, fails the step
before its ``run()`` with a message naming the file. Files of the same names
in a sub-folder are the person's and run as before.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution.engine.inputs import file_parameter_names
from bionodulo.execution.executor import WorkflowExecutor

REFUSAL = "BioNodulo keeps its own"


class TakesFile:
    RETURN_NAMES = ("out",)
    SOURCE_KEYS = ("file", "file_path")
    calls: list[dict[str, Any]] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"file": ("FILE", {}), "file_path": ("STRING", {})}, "hidden": {}}

    def run(self, context: Any, **kwargs: Any) -> dict[str, Any]:
        TakesFile.calls.append(kwargs)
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
