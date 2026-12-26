"""Stop ends a step that only waits, wherever it stands, and what a step does besides waiting is not cut in two."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from bionodulo.execution.engine import scheduler
from bionodulo.execution.errors import NodeCancelledError
from bionodulo.execution.executor import WorkflowExecutor
from tests.execution.test_stored_results_keep_their_files import Policy, Step, edge, node, step, subgraph
from tests.support.builtin_registry import builtin_node_class
from tests.support.executor_doubles import StubRegistry, execution_settings

HOUR = 3600
FAR_AWAY = "2999-01-01T00:00:00Z"

# Every step of the app that waits by itself: for a clock, a file, a person, free resources, an answer from the network.
WAITING: dict[str, tuple[str, dict[str, Any]]] = {
    "sleep": ("sleep", {"seconds": HOUR}),
    "breakpoint": ("breakpoint", {"value": "x", "timeout": HOUR}),
    "wait_file": ("wait_for", {"condition": "file_exists", "path": "never.txt"}),
    "wait_file_rarely": ("wait_for", {"condition": "file_exists", "path": "never.txt", "poll_interval": HOUR}),
    "wait_file_gone": ("wait_for", {"condition": "file_not_exists", "path": "."}),
    "wait_time": ("wait_for", {"condition": "elapsed_time", "seconds": HOUR}),
    "delay": ("delay_wait", {"mode": "delay", "delay_seconds": HOUR}),
    "delay_until": ("delay_wait", {"mode": "until_time", "target_time": FAR_AWAY}),
    "delay_file": ("delay_wait", {"mode": "file_exists", "watch_path": "never.txt", "poll_interval": HOUR}),
    "delay_file_gone": ("delay_wait", {"mode": "file_not_exists", "watch_path": "."}),
    "delay_process": ("delay_wait", {"mode": "process_complete", "watch_path": "."}),
    "delay_url": ("delay_wait", {"mode": "poll_url", "poll_url": "https://example.org/ready"}),
    "resources": ("resource_monitor", {"input": "x", "min_free_memory_gb": 1e9, "max_wait_seconds": HOUR, "fail_on_insufficient": True}),
    "review": ("pause_resume", {"input": "x"}),
    # An address and no name, which would be looked up in the network.
    "http": ("http_request", {"url": "https://1.1.1.1/slow"}),
    "blast": ("ncbi_blast", {"query_sequence": "ACGTACGTACGT", "database": "nt", "email": "a@example.org"}),
    "interpro": ("interpro_scan", {"sequence": "MKTAYIAKQR", "email": "a@example.org"}),
    "clustal": ("ebi_clustal_omega", {"sequences": ">a\nMKTAYIAK\n>b\nMKTAYIAR\n>c\nMKTAYIAQ", "email": "a@example.org"}),
    "boltz": (
        "nim_boltz2_predict",
        {"polymers": json.dumps({"A": {"type": "protein", "sequence": "MKTAYIAKQR"}}), "api_key": "typed-for-a-test"},
    ),
}
CONTROL = ("foreach", "while_loop", "parallel_for", "try_catch", "sub_workflow")


async def _busy_service(self: Any, method: str, url: str, **_: Any) -> httpx.Response:
    """Takes every job and never finishes it."""
    if url.endswith("/slow"):
        await asyncio.Event().wait()
    if url.endswith("/ready"):
        raise httpx.ConnectError("not up yet")
    request = httpx.Request(method, url)
    if method == "POST" and "ebi.ac.uk" in url:
        return httpx.Response(200, text="JOB1", request=request)
    if method == "POST":
        return httpx.Response(200, text="RID = JOB1\nRTOE = 1\n", request=request)
    return httpx.Response(200, text="RUNNING" if "ebi.ac.uk" in url else "Status=WAITING", request=request)


async def _busy_model(self: Any, method: str, url: str, **_: Any) -> httpx.Response:
    return httpx.Response(202, json={"status": "pending"}, headers={"nvcf-reqid": "JOB1"}, request=httpx.Request(method, url))


@pytest.fixture(autouse=True)
def _services_that_never_finish(monkeypatch: pytest.MonkeyPatch) -> None:
    builtin_node_class("sleep")  # Loads the modules.
    monkeypatch.setattr(sys.modules["bionodulo.nodes.builtin.api.http"].APIHttpClient, "_dispatch", _busy_service)
    monkeypatch.setattr(sys.modules["bionodulo.nodes.builtin.nim_family.adapter"].NimClient, "_request", _busy_model)


def _executor(tmp_path: Path, **own: Any) -> WorkflowExecutor:
    names = {*(kind for kind, _ in WAITING.values()), *CONTROL}
    classes = {**{name: builtin_node_class(name) for name in names}, "say": step(lambda folder, **_: "said"), **own}
    return WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry(classes),
        settings=execution_settings(max_workers=64),
    )


def _waiting(tmp_path: Path, name: str, node_id: str | None = None) -> dict[str, Any]:
    kind, params = WAITING[name]
    places = {key: str(tmp_path / params[key]) for key in ("path", "watch_path") if key in params}
    return {"id": node_id or name, "type": kind, "params": {**params, **places}, "outputs": {}}


class Stopped:
    """A run that was stopped while its steps were at work, and how long it took to end."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.failed: list[dict[str, Any]] = []
        self.result: dict[str, Any] = {}
        self.took = 0.0

    def status(self, node_id: str) -> str:
        return str(self.result["node_results"][node_id]["status"])


