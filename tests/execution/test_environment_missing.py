"""A step refused because the workflow's tools are not installed is refused once.

Under isolation ``always`` a step never takes its tool from the system PATH.
While the workflow's environment is not installed another attempt cannot help,
so no retry policy repeats the refusal, neither at the step itself nor at a
subgraph around it, and neither do the retries of a Try / Catch step. The dry run names such a step beforehand, unless the run
would replay its stored result.
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.environments import pixi
from bionodulo.environments.plan import (
    _manifest_text_for_plan,
    get_environment_plan_id,
    workflow_to_environment_plan,
)
from bionodulo.environments.store import get_env_dir
from bionodulo.execution.engine import context as context_module
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry

STARTED: list[str] = []


class _Step:
    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("ANY",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"value": ("ANY", {})}, "hidden": {}}


class Samtools(_Step):
    REQUIRED_CONDA_PACKAGES = ["samtools"]

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        await context.run_command(["samtools", "--version"])
        return {"outputs": {"out": context.node_id}}


class Bwa(_Step):
    REQUIRED_CONDA_PACKAGES = ["bwa"]

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        await context.run_command(["bwa"])
        return {"outputs": {"out": context.node_id}}


class Policy(_Step):
    """Asks for two more attempts of what reads from it, whatever the error, as the Retry node does."""

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        context.run_metadata.setdefault("retry_policies", []).append(
            {"node_id": context.node_id, "max_retries": 2, "retry_on": "all", "delay_seconds": 0}
        )
        return {"outputs": {"out": value}}


class Flaky(_Step):
    """Fails until it has been tried ``failures`` times."""

    failures = 1
    tried = 0

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        Flaky.tried += 1
        if Flaky.tried <= Flaky.failures:
            raise RuntimeError("temporary failure")
        return {"outputs": {"out": context.node_id}}


class Works(_Step):
    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        return {"outputs": {"out": context.node_id}}


class _Registry:
    """The steps above and the real loop and try/catch nodes."""

    STEPS: dict[str, type] = {
        "samtools": Samtools,
        "bwa": Bwa,
        "policy": Policy,
        "flaky": Flaky,
        "works": Works,
    }

    def __init__(self) -> None:
        self._real = NodeRegistry.create_isolated()

    def get(self, node_type: str) -> type | None:
        return self.STEPS.get(node_type) or self._real.get(node_type)


@pytest.fixture(autouse=True)
def _record_started_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    STARTED.clear()
    monkeypatch.setattr(Flaky, "tried", 0)
    monkeypatch.setattr(Flaky, "failures", 1)
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: Path("/opt/pixi"))

    async def started(*, node_id: str, **_: Any) -> dict[str, Any]:
        STARTED.append(node_id)
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(context_module, "run_subprocess", started)


def _node(node_id: str, node_type: str, inputs: dict[str, Any] | None = None, **fields: Any) -> dict[str, Any]:
    values = {name: {"value": value} for name, value in (inputs or {}).items()}
    return {"id": node_id, "type": node_type, "params": {}, "inputs": values, **fields}


def _edge(source: str, output: str, target: str, port: str = "value") -> dict[str, Any]:
    return {"from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


def _subgraph(node_id: str, *nodes: dict[str, Any], edges: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    inner = {"nodes": list(nodes), "edges": list(edges)}
    return {"id": node_id, "type": "subgraph", "params": {"workflow": inner, "input_ports": [], "output_ports": []}}


def _behind_policy(step: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": [_node("policy", "policy"), step], "edges": [_edge("policy", "out", step["id"])]}


def _executor(workspace: Path) -> WorkflowExecutor:
    settings = SimpleNamespace(
        execution=SimpleNamespace(max_workers=1, content_hashing="off", env_isolation="always"), api_secrets={}
    )
    return WorkflowExecutor(
        workspace_dir=workspace, cache_dir=workspace / "cache", registry=_Registry(), settings=settings
    )


def _refusal(workflow: dict[str, Any]) -> str:
    env_id = get_environment_plan_id(workflow_to_environment_plan(workflow, _Registry()))
    return (
        f"Environment isolation is set to always, but this workflow's environment {env_id} is not installed: "
        "the step's tool is not started from the system PATH. Install the workflow's tools and run it again."
    )


async def _run(
    workspace: Path, workflow: dict[str, Any], **options: Any
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    result = await _executor(workspace).execute(
        "run", workflow, options=options, emit=lambda event, data: events.append((event, data))
    )
    return result, events


def _retries(events: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [data["node_id"] for event, data in events if event == "node_retry"]


SORT = _node("sort", "samtools")
IN_A_SUBGRAPH = _subgraph("step", SORT)
IN_A_NESTED_SUBGRAPH = _subgraph("step", _subgraph("deeper", SORT))
IN_A_LOOP = _subgraph(
    "step", _node("loop", "foreach", {"items": ["a", "b"]}), SORT, edges=(_edge("loop", "iteration", "sort"),)
)


def _guarded(*catch: dict[str, Any], tried: dict[str, Any] = SORT) -> dict[str, Any]:
    """A subgraph with a Try / Catch step whose try branch is *tried*; *catch* is its catch branch."""
    edges = [_edge("guard", "try", tried["id"]), _edge(tried["id"], "out", "guard", "_try_result")]
    for node in catch:
        edges += [_edge("guard", "catch", node["id"]), _edge(node["id"], "out", "guard", "_catch_result")]
    return _subgraph("step", _node("guard", "try_catch", {"try_input": "x"}), tried, *catch, edges=tuple(edges))


@pytest.mark.asyncio
async def test_a_refused_step_is_not_tried_again(tmp_path: Path) -> None:
    workflow = _behind_policy(_node("step", "samtools"))

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "failed"
    assert _retries(events) == []
    failure = result["node_results"]["step"]
    assert failure["attempts"] == 1
    assert failure["error"] == f"Execution failed for step: {_refusal(workflow)}"
    assert failure["error_code"] == "environment_missing"
    assert STARTED == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "step, path",
    [
        (IN_A_SUBGRAPH, "sort: Execution failed for sort: "),
        (
            IN_A_NESTED_SUBGRAPH,
            "deeper: Execution failed for deeper: Subgraph 'deeper' failed: sort: Execution failed for sort: ",
        ),
        (IN_A_LOOP, "loop: Execution failed for loop: "),
    ],
    ids=["subgraph", "nested", "loop"],
)
async def test_a_subgraph_with_a_refused_step_is_not_tried_again(
    tmp_path: Path, step: dict[str, Any], path: str
) -> None:
    workflow = _behind_policy(step)

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "failed"
    assert _retries(events) == []
    failure = result["node_results"]["step"]
    assert failure["attempts"] == 1
    shown = f"{path}{_refusal(workflow)}"[:500]
    assert failure["error"] == f"Execution failed for step: Subgraph 'step' failed: {shown}"
    assert STARTED == []


MUTED_HANDLER = _node("rescue", "works", ui={"muted": True})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "guarded",
    [_guarded(MUTED_HANDLER), _guarded(_node("rescue", "bwa"))],
    ids=["handler cannot run", "handler is refused too"],
)
async def test_a_refusal_no_handler_deals_with_is_not_tried_again(tmp_path: Path, guarded: dict[str, Any]) -> None:
    workflow = _behind_policy(guarded)

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "failed"
    assert _refusal(workflow) in result["node_results"]["step"]["error"]
    assert _retries(events) == []


@pytest.mark.asyncio
async def test_a_refusal_the_try_catch_step_does_not_catch_is_not_tried_again(tmp_path: Path) -> None:
    guarded = _guarded(_node("rescue", "works"))
    guarded["params"]["workflow"]["nodes"][0]["inputs"]["catch_errors"] = {"value": "ValueError"}
    workflow = _behind_policy(guarded)

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "failed"
    assert _retries(events) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "guarded", [_guarded(_node("rescue", "works")), _guarded()], ids=["catch branch", "no catch branch"]
)
async def test_a_handled_refusal_lets_the_subgraph_complete(tmp_path: Path, guarded: dict[str, Any]) -> None:
    # A Try / Catch step without a catch branch hands the error on as its output.
    result, events = await _run(tmp_path, _behind_policy(guarded))

    assert result["status"] == "completed", result
    assert _retries(events) == []


@pytest.mark.asyncio
async def test_a_refused_handler_does_not_stop_the_retry_of_what_it_handles(tmp_path: Path) -> None:
    # The try branch fails once for a reason of its own; the next attempt needs no handler.
    guarded = _guarded(_node("rescue", "bwa"), tried=_node("fetch", "flaky"))

    result, events = await _run(tmp_path, _behind_policy(guarded))

    assert result["status"] == "completed", result
    assert _retries(events) == ["step"]


def _starts(events: list[tuple[str, dict[str, Any]]], node_id: str) -> int:
    return sum(event == "node_start" and data["node_id"] == node_id for event, data in events)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "catch, catch_errors, status",
    [((_node("rescue", "works"),), "", "completed"), ((), "", "completed"), ((), "ValueError", "failed")],
    ids=["catch branch", "no catch branch", "not caught"],
)
async def test_the_retries_of_a_try_catch_step_do_not_repeat_a_refusal(
    tmp_path: Path, catch: tuple[dict[str, Any], ...], catch_errors: str, status: str
) -> None:
    workflow = _guarded(*catch)["params"]["workflow"]
    workflow["nodes"][0]["inputs"].update(
        max_retries={"value": 1}, retry_delay={"value": 300}, catch_errors={"value": catch_errors}
    )

    # A retry would first wait five minutes, so the run ends in time only without one.
    result, events = await asyncio.wait_for(_run(tmp_path, workflow), timeout=120)

    guard = result["node_results"]["guard"]
    assert result["status"] == status, result["node_results"]
    assert _starts(events, "sort") == 1
    assert _starts(events, "rescue") == len(catch)
    if status == "failed":
        assert guard["error_code"] == "environment_missing"
    else:
        assert guard["outputs"]["retry_count"] == 0
        assert _refusal(workflow) in guard["outputs"]["error_info"]


@pytest.mark.asyncio
async def test_a_try_branch_refused_after_a_retry_reports_the_retry_it_made(tmp_path: Path) -> None:
    # The first attempt fails for a reason of its own and is tried again; the second is refused.
    workflow = _guarded(_node("rescue", "works"))["params"]["workflow"]
    workflow["nodes"][0]["inputs"].update(max_retries={"value": 5}, retry_delay={"value": 0})
    workflow["nodes"].insert(1, _node("fetch", "flaky"))
    workflow["edges"] = [
        _edge("guard", "try", "fetch"),
        _edge("fetch", "out", "sort"),
        *(edge for edge in workflow["edges"] if edge["to"]["node"] != "sort"),
    ]

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert (_starts(events, "fetch"), _starts(events, "sort"), _starts(events, "rescue")) == (2, 1, 1)
    assert result["node_results"]["guard"]["outputs"]["retry_count"] == 1


@pytest.mark.asyncio
async def test_a_refused_step_that_lets_the_run_go_on_does_not_stop_the_retry_of_its_subgraph(tmp_path: Path) -> None:
    survives = _node("sort", "samtools", continueOnFail=True)

    result, events = await _run(tmp_path, _behind_policy(_subgraph("step", survives, _node("fetch", "flaky"))))

    assert result["status"] == "completed", result
    assert _retries(events) == ["step"]
    assert result["node_results"]["step"]["attempts"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "step", [_node("step", "flaky"), _subgraph("step", _node("fetch", "flaky"))], ids=["step", "subgraph"]
)
async def test_any_other_failure_is_tried_as_often_as_the_policy_says(
    tmp_path: Path, step: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Flaky, "failures", 10)

    result, events = await _run(tmp_path, _behind_policy(step))

    assert result["status"] == "failed"
    assert _retries(events) == ["step", "step"]
    assert result["node_results"]["step"]["attempts"] == 3


class _LibraryError(Exception):
    """An exception of a library: some have a method, or a number, under the name of our error code."""

    def code(self) -> str:
        return "UNAVAILABLE"


@pytest.mark.asyncio
async def test_a_librarys_own_code_does_not_reach_the_stored_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fails(self: Any, context: Any, **_: Any) -> dict[str, Any]:
        raise _LibraryError("no connection")

    monkeypatch.setattr(Works, "run", fails)

    result, _events = await _run(tmp_path, {"nodes": [_node("step", "works")], "edges": []})

    assert "no connection" in result["node_results"]["step"]["error"]
    assert "error_code" not in result["node_results"]["step"]


@pytest.mark.asyncio
async def test_the_dry_run_names_only_the_steps_the_run_would_not_replay(tmp_path: Path) -> None:
    finished = {"nodes": [SORT], "edges": []}
    plan = workflow_to_environment_plan(finished, _Registry())
    env_dir = get_env_dir(get_environment_plan_id(plan), tmp_path)
    (env_dir / ".pixi" / "envs" / "default" / "bin").mkdir(parents=True)
    (env_dir / "pixi.toml").write_text(_manifest_text_for_plan(plan), encoding="utf-8")
    first = await _executor(tmp_path).execute("first", finished)
    assert first["status"] == "completed", first
    shutil.rmtree(env_dir)

    workflow = {"nodes": [SORT, _node("index", "bwa")], "edges": []}
    preview = await _executor(tmp_path).dry_run("preview", workflow)
    result, _events = await _run(tmp_path, workflow)

    planned = {entry["node_id"]: entry for entry in preview["nodes"]}
    assert planned["sort"]["cache"]["hit"] is True
    assert "environment_missing" not in planned["sort"]
    assert planned["index"]["cache"]["hit"] is False
    assert planned["index"]["environment_missing"] == (
        f"The run stops this step if it starts a tool. {_refusal(workflow)}"
    )
    assert {node_id: node["status"] for node_id, node in result["node_results"].items()} == {
        "sort": "cached",
        "index": "failed",
    }
    assert STARTED == ["sort"]
