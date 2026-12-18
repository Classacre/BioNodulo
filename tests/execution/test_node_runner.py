"""One node through the stages of a run: what stops the run, what is recorded, what the cache is keyed on."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine import artifacts
from bionodulo.execution.engine.artifacts import make_step_folder
from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.node_policy import node_cache_key
from bionodulo.execution.engine.node_runner import run_one_node
from bionodulo.execution.errors import NodeCancelledError
from bionodulo.execution.executor import WorkflowExecutor


class Echo:
    RETURN_NAMES = ("out",)
    calls: list[Any] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"value": ("ANY", {})}, "hidden": {}}

    def run(self, context: Any, value: Any = None) -> dict[str, Any]:
        Echo.calls.append((context.node_id, value))
        return {"outputs": {"out": value}}


class Fails:
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"value": ("ANY", {})}, "hidden": {}}

    def run(self, context: Any, value: Any = None) -> dict[str, Any]:
        raise RuntimeError("curl -u me:hunter2 https://example.org failed")


class WritesItsFolder:
    """Declares output_dir as an input of its own: for this type it is a value like any other."""

    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"value": ("ANY", {}), "output_dir": ("STRING", {})}, "hidden": {}}


class Registry:
    CLASSES = {"echo": Echo, "fails": Fails, "writes": WritesItsFolder}

    def get(self, node_type: str) -> type | None:
        return self.CLASSES.get(node_type)


def _executor(tmp_path: Path) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=Registry())


def _edge(source: str, target: str) -> dict[str, str]:
    return {"source_node": source, "source_output": "out", "target_node": target, "target_input": "value"}


def _node(node_id: str, node_type: str = "echo", **extra: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "outputs": {"out": {}}, **extra}


async def _run(executor: WorkflowExecutor, workflow: dict[str, Any], **options: Any) -> tuple[dict[str, Any], list[Any]]:
    events: list[tuple[str, dict[str, Any]]] = []
    result = await executor.execute(
        "run", workflow, options={"embed_provenance": False, **options},
        emit=lambda event, data: events.append((event, data)),
    )
    return result, events


@pytest.mark.asyncio
async def test_a_failure_stops_the_run_and_the_nodes_behind_it_get_a_final_status(tmp_path: Path) -> None:
    workflow = {"nodes": [_node("bad", "fails"), _node("after")], "edges": [_edge("bad", "after")]}
    Echo.calls = []

    result, events = await _run(_executor(tmp_path), workflow)

    assert result["status"] == "failed"
    assert Echo.calls == []
    assert result["node_results"]["bad"]["status"] == "failed"
    assert result["node_results"]["after"] == {"status": "skipped_cancelled"}
    assert result["metadata"]["failed_nodes"] == ["bad"]
    # The reason is masked wherever it leaves the engine.
    failure = next(data for event, data in events if event == "node_error")
    for text in (failure["error"], failure["traceback"], result["node_results"]["bad"]["error"],
                 result["metadata"]["nodes"]["bad"]["error"]):
        assert "hunter2" not in text
    assert failure["error"].startswith("Execution failed for bad: curl -u me:")


@pytest.mark.asyncio
async def test_a_run_that_does_not_stop_on_errors_goes_on_with_what_does_not_read_the_failure(tmp_path: Path) -> None:
    workflow = {"nodes": [_node("bad", "fails"), _node("side", params={"value": "s"})], "edges": []}
    Echo.calls = []

    result, _events = await _run(_executor(tmp_path), workflow, stop_on_error=False)

    assert result["status"] == "failed"
    assert Echo.calls == [("side", "s")]
    assert result["node_results"]["side"]["status"] == "completed"


@pytest.mark.asyncio
async def test_a_node_that_continues_on_fail_hands_its_error_on_and_the_run_completes(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("bad", "fails", continueOnFail=True, outputs={"out": {}, "error_type": {}}), _node("after")],
        "edges": [{"source_node": "bad", "source_output": "error_type", "target_node": "after", "target_input": "value"}],
    }
    Echo.calls = []

    result, _events = await _run(_executor(tmp_path), workflow)

    assert result["status"] == "completed"
    assert result["node_results"]["bad"]["continue_on_fail"] is True
    assert Echo.calls == [("after", "RuntimeError")]


@pytest.mark.asyncio
async def test_a_run_cancelled_before_it_starts_runs_nothing(tmp_path: Path) -> None:
    cancel_event = asyncio.Event()
    cancel_event.set()
    events: list[tuple[str, dict[str, Any]]] = []
    Echo.calls = []

    result = await _executor(tmp_path).execute(
        "run", {"nodes": [_node("a"), _node("b")], "edges": [_edge("a", "b")]},
        options={"embed_provenance": False}, cancel_event=cancel_event,
        emit=lambda event, data: events.append((event, data)),
    )

    assert result["status"] == "cancelled"
    assert Echo.calls == []
    assert {entry["status"] for entry in result["node_results"].values()} == {"skipped_cancelled"}
    assert [event for event, _data in events if event in ("node_start", "node_complete")] == []


@pytest.mark.asyncio
async def test_a_step_folder_the_system_refuses_fails_the_node_and_names_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_folder = Path.mkdir

    def refuse_the_step_folder(self: Path, *args: Any, **kwargs: Any) -> None:
        if self.name == "align":
            raise OSError(206, "The filename or extension is too long")
        make_folder(self, *args, **kwargs)

    executor = _executor(tmp_path)
    monkeypatch.setattr(Path, "mkdir", refuse_the_step_folder)
    Echo.calls = []

    result, events = await _run(executor, {"nodes": [_node("align", params={"value": 1})], "edges": []})

    assert result["status"] == "failed"
    assert Echo.calls == []
    error = result["node_results"]["align"]["error"]
    assert error.startswith("Node 'align' cannot work in ")
    assert [data["node_id"] for event, data in events if event == "node_error"] == ["align"]


def test_a_path_past_the_windows_limit_is_reported_as_that(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: Path, *args: Any, **kwargs: Any) -> None:
        raise OSError(206, "The filename or extension is too long")

    node_id = "n" * 128
    root = tmp_path / ("r" * 120)
    monkeypatch.setattr(artifacts, "_on_windows", lambda: True)
    monkeypatch.setattr(Path, "mkdir", refuse)

    with pytest.raises(ValueError) as refused:
        make_step_folder(root, node_id)

    message = str(refused.value)
    assert f"Node '{node_id}' cannot work in" in message
    assert f"Windows allows fewer than {artifacts.WINDOWS_FOLDER_PATH_LIMIT}" in message
    assert "shorter node id" in message

    # Elsewhere, and for a short path, the system's own reason is passed on.
    monkeypatch.setattr(artifacts, "_on_windows", lambda: False)
    with pytest.raises(ValueError, match="too long"):
        make_step_folder(root, node_id)


def test_a_step_folder_is_made_inside_its_run(tmp_path: Path) -> None:
    assert make_step_folder(tmp_path / "runs" / "r1", "align") == tmp_path / "runs" / "r1" / "align"
    assert (tmp_path / "runs" / "r1" / "align").is_dir()
    with pytest.raises(ValueError, match="cannot be the name of its folder"):
        make_step_folder(tmp_path, "../up")


def test_a_value_the_engine_ignores_is_not_part_of_the_cache_key(tmp_path: Path) -> None:
    executor = _executor(tmp_path)

    def key(node_class: type, **values: Any) -> str | None:
        return node_cache_key(
            executor, node_type="tool", node_class=node_class, params=dict(values), inputs=dict(values), upstream_keys={}
        )

    plain = key(Echo, value="reads.fq")
    assert key(Echo, value="reads.fq", output_dir="/somewhere/else", context="x") == plain
    assert key(Echo, value="other.fq") != plain
    # A type that declares the input reads it, so it counts.
    assert key(WritesItsFolder, value="reads.fq", output_dir="a") != key(WritesItsFolder, value="reads.fq", output_dir="b")


def _context(tmp_path: Path, executor: WorkflowExecutor | None, events: list[Any]) -> ExecutionContext:
    return ExecutionContext(
        run_id="run",
        node_id="n",
        node_type="echo",
        node_dir=tmp_path,
        workspace_dir=tmp_path,
        params={"value": "v"},
        api_secrets={},
        emit=lambda event, data: events.append((event, data)),
        cancel_event=asyncio.Event(),
        executor=executor,
    )


@pytest.mark.asyncio
async def test_a_node_s_own_work_runs_once_without_a_policy_and_again_under_one(tmp_path: Path) -> None:
    class Flaky:
        RETURN_NAMES = ("out",)
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {"value": ("ANY", {})}, "hidden": {}}

        def run(self, context: Any, value: Any = None) -> dict[str, Any]:
            Flaky.attempts += 1
            if Flaky.attempts < 3:
                raise TimeoutError("deadline exceeded")
            return {"outputs": {"out": value}}

    executor = _executor(tmp_path)
    node = {"id": "n", "type": "flaky", "_node_class": Flaky}
    events: list[Any] = []

    with pytest.raises(TimeoutError) as failed:
        await run_one_node(_context(tmp_path, executor, events), node, {}, None)
    assert failed.value.attempts == 1 and events == []

    Flaky.attempts = 0
    policy = {"max_retries": 5, "retry_on": "timeout", "delay_seconds": 0}
    result = await run_one_node(_context(tmp_path, executor, events), node, {}, policy)
    assert result == {"outputs": {"out": "v"}, "attempts": 3}
    assert [(event, data["attempt"], data["max_attempts"]) for event, data in events] == [
        ("node_retry", 2, 6), ("node_retry", 3, 6),
    ]

    # A policy for another kind of failure does not apply, and a cancelled run is never retried.
    Flaky.attempts = 0
    with pytest.raises(TimeoutError):
        await run_one_node(_context(tmp_path, executor, []), node, {}, {**policy, "retry_on": "memory"})
    assert Flaky.attempts == 1

    class Cancelled(Flaky):
        def run(self, context: Any, value: Any = None) -> dict[str, Any]:
            Cancelled.attempts += 1
            raise NodeCancelledError("stopped")

    Cancelled.attempts = 0
    with pytest.raises(NodeCancelledError):
        await run_one_node(
            _context(tmp_path, executor, []), {"id": "n", "type": "x", "_node_class": Cancelled}, {},
            {**policy, "retry_on": "all"},
        )
    assert Cancelled.attempts == 1


@pytest.mark.asyncio
async def test_a_node_without_an_executor_cannot_run(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="has no executor to run in"):
        await run_one_node(_context(tmp_path, None, []), {"id": "n", "type": "echo"}, {}, None)


class Plots:
    """Writes a plot beside its output and registers it: the plot is not one of its outputs."""

    RETURN_NAMES = ("table",)
    runs = 0

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"value": ("ANY", {})}, "hidden": {}}

    def run(self, context: Any, value: Any = None) -> dict[str, Any]:
        Plots.runs += 1
        table = context.node_dir / "table.bin"
        table.write_bytes(b"\x00\x01")
        plot = context.node_dir / "plot.png"
        plot.write_bytes(b"png")
        context.register_preview(plot, label="Coverage plot")
        return {"outputs": {"table": str(table)}}


@pytest.mark.asyncio
async def test_a_replayed_node_shows_the_previews_it_registered_when_it_ran(tmp_path: Path) -> None:
    executor = _executor(tmp_path)
    Registry.CLASSES["plots"] = Plots
    workflow = {"nodes": [{"id": "qc", "type": "plots", "params": {"value": 1}}], "edges": []}
    Plots.runs = 0

    def registered(result: dict[str, Any]) -> list[tuple[str, str, str]]:
        return [
            (Path(preview["path"]).name, preview["label"], preview["node_id"])
            for preview in result["previews"]
            if preview["label"] == "Coverage plot"
        ]

    first = await executor.execute("first", workflow, options={"embed_provenance": False})
    events: list[tuple[str, dict[str, Any]]] = []
    second = await executor.execute(
        "second", {"nodes": [{**workflow["nodes"][0], "id": "renamed"}], "edges": []},
        options={"embed_provenance": False}, emit=lambda event, data: events.append((event, data)),
    )

    assert first["node_results"]["qc"]["status"] == "completed"
    assert second["node_results"]["renamed"]["status"] == "cached"
    assert Plots.runs == 1
    assert registered(first) == [("plot.png", "Coverage plot", "qc")]
    # The preview belongs to the node of this run, whatever the node was called when it ran.
    assert registered(second) == [("plot.png", "Coverage plot", "renamed")]
    assert [(data["label"], data["node_id"]) for event, data in events if event == "preview"] == [
        ("Coverage plot", "renamed")
    ]

    # A preview whose file is gone is not offered.
    (tmp_path / "ws" / "runs" / "first" / "qc" / "plot.png").unlink()
    third = await executor.execute("third", workflow, options={"embed_provenance": False})
    assert third["node_results"]["qc"]["status"] == "cached"
    assert registered(third) == []


def _merge_class() -> type:
    from bionodulo.nodes.registry import NodeRegistry

    registry = NodeRegistry()
    registry.load_builtin_nodes()
    merge = registry.get("merge")
    assert merge is not None
    return merge


def _into_a_merge(*, a: dict[str, Any], b: dict[str, Any], setting_edge: bool) -> dict[str, Any]:
    """``a`` and ``b`` into a Merge whose strategy can come from a step of its own."""
    edges = [
        {"source_node": "a", "source_output": "out", "target_node": "m", "target_input": "input_0"},
        {"source_node": "b", "source_output": "out", "target_node": "m", "target_input": "input_1"},
        {"source_node": "m", "source_output": "merged", "target_node": "use", "target_input": "value"},
    ]
    if setting_edge:
        edges.append({"source_node": "how", "source_output": "out", "target_node": "m", "target_input": "strategy"})
    return {
        "nodes": [
            _node("a", params={"value": "A"}, ui=a),
            _node("b", params={"value": "B"}, ui=b),
            _node("how", params={"value": "append"}),
            {"id": "m", "type": "merge", "params": {"num_inputs": 2, "strategy": "append"}},
            _node("use"),
        ],
        "edges": edges,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("setting_edge", [False, True])
async def test_a_merge_without_data_does_not_run_on_a_setting_that_is_connected(
    tmp_path: Path, setting_edge: bool
) -> None:
    Registry.CLASSES["merge"] = _merge_class()
    muted = {"muted": True}
    Echo.calls = []

    result, _events = await _run(_executor(tmp_path), _into_a_merge(a=muted, b=muted, setting_edge=setting_edge))

    assert result["status"] == "completed"
    assert result["node_results"]["m"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "a", "source_output": "out"},
    }
    assert result["node_results"]["use"]["status"] == "skipped"
    assert "use" not in {node_id for node_id, _value in Echo.calls}


@pytest.mark.asyncio
async def test_a_merge_still_runs_on_the_data_that_arrived(tmp_path: Path) -> None:
    Registry.CLASSES["merge"] = _merge_class()
    Echo.calls = []

    result, _events = await _run(_executor(tmp_path), _into_a_merge(a={"muted": True}, b={}, setting_edge=True))

    assert result["status"] == "completed", result["node_results"]
    assert result["node_results"]["m"]["status"] == "completed"
    assert ("use", ["B"]) in Echo.calls
