"""A step set to continue on failure lets the run go on, also when it could not start.

A step can fail before its own work begins: its folder cannot be made, or
what it runs on cannot be worked out. That is a failure like any other. With
the setting the steps behind it get its error outputs, in a loop, in a try
branch and at the top level alike; without it the run, the pass or the branch
fails. Either way the reason is in the live events and in the stored ones.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine import node_runner
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry


class Tool:
    """Returns the value it was given."""

    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        return {"outputs": {"out": f"{context.node_id}({value})"}}


class Registry:
    """``tool`` and the real control nodes."""

    def __init__(self) -> None:
        self._real = NodeRegistry.create_isolated()

    def get(self, node_type: str) -> type | None:
        return Tool if node_type == "tool" else self._real.get(node_type)


class Store:
    """Keeps the durable run events."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def append_event(self, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        self.events.append((event_type, payload))


Events = list[tuple[str, dict[str, Any]]]


def _node(node_id: str, node_type: str, **inputs: Any) -> dict[str, Any]:
    values = {name: {"value": value} for name, value in inputs.items()}
    return {"id": node_id, "type": node_type, "params": {}, "inputs": values}


def _edge(source: str, output: str, target: str, port: str = "value") -> dict[str, Any]:
    return {"from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


def _risky(goes_on: bool, **inputs: Any) -> dict[str, Any]:
    return {
        **_node("risky", "tool", **inputs),
        "continueOnFail": goes_on,
        "outputs": {"out": {}, "error_message": {}},
    }


def _loop(kind: str, goes_on: bool) -> dict[str, Any]:
    """``loop`` over three items: ``risky``, then ``report``, which reads its error."""
    result_port = "body_result" if kind == "foreach" else "_parallel_results"
    return {
        "nodes": [_node("loop", kind, items=["a", "b", "c"]), _risky(goes_on), _node("report", "tool")],
        "edges": [
            _edge("loop", "iteration", "risky"),
            _edge("risky", "error_message", "report"),
            _edge("report", "out", "loop", result_port),
        ],
    }


def _block(*folder: str, root: Path) -> None:
    """Put a file where a step's folder has to be."""
    path = root.joinpath("runs", "run", *folder)
    path.parent.mkdir(parents=True)
    path.write_text("in the way", encoding="utf-8")


async def _run(
    tmp_path: Path, workflow: dict[str, Any], store: Store | None = None, **options: Any
) -> tuple[dict[str, Any], Events]:
    events: Events = []
    executor = WorkflowExecutor(
        workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry(), run_store=store
    )
    result = await executor.execute(
        "run", workflow, force=True, options=options, emit=lambda event, data: events.append((event, data))
    )
    return result, events


def _errors(events: Events, node_id: str = "risky") -> list[dict[str, Any]]:
    return [data for event, data in events if event == "node_error" and data["node_id"] == node_id]


LOOPS = pytest.mark.parametrize("kind, folder", [("foreach", "iterations"), ("parallel_for", "parallel")])


@pytest.mark.asyncio
@LOOPS
async def test_a_pass_goes_on_behind_a_step_that_could_not_start(tmp_path: Path, kind: str, folder: str) -> None:
    _block("loop", folder, "0002", "risky", root=tmp_path)

    result, _events = await _run(tmp_path, _loop(kind, goes_on=True))

    assert result["status"] == "completed", result["node_results"]
    outputs = result["node_results"]["loop"]["outputs"]
    assert outputs["all_succeeded"] is True
    first, second, third = outputs["results"]
    assert (first, third) == ("report(None)", "report(None)")
    assert second.startswith("report(Node 'risky' cannot work in ")


@pytest.mark.asyncio
async def test_a_foreach_fails_with_the_reason_without_the_setting(tmp_path: Path) -> None:
    _block("loop", "iterations", "0002", "risky", root=tmp_path)

    result, _events = await _run(tmp_path, _loop("foreach", goes_on=False))

    assert result["status"] == "failed"
    assert "Node 'risky' cannot work in " in result["node_results"]["loop"]["error"]


@pytest.mark.asyncio
async def test_a_parallel_for_counts_a_failed_chunk_without_the_setting(tmp_path: Path) -> None:
    _block("loop", "parallel", "0002", "risky", root=tmp_path)

    result, _events = await _run(tmp_path, _loop("parallel_for", goes_on=False))

    outputs = result["node_results"]["loop"]["outputs"]
    assert outputs["results"][1] is None
    assert outputs["completed_count"] == 2
    assert outputs["all_succeeded"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("stop_on_error", [True, False])
async def test_the_run_goes_on_behind_a_step_that_could_not_start(tmp_path: Path, stop_on_error: bool) -> None:
    _block("risky", root=tmp_path)
    workflow = {
        "nodes": [_risky(True, value="x"), _node("report", "tool"), _node("last", "tool")],
        "edges": [_edge("risky", "error_message", "report"), _edge("report", "out", "last")],
    }

    result, _events = await _run(tmp_path, workflow, stop_on_error=stop_on_error)

    assert result["status"] == "completed", result["node_results"]
    failed = result["node_results"]["risky"]
    assert (failed["status"], failed["continue_on_fail"]) == ("failed", True)
    assert failed["outputs"]["out"] is None
    reason = failed["outputs"]["error_message"]
    assert reason.startswith("Node 'risky' cannot work in ")
    assert result["node_results"]["report"]["outputs"]["out"] == f"report({reason})"
    assert result["node_results"]["last"]["status"] == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize("stop_on_error, behind", [(True, "skipped_cancelled"), (False, "completed")])
async def test_the_run_fails_without_the_setting(tmp_path: Path, stop_on_error: bool, behind: str) -> None:
    _block("risky", root=tmp_path)
    workflow = {
        "nodes": [_risky(False, value="x"), _node("last", "tool", value="own")],
        "edges": [_edge("risky", "out", "last")],
    }

    result, _events = await _run(tmp_path, workflow, stop_on_error=stop_on_error)

    assert result["status"] == "failed"
    assert "outputs" not in result["node_results"]["risky"]
    assert result["node_results"]["last"]["status"] == behind


@pytest.mark.asyncio
@pytest.mark.parametrize("goes_on", [True, False])
async def test_an_input_that_cannot_be_resolved_follows_the_same_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, goes_on: bool
) -> None:
    resolve = node_runner.resolve_inputs

    def refuse(registry: Any, node_id: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
        if node_id == "risky":
            raise ValueError("no such parameter; password=hunter2secret")
        return resolve(registry, node_id, *args, **kwargs)

    monkeypatch.setattr(node_runner, "resolve_inputs", refuse)

    result, events = await _run(tmp_path, _loop("foreach", goes_on))

    assert result["status"] == ("completed" if goes_on else "failed")
    assert "no such parameter" in str(result["node_results"]["loop"])
    assert len(_errors(events)) == (3 if goes_on else 1)
    assert "hunter2secret" not in str(result) + str(events)


@pytest.mark.asyncio
@LOOPS
@pytest.mark.parametrize("goes_on", [True, False])
async def test_an_error_while_a_body_step_is_prepared_is_that_steps_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, folder: str, goes_on: bool
) -> None:
    prefix_for = node_runner.env_prefix_for_node

    def broken(registry: Any, node: dict[str, Any], workflow_env: Any) -> list[str]:
        if node["id"] == "risky":
            raise RuntimeError("the environment is broken")
        return prefix_for(registry, node, workflow_env)

    monkeypatch.setattr(node_runner, "env_prefix_for_node", broken)

    result, events = await _run(tmp_path, _loop(kind, goes_on))

    # A failed chunk leaves a Parallel For completed; a failed pass ends a For Each.
    assert result["status"] == ("completed" if goes_on or kind == "parallel_for" else "failed")
    if goes_on:
        assert result["node_results"]["loop"]["outputs"]["results"] == ["report(the environment is broken)"] * 3
    announced = _errors(events)
    assert len(announced) == (1 if kind == "foreach" and not goes_on else 3)
    for data in announced:
        assert "the environment is broken" in data["error"]
        assert (data["scope"], data["loop_parent"]) == ("loop_body", "loop")


@pytest.mark.asyncio
@pytest.mark.parametrize("goes_on", [True, False])
async def test_the_reason_stays_in_the_stored_run_events(tmp_path: Path, goes_on: bool) -> None:
    _block("loop", "iterations", "0002", "risky", root=tmp_path)
    store = Store()

    await _run(tmp_path, _loop("foreach", goes_on), store)

    (stored,) = _errors(store.events)
    assert "Node 'risky' cannot work in " in stored["error"]
    assert (stored["scope"], stored["iteration"], stored["scoped_id"]) == ("loop_body", 2, "loop@0002/risky")
    assert (stored["attempts"], stored["error_code"]) == (0, "")


@pytest.mark.asyncio
@pytest.mark.parametrize("goes_on", [True, False])
async def test_a_try_branch_follows_the_same_rule(tmp_path: Path, goes_on: bool) -> None:
    _block("guard", "try_catch", "try-1", "risky", root=tmp_path)
    workflow = {
        "nodes": [_node("guard", "try_catch", try_input="x"), _risky(goes_on), _node("rescue", "tool")],
        "edges": [
            _edge("guard", "try", "risky"),
            _edge("risky", "error_message", "guard", "_try_result"),
            _edge("guard", "catch", "rescue"),
            _edge("rescue", "out", "guard", "_catch_result"),
        ],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    outputs = result["node_results"]["guard"]["outputs"]
    assert outputs["succeeded"] is goes_on
    assert "Node 'risky' cannot work in " in outputs["output"]
    started = [data["node_id"] for event, data in events if event == "node_start"]
    assert ("rescue" in started) is not goes_on


@pytest.mark.asyncio
@pytest.mark.parametrize("goes_on", [True, False])
@pytest.mark.parametrize("code", ["missing_environment", 404])
async def test_the_stored_result_names_the_same_error_code_as_the_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: Any, goes_on: bool
) -> None:
    class Refused(ValueError):
        pass

    def refuse(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        refusal = Refused("not here")
        refusal.code = code  # type: ignore[attr-defined]
        raise refusal

    monkeypatch.setattr(node_runner, "resolve_inputs", refuse)
    store = Store()

    result, _events = await _run(tmp_path, {"nodes": [_risky(goes_on, value="x")], "edges": []}, store)

    (stored,) = _errors(store.events)
    assert stored["error_code"] == code
    # Like for a later failure, only a name is kept: a library may use the attribute for anything.
    assert result["node_results"]["risky"].get("error_code") == (code if isinstance(code, str) else None)