async def _stop(
    executor: WorkflowExecutor,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    waits_for: Callable[[Stopped], bool],
    *,
    run_id: str = "run",
) -> Stopped:
    seen, cancel = Stopped(), asyncio.Event()

    def emit(event: str, data: dict[str, Any]) -> None:
        if event == "node_start":
            seen.started.append(str(data["node_id"]))
        if event == "node_error":
            seen.failed.append(data)

    run = asyncio.create_task(
        executor.execute(run_id, {"nodes": nodes, "edges": edges}, cancel_event=cancel, emit=emit)
    )
    async with asyncio.timeout(60):
        while not waits_for(seen):
            assert not run.done(), run.result()
            await asyncio.sleep(0.01)
    # From the start of a step to its wait: it reads the disk in a worker thread first.
    await asyncio.sleep(0.5)
    assert not run.done(), run.result()
    pressed = time.monotonic()
    cancel.set()
    seen.result = await asyncio.wait_for(run, 60)
    seen.took = time.monotonic() - pressed
    return seen


def _all_begun(names: list[str]) -> Callable[[Stopped], bool]:
    return lambda seen: set(names) <= set(seen.started)


@pytest.mark.asyncio
async def test_stop_ends_every_step_that_waits(tmp_path: Path) -> None:
    seen = await _stop(_executor(tmp_path), [_waiting(tmp_path, name) for name in WAITING], [], _all_begun(list(WAITING)))

    assert seen.result["status"] == seen.result["metadata"]["status"] == "cancelled"
    assert {name: seen.status(name) for name in WAITING} == dict.fromkeys(WAITING, "cancelled")
    assert seen.failed == []
    # The request for a review is taken back: nobody finds it open afterwards.
    (request,) = (tmp_path / "pause_requests").glob("*.json")
    assert json.loads(request.read_text(encoding="utf-8"))["status"] == "cancelled"


@pytest.mark.asyncio
async def test_stop_answers_within_two_seconds(tmp_path: Path) -> None:
    took = []
    for attempt in range(3):  # A busy machine may be slow once.
        nodes = [_waiting(tmp_path, "sleep"), _waiting(tmp_path, "wait_file")]
        seen = await _stop(_executor(tmp_path), nodes, [], _all_begun(["sleep", "wait_file"]), run_id=f"run-{attempt}")
        took.append(seen.took)
        if seen.took < 2:
            break
    assert min(took) < 2


