"""What Checkpoint nodes write into the manifest: a subgraph's own checkpoints, and several at the same moment."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution.checkpoints import CheckpointManifest
from bionodulo.execution.executor import WorkflowExecutor
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry


def _checkpoint(node_id: str, name: str) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": "checkpoint",
        "params": {"checkpoint_name": name, "input": f"data of {name}"},
        "outputs": {"passthrough": {}, "checkpoint_file": {}, "checkpoint_info": {}},
    }


def _workflow(inner_id: str, *, inner_last: bool, outer_name: str, inner_name: str) -> dict[str, Any]:
    """An outer step 'ckpt' and a subgraph 'sub' with a Checkpoint *inner_id* inside, one after the other."""
    subgraph = {
        "id": "sub",
        "type": "subgraph",
        "params": {
            "workflow": {"nodes": [_checkpoint(inner_id, inner_name)], "edges": []},
            "input_ports": [
                {"name": "in", "type": "ANY", "innerNodeId": inner_id, "innerSlot": "input"},
            ],
            "output_ports": [
                {"name": "out", "type": "ANY", "innerNodeId": inner_id, "innerSlot": "passthrough"},
            ],
        },
        "outputs": {"out": {}},
    }
    outer = _checkpoint("ckpt", outer_name)
    forwards = {"from": {"node": "ckpt", "output": "passthrough"}, "to": {"node": "sub", "input": "in"}}
    backwards = {"from": {"node": "sub", "output": "out"}, "to": {"node": "ckpt", "input": "input"}}
    if not inner_last:
        subgraph["params"]["input_ports"] = []
    return {"nodes": [outer, subgraph], "edges": [forwards if inner_last else backwards]}


def _run(workspace: Path, run_id: str, workflow: dict[str, Any]) -> dict[str, Any]:
    executor = WorkflowExecutor(
        workspace_dir=workspace, cache_dir=workspace / "cache", registry=shared_builtin_registry()
    )
    result = asyncio.run(executor.execute(run_id, workflow, options={"embed_provenance": False}))
    assert result["status"] == "completed", result["node_results"]
    return CheckpointManifest(workspace).load()


def _is_inner(entry: dict[str, Any]) -> bool:
    return Path(entry["checkpoint_path"]).parts[-4:-2] == ("sub", "ckpt")


@pytest.mark.parametrize("inner_last", [True, False])
def test_an_inner_checkpoint_never_replaces_the_outer_one_of_its_run(tmp_path: Path, inner_last: bool) -> None:
    manifest = _run(
        tmp_path, "r1", _workflow("ckpt", inner_last=inner_last, outer_name="same", inner_name="same")
    )

    assert not _is_inner(manifest["latest_by_run_node"]["r1:ckpt"])
    assert not _is_inner(manifest["latest_by_name"]["same"])
    entries = list(manifest["checkpoints"].values())
    assert len(entries) == 2
    inner = next(entry for entry in entries if _is_inner(entry))
    outer = next(entry for entry in entries if not _is_inner(entry))
    assert inner["subgraph_path"] == "sub"
    assert "subgraph_path" not in outer


def test_an_inner_checkpoint_of_a_later_run_takes_the_name(tmp_path: Path) -> None:
    workflow = _workflow("inner", inner_last=True, outer_name="outer", inner_name="shared")
    _run(tmp_path, "r1", {"nodes": [_checkpoint("ckpt", "shared")], "edges": []})

    manifest = _run(tmp_path, "r2", workflow)

    assert manifest["latest_by_name"]["shared"]["run_id"] == "r2"
    assert manifest["latest_by_name"]["shared"]["subgraph_path"] == "sub"


def test_an_inner_checkpoint_with_an_id_of_its_own_is_found(tmp_path: Path) -> None:
    _run(tmp_path, "r1", _workflow("inner", inner_last=True, outer_name="outer", inner_name="inner"))

    entry = CheckpointManifest(tmp_path).resolve("r1", "inner")

    assert entry["checkpoint_name"] == "inner"
    assert entry["subgraph_path"] == "sub"


def test_an_entry_without_the_field_resumes(tmp_path: Path) -> None:
    workflow = {"nodes": [_checkpoint("ckpt", "plain")], "edges": []}
    _run(tmp_path, "r1", workflow)
    entry = CheckpointManifest(tmp_path).latest_for_run("r1")
    assert entry is not None and "subgraph_path" not in entry

    executor = WorkflowExecutor(
        workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=shared_builtin_registry()
    )
    result = asyncio.run(
        executor.execute("r2", workflow, options={"resume_checkpoint": entry, "embed_provenance": False})
    )

    assert result["node_results"]["ckpt"]["status"] == "resumed"


# Written directly: a manifest left damaged, and several steps in one moment


def _write(workspace: Path, node_id: str, *, subgraph_path: str = "", name: str = "") -> None:
    node_dir = workspace / "runs" / "r1" / subgraph_path / node_id
    node_dir.mkdir(parents=True, exist_ok=True)
    context = SimpleNamespace(
        run_id="r1",
        node_id=node_id,
        node_type="checkpoint",
        node_dir=node_dir,
        workspace_dir=workspace,
        run_metadata={"subgraph_path": subgraph_path} if subgraph_path else {},
        params={},
        log=lambda *_: None,
        emit=lambda *_: None,
    )
    asyncio.run(
        builtin_node_class("checkpoint")().run(input=node_id, checkpoint_name=name or node_id, context=context)
    )


def test_a_stored_value_that_is_no_entry_holds_no_place(tmp_path: Path) -> None:
    folder = tmp_path / "checkpoints"
    folder.mkdir()
    (folder / "checkpoint_manifest.json").write_text(
        json.dumps({"latest_by_run_node": {"r1:ckpt": "damaged"}, "latest_by_name": {"ckpt": None}}),
        encoding="utf-8",
    )

    _write(tmp_path, "ckpt", subgraph_path="sub")

    manifest = CheckpointManifest(tmp_path).load()
    assert manifest["latest_by_run_node"]["r1:ckpt"]["subgraph_path"] == "sub"
    assert manifest["latest_by_name"]["ckpt"]["subgraph_path"] == "sub"


def test_checkpoints_that_finish_at_the_same_time_are_all_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    node_class = builtin_node_class("checkpoint")
    read = node_class._read_checkpoint_manifest

    def slow_read(path: Path) -> dict[str, Any]:
        manifest = read(path)
        time.sleep(0.05)
        return manifest

    monkeypatch.setattr(node_class, "_read_checkpoint_manifest", staticmethod(slow_read))
    names = [f"branch_{index}" for index in range(6)]

    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        list(pool.map(lambda name: _write(tmp_path, name), names))

    manifest = CheckpointManifest(tmp_path).load()
    assert set(manifest["latest_by_run_node"]) == {f"r1:{name}" for name in names}
    assert set(manifest["latest_by_name"]) == set(names)
    assert len(manifest["checkpoints"]) == len(names)
    assert [path.name for path in (tmp_path / "checkpoints").iterdir()] == ["checkpoint_manifest.json"]


def test_a_manifest_that_is_being_read_can_still_be_replaced(tmp_path: Path) -> None:
    """Windows refuses to replace a file another program holds open for a moment."""
    _write(tmp_path, "first")
    path = tmp_path / "checkpoints" / "checkpoint_manifest.json"
    opened = threading.Event()

    def hold() -> None:
        with path.open("rb"):
            opened.set()
            time.sleep(0.3)

    reader = threading.Thread(target=hold)
    reader.start()
    opened.wait(5)
    _write(tmp_path, "second")
    reader.join()

    assert set(CheckpointManifest(tmp_path).load()["latest_by_run_node"]) == {"r1:first", "r1:second"}


def _refusing(monkeypatch: pytest.MonkeyPatch, times: int | None) -> list[Path]:
    """Refuse the first *times* reads of a manifest (every one with None), as Windows does while it is replaced."""
    refused: list[Path] = []
    read_text = Path.read_text

    def read(path: Path, *args: Any, **kwargs: Any) -> str:
        if path.name == "checkpoint_manifest.json" and (times is None or len(refused) < times):
            refused.append(path)
            raise PermissionError(13, "Permission denied", str(path))
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    return refused


def test_a_manifest_that_is_being_replaced_is_read_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(tmp_path, "ckpt")
    refused = _refusing(monkeypatch, 2)

    entries = CheckpointManifest(tmp_path).for_run("r1")

    assert [entry["node_id"] for entry in entries] == ["ckpt"]
    assert len(refused) == 2


def test_a_manifest_that_can_never_be_read_counts_as_none_after_a_moment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path, "ckpt")
    refused = _refusing(monkeypatch, None)
    started = time.monotonic()

    assert CheckpointManifest(tmp_path).for_run("r1") == []

    assert len(refused) > 1
    assert time.monotonic() - started < 5


def test_a_workspace_without_a_manifest_has_no_checkpoint(tmp_path: Path) -> None:
    assert CheckpointManifest(tmp_path).for_run("r1") == []
    assert CheckpointManifest(tmp_path).load()["latest_by_run_node"] == {}
