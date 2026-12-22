"""A run is resumed on its own only from a checkpoint that covers what has to run again.

Retry of a failed run, and the start-up recovery with auto-resume, pick a
checkpoint without asking anyone. A resumed run restores the checkpoint's step
and executes what depends on it and what those read, so a checkpoint is good
for that only when every step the resume does not execute, the checkpoint's own
included, has finished.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio

from bionodulo.execution.checkpoints import CheckpointManifest
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore
from bionodulo.nodes.registry import NodeRegistry

CALLS: list[tuple[str, str]] = []
FAIL: set[tuple[str, str]] = set()


class Step:
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {"ref": ("ANY", {"default": "-"})}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, ref: Any = "-", **_: Any) -> dict[str, Any]:
        CALLS.append((context.run_id, context.node_id))
        if (context.run_id, context.node_id) in FAIL:
            raise RuntimeError(f"{context.node_id} broke")
        return {"outputs": {"out": f"{context.node_id}<{value}|{ref}>"}}


class Source:
    RETURN_NAMES = ("value",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"text": ("ANY", {"default": "x"})}, "hidden": {}}

    async def run(self, context: Any, text: Any = "x", **_: Any) -> dict[str, Any]:
        CALLS.append((context.run_id, context.node_id))
        return {"outputs": {"value": text}}


class Registry:
    """The shipped nodes (checkpoint, foreach) and the stand-in steps of this file."""

    STUBS = {"step": Step, "source": Source}

    def __init__(self) -> None:
        self._real = NodeRegistry.create_isolated()

    def get(self, node_type: str) -> Any:
        return self.STUBS.get(node_type) or self._real.get(node_type)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


def _node(node_id: str, node_type: str = "step", **extra: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "position": [0, 0], "params": {}, **extra}


def _link(source: str, output: str, target: str, port: str = "value") -> dict[str, Any]:
    return {"from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


def _beside() -> dict[str, Any]:
    """The step that may fail reads what the checkpoint reads: src -> cp -> qc, and src -> align -> report."""
    return {
        "name": "beside",
        "nodes": [_node("src", "source"), _node("cp", "checkpoint"), _node("qc"), _node("align"), _node("report")],
        "edges": [
            _link("src", "value", "cp", "input"),
            _link("cp", "passthrough", "qc"),
            _link("src", "value", "align"),
            _link("align", "out", "report"),
        ],
    }


def _behind() -> dict[str, Any]:
    """The step that may fail comes after the checkpoint: src -> cp -> align -> report."""
    return {
        "name": "behind",
        "nodes": [_node("src", "source"), _node("cp", "checkpoint"), _node("align"), _node("report")],
        "edges": [
            _link("src", "value", "cp", "input"),
            _link("cp", "passthrough", "align"),
            _link("align", "out", "report"),
        ],
    }


def _in_a_body(*, outer_checkpoint: bool = False) -> dict[str, Any]:
    """A checkpoint in the body of a loop, and the step that may fail after the loop."""
    nodes = [_node("loop", "foreach"), _node("work"), _node("cp", "checkpoint"), _node("after")]
    edges = [
        _link("loop", "iteration", "work"),
        _link("work", "out", "cp", "input"),
        _link("cp", "passthrough", "loop", "body_result"),
        _link("loop", "count", "after"),
    ]
    if outer_checkpoint:
        nodes = [_node("src", "source", params={"text": ["a", "b"]}), _node("cp0", "checkpoint"), *nodes]
        edges = [_link("src", "value", "cp0", "input"), _link("cp0", "passthrough", "loop", "items"), *edges]
    else:
        nodes[0]["params"] = {"items": ["a", "b"]}
    return {"name": "body", "nodes": nodes, "edges": edges}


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
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())
    run_queue = RunQueue(executor=executor, max_concurrent=1)
    yield run_queue
    await run_queue.shutdown()


async def _finished(queue: RunQueue, run_id: str) -> SimpleNamespace:
    """The run once the queue is idle: its status, its steps' statuses and the step it resumed from."""
    await asyncio.wait_for(queue.drain(), 60)
    run = queue.get_run(run_id)
    assert run is not None
    result = run["result"] or {}
    checkpoint = (result.get("metadata") or {}).get("resume_checkpoint")
    return SimpleNamespace(
        status=run["status"],
        error=str(result.get("error") or ""),
        nodes={node_id: info["status"] for node_id, info in (result.get("node_results") or {}).items()},
        resumed_from=checkpoint["node_id"] if checkpoint else None,
        called={node_id for call_run, node_id in CALLS if call_run == run_id},
    )