def _in_a_body(kind: str, tmp_path: Path, name: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    """The waiting step *name* in the body of a control node of *kind*, and the id of that control node."""
    inner, control = _waiting(tmp_path, name), f"{kind}-{name}"
    if kind == "foreach":
        params: dict[str, Any] = {"items": ["a", "b"], "stop_on_error": False}
        links = [edge(control, name, "value", "iteration"), edge(name, control, "body_result", "value")]
    elif kind == "while_loop":
        params = {"value": 1, "condition": True, "max_iterations": 5}
        links = [edge(control, name, "value", "iteration"), edge(name, control, "_body_result", "value")]
    elif kind == "parallel_for":
        params = {"items": ["a", "b", "c"], "chunk_size": 1, "max_concurrency": 2}
        links = [edge(control, name, "value", "iteration"), edge(name, control, "_parallel_results", "value")]
    else:
        params = {"try_input": "x", "max_retries": 2, "retry_delay": 0}
        links = [edge(control, name, "value", "try"), edge(name, control, "_try_result", "value")]
        handler = f"handler-{name}"
        links += [edge(control, handler, "value", "catch"), edge(handler, control, "_catch_result")]
        return [
            {"id": control, "type": "try_catch", "params": params, "outputs": {}}, inner, node(handler, "say"),
        ], links, control  # fmt: skip
    return [{"id": control, "type": kind, "params": params, "outputs": {}}, inner], links, control


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["foreach", "while_loop", "parallel_for", "try_catch"])
async def test_stop_ends_every_waiting_step_in_a_body(tmp_path: Path, kind: str) -> None:
    nodes, edges, controls = [], [], []
    for name in WAITING:
        its_nodes, its_edges, control = _in_a_body(kind, tmp_path, name)
        nodes += its_nodes
        edges += its_edges
        controls.append(control)

    seen = await _stop(_executor(tmp_path), nodes, edges, _all_begun(list(WAITING)))

    assert seen.result["status"] == "cancelled"
    assert {control: seen.status(control) for control in controls} == dict.fromkeys(controls, "cancelled")
    # Neither a failed pass, nor a failure to try again or to handle.
    assert seen.failed == []
    assert not [name for name in seen.started if name.startswith("handler")]
    begun = [name for name in seen.started if name in WAITING]
    assert len(begun) == len(WAITING) * (2 if kind == "parallel_for" else 1)


@pytest.mark.asyncio
async def test_stop_ends_a_wait_in_a_catch_branch(tmp_path: Path) -> None:
    def broken(folder: Path, **_: Any) -> str:
        raise RuntimeError("no such sample")

    guard = {"id": "guard", "type": "try_catch", "params": {"try_input": "x"}, "outputs": {}}
    links = [
        edge("guard", "broken", "value", "try"), edge("broken", "guard", "_try_result"),
        edge("guard", "sleep", "value", "catch"), edge("sleep", "guard", "_catch_result", "value"),
    ]  # fmt: skip
    nodes = [guard, node("broken"), _waiting(tmp_path, "sleep")]
    seen = await _stop(_executor(tmp_path, broken=step(broken)), nodes, links, _all_begun(["sleep"]))

    assert (seen.result["status"], seen.status("guard")) == ("cancelled", "cancelled")


@pytest.mark.asyncio
async def test_stop_ends_every_waiting_step_in_a_group_and_a_group_in_a_loop(tmp_path: Path) -> None:
    group = subgraph("group", [subgraph("deeper", [_waiting(tmp_path, name) for name in WAITING], [])], [])
    loop = {"id": "loop", "type": "foreach", "params": {"items": ["a", "b"]}, "outputs": {}}
    looped = subgraph("looped", [_waiting(tmp_path, "sleep", "in_loop")], [])
    looped["params"]["input_ports"] = [{"name": "value", "innerNodeId": "in_loop", "innerSlot": "value"}]
    links = [edge("loop", "looped", "value", "iteration")]

    seen = await _stop(_executor(tmp_path), [group, loop, looped], links, _all_begun([*WAITING, "in_loop"]))

    assert seen.result["status"] == "cancelled"
    assert (seen.status("group"), seen.status("loop")) == ("cancelled", "cancelled")
    assert seen.failed == []


@pytest.mark.asyncio
async def test_stop_ends_every_waiting_step_in_a_sub_workflow(tmp_path: Path) -> None:
    (tmp_path / "workflows").mkdir()
    inner = {"name": "Inner", "nodes": [_waiting(tmp_path, name) for name in WAITING], "edges": []}
    (tmp_path / "workflows" / "inner.json").write_text(json.dumps(inner), encoding="utf-8")
    sub = {"id": "sub", "type": "sub_workflow", "params": {"workflow_path": "inner"}, "outputs": {}}

    seen = await _stop(_executor(tmp_path), [sub], [], _all_begun(list(WAITING)))

    assert (seen.result["status"], seen.status("sub")) == ("cancelled", "cancelled")
    # The run inside ended in good order: its record says how, and names every step.
    (record,) = (tmp_path / "runs").glob("*_sub_sub/run_metadata.json")
    written = json.loads(record.read_text(encoding="utf-8"))
    assert written["status"] == "cancelled"
    assert {name: written["nodes"][name]["status"] for name in WAITING} == dict.fromkeys(WAITING, "cancelled")


