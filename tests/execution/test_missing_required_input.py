"""A step that gets no value for a required input stops before it starts and says which input it is.

A link can carry nothing although the step before it ran: that step did not
make the output, or it failed and the run went on. The engine compares what a
step got with what it requires, in one place for every step, and names the
step, the input and the link.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.core.older_inputs import OlderInput
from bionodulo.execution.engine.inputs import inputs_without_a_value
from bionodulo.execution.executor import WorkflowExecutor
from tests.support.builtin_registry import shared_builtin_registry


class Maker:
    """Makes ``reads`` and leaves ``mates`` out, as a tool does with an output that its settings do not ask for."""

    DISPLAY_NAME = "Read Maker"
    RETURN_TYPES = ("ANY", "ANY")
    RETURN_NAMES = ("reads", "mates")

    def __init__(self, reads: Any = "made") -> None:
        self.reads = reads

    def __call__(self) -> Maker:
        return self

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}}

    async def run(self, **_: Any) -> dict[str, Any]:
        return {"outputs": {"reads": self.reads}}


class Fails(Maker):
    async def run(self, **_: Any) -> dict[str, Any]:
        raise RuntimeError("the tool failed")


class Reader:
    """Keeps what it was started with."""

    DISPLAY_NAME = "Reader"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("read",)
    started: list[dict[str, Any]]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"file": ("FILE", {}), "count": ("INT", {"default": 3})},
            "optional": {"mates": ("FILE", {})},
        }

    async def run(self, context: Any, **given: Any) -> dict[str, Any]:
        self.started.append(given)
        return {"outputs": {"read": "read"}}


class TakesAnything(Reader):
    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"file": ("ANY", {})}}


class _Registry:
    """The classes of a test in front of the shipped ones."""

    def __init__(self, classes: dict[str, Any]) -> None:
        self.classes = classes

    def get(self, node_type: str) -> Any:
        return self.classes.get(node_type) or shared_builtin_registry().get(node_type)


@pytest.fixture
def reader() -> type[Reader]:
    return type("OneReader", (Reader,), {"started": []})


def step(node_id: str, node_type: str, title: str = "", **params: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "params": params, **({"ui": {"title": title}} if title else {})}


def link(source: str, output: str, target: str, name: str) -> dict[str, Any]:
    return {"from": {"node": source, "output": output}, "to": {"node": target, "input": name}}


async def run(
    tmp_path: Path, classes: dict[str, Any], nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry(classes))
    result = await executor.execute(
        "run", {"nodes": nodes, "edges": edges}, emit=lambda event, data: events.append((event, data))
    )
    return result, events


@pytest.mark.asyncio
async def test_split_file_behind_an_output_that_was_not_made_names_the_step_the_input_and_the_link(tmp_path: Path) -> None:
    result, events = await run(
        tmp_path, {"maker": Maker},
        [step("fastx", "maker"), step("split", "split_file", "Split my reads")], [link("fastx", "mates", "split", "file")],
    )

    said = (
        "Step 'split' (Split my reads) got no value for its required input 'file': "
        "the link from 'fastx' (Read Maker), output 'mates', carried nothing."
    )
    assert result["status"] == "failed"
    assert result["node_results"]["split"]["error"] == said
    assert [data["error"] for event, data in events if event == "node_error"] == [said]


@pytest.mark.asyncio
async def test_a_value_the_step_holds_itself_takes_the_place_of_the_link(tmp_path: Path, reader: type[Reader]) -> None:
    result, _events = await run(
        tmp_path, {"maker": Maker, "reader": reader},
        [step("fastx", "maker"), step("reads", "reader", file="own.fq")],
        [link("fastx", "mates", "reads", "file"), link("fastx", "mates", "reads", "mates")],
    )

    assert result["status"] == "completed"
    assert [(given["file"], given["count"], "mates" in given) for given in reader.started] == [("own.fq", 3, False)]


@pytest.mark.asyncio
async def test_an_older_name_of_the_input_gives_it_its_value_and_its_link_is_named_too(tmp_path: Path) -> None:
    renamed = type("Renamed", (Reader,), {"started": [], "OLDER_INPUTS": {"reads": OlderInput("file", ("FILE", {}))}})
    classes = {"maker": Maker, "reader": renamed}

    held, _ = await run(tmp_path / "held", classes, [step("count", "reader", reads="own.fq")], [])
    linked, _ = await run(
        tmp_path / "linked", classes, [step("fastx", "maker"), step("count", "reader")],
        [link("fastx", "reads", "count", "reads")],
    )
    refused, _ = await run(
        tmp_path / "refused", classes, [step("fastx", "maker"), step("count", "reader")],
        [link("fastx", "mates", "count", "reads")],
    )

    assert (held["status"], linked["status"], refused["status"]) == ("completed", "completed", "failed")
    assert [given["file"] for given in renamed.started] == ["own.fq", "made"]
    assert refused["node_results"]["count"]["error"] == (
        "Step 'count' (Reader) got no value for its required input 'file': "
        "the link from 'fastx' (Read Maker), output 'mates', carried nothing."
    )


@pytest.mark.asyncio
async def test_an_empty_answer_is_a_value_only_where_any_kind_is_taken(tmp_path: Path, reader: type[Reader]) -> None:
    anything = type("Anything", (TakesAnything,), {"started": []})
    nodes = [step("fastx", "maker"), step("reads", "reader")]
    edges = [link("fastx", "reads", "reads", "file")]

    refused, _ = await run(tmp_path / "file", {"maker": Maker(None), "reader": reader}, nodes, edges)
    taken, _ = await run(tmp_path / "any", {"maker": Maker(None), "reader": anything}, nodes, edges)
    # The error output of a step that did not fail carries nothing either.
    unharmed, _ = await run(
        tmp_path / "error", {"maker": Maker, "reader": anything}, nodes, [link("fastx", "error_message", "reads", "file")]
    )

    assert "required input 'file': the link from 'fastx'" in refused["node_results"]["reads"]["error"]
    assert reader.started == []
    assert (taken["status"], unharmed["status"]) == ("completed", "completed")
    assert anything.started == [{"file": None}, {}]


@pytest.mark.asyncio
async def test_behind_a_step_that_failed_a_tool_stops_and_a_branch_is_still_chosen(
    tmp_path: Path, reader: type[Reader]
) -> None:
    result, _events = await run(
        tmp_path, {"fails": Fails, "reader": reader},
        [
            {**step("tool", "fails"), "meta": {"continue_on_fail": True}},
            step("ask", "if_condition"),
            {**step("reads", "reader"), "meta": {"continue_on_fail": True}},
        ],
        [link("tool", "reads", "ask", "value"), link("tool", "reads", "reads", "file")],
    )

    assert result["node_results"]["ask"]["status"] == "completed"
    failed = result["node_results"]["reads"]
    assert failed["status"] == "failed"
    assert "required input 'file': the link from 'tool' (Read Maker), output 'reads', carried nothing." in failed["error"]
    assert reader.started == []


@pytest.mark.asyncio
async def test_inside_a_subgraph_and_a_loop_the_step_is_named_too(tmp_path: Path, reader: type[Reader]) -> None:
    inner = {"nodes": [step("reads", "reader")], "edges": []}
    port = {"name": "file", "innerNodeId": "reads", "innerSlot": "file"}
    around = {"id": "sub", "type": "subgraph", "params": {"workflow": inner, "input_ports": [port], "output_ports": []}}
    in_subgraph, _ = await run(
        tmp_path / "sub", {"maker": Maker, "reader": reader}, [step("fastx", "maker"), around],
        [link("fastx", "mates", "sub", "file")],
    )
    in_loop, _ = await run(
        tmp_path / "loop", {"maker": Maker, "reader": reader},
        [step("each", "foreach", items="[1, 2]"), step("fastx", "maker"), step("reads", "reader")],
        [
            link("each", "iteration", "fastx", "seed"), link("fastx", "mates", "reads", "file"),
            link("reads", "read", "each", "result"),
        ],
    )

    assert "Step 'reads' (Reader) got no value for its required input 'file': none is set there" in str(in_subgraph)
    assert "the link from 'fastx' (Read Maker), output 'mates', carried nothing" in str(in_loop)
    assert "failed" == in_subgraph["status"] == in_loop["status"]
    assert reader.started == []


def test_every_step_of_the_library_is_asked_for_all_it_requires() -> None:
    """The inputs left out are those that take a value of any kind, and so none."""
    asked = 0
    for node_type, node_class in shared_builtin_registry().all().items():
        required = (node_class.INPUT_TYPES() or {}).get("required") or {}
        kinds = {name: spec[0] if isinstance(spec, (list, tuple)) else spec for name, spec in required.items()}
        of_a_kind = [name for name, kind in kinds.items() if kind not in ("ANY", "*")]
        asked += len(of_a_kind)
        for values in ({}, dict.fromkeys(required)):
            assert inputs_without_a_value(node_class, values) == of_a_kind, node_type
        assert inputs_without_a_value(node_class, dict.fromkeys(required, "")) == [], node_type

    assert asked > 1_700