async def _submitted(queue: RunQueue, workflow: dict[str, Any], run_id: str, **options: Any) -> SimpleNamespace:
    await queue.submit(workflow, run_id=run_id, options=options, metadata={"name": workflow["name"]})
    return await _finished(queue, run_id)


async def _retried(queue: RunQueue, run_id: str, new_run_id: str) -> SimpleNamespace:
    await queue.retry(run_id, new_run_id=new_run_id)
    return await _finished(queue, new_run_id)


# --- Retry on the engine ----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_step_that_failed_beside_the_checkpoint_runs_again(queue: RunQueue) -> None:
    FAIL.add(("orig", "align"))
    assert (await _submitted(queue, _beside(), "orig")).status == "failed"
    assert CheckpointManifest(queue.executor.workspace_dir).latest_for_run("orig") is not None

    retry = await _retried(queue, "orig", "r1")

    assert retry.status == "completed"
    assert retry.called >= {"align", "report"}
    assert retry.nodes["align"] == retry.nodes["report"] == "completed"
    assert retry.resumed_from is None


@pytest.mark.asyncio
async def test_a_step_that_failed_behind_the_checkpoint_still_resumes_and_so_does_the_next_retry(
    queue: RunQueue,
) -> None:
    FAIL.update({("orig", "align"), ("r1", "align")})
    assert (await _submitted(queue, _behind(), "orig")).status == "failed"

    first = await _retried(queue, "orig", "r1")
    assert first.status == "failed"
    assert first.resumed_from == "cp"
    assert first.nodes["cp"] == "resumed"
    assert first.called == {"align"}

    second = await _retried(queue, "r1", "r2")
    assert second.status == "completed"
    assert second.resumed_from == "cp"
    assert second.called == {"align", "report"}


@pytest.mark.asyncio
async def test_a_checkpoint_step_that_failed_its_own_check_runs_again(queue: RunQueue) -> None:
    workflow = _behind()
    too_big = {"checkpoint_file": {"enabled": True, "min_size_bytes": 10**9}}
    next(node for node in workflow["nodes"] if node["id"] == "cp")["ui"] = {"validation": {"outputs": too_big}}
    original = await _submitted(queue, workflow, "orig")
    assert (original.status, original.nodes["cp"]) == ("failed", "failed")
    written = CheckpointManifest(queue.executor.workspace_dir).latest_for_run("orig")
    assert written is not None and written["node_id"] == "cp"

    retry = await _retried(queue, "orig", "r1")

    assert retry.resumed_from is None
    assert (retry.status, retry.nodes["cp"]) == ("failed", "failed")
    assert retry.called.isdisjoint({"align", "report"})


@pytest.mark.asyncio
async def test_a_muted_step_beside_the_checkpoint_does_not_stop_the_resume(queue: RunQueue) -> None:
    workflow = _behind()
    workflow["nodes"].append(_node("side", ui={"muted": True}))
    workflow["edges"].append(_link("src", "value", "side"))
    FAIL.add(("orig", "align"))
    original = await _submitted(queue, workflow, "orig")
    assert original.status == "failed"
    assert original.nodes["side"] == "muted"

    retry = await _retried(queue, "orig", "r1")

    assert retry.status == "completed"
    assert retry.resumed_from == "cp"
    assert retry.called == {"align", "report"}


