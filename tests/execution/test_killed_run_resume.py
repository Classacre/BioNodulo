"""Which checkpoint a run that was killed is resumed from, when some of its steps are muted or bypassed.

A killed run recorded nothing about its steps. What the engine would have
recorded for a muted or a bypassed step stands in the stored workflow, so such
a step beside the last checkpoint does not keep the run from being resumed.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.checkpoints import CheckpointManifest
from bionodulo.execution.queue import RunQueue, covering_checkpoint
from bionodulo.execution.run_store import RunStore
from tests.execution.test_retry_resume_coverage import (
    RecordingExecutor,
    Registry,
    _behind,
    _link,
    _node,
    _write_checkpoint,
)


def _with_side(**side: Any) -> dict[str, Any]:
    """src -> cp -> align -> report, and ``side``, which reads src beside the checkpoint."""
    workflow = _behind()
    workflow["nodes"].append(_node("side", **side))
    workflow["edges"].append(_link("src", "value", "side"))
    return workflow


def _marked(node_id: str, flag: str) -> dict[str, Any]:
    workflow = _behind()
    next(node for node in workflow["nodes"] if node["id"] == node_id)["ui"] = {flag: True}
    return workflow


def _covering(tmp_path: Path, workflow: dict[str, Any], recorded: dict[str, str] | None = None) -> str | None:
    """The step of the checkpoint the run is repeated from; the one checkpoint there is names ``cp``."""
    _write_checkpoint(tmp_path, "killed", "cp")
    candidates = CheckpointManifest(tmp_path).for_run("killed")
    assert [entry["node_id"] for entry in candidates] == ["cp"]
    found = covering_checkpoint(Registry(), workflow, {}, recorded or {}, candidates)
    return found["node_id"] if found else None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("side", "resumed"),
    [({"ui": {"muted": True}}, True), ({"meta": {"bypassed": True}}, True), ({}, False)],
    ids=["muted", "bypassed", "runs"],
)
async def test_a_killed_run_is_resumed_past_a_step_that_does_not_run(
    tmp_path: Path, side: dict[str, Any], resumed: bool
) -> None:
    _write_checkpoint(tmp_path, "killed", "cp")
    store = RunStore(tmp_path / "runs.db")
    store.upsert({
        "run_id": "killed", "status": "running", "workflow": _with_side(**side), "options": {},
        "metadata": {"name": "killed"}, "force": False, "force_nodes": [],
    })
    executor = RecordingExecutor(tmp_path, on_interrupt="auto_resume")
    executor.registry = Registry()  # type: ignore[attr-defined]
    queue = RunQueue(executor=executor, max_concurrent=1, store=store)  # type: ignore[arg-type]
    try:
        summary = queue.recover()
        await asyncio.wait_for(queue.drain(), 60)

        assert len(summary["resumed"]) == int(resumed)
        assert [call["options"]["resume_checkpoint"]["node_id"] for call in executor.calls] == ["cp"] * resumed
    finally:
        await queue.shutdown()
        store.close()


@pytest.mark.parametrize("flag", ["muted", "bypassed"])
def test_a_checkpoint_under_the_id_of_a_step_that_did_not_run_is_another_step_s(tmp_path: Path, flag: str) -> None:
    """A step inside a subgraph may have the same id, and neither an old entry nor its file says where it stands."""
    assert _covering(tmp_path, _behind()) == "cp"
    assert _covering(tmp_path, _marked("cp", flag)) is None


def test_what_the_run_recorded_wins_over_the_mark(tmp_path: Path) -> None:
    muted = _with_side(ui={"muted": True})
    recorded = {"src": "completed", "cp": "completed", "align": "failed"}

    assert _covering(tmp_path, muted, recorded) == "cp"
    assert _covering(tmp_path, muted, {**recorded, "side": "failed"}) is None


def test_a_step_that_reads_a_muted_one_still_keeps_a_killed_run_from_being_resumed(tmp_path: Path) -> None:
    """Whether the engine skipped it is known only from the state of the run, and a wrong guess would lose a step."""
    workflow = _with_side(ui={"muted": True})
    workflow["nodes"].append(_node("reads_side"))
    workflow["edges"].append(_link("side", "out", "reads_side"))

    assert _covering(tmp_path, workflow) is None
    assert _covering(tmp_path, workflow, {"side": "muted", "reads_side": "skipped"}) == "cp"
