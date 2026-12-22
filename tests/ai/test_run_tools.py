"""Assistant tools that start, follow and explain runs, and keep the event loop free.

A run the assistant starts (with the code tools on; with them off it proposes
the run, tests/ai/test_assistant_run_proposal.py) goes through the run queue
like the Run button, so it shows in the queue and outlives the chat turn.
Tools that block run in a worker thread, so one slow tool cannot stall the
server.
"""
from __future__ import annotations

import asyncio
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.ai import tools
from bionodulo.ai.assistant import chat_with_tools
from bionodulo.ai.runtime import ModelTurn, run_turn
from bionodulo.ai.tool_types import ToolDefinition
from bionodulo.ai.tools import ToolContext, aexecute_tool
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue


class _DoneNode:
    RETURN_NAMES = ("done",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {}, "optional": {"fixed": ("BOOLEAN", {"default": False})}, "hidden": {}}

    async def run(self, context=None, fixed=False, **_):
        if not fixed:
            raise RuntimeError("node needs the 'fixed' flag")
        return {"outputs": {"done": "ok"}}


class _Registry:
    def get(self, node_type: str):
        return {"flaky": _DoneNode}.get(node_type)

    def object_info(self, node_type=None):
        data = {"flaky": {"display_name": "Flaky", "category": "Test", "return_names": ["done"]}}
        return data if node_type is None else data.get(node_type)


def _workflow(fixed: bool = False) -> dict[str, Any]:
    return {"id": "wf-assistant", "name": "Assistant test", "edges": [],
            "nodes": [{"id": "n1", "type": "flaky", "params": {"fixed": fixed}}]}


#: The setting that lets the assistant start runs itself (bionodulo.ai.allowCodeTools), switched on.
CODE_TOOLS_ON = SimpleNamespace(get=lambda key, default=None: True if key == tools.ALLOW_CODE_TOOLS_SETTING else default)


async def _settled(queue: RunQueue, run_id: str) -> dict[str, Any]:
    for _ in range(500):
        record = queue.get_run(run_id)
        if record and record["status"] not in {"pending", "running"}:
            return record
        await asyncio.sleep(0.01)
    raise AssertionError(f"run {run_id} did not finish")


# --- run_workflow --------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_workflow_queues_the_run_and_returns_at_once(tmp_path: Path) -> None:
    release = asyncio.Event()

    class HeldNode(_DoneNode):
        async def run(self, context=None, fixed=False, **_):
            await release.wait()
            return await super().run(context=context, fixed=fixed)

    class HeldRegistry(_Registry):
        def get(self, node_type: str):
            return {"flaky": HeldNode}.get(node_type)

    registry = HeldRegistry()
    queue = RunQueue(executor=WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry))
    ctx = ToolContext(workflow=_workflow(fixed=True), registry=registry, run_queue=queue, settings_manager=CODE_TOOLS_ON)
    try:
        # The run cannot finish before it is released below, so a tool that
        # waited for it would run into this limit.
        result = await asyncio.wait_for(aexecute_tool("run_workflow", {}, ctx), 30)
        assert result["status"] == "ok", result
        run_id = result["result"]["run_id"]
        assert result["result"]["status"] == "queued"
        assert run_id.startswith("Assistant_test_")
        # Visible to the run list exactly like a run from the editor, with
        # the workflow id the editor paints results by.
        listed = {run["run_id"]: run for run in queue.list_runs()} | {
            run["run_id"]: run for run in queue.list_history()}
        assert listed[run_id]["workflow_id"] == "wf-assistant"
        assert listed[run_id]["workflow_name"] == "Assistant test"
        release.set()
        record = await _settled(queue, run_id)
        assert record["status"] == "completed"
        status = await aexecute_tool("get_run_status", {"run_id": run_id}, ctx)
        assert status["result"]["run_status"] == "completed"
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
async def test_run_workflow_refuses_an_invalid_graph_without_queueing(tmp_path: Path) -> None:
    submitted: list[Any] = []

    async def submit(**kwargs: Any) -> str:
        submitted.append(kwargs)
        return "never"

    workflow = {"id": "wf", "nodes": [{"id": "n1", "type": "does_not_exist"}], "edges": []}
    queue = SimpleNamespace(submit=submit)
    # With the code tools on, validation answers, as it does for a run from the editor.
    ctx = ToolContext(workflow=workflow, registry=_Registry(), run_queue=queue, settings_manager=CODE_TOOLS_ON)

    result = await aexecute_tool("run_workflow", {}, ctx)

    assert result["status"] == "error"
    assert "validation_errors" in result["result"]
    # The same check and the same errors by node as POST /api/runs.
    assert result["result"]["node_errors"] == {
        "n1": [{"code": "unregistered_type", "message": "Node 'n1' uses unregistered type 'does_not_exist'"}]
    }
    assert submitted == []

    # With them off (the default), nothing is queued either way: a type the app does not have is
    # named on the proposal as what the check cannot read, and the person's own Run validates.
    result = await aexecute_tool("run_workflow", {}, ToolContext(workflow=workflow, registry=_Registry(), run_queue=queue))

    assert result["status"] == "ok" and result["result"]["status"] == "awaiting_user"
    assert result["result"]["proposal"]["unreadable"] == ["node 'n1': 'does_not_exist' is not a node type this app has"]
    assert submitted == []


