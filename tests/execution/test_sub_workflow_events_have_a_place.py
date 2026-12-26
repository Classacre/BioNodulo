"""What runs inside a Sub-Workflow never reports as if it stood on the canvas.

The step starts a run of its own and passes that run's events on. A step in
there may have the id of a step on the canvas, so every event names its place.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue
from tests.support.builtin_registry import builtin_node_class
from tests.support.executor_doubles import StubRegistry, execution_settings


class Work:
    """Logs, shows a picture and says how far a download is; the workflow says when it fails."""

    RETURN_NAMES = ("out",)
    EXECUTOR_CACHE_POLICY = "always_run"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"after": ("ANY", {}), "fails": ("BOOLEAN", {})}, "hidden": {}}

    async def run(self, context: Any, fails: bool = False, **_: Any) -> dict[str, Any]:
        picture = Path(context.node_dir) / "picture.png"
        picture.write_bytes(b"picture")
        context.log("info", f"{context.run_id} at work")
        context.emit("node_download_progress", {"node_id": context.node_id, "downloaded_bytes": 1, "total_bytes": 2})
        context.register_preview(picture)
        # A turn of the event loop, so that a step beside this one can report in between.
        await asyncio.sleep(0)
        if fails:
            raise RuntimeError(f"reason of {context.run_id}")
        return {"outputs": {"out": str(picture)}}


def node(node_id: str, node_type: str = "work", **more: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "params": {}, "outputs": {"out": {}}, **more}


def call(node_id: str, workflow: str) -> dict[str, Any]:
    params = {"workflow_path": workflow}
    return {"id": node_id, "type": "sub_workflow", "params": params, "outputs": {"outputs": {}}}


def loop(node_id: str, *items: str) -> dict[str, Any]:
    return {"id": node_id, "type": "foreach", "params": {"items": list(items)}, "outputs": {"results": {}}}


def group(node_id: str, *nodes: dict[str, Any]) -> dict[str, Any]:
    params = {"workflow": {"nodes": list(nodes), "edges": []}, "input_ports": [], "output_ports": []}
    return {"id": node_id, "type": "subgraph", "params": params}


def edge(source: str, target: str, port: str = "after", out: str = "out") -> dict[str, Any]:
    return {"source_node": source, "target_node": target, "source_output": out, "target_input": port}


def save(workspace: Path, name: str, *nodes: dict[str, Any], edges: list[dict[str, Any]] | None = None) -> None:
    (workspace / "workflows").mkdir(exist_ok=True)
    workflow = {"name": name, "nodes": list(nodes), "edges": edges or []}
    (workspace / "workflows" / f"{name}.json").write_text(json.dumps(workflow), encoding="utf-8")


def executor_for(workspace: Path) -> WorkflowExecutor:
    classes = {
        "work": Work,
        "foreach": builtin_node_class("foreach"),
        "sub_workflow": builtin_node_class("sub_workflow"),
    }
    return WorkflowExecutor(
        workspace_dir=workspace,
        cache_dir=workspace / "cache",
        registry=StubRegistry(classes),
        settings=execution_settings(max_workers=1, env_isolation="off"),
    )


Events = list[tuple[str, dict[str, Any]]]


async def run(workspace: Path, *nodes: dict[str, Any], edges: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], Events]:
    events: Events = []
    result = await executor_for(workspace).execute(
        "run", {"nodes": list(nodes), "edges": edges or []}, emit=lambda event, data: events.append((event, dict(data)))
    )
    return result, events


def on_the_canvas(data: dict[str, Any]) -> bool:
    """As the queue, the editor and the cloud worker tell it."""
    return data.get("scope", "outer") == "outer" and not data.get("subgraph_path") and not data.get("scoped_id")


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [False, True])
async def test_a_canvas_step_keeps_its_own_state_while_it_waits_and_after_it_has_run(tmp_path: Path, fails: bool) -> None:
    """The run has a step "before" ahead of the Sub-Workflow and "behind" after it, and the inner one has both too."""
    save(tmp_path, "inner", node("behind"), node("before", params={"fails": fails}), edges=[edge("behind", "before")])
    outer = {
        "nodes": [node("before"), call("sub", "inner"), node("behind")],
        "edges": [edge("before", "sub", "inputs_ready"), edge("sub", "behind", out="outputs")],
    }
    states: list[dict[str, str]] = []
    events: Events = []

    def follow(event: str, data: dict[str, Any]) -> None:
        events.append((event, data))
        listed = queue.get_run("run")
        if event.startswith("node_") and listed is not None:
            states.append({entry["node_id"]: entry["status"] for entry in listed["node_statuses"]})

    queue = RunQueue(executor=executor_for(tmp_path), max_concurrent=1, emit=follow)
    try:
        await queue.submit(outer, run_id="run")
        async with asyncio.timeout(20):
            while not any(event == "queue_finish" for event, _ in events):
                await asyncio.sleep(0.01)
    finally:
        await queue.shutdown()

    during = [state for state in states if state.get("sub") == "running"]
    assert len(during) >= 6, "the inner steps report while the Sub-Workflow step is at work"
    assert all(state == {"before": "completed", "sub": "running"} for state in during)
    assert not any("error" in data and on_the_canvas(data) for event, data in events if data.get("node_id") == "before")

    # Each picture a canvas step shows is one it made itself.
    own_pictures = [Path(data["path"]).parts[-3:] for event, data in events if event == "preview" and on_the_canvas(data)]
    assert own_pictures == [("run", "before", "picture.png"), *([] if fails else [("run", "behind", "picture.png")])]
    # The inner steps are still heard of.
    inner_lines = [(data["scoped_id"], data["message"]) for event, data in events if event == "log" and "scoped_id" in data]
    assert inner_lines[:2] == [("sub/behind", "run_sub_sub at work"), ("sub/before", "run_sub_sub at work")]
    assert [event for event, _ in events if event in ("start", "complete", "error")] == ["start", "complete"]


@pytest.mark.asyncio
async def test_every_event_of_an_inner_step_names_its_place(tmp_path: Path) -> None:
    """A plain call, one per pass of a loop, one in a group, one inside another, and a loop and a group inside one."""
    save(tmp_path, "inner", node("plot"))
    save(tmp_path, "outer", call("deeper", "inner"))
    save(
        tmp_path, "mixed", loop("each", "a", "b"), node("body"), group("held", node("plot")),
        edges=[edge("each", "body", out="iteration"), edge("body", "each", "body_result")],
    )  # fmt: skip
    result, events = await run(
        tmp_path,
        node("plot"),
        call("sub", "inner"),
        loop("items", "a", "b"),
        call("looped", "inner"),
        group("g", call("grouped", "inner")),
        call("nested", "outer"),
        call("mix", "mixed"),
        edges=[edge("items", "looped", out="iteration"), edge("looped", "items", "body_result", "outputs")],
    )
    assert result["status"] == "completed", result["node_results"]

    places = {
        "sub/plot": ("subgraph", "sub"),
        "items@0001/looped/plot": ("subgraph", "looped"),
        "items@0002/looped/plot": ("subgraph", "looped"),
        "g/grouped/plot": ("subgraph", "g.grouped"),
        "nested/deeper/plot": ("subgraph", "nested.deeper"),
        "mix/each@0001/body": ("loop_body", "mix"),
        "mix/each@0002/body": ("loop_body", "mix"),
        "mix/held/plot": ("subgraph", "mix.held"),
    }
    for name in ("node_start", "node_download_progress", "preview", "node_complete"):
        found = {
            data["scoped_id"]: (data["scope"], data["subgraph_path"])
            for event, data in events
            if event == name and data["node_id"] in ("plot", "body") and not on_the_canvas(data)
        }
        assert found == places, name
        assert len([data for event, data in events if event == name and data["node_id"] == "plot" and on_the_canvas(data)]) == 1
    # A log line does not say in which pass of an inner loop it was written.
    lines = {(data.get("scoped_id"), data.get("subgraph_path")) for event, data in events if event == "log" and "at work" in data["message"]}
    assert lines == {(None, None), ("mix/body", "mix")} | {
        (place, path) for place, (_, path) in places.items() if "each@" not in place
    }  # fmt: skip


@pytest.mark.asyncio
async def test_an_inner_run_that_cannot_start_is_the_failure_of_its_step(tmp_path: Path) -> None:
    """Its error event would say that the whole run failed, also when the step may fail."""
    save(tmp_path, "round", node("a"), node("b"), edges=[edge("a", "b"), edge("b", "a")])
    may_fail = {**call("sub", "round"), "ui": {"continueOnFail": True}}

    result, events = await run(tmp_path, may_fail, node("beside"))

    assert [event for event, _ in events if event in ("start", "complete", "error")] == ["start", "complete"]
    (failure,) = [data for event, data in events if event == "node_error"]
    assert failure["node_id"] == "sub" and on_the_canvas(failure)
    assert "did not complete" in failure["error"] and "cycle" in failure["error"].lower()
    assert result["node_results"]["beside"]["status"] == "completed"


@pytest.mark.asyncio
async def test_a_step_left_out_in_there_is_no_step_the_run_left_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stored log says on the Sub-Workflow step what was muted inside it, at any depth."""
    quiet = [node("quiet", ui={"muted": True}), node("reader")]
    save(tmp_path, "deep", *quiet, edges=[edge("quiet", "reader")])
    save(tmp_path, "inner", *quiet, call("deeper", "deep"), edges=[edge("quiet", "reader")])

    result, events = await run(tmp_path, node("quiet"), node("reader"), call("sub", "inner"), edges=[edge("quiet", "reader")])

    assert result["status"] == "completed"
    assert "warnings" not in result["metadata"]
    warned = {(data["scoped_id"], data["subgraph_path"]) for event, data in events if event == "log" and data["level"] == "warn"}
    assert warned == {("sub/quiet", "sub"), ("sub/deeper/quiet", "sub.deeper")}
    notes = result["metadata"]["subgraph_notes"]
    assert {(note["host"], note["subgraph_path"], note["node_id"]) for note in notes} == {
        ("sub", "sub", "quiet"), ("sub", "sub.deeper", "quiet"),
    }  # fmt: skip

    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    with TestClient(create_app()) as client:
        lines = client.get("/api/runs/run/logs").json()["logs"]
    assert {line["node_id"] for line in lines if line["level"] == "warn"} == {"sub"}


@pytest.mark.asyncio
async def test_a_line_from_inside_a_group_names_its_step_exactly(tmp_path: Path) -> None:
    """The path joins ids with dots, and an id may hold a dot itself."""
    _, events = await run(tmp_path, node("plot"), group("qc.v1", group("a", node("plot"))))

    lines = [(data["node_id"], data.get("scoped_id")) for event, data in events if event == "log"]
    assert sorted(lines, key=str) == [("plot", "qc.v1/a/plot"), ("plot", None)]