@pytest.mark.asyncio
async def test_finished_steps_are_kept_and_the_stopped_one_has_no_result(tmp_path: Path) -> None:
    class Half(Step):
        """Writes a file, waits, and writes the rest."""

        whole = False

        async def run(self, context: Any, **_: Any) -> dict[str, Any]:
            result = context.node_dir / "result.txt"
            result.write_text("half", encoding="utf-8")
            if not type(self).whole:
                await asyncio.sleep(HOUR)
            result.write_text("whole", encoding="utf-8")
            return {"outputs": {"out": str(result)}}

    nodes, links = [node("say"), node("half", "half"), node("after", "say")], [edge("say", "half"), edge("half", "after")]
    executor = _executor(tmp_path, half=Half)
    seen = await _stop(executor, nodes, links, _all_begun(["half"]))
    assert {name: seen.status(name) for name in ("say", "half", "after")} == {
        "say": "completed", "half": "cancelled", "after": "skipped_cancelled",
    }  # fmt: skip
    assert "half" not in seen.result["outputs"]

    Half.whole = True
    again = await executor.execute("again", {"nodes": nodes, "edges": links})
    assert again["status"] == "completed"
    assert again["node_results"]["say"]["status"] == "cached"
    assert again["node_results"]["half"]["status"] == "completed"
    assert Path(again["outputs"]["half"]["out"]).read_text(encoding="utf-8") == "whole"


async def _as_it_is(work: Any) -> Any:
    return await work


async def _with_a_limit(work: Any) -> Any:
    return await asyncio.wait_for(work, HOUR)  # Python 3.11 runs *work* in a task of its own.


@pytest.mark.asyncio
@pytest.mark.parametrize("waits", [_as_it_is, _with_a_limit])
async def test_a_step_is_not_left_while_its_thread_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, waits: Callable[[Any], Any]
) -> None:
    monkeypatch.setattr(scheduler, "WAIT_GRACE_SECONDS", 0.05)
    go_on, done = threading.Event(), []

    class Works(Step):
        async def run(self, context: Any, **_: Any) -> dict[str, Any]:
            def write() -> None:
                go_on.wait(30)
                done.append("written")

            await waits(asyncio.to_thread(write))
            await waits(asyncio.sleep(HOUR))
            return {"outputs": {"out": "never"}}

    asyncio.get_running_loop().call_later(1.5, go_on.set)
    seen = await _stop(_executor(tmp_path, works=Works), [node("works")], [], _all_begun(["works"]))

    assert done == ["written"]  # And only then was the wait behind it ended.
    assert (seen.result["status"], seen.status("works")) == ("cancelled", "cancelled")


@pytest.mark.asyncio
async def test_stop_ends_a_step_whose_own_time_limit_runs_out_with_the_grace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scheduler, "WAIT_GRACE_SECONDS", 0.05)
    tidied: list[str] = []

    class Polls(Step):
        async def run(self, context: Any, **_: Any) -> dict[str, Any]:
            while True:
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(0.05):
                        try:
                            await asyncio.sleep(HOUR)
                        finally:
                            if not tidied:  # The first time it is at this when the grace ends.
                                await context.cancel_event.wait()
                                await asyncio.sleep(0.3)
                            tidied.append("tidied")

    seen = await _stop(_executor(tmp_path, polls=Polls), [node("polls")], [], _all_begun(["polls"]))

    assert len(tidied) > 1  # The limit was no stop: the step went on after it.
    assert (seen.result["status"], seen.status("polls")) == ("cancelled", "cancelled")


