"""The run a Sub-Workflow step starts: what its record says, where it works again, and how its events are told apart.

It lies beside the run the step belongs to. The cloud worker takes its files
along by the record alone, also while the run is still at work.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.execution.test_stored_results_keep_their_files import as_step, edge, executor_for, node, step, subgraph
from tests.support.builtin_registry import builtin_node_class


def call(node_id: str, workflow: str, **params: Any) -> dict[str, Any]:
    return {
        "id": node_id, "type": "sub_workflow", "params": {"workflow_path": workflow, **params}, "outputs": {"outputs": {}},
    }  # fmt: skip


def save(tmp_path: Path, name: str, nodes: list[dict[str, Any]], edges: list[dict[str, Any]] | None = None) -> None:
    (tmp_path / "workflows").mkdir(exist_ok=True)
    workflow = {"name": name, "nodes": nodes, "edges": edges or []}
    (tmp_path / "workflows" / f"{name}.json").write_text(json.dumps(workflow), encoding="utf-8")


CLASSES = {
    "sub_workflow": builtin_node_class("sub_workflow"),
    "foreach": builtin_node_class("foreach"),
    "parallel_for": builtin_node_class("parallel_for"),
    "item": as_step(lambda folder, value=None, **_: {"item": value}, stored=False),
}


def record_of(tmp_path: Path, run_id: str) -> dict[str, Any]:
    record: dict[str, Any] = json.loads((tmp_path / "runs" / run_id / "run_metadata.json").read_text(encoding="utf-8"))
    return record


@pytest.mark.asyncio
async def test_its_record_names_the_step_that_began_it_from_the_start(tmp_path: Path) -> None:
    """A plain call, one in every pass of a loop, one in a subgraph, and one inside another."""
    seen: dict[str, dict[str, Any]] = {}

    def look(folder: Path, **_: Any) -> str:
        seen[folder.parent.name] = record_of(tmp_path, folder.parent.name)
        return "seen"

    save(tmp_path, "inner", [node("look")])
    save(tmp_path, "outer", [call("deeper", "inner")])
    loop = {"id": "each", "type": "foreach", "params": {"items": ["a", "b"]}}
    group = subgraph("group", [call("grouped", "inner")], [])
    result = await executor_for(tmp_path, {**CLASSES, "look": step(look, stored=False)}).execute(
        "run",
        {
            "nodes": [call("plain", "inner"), call("nested", "outer"), loop, call("looped", "inner"), group],
            "edges": [edge("each", "looped", "after", "iteration"), edge("looped", "each", "body_result", "outputs")],
        },
    )
    assert result["status"] == "completed", result

    began = {
        "run_sub_plain": ("run", "plain"),
        "run_sub_nested_sub_deeper": ("run_sub_nested", "deeper"),
        "run_sub_looped": ("run", "each/iterations/0001/looped"),
        "run_sub_looped-run2": ("run", "each/iterations/0002/looped"),
        "run_sub_grouped": ("run", "group/grouped"),
    }
    assert {run_id: (record["started_by"]["run_id"], record["started_by"]["folder"]) for run_id, record in seen.items()} == began
    assert {record["status"] for record in seen.values()} == {"running"}
    for run_id, record in seen.items():
        finished = record_of(tmp_path, run_id)
        assert (finished["status"], finished["started_by"]) == ("completed", record["started_by"])
    assert "started_by" not in record_of(tmp_path, "run")


@pytest.mark.asyncio
async def test_the_file_of_the_step_names_the_run_that_was_made(tmp_path: Path) -> None:
    save(tmp_path, "inner", [node("work")])
    executor = executor_for(tmp_path, {**CLASSES, "work": step(lambda folder, **_: "done")})
    workflow = {
        "nodes": [{"id": "each", "type": "foreach", "params": {"items": ["a", "b"]}}, call("looped", "inner")],
        "edges": [edge("each", "looped", "after", "iteration"), edge("looped", "each", "body_result", "outputs")],
    }
    assert (await executor.execute("run", workflow))["status"] == "completed"

    passes = tmp_path / "runs" / "run" / "each" / "iterations"
    made = [
        json.loads((passes / number / "looped" / "sub_workflow_metadata.json").read_text(encoding="utf-8"))
        for number in ("0001", "0002")
    ]
    assert [metadata["sub_run_id"] for metadata in made] == ["run_sub_looped", "run_sub_looped-run2"]
    assert all(metadata["sub_run_id"] == metadata["executor_metadata"]["run_id"] for metadata in made)


@pytest.mark.asyncio
async def test_after_a_restart_no_item_works_among_the_files_of_another(tmp_path: Path) -> None:
    """The folders of the first attempt came along to the new machine, and the items start in another order there."""

    def leave(folder: Path, value: Any = None, **_: Any) -> str:
        (folder / f"{value}.part").write_text(str(value), encoding="utf-8")
        return str(folder)

    def write(folder: Path, value: Any = None, **_: Any) -> str:
        runs.append(str(value))
        (folder / "result.txt").write_text(str(value), encoding="utf-8")
        return str(folder / "result.txt")

    runs: list[str] = []
    save(tmp_path, "inner", [node("write", value="{{item}}"), node("leave", value="{{item}}")])
    classes = {**CLASSES, "write": step(write), "leave": step(leave, stored=False)}

    async def attempt(items: list[str]) -> dict[str, dict[str, Any]]:
        loop = {"id": "each", "type": "foreach", "params": {"items": items}}
        result = await executor_for(tmp_path, classes).execute(
            "run",
            {
                "nodes": [loop, node("item"), call("looped", "inner")],
                "edges": [
                    edge("each", "item", "value", "iteration"),
                    edge("item", "looped", "inputs"),
                    edge("looped", "each", "body_result", "outputs"),
                ],
            },
        )
        assert result["status"] == "completed", result
        return {item: json.loads(text) for item, text in zip(items, result["outputs"]["each"]["results"])}

    first = await attempt(["a", "b"])
    second = await attempt(["b", "a"])

    for item, outputs in second.items():
        assert [path.name for path in Path(outputs["leave"]["out"]).iterdir()] == [f"{item}.part"]
        # The stored result is still found where the first attempt made it.
        assert outputs["write"]["out"] == first[item]["write"]["out"]
        assert Path(outputs["write"]["out"]).read_text(encoding="utf-8") == item
    assert runs == ["a", "b"]
    assert record_of(tmp_path, "run_sub_looped-run3")["started_by"]["folder"] == "each/iterations/0001/looped"


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [False, True])
async def test_its_steps_and_its_end_are_not_those_of_the_run_around_it(tmp_path: Path, fails: bool) -> None:
    """A step of the inner run can have the id of a step on the canvas."""

    def work(folder: Path, **_: Any) -> str:
        if fails and folder.parent.name != "run":
            raise RuntimeError("the inner step fails")
        return "done"

    save(tmp_path, "inner", [node("work"), {"id": "each", "type": "foreach", "params": {"items": ["a"]}}, node("body")],
         [edge("work", "each", "after"), edge("each", "body", "value", "iteration"), edge("body", "each", "body_result")])  # fmt: skip
    events: list[tuple[str, dict[str, Any]]] = []
    classes = {**CLASSES, "work": step(work, stored=False), "body": step(lambda folder, **_: "done", stored=False)}
    result = await executor_for(tmp_path, classes).execute(
        "run",
        {"nodes": [node("work"), call("sub", "inner")], "edges": [edge("work", "sub", "after")]},
        emit=lambda event, data: events.append((event, dict(data))),
    )

    assert result["status"] == ("failed" if fails else "completed")
    assert [(event, data["run_id"]) for event, data in events if event in ("start", "complete")] == [
        ("start", "run"), ("complete", "run"),
    ]  # fmt: skip
    places = [(data["scope"], data.get("scoped_id")) for event, data in events if event == "node_start"]
    inner = [("subgraph", "sub/work"), ("subgraph", "sub/each"), ("loop_body", "sub/each@0001/body")]
    assert places == [("outer", None), ("outer", None), *(inner[:1] if fails else inner)]
    failed = [(data["scope"], data["node_id"]) for event, data in events if event == "node_error"]
    assert failed == ([("subgraph", "work"), ("outer", "sub")] if fails else [])
