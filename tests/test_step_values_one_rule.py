"""One rule for the values of a step: the run, the checks and the engine's own reading agree.

A workflow file can hold two values for the same input of a step - under
``params``, under ``widgets`` and under ``inputs``. Which of them the step
actually receives is the engine's business; the checks must read the same one,
or Validate passes a value nobody uses and refuses a sound workflow.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.inputs import resolve_inputs, with_defaults
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.graph import WorkflowGraph
from bionodulo.workflow.validation import validate_workflow
from tests.execution.test_loop_values import CALLS, Registry, _node, _run

# Each case: what the node holds besides its id and type, and the value the
# engine's rule gives the input "value".
CASES: dict[str, tuple[dict[str, Any], Any]] = {
    "params only": (dict(params={"value": "P"}), "P"),
    "params P, widgets W, no inputs": (dict(params={"value": "P"}, widgets={"value": "W"}), "P"),
    "params P, widgets W, inputs of another name": (
        dict(params={"value": "P"}, widgets={"value": "W"}, inputs={"extra": "e"}), "W",
    ),
    "params P, inputs null": (dict(params={"value": "P"}, inputs={"value": None}), None),
    "params P, inputs a type description": (
        dict(params={"value": "P"}, inputs={"value": {"type": "FILE"}}), {"type": "FILE"},
    ),
    "params P, inputs a JSON object": (dict(params={"value": "P"}, inputs={"value": {"a": 1}}), {"a": 1}),
    "params P, inputs wrapped in value": (dict(params={"value": "P"}, inputs={"value": {"value": "I"}}), "I"),
}


def _workflow(held: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": [{**_node("n", "step"), **held}], "edges": []}


def _handed_by_the_run(tmp_path: Path, workflow: dict[str, Any]) -> Any:
    """The value the step was really called with; the stub records it in CALLS."""
    CALLS.clear()
    result, _ = asyncio.run(_run(tmp_path, workflow))
    assert result["status"] == "completed", result
    calls = [call for call in CALLS if call[0] == "n"]
    assert len(calls) == 1, calls
    return calls[0][1]


def _read_by_the_engine(workflow: dict[str, Any], registry: Registry) -> Any:
    """What the engine's own two functions give the input, without links or workflow parameters."""
    node = {node["id"]: node for node in workflow["nodes"]}["n"]
    inputs = resolve_inputs(registry, "n", node, {}, {})
    return with_defaults(node, inputs, registry.get("step")).get("value")


@pytest.mark.parametrize("case", list(CASES))
def test_the_run_the_checks_and_the_engine_read_one_value(case: str, tmp_path: Path) -> None:
    held, expected = CASES[case]
    workflow = _workflow(held)
    registry = Registry()

    handed = _handed_by_the_run(tmp_path, workflow)
    checks = WorkflowGraph.read(workflow, registry).values_with_defaults("n").get("value")
    engine = _read_by_the_engine(workflow, registry)

    assert handed == expected, f"{case}: the run hands {handed!r}"
    assert checks == expected, f"{case}: the checks read {checks!r}"
    assert engine == expected, f"{case}: the engine's own reading gives {engine!r}"


def test_a_name_only_the_widgets_hold_still_reaches_the_step(tmp_path: Path) -> None:
    """An ``inputs`` object of another name does not hide the widgets of the rest."""
    workflow = _workflow(dict(params={"value": "P", "ref": "pr"}, widgets={"ref": "wr"}, inputs={"extra": "e"}))
    registry = Registry()

    CALLS.clear()
    result, _ = asyncio.run(_run(tmp_path, workflow))
    assert result["status"] == "completed", result
    assert [call for call in CALLS if call[0] == "n"][0][2] == "wr"
    assert WorkflowGraph.read(workflow, registry).values_with_defaults("n").get("ref") == "wr"


def test_a_field_is_still_read_as_a_field() -> None:
    """``values`` keeps answering what the fields hold, whatever the run uses."""
    graph = WorkflowGraph.read(_workflow(dict(params={"value": "P"}, widgets={"value": "W"})), Registry())

    assert graph.values("n") == {"value": "W"}
    assert graph.run_values("n") == {"value": "P"}


# --- The two guards: the set of workflows Validate accepts does not move. ---


@pytest.fixture(scope="module")
def registry() -> NodeRegistry:
    return NodeRegistry.create_isolated()


def _input_fastq(held: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": [{"id": "fq", "type": "input_fastq", **held}], "edges": []}


@pytest.mark.parametrize("entry", [None, {"value": None}, {"type": "FILE"}], ids=["null", "wrapped null", "a type"])
def test_a_required_input_with_only_such_an_entry_is_still_refused(registry: NodeRegistry, entry: Any) -> None:
    """Guard: nothing Validate refuses today starts passing."""
    result = validate_workflow(_input_fastq({"inputs": {"reads": entry}}), registry)

    assert not result.valid
    assert [issue["code"] for issue in result.node_errors["fq"]] == ["missing_required_input"]


def test_an_entry_without_a_shape_is_a_warning_and_no_refusal(registry: NodeRegistry) -> None:
    """Guard: nothing that passes today is refused; the person is told once, by name."""
    workflow = _input_fastq(
        {"params": {"reads": "/data/a.fq", "sample_name": "s1"},
         "inputs": {"reads": "/data/a.fq", "sample_name": None}}
    )

    result = validate_workflow(workflow, registry)

    assert result.valid, result.errors
    said = [warning for warning in result.warnings if "'sample_name'" in warning]
    assert len(said) == 1, result.warnings
    assert "holds nothing" in said[0]


class _Shapes:
    """One input that takes an object and one that does not."""

    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"settings": ("JSON", {}), "label": ("STRING", {})}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        return {"outputs": {"out": context.node_id}}


class _ShapeRegistry:
    def get(self, node_type: str) -> type | None:
        return _Shapes if node_type == "shapes" else None


def test_an_object_is_a_value_where_the_input_declares_one_and_not_elsewhere() -> None:
    workflow = {
        "nodes": [{"id": "s", "type": "shapes", "inputs": {"settings": {"a": 1}, "label": {"a": 1}}}],
        "edges": [],
    }

    result = validate_workflow(workflow, _ShapeRegistry())

    assert result.valid, result.errors
    assert [warning for warning in result.warnings if "'settings'" in warning] == []
    said = [warning for warning in result.warnings if "'label'" in warning]
    assert len(said) == 1, result.warnings
    assert "a description of a value" in said[0]
