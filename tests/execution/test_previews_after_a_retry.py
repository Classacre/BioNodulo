"""After a step was tried again it shows what its last attempt made, and nothing of the ones that failed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.events import NODE_RETRY, PREVIEW
from bionodulo.execution.executor import WorkflowExecutor
from tests.support.builtin_registry import builtin_node_class
from tests.support.executor_doubles import StubRegistry


class Plot:
    """Draws a plot, registers it and fails until its last attempt. The names of the plots are one per attempt."""

    RETURN_NAMES = ("out",)
    names: tuple[str, ...] = ()
    folders: list[Path]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"value": ("ANY", {})}, "hidden": {}}

    def run(self, context: Any, **_: Any) -> dict[str, Any]:
        cls = type(self)
        cls.folders.append(Path(context.node_dir))
        attempt = len(cls.folders)
        plot = Path(context.node_dir) / cls.names[attempt - 1]
        plot.write_bytes(b"plot %d" % attempt)
        context.register_preview(plot, f"attempt {attempt}")
        if attempt < len(cls.names):
            raise RuntimeError("transient failure")
        return {"outputs": {"out": "drawn"}}


def plot(*names: str) -> type[Plot]:
    return type("PlotForTest", (Plot,), {"names": names, "folders": []})


class Policy:
    RETURN_NAMES = ("out",)
    EXECUTOR_CACHE_POLICY = "always_run"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {}

    def run(self, context: Any, **_: Any) -> dict[str, Any]:
        context.run_metadata.setdefault("retry_policies", []).append(
            {
                "node_id": context.node_id,
                "max_retries": 2,
                "delay_seconds": 0.0,
                "retry_on": "all",
                "target_nodes": ["A"],
            }
        )
        return {"outputs": {"out": "set"}}


class FailsOnce:
    RETURN_NAMES = ("out",)
    EXECUTOR_CACHE_POLICY = "always_run"
    calls = 0

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"value": ("ANY", {})}, "hidden": {}}

    def run(self, context: Any, **_: Any) -> dict[str, Any]:
        type(self).calls += 1
        if type(self).calls == 1:
            raise RuntimeError("transient failure")
        return {"outputs": {"out": "ok"}}


def link(source: str, target: str, port: str = "value", out: str = "out") -> dict[str, Any]:
    return {"source_node": source, "target_node": target, "source_output": out, "target_input": port}


def step(node_id: str, node_type: str) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "params": {}, "outputs": {"out": {}}}


async def run(
    tmp_path: Path,
    classes: dict[str, Any],
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    run_id: str = "run",
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]], WorkflowExecutor]:
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=StubRegistry(classes))
    events: list[tuple[str, dict[str, Any]]] = []
    result = await executor.execute(
        run_id, {"nodes": nodes, "edges": edges}, emit=lambda name, data: events.append((name, dict(data)))
    )
    return result, events, executor


def shown(previews: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(Path(preview["path"]).name, preview["label"]) for preview in previews]


@pytest.mark.asyncio
@pytest.mark.parametrize("names", [("plot.png", "plot.png", "plot.png"), ("a.png", "b.png", "c.png")])
async def test_a_step_that_failed_twice_shows_the_plot_of_its_third_attempt(
    tmp_path: Path, names: tuple[str, ...]
) -> None:
    classes = {"policy": Policy, "plot": plot(*names)}
    nodes, edges = [step("policy", "policy"), step("A", "plot")], [link("policy", "A")]
    result, events, executor = await run(tmp_path, classes, nodes, edges)

    assert result["status"] == "completed", result
    assert shown(result["previews"]) == [(names[-1], "attempt 3")]
    assert all(Path(preview["path"]).read_bytes() == b"plot 3" for preview in result["previews"])
    marker = executor.cache.read_marker(result["node_results"]["A"]["cache_key"])
    assert marker is not None and shown(marker["previews"]) == [(names[-1], "attempt 3")]
    # Whoever follows the run hears of the retry before the next plot, and can drop the last one then.
    assert [name for name, data in events if name in (PREVIEW, NODE_RETRY) and data["node_id"] == "A"] == [
        PREVIEW, NODE_RETRY, PREVIEW, NODE_RETRY, PREVIEW,
    ]  # fmt: skip
    executor.cache.close()

    # The stored result shows the one plot again.
    result, events, executor = await run(tmp_path, classes, nodes, edges, "next")
    assert result["node_results"]["A"]["status"] == "cached"
    assert shown(result["previews"]) == [(names[-1], "attempt 3")]
    assert [data["label"] for name, data in events if name == PREVIEW] == ["attempt 3"]


@pytest.mark.asyncio
async def test_a_step_that_shows_nothing_in_its_last_attempt_shows_nothing(tmp_path: Path) -> None:
    class ShowsOnceAndFails(Plot):
        folders: list[Path] = []

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            if self.folders:
                return {"outputs": {"out": 1}}
            type(self).names = ("plot.png", "")
            return super().run(context)

    result, _events, _ = await run(
        tmp_path,
        {"policy": Policy, "plot": ShowsOnceAndFails},
        [step("policy", "policy"), step("A", "plot")],
        [link("policy", "A")],
    )
    assert result["status"] == "completed", result
    assert result["previews"] == []


class PlotOutput(Plot):
    """Its plot is its output as well, as most steps that draw have it."""

    def run(self, context: Any, **inputs: Any) -> dict[str, Any]:
        super().run(context, **inputs)
        return {"outputs": {"out": str(Path(context.node_dir) / self.names[0])}}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", [Plot, PlotOutput])
async def test_a_finished_step_of_a_retried_group_is_announced_again(tmp_path: Path, kind: type[Plot]) -> None:
    """The retry of the group tells the editor to forget the plots in it, and the finished step does not run again."""
    drawn = type("Drawn", (kind,), {"names": ("plot.png",), "folders": []})
    flaky = type("Flaky", (FailsOnce,), {"calls": 0})
    group = {
        "id": "A",
        "type": "subgraph",
        "params": {
            "workflow": {"nodes": [step("plot", "plot"), step("flaky", "flaky")], "edges": [link("plot", "flaky")]},
            "input_ports": [],
            "output_ports": [{"name": "out", "innerNodeId": "flaky", "innerSlot": "out"}],
        },
        "outputs": {"out": {}},
    }
    result, events, _ = await run(
        tmp_path,
        {"policy": Policy, "plot": drawn, "flaky": flaky},
        [step("policy", "policy"), group],
        [link("policy", "A")],
    )
    assert result["status"] == "completed", result
    assert len(drawn.folders) == 1
    told = [(name, data.get("scoped_id"), data["node_id"]) for name, data in events if name in (PREVIEW, NODE_RETRY)]
    assert told == [(PREVIEW, "A/plot", "plot"), (NODE_RETRY, None, "A"), (PREVIEW, "A/plot", "plot")]


@pytest.mark.asyncio
@pytest.mark.parametrize("ending", ["the second attempt succeeds", "every attempt fails"])
async def test_a_try_catch_that_tries_again_shows_the_plots_of_its_last_attempt(tmp_path: Path, ending: str) -> None:
    class DrawsEveryTime(Plot):
        folders: list[Path] = []

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            number = len(self.folders) + 1
            self.folders.append(Path(context.node_dir))
            file = Path(context.node_dir) / "plot.png"
            file.write_bytes(b"x")
            context.register_preview(file, f"attempt {number}")
            return {"outputs": {"out": "drawn"}}

    class Fails(FailsOnce):
        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            if ending != "every attempt fails":
                return super().run(context)
            raise RuntimeError("transient failure")

    guard = {"id": "guard", "type": "try_catch", "params": {"try_input": "x", "max_retries": 1, "retry_delay": 0}}
    result, _events, _ = await run(
        tmp_path,
        {"try_catch": builtin_node_class("try_catch"), "plot": DrawsEveryTime, "flaky": Fails},
        [guard, step("plot", "plot"), step("flaky", "flaky")],
        [link("guard", "plot", out="try"), link("plot", "flaky"), link("flaky", "guard", "_try_result")],
    )
    assert result["status"] == "completed", result  # The step hands the last failure on as its result.
    assert len(DrawsEveryTime.folders) == 2
    assert [entry["label"] for entry in result["previews"] if entry["node_id"] == "plot"] == ["attempt 2"]
