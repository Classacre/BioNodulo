"""Every way to start a run passes the check of POST /api/runs, and that check refuses only what the engine cannot run.

POST /api/runs queues a workflow whose required values are set under a node's
``inputs`` (the engine reads them there) and refuses a link into an input the
node does not have. Retry (the route and the assistant's retry_run), a due
trigger and the start-up recovery with auto-resume take a stored or embedded
workflow to the queue: each is checked the same way, and one that is refused
is answered or recorded with the reasons instead of failing during the run.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.ai.tools import ALLOW_CODE_TOOLS_SETTING, ToolContext, aexecute_tool
from bionodulo.core.config import SettingsManager
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue, RunRequest, RunStatus
from bionodulo.execution.run_store import RunStore
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.trigger_runner import WorkflowTriggerRunner
from tests.support.triggers import confirmed


def _link(source: str, output: str, target: str, input_name: str) -> dict[str, Any]:
    return {"from": {"node": source, "output": output}, "to": {"node": target, "input": input_name}}


def _valid() -> dict[str, Any]:
    return {
        "name": "valid",
        "nodes": [
            {"id": "fq", "type": "input_fastq", "params": {"reads": "/data/a.fq"}},
            {"id": "qc", "type": "fastqc", "params": {}},
        ],
        "edges": [_link("fq", "reads", "qc", "reads")],
    }


def _stale_output() -> dict[str, Any]:
    """A link from an output fastqc no longer has, as an older version may have stored it."""
    return {
        "name": "stale",
        "nodes": [
            {"id": "fq", "type": "input_fastq", "params": {"reads": "/data/a.fq"}},
            {"id": "qc", "type": "fastqc", "params": {}},
            {"id": "mq", "type": "multiqc", "params": {}},
        ],
        "edges": [_link("fq", "reads", "qc", "reads"), _link("qc", "old_output", "mq", "reports")],
    }


@pytest.fixture()
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_run_queue: Any) -> Iterator[SimpleNamespace]:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    with TestClient(create_app()) as client:
        queue = fake_run_queue(executor=client.app.state.run_queue.executor)
        client.app.state.run_queue = queue
        yield SimpleNamespace(http=client, queue=queue)


# --- POST /api/runs: values under inputs, links into inputs a node does not have ---------------------


def test_values_set_under_a_node_s_inputs_are_queued(app: SimpleNamespace) -> None:
    flat = {
        "nodes": {
            "fq": {"type": "input_fastq", "inputs": {"reads": "/data/a.fq"}},
            "qc": {"type": "fastqc", "inputs": {}},
        },
        "edges": [{"source": "fq", "source_output": "reads", "target": "qc", "target_input": "reads"}],
    }
    wrapped = {
        "nodes": [
            {"id": "fq", "type": "input_fastq", "inputs": {"reads": {"value": "/data/a.fq"}}},
            {"id": "qc", "type": "fastqc", "params": {}},
        ],
        "edges": [_link("fq", "reads", "qc", "reads")],
    }

    for workflow in (flat, wrapped):
        response = app.http.post("/api/runs", json={"workflow": workflow, "name": "inputs"})
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "queued"
    assert len(app.queue.submit_calls) == 2


@pytest.mark.parametrize("entry", [{"type": "FILE"}, {"value": None}], ids=["type spec", "null value"])
def test_a_type_description_or_a_null_under_inputs_is_still_refused(app: SimpleNamespace, entry: Any) -> None:
    workflow = {
        "nodes": [
            {"id": "fq", "type": "input_fastq", "inputs": {"reads": entry}},
            {"id": "qc", "type": "fastqc", "params": {}},
        ],
        "edges": [_link("fq", "reads", "qc", "reads")],
    }

    response = app.http.post("/api/runs", json={"workflow": workflow})

    assert response.status_code == 422, response.text
    assert response.json()["detail"]["node_errors"]["fq"] == [{
        "code": "missing_required_input", "input": "reads",
        "message": "Node 'fq' (input_fastq) missing required input 'reads'",
    }]
    assert app.queue.submit_calls == []


def test_a_link_into_an_input_the_node_does_not_have_is_refused(app: SimpleNamespace) -> None:
    workflow = {
        "nodes": [
            {"id": "fq", "type": "input_fastq", "params": {"reads": "/data/a.fq"}},
            {"id": "qc", "type": "fastqc", "params": {}},
            {"id": "mq", "type": "multiqc", "params": {}},
        ],
        "edges": [_link("fq", "reads", "qc", "reads"), _link("qc", "report_dir", "mq", "reports_renamed")],
    }

    response = app.http.post("/api/runs", json={"workflow": workflow})

    assert response.status_code == 422, response.text
    assert response.json()["detail"]["node_errors"]["mq"] == [
        {"code": "unknown_port", "input": "reports_renamed",
         "message": "Edge into node 'mq' (multiqc) references unknown input port 'reports_renamed'"},
        {"code": "missing_required_input", "input": "reports",
         "message": "Node 'mq' (multiqc) missing required input 'reports'"},
    ]
    assert app.queue.submit_calls == []


# --- Retry -----------------------------------------------------------------------------------------


def _store_finished_run(queue: RunQueue, run_id: str, workflow: dict[str, Any]) -> None:
    """A finished run as an older version stored it, without running anything."""
    queue._record_history(RunRequest(run_id=run_id, workflow=workflow, status=RunStatus.COMPLETED))


def test_retrying_a_stored_run_that_is_not_valid_is_refused_as_a_new_run_is(app: SimpleNamespace) -> None:
    _store_finished_run(app.queue, "old", _stale_output())

    retried = app.http.post("/api/runs/old/retry")
    submitted = app.http.post("/api/runs", json={"workflow": _stale_output()})

    assert retried.status_code == 422, retried.text
    assert retried.json() == submitted.json()
    assert set(retried.json()["detail"]) == {"message", "errors", "node_errors", "graph_errors"}
    assert app.queue.submit_calls == []


def test_retrying_a_valid_stored_run_queues_it(app: SimpleNamespace) -> None:
    _store_finished_run(app.queue, "good", _valid())

    response = app.http.post("/api/runs/good/retry")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "queued"
    assert [call["run_id"] for call in app.queue.submit_calls] == [response.json()["run_id"]]
    assert app.queue.submit_calls[0]["metadata"]["retry_of"] == "good"


def test_retrying_an_unknown_run_is_still_not_found(app: SimpleNamespace) -> None:
    assert app.http.post("/api/runs/never/retry").status_code == 404


@pytest.mark.asyncio
async def test_the_assistant_s_retry_is_refused_as_its_run_is(app: SimpleNamespace, tmp_path: Path) -> None:
    _store_finished_run(app.queue, "old", _stale_output())
    manager = SettingsManager(tmp_path / "settings.json", persistent=False)
    manager.set(ALLOW_CODE_TOOLS_SETTING, True)
    ctx = ToolContext(workflow=_stale_output(), registry=app.queue.executor.registry,
                      settings=SimpleNamespace(project_root=str(tmp_path)), settings_manager=manager,
                      run_queue=app.queue)

    ran = await aexecute_tool("run_workflow", {}, ctx)
    retried = await aexecute_tool("retry_run", {"run_id": "old"}, ctx)

    assert retried == ran
    assert retried["result"]["error"] == "Workflow is invalid; fix these before running."
    assert retried["result"]["node_errors"]["qc"][0]["code"] == "unknown_port"
    assert set(retried["result"]) == {"error", "validation_errors", "node_errors", "graph_errors"}
    assert app.queue.submit_calls == []


# --- Due triggers ----------------------------------------------------------------------------------


def _schedule_trigger(trigger_dir: Path, name: str, workflow: dict[str, Any]) -> Path:
    path = trigger_dir / f"schedule_{name}.json"
    path.write_text(json.dumps({
        "trigger_type": "schedule",
        "status": "registered",
        "target_workflow": name,
        "cron_expression": "30 2 * * 1",
        "timezone": "UTC",
        "next_run_at": "2026-06-08T02:30:00+00:00",
        "next_run_at_utc": "2026-06-08T02:30:00+00:00",
        "payload": {},
        "workflow": workflow,
    }), encoding="utf-8")
    return confirmed(path)


@pytest.mark.asyncio
async def test_a_due_trigger_whose_workflow_is_not_valid_is_skipped_with_its_errors(
    tmp_path: Path, fake_run_queue: Any,
) -> None:
    trigger_dir = tmp_path / "workflow_triggers"
    trigger_dir.mkdir()
    broken = _schedule_trigger(trigger_dir, "a_broken", _stale_output())
    valid = _schedule_trigger(trigger_dir, "b_valid", _valid())
    executor = WorkflowExecutor(workspace_dir=tmp_path / "work", registry=NodeRegistry.create_isolated())
    queue = fake_run_queue(executor=executor)
    runner = WorkflowTriggerRunner(trigger_dir=trigger_dir, queue=queue)

    evaluated = await runner.evaluate(now="2026-06-08T02:30:00+00:00", submit_runs=True)

    by_file = {Path(entry["trigger_file"]).name: entry for entry in evaluated["submitted_runs"]}
    assert by_file["schedule_a_broken.json"] == {
        "trigger_file": str(broken),
        "status": "skipped",
        "reason": "invalid_workflow",
        "due_at": "2026-06-08T02:30:00+00:00",
        "errors": ["Edge from node 'qc' (fastqc) references unknown output port 'old_output'"],
    }
    assert by_file["schedule_b_valid.json"]["status"] == "submitted"
    assert [call["workflow"]["name"] for call in queue.submit_calls] == ["valid"]
    assert "last_submitted_due_at" not in json.loads(broken.read_text(encoding="utf-8"))
    assert json.loads(valid.read_text(encoding="utf-8"))["last_submitted_due_at"] == "2026-06-08T02:30:00+00:00"


# --- Start-up recovery with auto-resume ------------------------------------------------------------


class _ResumingExecutor:
    """The engine as recovery sees it: its settings, registry and workspace; a run completes at once."""

    def __init__(self, workspace_dir: Path, registry: NodeRegistry) -> None:
        self.workspace_dir = workspace_dir
        self.registry = registry
        self.settings = SimpleNamespace(execution=SimpleNamespace(on_interrupt="auto_resume"))
        self.calls: list[dict[str, Any]] = []

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"status": "completed"}


def _persist(store: RunStore, run_id: str, status: str, workflow: Any) -> None:
    store.upsert({
        "run_id": run_id, "status": status, "workflow": workflow, "options": {}, "metadata": {"name": run_id},
        "force": False, "force_nodes": [],
    })


def _dangling() -> dict[str, Any]:
    return {
        "name": "dangling",
        "nodes": [{"id": "fq", "type": "input_fastq", "params": {"reads": "/data/a.fq"}}],
        "edges": [_link("fq", "reads", "gone", "reads")],
    }


def _write_checkpoint(workspace: Path, run_id: str) -> None:
    checkpoint = workspace / "checkpoints" / "after_qc.json"
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    checkpoint.write_text(json.dumps({"version": "1.0", "data": "qc-passed"}), encoding="utf-8")
    entry = {"checkpoint_name": "after_qc", "checkpoint_path": str(checkpoint), "run_id": run_id,
             "node_id": "qc", "node_type": "fastqc"}
    (workspace / "checkpoints" / "checkpoint_manifest.json").write_text(
        json.dumps({"version": "1.0", "latest_by_run_node": {f"{run_id}:qc": entry}}), encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_recovery_re_enqueues_only_pending_runs_the_check_accepts(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")
    _persist(store, "broken", "pending", _dangling())
    _persist(store, "unreadable", "pending", ["not", "a", "workflow"])
    _persist(store, "good", "pending", _valid())
    queue = RunQueue(executor=_ResumingExecutor(tmp_path, NodeRegistry.create_isolated()), store=store)

    summary = queue.recover()

    assert summary["requeued"] == ["good"]
    assert [run["run_id"] for run in queue.queue_state()["pending"]] == ["good"]
    broken = queue.get_run("broken")
    assert broken is not None and broken["status"] == "interrupted"
    stored = store.get("broken")
    assert stored["status"] == "interrupted"
    assert stored["finished_at"] is not None
    assert stored["metadata"]["recovery_refused"] == ["Edge references unknown target node 'gone'"]
    unreadable = store.get("unreadable")
    assert unreadable["status"] == "interrupted"
    assert unreadable["metadata"]["recovery_refused"][0].startswith("The stored workflow could not be checked")
    await queue.shutdown()
    store.close()


@pytest.mark.asyncio
async def test_recovery_does_not_resume_an_interrupted_run_the_check_refuses(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")
    _persist(store, "orphan", "running", _dangling())
    _write_checkpoint(tmp_path, "orphan")
    executor = _ResumingExecutor(tmp_path, NodeRegistry.create_isolated())
    queue = RunQueue(executor=executor, store=store)

    summary = queue.recover()

    assert summary["resumed"] == []
    assert queue.queue_state()["pending"] == []
    assert queue.get_run("orphan")["status"] == "interrupted"
    stored = store.get("orphan")
    assert stored["status"] == "interrupted"
    assert stored["finished_at"] is not None
    assert stored["metadata"]["recovery_refused"] == ["Edge references unknown target node 'gone'"]
    assert executor.calls == []
    await queue.shutdown()
    store.close()


@pytest.mark.asyncio
async def test_recovery_still_resumes_a_valid_interrupted_run(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")
    _persist(store, "orphan", "running", _valid())
    _write_checkpoint(tmp_path, "orphan")
    queue = RunQueue(executor=_ResumingExecutor(tmp_path, NodeRegistry.create_isolated()), store=store)

    summary = queue.recover()

    assert len(summary["resumed"]) == 1 and summary["resumed"][0].startswith("orphan_resume_")
    assert "recovery_refused" not in store.get("orphan")["metadata"]
    await queue.shutdown()
    store.close()