@pytest.mark.asyncio
async def test_a_stop_is_not_lost_when_the_answer_comes_in_the_same_moment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scheduler, "WAIT_GRACE_SECONDS", 0.05)
    stop, answer = asyncio.Event(), asyncio.Event()

    async def polls() -> None:
        await asyncio.wait_for(answer.wait(), HOUR)  # Python 3.11 gives the answer and forgets the cancel.
        await asyncio.sleep(HOUR)

    def answers_now() -> bool:  # Asked right before the step is broken off.
        answer.set()
        return False

    asyncio.get_running_loop().call_later(0.05, stop.set)
    with pytest.raises(NodeCancelledError):
        async with asyncio.timeout(20):
            await scheduler.until_stopped(polls(), stop, starts_programs=answers_now, name="polls")


@pytest.mark.asyncio
async def test_commands_beside_each_other_are_ended_and_not_abandoned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scheduler, "WAIT_GRACE_SECONDS", 0.0)
    ended: list[str] = []

    async def slow_to_end(**given: Any) -> dict[str, Any]:
        await given["cancel_event"].wait()
        await asyncio.sleep(0.3)  # Longer than the grace: a program that takes its time.
        ended.append("command")
        raise RuntimeError("ended by the stop")

    monkeypatch.setattr("bionodulo.execution.engine.context.run_subprocess", slow_to_end)

    class Two(Step):
        async def run(self, context: Any, **_: Any) -> dict[str, Any]:
            await asyncio.gather(*(context.run_command(["tool"]) for _ in range(2)), return_exceptions=True)
            await asyncio.sleep(HOUR)
            return {"outputs": {"out": "never"}}

    seen = await _stop(_executor(tmp_path, two=Two), [node("two")], [], _all_begun(["two"]))

    assert ended == ["command", "command"]
    assert (seen.result["status"], seen.status("two")) == ("cancelled", "cancelled")


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["error", "value"])
async def test_what_a_step_makes_of_being_broken_off_does_not_count(tmp_path: Path, answer: str) -> None:
    class Hides(Step):
        async def run(self, context: Any, **_: Any) -> dict[str, Any]:
            try:
                await asyncio.sleep(HOUR)
            except BaseException as exc:
                if answer == "error":
                    raise RuntimeError("the wait went wrong") from exc
            return {"outputs": {"out": "half"}}

    seen = await _stop(_executor(tmp_path, hides=Hides), [node("hides")], [], _all_begun(["hides"]))

    assert (seen.result["status"], seen.status("hides")) == ("cancelled", "cancelled")
    assert seen.failed == []


@pytest.mark.asyncio
async def test_stop_ends_the_pause_before_another_attempt(tmp_path: Path) -> None:
    def broken(folder: Path, **_: Any) -> str:
        raise RuntimeError("not today")

    class Patient(Policy):
        targets = ("broken",)

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            result = super().run(context)
            context.run_metadata["retry_policies"][-1]["delay_seconds"] = HOUR
            return result

    executor = _executor(tmp_path, policy=Patient, broken=step(broken))
    seen = await _stop(executor, [node("policy"), node("broken")], [edge("policy", "broken")], _all_begun(["broken"]))

    assert (seen.result["status"], seen.status("broken")) == ("cancelled", "cancelled")


@pytest.mark.asyncio
async def test_a_step_broken_off_with_its_run_puts_things_in_order_undisturbed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scheduler, "WAIT_GRACE_SECONDS", 0.05)
    told: list[str] = []

    class Tidy(Step):
        async def run(self, context: Any, **_: Any) -> dict[str, Any]:
            try:
                told.append("began")
                await asyncio.sleep(HOUR)
            finally:
                await asyncio.sleep(0.4)  # Longer than the grace, which began with the same stop.
                told.append("tidied")
            return {"outputs": {"out": "never"}}

    run = asyncio.create_task(_executor(tmp_path, tidy=Tidy).execute("run", {"nodes": [node("tidy")], "edges": []}))
    async with asyncio.timeout(60):
        while not told:
            await asyncio.sleep(0.01)
    run.cancel()  # What the queue does when the app closes.
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(run, 20)
    assert told == ["began", "tidied"]


@pytest.mark.parametrize(("kind", "limit"), [("wait_for", "timeout"), ("delay_wait", "max_wait")])
def test_the_step_says_what_no_time_limit_means(kind: str, limit: str) -> None:
    text = builtin_node_class(kind).INPUT_TYPES()["optional"][limit][1]["description"]
    assert "Empty or 0 sets no limit" in text and "the run is stopped" in text