@pytest.mark.asyncio
async def test_run_workflow_without_a_queue_reports_it() -> None:
    result = await aexecute_tool("run_workflow", {}, ToolContext(workflow=_workflow(), registry=_Registry()))
    assert result["status"] == "error"
    assert "run queue" in result["error"]


@pytest.mark.asyncio
async def test_assistant_queues_reads_the_failure_drafts_the_fix_and_queues_it_once_applied(
    tmp_path: Path, monkeypatch,
) -> None:
    """The debug loop with a scripted model and the code tools on: queue, explain the failure,
    draft the fix, and queue again only after the user applied the fix."""
    registry = _Registry()
    queue = RunQueue(executor=WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry))
    run_ids: list[str] = []
    script: list[Any] = []
    reply = ""

    def _call(name: str, args: dict[str, Any]) -> SimpleNamespace:
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[
            SimpleNamespace(id=f"c{len(script)}_{name}", type="function",
                            function=SimpleNamespace(name=name, arguments=json.dumps(args))),
        ]))])

    async def fake_acompletion(**kwargs: Any) -> SimpleNamespace:
        last = kwargs["messages"][-1]
        if last.get("role") == "tool" and last.get("name") == "run_workflow":
            outcome = json.loads(last["content"])
            if outcome["status"] == "ok":
                run_ids.append(outcome["result"]["run_id"])
                # The user comes back once the queued run has finished.
                await _settled(queue, run_ids[-1])
        if script:
            name, args = script.pop(0)()
            return _call(name, args)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply, tool_calls=[]))])

    async def chat(workflow: dict[str, Any]) -> Any:
        return await chat_with_tools(
            "Make this workflow run successfully.", workflow=workflow, history=[], workflow_id="wf-assistant",
            registry=registry, run_queue=queue, settings=SimpleNamespace(project_root=tmp_path), api_key="sk-test",
            settings_manager=CODE_TOOLS_ON,
        )

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_acompletion))
    try:
        script[:] = [
            lambda: ("run_workflow", {}),
            lambda: ("explain_last_failure", {}),
            lambda: ("update_node", {"node_id": "n1", "params": {"fixed": True}}),
            lambda: ("run_workflow", {}),
        ]
        reply = "I drafted the fix; apply it and I will run the workflow again."
        drafted = await chat(_workflow())
        # The user reviews and applies the proposal; the next request brings it.
        script[:] = [
            lambda: ("run_workflow", {}),
            lambda: ("get_run_status", {"run_id": run_ids[-1]}),
        ]
        reply = "The applied fix ran and the run completed."
        applied = await chat(drafted.proposed_workflow)
    finally:
        await queue.shutdown()

    first = [step for step in drafted.steps if step.type == "tool_result"]
    explained = next(step.result["result"] for step in first if step.name == "explain_last_failure")
    assert explained["run_id"] == run_ids[0]
    assert explained["run_status"] == "failed"
    assert explained["failing_node"]["id"] == "n1"
    assert "fixed" in explained["failing_node"]["error"]
    refused = [step for step in first if step.name == "run_workflow"][-1]
    assert refused.status == "error"
    assert "not applied" in refused.result["error"]
    assert drafted.proposed_workflow is not None
    assert drafted.proposed_workflow["nodes"][0]["params"]["fixed"] is True

    second = {step.name: step.result for step in applied.steps if step.type == "tool_result"}
    assert second["get_run_status"]["result"]["run_status"] == "completed"
    assert len(run_ids) == 2
    assert applied.reply == "The applied fix ran and the run completed."


# --- explain_last_failure --------------------------------------------------------


