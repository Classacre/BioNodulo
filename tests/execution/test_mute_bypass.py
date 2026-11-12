"""Mute and Bypass as the editor saves them.

The editor writes the toggles to ``node.ui`` and templates to ``node.meta``;
the engine honours both. A bypassed node runs nothing and hands each output
the first upstream-fed input of the same declared type; an output without one
is inactive, so its consumers skip instead of receiving a made-up value.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.workflow.ui_nodes import node_flag


class Source:
    RETURN_TYPES = ("FASTQ",)
    RETURN_NAMES = ("reads",)
    calls: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"sample": ("STRING", {"default": "S1"})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, sample: str) -> dict[str, Any]:
        Source.calls.append(context.node_id)
        return {"outputs": {"reads": f"{sample}.fastq"}}


class Trim:
    RETURN_TYPES = ("FASTQ", "HTML", "INT")
    RETURN_NAMES = ("trimmed", "report", "kept")
    calls: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"reads": ("FASTQ", {})},
            "optional": {"min_length": ("INT", {"default": 20}), "adapter": ("STRING", {"default": "AGAT"})},
            "hidden": {},
        }

    async def run(self, context: Any, reads: str, **_: Any) -> dict[str, Any]:
        Trim.calls.append(context.node_id)
        return {"outputs": {"trimmed": f"trimmed-{reads}", "report": "report.html", "kept": 10}}


class Relabel:
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("result",)
    calls: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"label": ("STRING", {"default": "x"}), "data": ("FASTQ", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        Relabel.calls.append(context.node_id)
        return {"outputs": {"result": "relabelled"}}


class Sink:
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("value",)
    received: dict[str, Any] = {}

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any) -> dict[str, Any]:
        Sink.received[context.node_id] = value
        return {"outputs": {"value": value}}


class Registry:
    def get(self, node_type: str) -> type | None:
        return {"source": Source, "trim": Trim, "relabel": Relabel, "sink": Sink}.get(node_type)


@pytest.fixture(autouse=True)
def _reset_calls() -> None:
    Source.calls = []
    Trim.calls = []
    Relabel.calls = []
    Sink.received = {}


def _node(node_id: str, node_type: str, params: dict[str, Any] | None = None, **ui: Any) -> dict[str, Any]:
    """A node as the editor saves it."""
    node: dict[str, Any] = {"id": node_id, "type": node_type, "position": [0, 0], "params": params or {}}
    if ui:
        node["ui"] = ui
    return node


def _edge(source: str, output: str, target: str, port: str) -> dict[str, Any]:
    return {"id": f"{source}-{target}-{port}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


async def _run(tmp_path: Path, workflow: dict[str, Any]) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())
    result = await executor.execute("run", workflow, force=True, emit=lambda event, data: events.append((event, data)))
    return result, events


def _statuses(result: dict[str, Any]) -> dict[str, str]:
    return {node_id: entry["status"] for node_id, entry in result["node_results"].items()}


def test_node_flag_reads_the_editor_and_the_template_location() -> None:
    assert node_flag({"ui": {"muted": True}}, "muted")
    assert node_flag({"meta": {"bypassed": True}}, "bypassed")
    assert not node_flag({"ui": {"muted": False}, "meta": {}}, "muted")
    assert not node_flag({"ui": {"bypassed": True}}, "muted")
    assert not node_flag({"ui": None, "meta": "x"}, "muted")


@pytest.mark.asyncio
async def test_a_node_muted_in_the_editor_does_not_run(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("src", "source", muted=True), _node("sink", "sink")],
        "edges": [_edge("src", "reads", "sink", "value")],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert Source.calls == []
    assert _statuses(result) == {"src": "muted", "sink": "skipped"}
    assert result["node_results"]["sink"]["reason"] == "inactive_branch"
    assert ("node_skip", {"run_id": "run", "node_id": "src", "reason": "muted"}) in events


@pytest.mark.asyncio
async def test_a_node_muted_in_a_template_still_does_not_run(tmp_path: Path) -> None:
    source = _node("src", "source")
    source["meta"] = {"muted": True}

    result, _events = await _run(tmp_path, {"nodes": [source], "edges": []})

    assert Source.calls == []
    assert _statuses(result) == {"src": "muted"}


@pytest.mark.asyncio
async def test_a_bypassed_node_passes_its_fed_input_through_by_type(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("src", "source", {"sample": "S7"}),
            _node("trim", "trim", {"min_length": 50, "adapter": "CTGT"}, bypassed=True),
            _node("reads_sink", "sink"),
            _node("report_sink", "sink"),
            _node("count_sink", "sink"),
        ],
        "edges": [
            _edge("src", "reads", "trim", "reads"),
            _edge("trim", "trimmed", "reads_sink", "value"),
            _edge("trim", "report", "report_sink", "value"),
            _edge("trim", "kept", "count_sink", "value"),
        ],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert Trim.calls == []
    assert result["node_results"]["trim"] == {"status": "bypassed", "outputs": {"trimmed": "S7.fastq"}}
    assert ("node_bypass", {"run_id": "run", "node_id": "trim", "outputs": {"trimmed": "S7.fastq"}}) in events
    assert Sink.received == {"reads_sink": "S7.fastq"}
    # No HTML or INT input is fed: the widget value 50 is not a count of
    # kept reads, so those consumers skip rather than receive it.
    assert _statuses(result) == {
        "src": "completed",
        "trim": "bypassed",
        "reads_sink": "completed",
        "report_sink": "skipped",
        "count_sink": "skipped",
    }
    assert result["node_results"]["count_sink"]["upstream"] == {"source_node": "trim", "source_output": "kept"}


@pytest.mark.asyncio
async def test_a_bypassed_any_output_takes_the_first_fed_input(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("src", "source", {"sample": "S2"}),
            _node("relabel", "relabel", {"label": "literal"}, bypassed=True),
            _node("sink", "sink"),
        ],
        "edges": [
            _edge("src", "reads", "relabel", "data"),
            _edge("relabel", "result", "sink", "value"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert Relabel.calls == []
    assert result["node_results"]["relabel"]["outputs"] == {"result": "S2.fastq"}
    assert Sink.received == {"sink": "S2.fastq"}


@pytest.mark.asyncio
async def test_a_bypassed_node_without_fed_inputs_deactivates_its_outputs(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("trim", "trim", {"reads": "typed.fastq"}, bypassed=True), _node("sink", "sink")],
        "edges": [_edge("trim", "trimmed", "sink", "value")],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert Trim.calls == []
    assert result["node_results"]["trim"] == {"status": "bypassed", "outputs": {}}
    assert result["node_results"]["sink"]["status"] == "skipped"
    assert Sink.received == {}