@pytest.mark.asyncio
async def test_a_checkpoint_in_a_loop_body_does_not_stop_the_retry(queue: RunQueue) -> None:
    FAIL.add(("orig", "after"))
    assert (await _submitted(queue, _in_a_body(), "orig")).status == "failed"
    latest = CheckpointManifest(queue.executor.workspace_dir).latest_for_run("orig")
    assert latest is not None and latest["node_id"] == "cp"

    retry = await _retried(queue, "orig", "r1")

    assert (retry.status, retry.error) == ("completed", "")
    assert "after" in retry.called
    assert retry.resumed_from is None


@pytest.mark.asyncio
async def test_an_older_checkpoint_before_the_loop_is_used_instead_of_the_one_in_its_body(queue: RunQueue) -> None:
    FAIL.add(("orig", "after"))
    assert (await _submitted(queue, _in_a_body(outer_checkpoint=True), "orig")).status == "failed"
    written = [entry["node_id"] for entry in CheckpointManifest(queue.executor.workspace_dir).for_run("orig")]
    assert written == ["cp", "cp0"]

    retry = await _retried(queue, "orig", "r1")

    assert (retry.status, retry.error) == ("completed", "")
    assert retry.resumed_from == "cp0"
    assert retry.nodes["cp0"] == "resumed"
    assert "src" not in retry.called and "after" in retry.called


@pytest.mark.asyncio
async def test_a_stored_checkpoint_the_plan_refuses_is_dropped(queue: RunQueue) -> None:
    FAIL.add(("orig", "after"))
    await _submitted(queue, _in_a_body(), "orig")
    in_the_body = CheckpointManifest(queue.executor.workspace_dir).latest_for_run("orig")
    # A resume someone asks for by hand is still refused.
    old = await _submitted(queue, _in_a_body(), "old", resume_checkpoint=in_the_body)
    assert old.status == "failed"
    assert "is not executable in this workflow" in old.error

    retry = await _retried(queue, "old", "r3")

    assert (retry.status, retry.error) == ("completed", "")
    assert retry.resumed_from is None


@pytest.mark.asyncio
async def test_a_checkpoint_whose_file_is_gone_does_not_stop_the_retry(queue: RunQueue) -> None:
    FAIL.add(("orig", "align"))
    await _submitted(queue, _behind(), "orig")
    checkpoint = CheckpointManifest(queue.executor.workspace_dir).latest_for_run("orig")
    assert checkpoint is not None
    Path(checkpoint["checkpoint_path"]).unlink()

    retry = await _retried(queue, "orig", "r1")

    assert (retry.status, retry.error) == ("completed", "")
    assert retry.resumed_from is None
    assert retry.called >= {"align", "report"}


# --- Runs that recorded nothing about their steps ---------------------------------------------------


class RecordingExecutor:
    """An engine without a registry that only notes how it is called; its first run fails without a step's status."""

    def __init__(self, workspace_dir: Path, on_interrupt: str = "manual") -> None:
        self.workspace_dir = workspace_dir
        self.settings = SimpleNamespace(execution=SimpleNamespace(on_interrupt=on_interrupt))
        self.calls: list[dict[str, Any]] = []

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if len(self.calls) == 1:
            return {"status": "failed", "error": "x"}
        return {"status": "completed"}