class _FakeQueue:
    def __init__(self, history: list[dict[str, Any]], records: dict[str, dict[str, Any]],
                 active: list[dict[str, Any]] | None = None) -> None:
        self._history = history
        self._records = records
        self._active = active or []

    def list_runs(self) -> list[dict[str, Any]]:
        return list(self._active)

    def list_history(self) -> list[dict[str, Any]]:
        return list(self._history)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        return self._records.get(run_id)


@pytest.mark.asyncio
async def test_explain_last_failure_returns_the_node_error_and_log_tail(tmp_path: Path) -> None:
    node_dir = tmp_path / "runs" / "r2" / "align"
    node_dir.mkdir(parents=True)
    (node_dir / "stdout.log").write_text("indexing reference\n", encoding="utf-8")
    (node_dir / "stderr.log").write_text("bwa: reference.fa.bwt not found\n", encoding="utf-8")
    queue = _FakeQueue(
        history=[
            {"run_id": "r3", "workflow_name": "Newest", "status": "completed", "node_statuses": []},
            {"run_id": "r2", "workflow_name": "Alignment", "status": "failed",
             "node_statuses": [{"node_id": "align", "status": "failed", "error": "exit 1"}]},
            {"run_id": "r1", "workflow_name": "Older", "status": "failed", "node_statuses": []},
        ],
        records={"r2": {"run_id": "r2", "status": "failed", "result": {
            "status": "failed",
            "node_results": {
                "fetch": {"status": "completed"},
                "align": {"status": "failed", "error": "bwa exited with code 1", "command": "bwa mem ref.fa"},
            },
        }}},
    )
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path), run_queue=queue)

    result = await aexecute_tool("explain_last_failure", {}, ctx)

    assert result["status"] == "ok", result
    explained = result["result"]
    assert explained["run_id"] == "r2"
    assert explained["workflow_name"] == "Alignment"
    assert explained["run_status"] == "failed"
    assert explained["failing_node"] == {"id": "align", "error": "bwa exited with code 1", "command": "bwa mem ref.fa"}
    assert any("reference.fa.bwt not found" in line for line in explained["log_tail"])
    assert any("indexing reference" in line for line in explained["log_tail"])


@pytest.mark.asyncio
async def test_explain_last_failure_reads_cancelled_and_queue_level_failures(tmp_path: Path) -> None:
    queue = _FakeQueue(
        history=[{"run_id": "r9", "workflow_name": "Stopped", "status": "interrupted",
                  "node_statuses": [{"node_id": "slow", "status": "failed", "error": "terminated"}]}],
        records={"r9": {"run_id": "r9", "status": "interrupted",
                        "result": {"status": "failed", "error": "executor crashed"}}},
    )
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path), run_queue=queue)

    result = await aexecute_tool("explain_last_failure", {}, ctx)

    # The run failed; the tool did not.
    assert result["status"] == "ok", result
    explained = result["result"]
    assert explained["run_status"] == "interrupted"
    assert explained["run_error"] == "executor crashed"
    assert explained["failing_node"]["id"] == "slow"
    assert explained["log_tail"] == []


@pytest.mark.asyncio
async def test_explain_last_failure_sees_a_stopped_run_that_is_still_winding_down(tmp_path: Path) -> None:
    queue = _FakeQueue(
        history=[{"run_id": "old", "workflow_name": "Older", "status": "failed", "node_statuses": []}],
        records={"stopped": {"run_id": "stopped", "status": "cancelled", "result": None}},
        active=[{"run_id": "stopped", "workflow_name": "Long", "status": "cancelled", "node_statuses": []}],
    )
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path), run_queue=queue)

    result = await aexecute_tool("explain_last_failure", {}, ctx)

    assert result["result"]["run_id"] == "stopped"
    assert result["result"]["run_status"] == "cancelled"
    assert result["result"]["failing_node"] is None


@pytest.mark.asyncio
async def test_explain_last_failure_without_failures_or_queue() -> None:
    clean = ToolContext(workflow={}, run_queue=_FakeQueue(
        history=[{"run_id": "r1", "status": "completed"}], records={}))
    result = await aexecute_tool("explain_last_failure", {}, clean)
    assert result["status"] == "ok"
    assert result["result"]["failed_run"] is None

    missing = await aexecute_tool("explain_last_failure", {}, ToolContext(workflow={}))
    assert missing["status"] == "error"


