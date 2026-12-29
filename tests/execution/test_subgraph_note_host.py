"""The lines a subgraph's inner run leaves in the log are shown on the step that holds the subgraph.

A node id may hold a dot, and so may a path of subgraphs, whose parts are joined
with dots. So the engine says which step holds the subgraph, instead of leaving
it to be read out of the path.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.execution.engine.subgraph import keep_inner_notes
from bionodulo.execution.executor import WorkflowExecutor
from tests.execution.test_retry_resume_coverage import Registry, _link, _node


def _with_a_muted_step() -> dict[str, Any]:
    """An inner workflow that warns: 'quiet' is muted, so 'reader' does not run."""
    return {
        "nodes": [_node("t", "source"), _node("quiet", ui={"muted": True}), _node("reader")],
        "edges": [_link("t", "value", "quiet"), _link("quiet", "out", "reader")],
    }


def _subgraph(node_id: str, inner: dict[str, Any]) -> dict[str, Any]:
    return _node(node_id, "subgraph", params={"workflow": inner, "input_ports": [], "output_ports": []})


def _run(workspace: Path, workflow: dict[str, Any]) -> list[dict[str, Any]]:
    executor = WorkflowExecutor(workspace_dir=workspace, cache_dir=workspace / "cache", registry=Registry())
    result = asyncio.run(executor.execute("run", workflow, options={"embed_provenance": False}))
    assert result["status"] == "completed", result["node_results"]
    stored = json.loads((workspace / "runs" / "run" / "run_metadata.json").read_text(encoding="utf-8"))
    assert stored["subgraph_notes"] == result["metadata"]["subgraph_notes"]
    return stored["subgraph_notes"]


def test_the_run_log_shows_the_lines_on_a_subgraph_whose_id_holds_a_dot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from server import create_app

    notes = _run(tmp_path, {"nodes": [_subgraph("qc.v1", _with_a_muted_step())], "edges": []})
    assert notes and {note["host"] for note in notes} == {"qc.v1"}

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    with TestClient(create_app()) as client:
        whole = client.get("/api/runs/run/logs").json()["logs"]
        of_the_step = client.get("/api/runs/run/logs", params={"node_id": "qc.v1"}).json()["logs"]

    lines = [line for line in whole if line.get("subgraph_path")]
    assert [line["message"] for line in lines] == [note["message"] for note in notes]
    for line in lines:
        assert (line["node_id"], line["subgraph_path"]) == ("qc.v1", "qc.v1")
        assert line["inner_node_id"]
        assert line in of_the_step
    assert not [line for line in whole if line["node_id"] == "qc"]


def test_the_outermost_step_is_the_host_of_a_deeper_subgraph(tmp_path: Path) -> None:
    middle = {"nodes": [_subgraph("a.b", _with_a_muted_step())], "edges": []}

    notes = _run(tmp_path, {"nodes": [_subgraph("top.x", middle)], "edges": []})

    assert {(note["host"], note["subgraph_path"]) for note in notes} == {("top.x", "top.x.a.b")}


def test_a_subgraph_in_a_loop_is_the_host_and_notes_each_line_once(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("loop", "foreach", params={"items": ["a", "b", "c"]}),
            _subgraph("in.ner", _with_a_muted_step()),
            _node("last"),
        ],
        "edges": [
            _link("loop", "iteration", "in.ner"),
            _link("in.ner", "subgraph_dir", "last"),
            _link("last", "out", "loop", "body_result"),
        ],
    }

    notes = _run(tmp_path, workflow)

    assert {note["host"] for note in notes} == {"in.ner"}
    assert len({json.dumps(note, sort_keys=True) for note in notes}) == len(notes)


def _inner(message: str) -> dict[str, Any]:
    return {"warnings": [{"node_id": "reader", "message": message}]}


@pytest.mark.parametrize(("messages", "kept"), [(["same"] * 3, 1), (["one", "two", "three"], 3)])
def test_a_line_is_noted_once(messages: list[str], kept: int) -> None:
    metadata: dict[str, Any] = {}
    for message in messages:
        keep_inner_notes(metadata, _inner(message), "sub", "sub")

    assert [note["message"] for note in metadata["subgraph_notes"]] == messages[:kept]


def test_the_same_line_of_two_subgraphs_is_noted_for_each(tmp_path: Path) -> None:
    """'a.b' in 'top' and 'b' in 'top.a' have the same path."""
    metadata: dict[str, Any] = {}
    for host in ("top", "top.a"):
        keep_inner_notes(metadata, {"subgraph_notes": [
            {"subgraph_path": "top.a.b", "node_id": "reader", "level": "warn", "message": "same", "host": "inner"}
        ]}, host, host)

    assert [note["host"] for note in metadata["subgraph_notes"]] == ["top", "top.a"]


def test_a_long_loop_with_a_new_line_in_every_pass_stays_quick() -> None:
    metadata: dict[str, Any] = {}
    started = time.perf_counter()

    for number in range(8000):
        keep_inner_notes(metadata, _inner(f"item {number}"), "sub", "sub")

    assert time.perf_counter() - started < 1
    assert len(json.loads(json.dumps(metadata))["subgraph_notes"]) == 8000