def _write_checkpoint(workspace: Path, run_id: str, node_id: str) -> None:
    checkpoint = workspace / "checkpoints" / "after_qc.json"
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    checkpoint.write_text(json.dumps({"version": "1.0", "data": "qc-passed"}), encoding="utf-8")
    entry = {
        "checkpoint_name": "after_qc",
        "checkpoint_path": str(checkpoint),
        "run_id": run_id,
        "node_id": node_id,
        "node_type": "checkpoint",
    }
    (checkpoint.parent / "checkpoint_manifest.json").write_text(
        json.dumps({"version": "1.0", "latest_by_run_node": {f"{run_id}:{node_id}": entry}}), encoding="utf-8"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("beside", [True, False], ids=["a step beside the checkpoint", "every step behind it"])
async def test_a_failed_run_without_statuses_resumes_only_when_no_step_is_beside_the_checkpoint(
    tmp_path: Path, beside: bool
) -> None:
    _write_checkpoint(tmp_path, "original", "checkpoint")
    workflow = {
        "name": "no statuses",
        "nodes": [{"id": "checkpoint", "type": "checkpoint"}, {"id": "downstream", "type": "demo"}],
        "edges": [
            {
                "source_node": "checkpoint",
                "source_output": "passthrough",
                "target_node": "downstream",
                "target_input": "input",
            }
        ],
    }
    if beside:
        workflow["nodes"].append({"id": "side", "type": "demo"})
    executor = RecordingExecutor(tmp_path)
    queue = RunQueue(executor=executor, max_concurrent=1)  # type: ignore[arg-type]
    try:
        await queue.submit(workflow, run_id="original")
        await asyncio.wait_for(queue.drain(), 60)
        await queue.retry("original", new_run_id="retry")
        await asyncio.wait_for(queue.drain(), 60)

        assert len(executor.calls) == 2
        assert ("resume_checkpoint" in executor.calls[1]["options"]) is not beside
        assert ("resume_checkpoint" in queue._find("retry").metadata) is not beside  # type: ignore[union-attr]
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("beside", [True, False], ids=["steps beside the checkpoint", "every other step behind it"])
async def test_recovery_resumes_only_from_a_checkpoint_that_covers_the_unfinished_steps(
    tmp_path: Path, beside: bool
) -> None:
    _write_checkpoint(tmp_path, "orphan", "cp")
    workflow = _beside()
    if not beside:
        workflow["nodes"] = [node for node in workflow["nodes"] if node["id"] in {"src", "cp", "qc"}]
        workflow["edges"] = workflow["edges"][:2]
    store = RunStore(tmp_path / "runs.db")
    store.upsert({
        "run_id": "orphan", "status": "running", "workflow": workflow, "options": {}, "metadata": {"name": "orphan"},
        "force": False, "force_nodes": [],
    })
    executor = RecordingExecutor(tmp_path, on_interrupt="auto_resume")
    queue = RunQueue(executor=executor, max_concurrent=1, store=store)  # type: ignore[arg-type]
    try:
        summary = queue.recover()
        await asyncio.wait_for(queue.drain(), 60)

        orphan = queue.get_run("orphan")
        assert orphan is not None and orphan["status"] == "interrupted"
        if beside:
            assert summary["resumed"] == []
            assert executor.calls == []
        else:
            assert len(summary["resumed"]) == 1 and summary["resumed"][0].startswith("orphan_resume_")
            assert executor.calls[0]["options"]["resume_checkpoint"]["node_id"] == "cp"
    finally:
        await queue.shutdown()
        store.close()


@pytest.mark.asyncio
async def test_recovery_goes_on_after_a_stored_workflow_nobody_can_read(tmp_path: Path) -> None:
    _write_checkpoint(tmp_path, "orphan", "cp")
    store = RunStore(tmp_path / "runs.db")
    store.upsert({
        "run_id": "orphan", "status": "running", "workflow": ["not", "a", "workflow"], "options": {},
        "metadata": {"name": "orphan"}, "force": False, "force_nodes": [],
    })
    queue = RunQueue(executor=RecordingExecutor(tmp_path, on_interrupt="auto_resume"), store=store)  # type: ignore[arg-type]
    try:
        assert queue.recover()["resumed"] == []
        assert store.get("orphan")["metadata"]["recovery_refused"][0].startswith("The stored workflow could not be")
    finally:
        await queue.shutdown()
        store.close()