# --- get_run_status ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_run_is_a_successful_status_answer_without_the_workflow() -> None:
    from bionodulo.ai.runtime import tool_failed

    record = {
        "run_id": "r7", "status": "failed", "workflow_id": "wf", "workflow_name": "Alignment",
        "created_at": 100.0, "started_at": 101.0, "finished_at": 130.5,
        "workflow": {"nodes": [{"id": "align", "type": "bwa_mem", "params": {"reference": "ref.fa"}}]},
        "node_statuses": [
            {"node_id": "fetch", "status": "completed", "type": "input_file"},
            {"node_id": "align", "status": "failed", "type": "bwa_mem", "error": "bwa exited with code 1"},
        ],
        "result": {
            "status": "failed",
            "error": "Node align failed",
            "node_results": {"align": {"status": "failed", "outputs": {"bam": "/very/large/output"}}},
            "metadata": {"nodes": {
                "fetch": {"status": "completed", "started_at": 101.0, "finished_at": 101.25},
                "align": {"status": "failed", "started_at": 101.25, "finished_at": 130.5},
            }},
        },
    }
    ctx = ToolContext(workflow={}, run_queue=_FakeQueue(history=[], records={"r7": record}))

    answer = await aexecute_tool("get_run_status", {"run_id": "r7"}, ctx)

    assert answer["status"] == "ok", answer
    assert tool_failed(answer) is False
    assert answer["result"] == {
        "run_id": "r7", "workflow_id": "wf", "workflow_name": "Alignment",
        "run_status": "failed", "run_error": "Node align failed",
        "created_at": 100.0, "started_at": 101.0, "finished_at": 130.5,
        "node_statuses": [
            {"node_id": "fetch", "status": "completed", "type": "input_file", "seconds": 0.25},
            {"node_id": "align", "status": "failed", "type": "bwa_mem", "error": "bwa exited with code 1",
             "seconds": 29.25},
        ],
    }


@pytest.mark.asyncio
async def test_run_status_of_an_unknown_run_is_a_tool_error() -> None:
    ctx = ToolContext(workflow={}, run_queue=_FakeQueue(history=[], records={}))

    answer = await aexecute_tool("get_run_status", {"run_id": "nope"}, ctx)

    assert answer["status"] == "error"
    assert "not found" in answer["error"]


# --- get_dependency_report ---------------------------------------------------------


@pytest.mark.asyncio
async def test_dependency_report_works_inside_a_running_event_loop(tmp_path: Path) -> None:
    from bionodulo.nodes.registry import NodeRegistry

    asyncio.get_running_loop()  # the chat calls tools from inside the server's loop
    workflow = {"id": "wf", "nodes": [{"id": "n1", "type": "definitely_not_a_node"}], "edges": []}
    ctx = ToolContext(workflow=workflow, registry=NodeRegistry.create_isolated(),
                      settings=SimpleNamespace(project_root=tmp_path))

    result = await aexecute_tool("get_dependency_report", {}, ctx)

    assert result["status"] == "ok", result
    report = result["result"]
    assert [node["node_type"] for node in report["missing_nodes"]] == ["definitely_not_a_node"]
    assert "asyncio.run" not in json.dumps(report)


# --- keeping the event loop free -----------------------------------------------------


@pytest.mark.asyncio
async def test_a_blocking_tool_times_out_while_other_requests_are_served(monkeypatch) -> None:
    release, returned = threading.Event(), threading.Event()

    def blocking_tool(ctx: ToolContext, **_: Any) -> dict[str, Any]:
        release.wait(30)
        returned.set()
        return {"done": True}

    sleeper = ToolDefinition("blocking_probe", "Sleeps", [], blocking_tool)
    monkeypatch.setitem(tools._TOOLS_BY_NAME, "blocking_probe", sleeper)
    ctx = ToolContext(workflow={})
    rounds = 0

    async def model(_messages: Any, _on_text: Any) -> ModelTurn:
        nonlocal rounds
        rounds += 1
        if rounds == 1:
            return ModelTurn("", [{"id": "c1", "name": "blocking_probe", "arguments": {}}])
        return ModelTurn("done")

    ticks = 0

    async def other_request() -> None:
        nonlocal ticks
        for _ in range(10):
            await asyncio.sleep(0.02)
            ticks += 1

    turn, _ = await asyncio.gather(
        run_turn(messages=[], model=model, execute=lambda name, args: aexecute_tool(name, args, ctx),
                 allowed_tools={"blocking_probe"}, truncate=lambda text: text, tool_timeout=0.2),
        other_request(),
    )
    waited_for_the_thread = returned.is_set()
    release.set()

    result = next(step for step in turn.steps if step.type == "tool_result")
    assert result.status == "error"
    assert "timed out" in result.result["error"]
    assert ticks == 10
    assert not waited_for_the_thread
    assert turn.reply == "done"


