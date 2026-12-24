"""Which checkpoint a run is resumed from: one of the step itself, and one that covers what has to run again.

Node ids are numbered anew inside a subgraph, so a Checkpoint in there may have
the id of a step outside it, and its manifest entry then stands under that
step's name. No run may restore the outer step from it, whoever asks: Retry,
the start-up recovery or a person with a resume by hand.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from bionodulo.execution.checkpoints import CheckpointManifest
from bionodulo.execution.engine import plan as plan_module
from bionodulo.execution.engine.plan import build_execution_plan, executed_when_resumed
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue, covering_checkpoint
from tests.execution.test_retry_resume_coverage import (
    CALLS,
    FAIL,
    Registry,
    _behind,
    _beside,
    _finished,
    _in_a_body,
    _link,
    _node,
    _retried,
    _submitted,
)


class TwoNames(Registry):
    """The shipped Checkpoint also answers to a second name."""

    def get(self, node_type: str) -> Any:
        return super().get("checkpoint" if node_type == "old_checkpoint" else node_type)


@pytest.fixture(autouse=True)
def _nothing_called_and_nothing_fails(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("BIONODULO_MAX_WORKERS", "1")
    CALLS.clear()
    FAIL.clear()
    yield
    CALLS.clear()
    FAIL.clear()


@pytest_asyncio.fixture()
async def queue(tmp_path: Path) -> AsyncIterator[RunQueue]:
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=TwoNames())
    run_queue = RunQueue(executor=executor, max_concurrent=1)
    yield run_queue
    await run_queue.shutdown()


def _with_inner(outer: dict[str, Any], *, port: str, inner_id: str = "x", metadata: bool = True) -> dict[str, Any]:
    """src -> *outer* (id x) -> after, and a subgraph 'sub' with a Checkpoint *inner_id* over INNER -> after."""
    inner = {
        "nodes": [
            _node("t", "source", params={"text": "INNER"}),
            _node(inner_id, "checkpoint", params={"include_upstream_metadata": metadata}),
        ],
        "edges": [_link("t", "value", inner_id, "input")],
    }
    ports = [{"name": "o", "innerNodeId": inner_id, "innerSlot": "passthrough"}]
    return {
        "name": "scope",
        "nodes": [
            _node("src", "source", params={"text": "OUTER"}),
            outer,
            _node("sub", "subgraph", params={"workflow": inner, "input_ports": [], "output_ports": ports}),
            _node("after"),
        ],
        "edges": [
            _link("src", "value", "x", "input" if outer["type"].endswith("checkpoint") else "value"),
            _link("sub", "o", "after"),
            _link("x", port, "after", "ref"),
        ],
    }


def _value(queue: RunQueue, run_id: str, node_id: str = "after") -> Any:
    run = queue.get_run(run_id)
    assert run is not None
    return run["result"]["node_results"][node_id]["outputs"]["out"]


def _manifest_path(workspace: Path) -> Path:
    return CheckpointManifest(workspace).path


def _change_entry(workspace: Path, key: str, change: Any) -> dict[str, Any]:
    """Put what *change* makes of the manifest under *key* as the newest checkpoint, and return it."""
    path = _manifest_path(workspace)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    entry = change(manifest)
    manifest["latest_by_run_node"][key] = entry
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return entry


def _inner_as_once_written(manifest: dict[str, Any]) -> dict[str, Any]:
    """The entry of the Checkpoint inside the subgraph as older versions wrote it: nothing says where it was."""
    (inner,) = [entry for entry in manifest["checkpoints"].values() if entry.get("subgraph_path")]
    return {key: value for key, value in inner.items() if key != "subgraph_path"}


# --- A checkpoint of another place ------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("outer", "port", "expected"),
    [
        (_node("x"), "out", "after<INNER|x<OUTER|->>"),
        (_node("x", "checkpoint", ui={"bypassed": True}), "passthrough", "after<INNER|OUTER>"),
    ],
    ids=["a step of another type", "a bypassed Checkpoint"],
)
async def test_an_outer_step_never_gets_the_data_of_a_checkpoint_inside_a_subgraph(
    queue: RunQueue, outer: dict[str, Any], port: str, expected: str
) -> None:
    workflow = _with_inner(outer, port=port)
    FAIL.add(("orig", "after"))
    assert (await _submitted(queue, workflow, "orig")).status == "failed"
    assert [entry["node_id"] for entry in CheckpointManifest(queue.executor.workspace_dir).for_run("orig")] == ["x"]

    retry = await _retried(queue, "orig", "r1")

    assert (retry.status, retry.error) == ("completed", "")
    assert retry.resumed_from is None
    assert _value(queue, "r1") == expected
    # What a run that never failed gives, without a replay from the cache.
    await queue.submit(workflow, run_id="clean", force=True)
    await _finished(queue, "clean")
    assert _value(queue, "clean") == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outer", [_node("x", "checkpoint"), _node("x", "checkpoint", ui={"bypassed": True})], ids=["active", "bypassed"]
)
async def test_an_inner_entry_without_the_place_field_is_known_by_its_file(
    queue: RunQueue, outer: dict[str, Any]
) -> None:
    FAIL.add(("orig", "after"))
    assert (await _submitted(queue, _with_inner(outer, port="passthrough"), "orig")).status == "failed"
    old = _change_entry(queue.executor.workspace_dir, "orig:x", _inner_as_once_written)
    assert old["node_type"] == "checkpoint"

    retry = await _retried(queue, "orig", "r1")

    assert (retry.status, retry.error) == ("completed", "")
    assert retry.resumed_from is None
    assert _value(queue, "r1") == "after<INNER|OUTER>"


@pytest.mark.asyncio
@pytest.mark.parametrize("old", [False, True], ids=["with the place field", "as once written"])
@pytest.mark.parametrize("outer_type", ["step", "checkpoint"])
async def test_a_resume_by_hand_from_an_inner_checkpoint_says_why_it_is_refused(
    queue: RunQueue, outer_type: str, old: bool
) -> None:
    workflow = _with_inner(_node("x", outer_type), port="out" if outer_type == "step" else "passthrough")
    await _submitted(queue, workflow, "orig")
    manifest = CheckpointManifest(queue.executor.workspace_dir).load()
    (entry,) = [entry for entry in manifest["checkpoints"].values() if entry.get("subgraph_path")]
    if old:
        entry = _inner_as_once_written(manifest)

    result = await queue.executor.execute("by-hand", workflow, options={"resume_checkpoint": entry})
    preview = await queue.executor.dry_run("by-hand", workflow, options={"resume_checkpoint": entry})

    assert result["status"] == preview["status"] == "failed"
    if old and outer_type == "step":
        reason = "Resume checkpoint of node 'x' was written by a 'checkpoint' step, but 'x' is a 'step' step"
    else:
        reason = (
            "Resume checkpoint node 'x' is inside subgraph 'sub'; "
            "only a step of the run's own graph can be resumed from"
        )
    assert result["error"] == preview["error"] == reason


@pytest.mark.asyncio
async def test_a_checkpoint_the_person_s_resume_took_from_a_subgraph_is_not_inherited(queue: RunQueue) -> None:
    """A run that once restored the wrong data was stored with that checkpoint; its Retry must not repeat it."""
    workflow = _with_inner(_node("x"), port="out")
    await _submitted(queue, workflow, "orig")
    (entry,) = CheckpointManifest(queue.executor.workspace_dir).for_run("orig")
    refused = await _submitted(queue, workflow, "old", resume_checkpoint=entry)
    assert refused.status == "failed"

    retry = await _retried(queue, "old", "r1")

    assert (retry.status, retry.resumed_from) == ("completed", None)
    assert _value(queue, "r1") == "after<INNER|x<OUTER|->>"


@pytest.mark.asyncio
async def test_the_outer_checkpoint_beside_an_inner_one_of_the_same_id_is_used(queue: RunQueue) -> None:
    FAIL.add(("orig", "after"))
    await _submitted(queue, _with_inner(_node("x", "checkpoint"), port="passthrough"), "orig")

    retry = await _retried(queue, "orig", "r1")

    assert (retry.status, retry.resumed_from, retry.nodes["x"]) == ("completed", "x", "resumed")
    assert _value(queue, "r1") == "after<INNER|OUTER>"


@pytest.mark.asyncio
async def test_an_inner_checkpoint_with_an_id_of_its_own_does_not_stop_the_retry(queue: RunQueue) -> None:
    FAIL.add(("orig", "after"))
    await _submitted(queue, _with_inner(_node("x"), port="out", inner_id="y"), "orig")

    retry = await _retried(queue, "orig", "r1")

    assert (retry.status, retry.error, retry.resumed_from) == ("completed", "", None)


@pytest.mark.asyncio
@pytest.mark.parametrize("node_type", [None, "old_checkpoint"], ids=["no type", "another name of the same class"])
async def test_an_entry_that_says_less_or_names_its_type_otherwise_still_resumes(
    queue: RunQueue, node_type: str | None
) -> None:
    FAIL.add(("orig", "align"))
    await _submitted(queue, _behind(), "orig")

    def change(manifest: dict[str, Any]) -> dict[str, Any]:
        entry = {key: value for key, value in manifest["latest_by_run_node"]["orig:cp"].items() if key != "node_type"}
        assert "subgraph_path" not in entry
        return {**entry, "node_type": node_type} if node_type else entry

    _change_entry(queue.executor.workspace_dir, "orig:cp", change)

    retry = await _retried(queue, "orig", "r1")

    assert (retry.status, retry.resumed_from) == ("completed", "cp")


@pytest.mark.asyncio
async def test_a_checkpoint_without_its_metadata_still_resumes(queue: RunQueue) -> None:
    workflow = _behind()
    next(node for node in workflow["nodes"] if node["id"] == "cp")["params"] = {"include_upstream_metadata": False}
    FAIL.add(("orig", "align"))
    await _submitted(queue, workflow, "orig")

    assert (await _retried(queue, "orig", "r1")).resumed_from == "cp"


# --- A step that was skipped -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_step_skipped_behind_a_muted_one_does_not_stop_the_resume(queue: RunQueue) -> None:
    workflow = _behind()
    workflow["nodes"] += [_node("side", ui={"muted": True}), _node("side2")]
    workflow["edges"] += [_link("src", "value", "side"), _link("side", "out", "side2")]
    FAIL.add(("orig", "align"))
    original = await _submitted(queue, workflow, "orig")
    assert (original.nodes["side"], original.nodes["side2"]) == ("muted", "skipped")

    retry = await _retried(queue, "orig", "r1")

    assert (retry.status, retry.resumed_from) == ("completed", "cp")
    assert retry.called == {"align", "report"}


def _candidate(folder: Path, node_id: str) -> dict[str, Any]:
    path = folder / f"{node_id}.json"
    path.write_text(json.dumps({"version": "1.0", "data": node_id}), encoding="utf-8")
    return {"node_id": node_id, "node_type": "checkpoint", "checkpoint_path": str(path)}


def _with_a_skipped_side() -> dict[str, Any]:
    """src -> cp -> report; src -> risky -> report, so a resume at cp runs risky again; risky -> s1 -> s2 is left out."""
    return {
        "name": "skipped side",
        "nodes": [
            _node("src", "source"), _node("cp", "checkpoint"), _node("report"),
            _node("risky"), _node("s1"), _node("s2"),
        ],
        "edges": [
            _link("src", "value", "cp", "input"),
            _link("cp", "passthrough", "report"),
            _link("src", "value", "risky"),
            _link("risky", "out", "report", "ref"),
            _link("risky", "out", "s1"),
            _link("s1", "out", "s2"),
        ],
    }


@pytest.mark.parametrize(
    ("changed", "covers"),
    [
        ({"risky": "failed"}, False),
        ({"risky": "failed", "s1": "completed"}, True),
        ({"risky": "cancelled"}, False),
        ({"risky": "skipped_cancelled"}, False),
        ({"risky": None}, False),
        ({"s1": None}, False),
        ({"risky": "completed"}, True),
        ({"risky": "muted"}, True),
        ({"s1": "completed"}, True),
    ],
    ids=[
        "behind a failure", "a finished step between", "behind a cancel", "behind a step that never began",
        "behind a step without a status", "behind a skipped step without a status", "a branch not taken",
        "behind a mute", "the last one alone",
    ],
)
def test_a_skipped_step_counts_by_what_feeds_it(tmp_path: Path, changed: dict[str, str | None], covers: bool) -> None:
    workflow = _with_a_skipped_side()
    recorded = {
        "src": "completed", "cp": "completed", "report": "failed", "risky": "completed",
        "s1": "skipped", "s2": "skipped",
    }
    recorded = {node_id: status for node_id, status in {**recorded, **changed}.items() if status is not None}
    candidate = _candidate(tmp_path, "cp")

    found = covering_checkpoint(Registry(), workflow, {}, recorded, [candidate])

    assert found == (candidate if covers else None)


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["skipped", "bypassed", "muted"])
async def test_a_step_that_wrote_no_checkpoint_itself_is_not_resumed_from(queue: RunQueue, state: str) -> None:
    """Neither the entry nor its file says that it is of the Checkpoint inside the subgraph."""
    ui = {} if state == "skipped" else {state: True}
    workflow = _with_inner(_node("x", "checkpoint", ui=ui), port="passthrough", metadata=False)
    if state == "skipped":
        workflow["nodes"].insert(1, _node("m", ui={"muted": True}))
        workflow["edges"][0] = _link("src", "value", "m")
        workflow["edges"].append(_link("m", "out", "x", "input"))
    original = await _submitted(queue, workflow, "orig")
    assert original.nodes["x"] == state
    entry = _change_entry(queue.executor.workspace_dir, "orig:x", _inner_as_once_written)

    found = covering_checkpoint(queue.executor.registry, workflow, {}, original.nodes, [entry])

    assert found is None


# --- What is read to find out -------------------------------------------------------------------------


def _six_beside(failed: str) -> dict[str, Any]:
    """src feeds cp1 to cp6 and *failed*; 'last' reads cp6."""
    names = [f"cp{number}" for number in range(1, 7)]
    return {
        "name": "six",
        "nodes": [
            _node("src", "source"), *(_node(name, "checkpoint") for name in names), _node(failed), _node("last"),
        ],
        "edges": [
            _link("src", "value", failed),
            *(_link("src", "value", name, "input") for name in names),
            _link("cp6", "passthrough", "last"),
        ],
    }


@pytest.mark.parametrize("covers", [False, True])
def test_only_the_file_of_a_checkpoint_that_covers_is_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, covers: bool
) -> None:
    opened: list[str] = []
    load = plan_module.load_checkpoint_payload

    def counting(entry: dict[str, Any]) -> dict[str, Any]:
        opened.append(entry["node_id"])
        return load(entry)

    monkeypatch.setattr(plan_module, "load_checkpoint_payload", counting)
    workflow = _six_beside("side")
    recorded = {node["id"]: "completed" for node in workflow["nodes"]}
    recorded["last" if covers else "side"] = "failed"
    candidates = [_candidate(tmp_path, f"cp{number}") for number in (6, 5, 4, 3, 2, 1)]

    found = covering_checkpoint(Registry(), workflow, {}, recorded, candidates)

    assert found == (candidates[0] if covers else None)
    assert opened == (["cp6"] if covers else [])


def test_a_covering_checkpoint_whose_file_is_gone_gives_way_to_the_next(tmp_path: Path) -> None:
    workflow = _behind()
    workflow["nodes"].insert(1, _node("cp0", "checkpoint"))
    workflow["edges"][0] = _link("src", "value", "cp0", "input")
    workflow["edges"].append(_link("cp0", "passthrough", "cp", "input"))
    newest, older = _candidate(tmp_path, "cp"), _candidate(tmp_path, "cp0")
    Path(newest["checkpoint_path"]).unlink()
    recorded = {"src": "completed", "cp0": "completed", "cp": "completed", "align": "failed"}

    assert covering_checkpoint(Registry(), workflow, {}, recorded, [newest, older]) == older


@pytest.mark.parametrize(
    "workflow",
    [_beside(), _behind(), _in_a_body(), _in_a_body(outer_checkpoint=True), _with_a_skipped_side(), _six_beside("s")],
    ids=["beside", "behind", "body", "body behind a checkpoint", "skipped side", "six"],
)
def test_the_steps_a_resume_executes_are_known_without_the_checkpoint_s_file(
    tmp_path: Path, workflow: dict[str, Any]
) -> None:
    registry = Registry()
    full = build_execution_plan(workflow, {}, registry)
    assert full.nodes
    for node_id in full.nodes:
        candidate = {**_candidate(tmp_path, node_id), "node_type": full.nodes[node_id]["type"]}
        resumed = build_execution_plan(workflow, {"resume_checkpoint": candidate}, registry)
        assert executed_when_resumed(node_id, full.upstream_of, full.downstream_of) == set(resumed.nodes), node_id


@pytest.mark.asyncio
async def test_the_recovery_after_a_restart_passes_over_an_inner_checkpoint(tmp_path: Path) -> None:
    """Start-up recovery chooses like Retry: the entry of the step inside the subgraph resumes nothing."""
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())
    queue = RunQueue(executor=executor, max_concurrent=1)
    try:
        workflow = _with_inner(_node("x"), port="out")
        await queue.submit(workflow, run_id="orig")
        await _finished(queue, "orig")
        (entry,) = CheckpointManifest(tmp_path).for_run("orig")
        # A killed run has stored no status for any step.
        assert covering_checkpoint(executor.registry, workflow, {}, {}, [entry]) is None
        same_without_a_type = {key: value for key, value in entry.items() if key != "node_type"}
        assert covering_checkpoint(executor.registry, workflow, {}, {}, [same_without_a_type]) is None
    finally:
        await queue.shutdown()