@pytest.mark.asyncio
async def test_sync_tools_run_off_the_event_loop_thread(monkeypatch) -> None:
    import threading

    seen: list[str] = []

    def probe(ctx: ToolContext, **_: Any) -> dict[str, Any]:
        seen.append(threading.current_thread().name)
        return {"ok": True}

    monkeypatch.setitem(tools._TOOLS_BY_NAME, "thread_probe", ToolDefinition("thread_probe", "Probe", [], probe))

    result = await aexecute_tool("thread_probe", {}, ToolContext(workflow={}))

    assert result["status"] == "ok"
    assert seen and seen[0] != threading.current_thread().name


# --- download_dataset ---------------------------------------------------------------


class _Stream:
    def __init__(self, size: int) -> None:
        self._size = size

    async def __aenter__(self) -> _Stream:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False

    def raise_for_status(self) -> None:
        return None

    async def aiter_bytes(self, chunk_size: int):
        remaining = self._size
        while remaining > 0:
            step = min(chunk_size, remaining)
            remaining -= step
            yield b"x" * step


class _FakeClient:
    sizes: dict[str, int] = {}
    portal_rows = ""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> _FakeClient:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False

    def stream(self, method: str, url: str) -> _Stream:
        return _Stream(self.sizes[url])

    async def get(self, url: str) -> SimpleNamespace:
        return SimpleNamespace(text=self.portal_rows, raise_for_status=lambda: None)


@pytest.fixture
def fake_downloads(monkeypatch):
    import httpx

    from bionodulo.core import netguard

    async def allow(url: str) -> None:
        return None

    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)
    monkeypatch.setattr(netguard, "assert_safe_url_async", allow)
    monkeypatch.setattr(netguard, "safe_request_event_hook", lambda: None)
    _FakeClient.portal_rows = (
        "run_accession\tfastq_ftp\n"
        "SRR000001\tftp.sra.ebi.ac.uk/vol1/SRR000001_1.fastq.gz;ftp.sra.ebi.ac.uk/vol1/SRR000001_2.fastq.gz\n"
    )
    return _FakeClient


@pytest.mark.asyncio
async def test_download_dataset_numbers_dest_name_for_paired_files(tmp_path: Path, fake_downloads) -> None:
    fake_downloads.sizes = {
        "https://ftp.sra.ebi.ac.uk/vol1/SRR000001_1.fastq.gz": 1000,
        "https://ftp.sra.ebi.ac.uk/vol1/SRR000001_2.fastq.gz": 1000,
    }
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    result = await aexecute_tool("download_dataset", {"source": "SRR000001", "dest_name": "sample.fastq.gz"}, ctx)

    assert result["status"] == "ok", result
    paths = [Path(item["path"]).name for item in result["result"]["downloaded"]]
    assert paths == ["sample_1.fastq.gz", "sample_2.fastq.gz"]
    assert (tmp_path / "data" / "sample_1.fastq.gz").stat().st_size == 1000
    assert (tmp_path / "data" / "sample_2.fastq.gz").stat().st_size == 1000


@pytest.mark.asyncio
async def test_download_dataset_budget_covers_every_file_of_an_accession(tmp_path: Path, fake_downloads) -> None:
    mib = 1024 * 1024
    fake_downloads.sizes = {
        "https://ftp.sra.ebi.ac.uk/vol1/SRR000001_1.fastq.gz": int(0.75 * mib),
        "https://ftp.sra.ebi.ac.uk/vol1/SRR000001_2.fastq.gz": int(0.75 * mib),
    }
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    result = await aexecute_tool("download_dataset", {"source": "SRR000001", "max_mb": 1}, ctx)

    first, second = result["result"]["downloaded"]
    assert first["bytes"] == int(0.75 * mib)
    assert "limit" in second["error"]
    assert not (tmp_path / "data" / "SRR000001_2.fastq.gz").exists()


@pytest.mark.asyncio
async def test_download_dataset_single_url_takes_dest_name_as_given(tmp_path: Path, fake_downloads) -> None:
    fake_downloads.sizes = {"https://zenodo.org/records/1/files/reads.fq": 10}
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    result = await aexecute_tool(
        "download_dataset", {"source": "https://zenodo.org/records/1/files/reads.fq", "dest_name": "mine.fq"}, ctx)

    assert result["status"] == "ok", result
    assert Path(result["result"]["downloaded"][0]["path"]).name == "mine.fq"

