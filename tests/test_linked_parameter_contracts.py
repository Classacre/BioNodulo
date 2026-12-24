"""The data contracts do not judge a parameter that a link feeds by the value in its field.

The run replaces that value, and the parameter's default, with what the link
delivers, which nobody knows before the run. A contract that depends on such a
parameter is unverified, for Validate and at the start of a run alike.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.nodes.semantic_contracts import (
    Clause,
    Guarantee,
    NodeSemanticContract,
    SemanticContractLibrary,
    SemanticDimension,
)
from bionodulo.workflow.semantic_checks import check_workflow_semantics
from bionodulo.workflow.validation import validate_workflow


def _node(node_id: str, node_type: str, **values: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "position": [0, 0], "params": {}, **values}


def _link(source: str, output: str, target: str, port: str) -> dict[str, Any]:
    return {
        "id": f"{source}-{target}.{port}",
        "from": {"node": source, "output": output},
        "to": {"node": target, "input": port},
    }


def _normalized_into_deseq2(*, linked: bool, **normalize: Any) -> dict[str, Any]:
    """DESeq2 wants raw counts; normalize_data hands on what its parameter ``method`` says, which a link may feed."""
    nodes = [
        _node("counts", "input_file", params={"file_path": "counts.csv"}),
        _node("normalize", "normalize_data", **normalize),
        _node("de", "deseq2"),
    ]
    edges = [
        _link("counts", "file", "normalize", "table"),
        _link("normalize", "normalized_table", "de", "count_matrix"),
    ]
    if linked:
        nodes.append(_node("text", "string_format", params={"template": "log2"}))
        edges.append(_link("text", "text", "normalize", "method"))
    return {"nodes": nodes, "edges": edges}


def _violations(workflow: dict[str, Any], registry: NodeRegistry, tmp_path: Path) -> list[str]:
    """The violated states, by Validate and at the start of a run, which must agree."""
    result = validate_workflow(workflow, registry)
    reported = [
        entry["message"] for entries in result.node_errors.values() for entry in entries
        if entry["code"] == "semantic_violation"
    ]
    run = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry)
    refused = run.check_semantics(workflow)
    assert reported == [violation.explanation() for violation in refused.violations]
    assert refused.ok is not bool(reported)
    return [str(violation.observed_value) for violation in refused.violations]


CPM_IN_THE_FIELD: dict[str, dict[str, Any]] = {
    "params": {"params": {"method": "cpm"}},
    "widgets": {"widgets": {"method": "cpm"}},
    "inputs": {"inputs": {"method": "cpm"}},
    "value in inputs": {"inputs": {"method": {"value": "cpm"}}},
}


@pytest.mark.parametrize("field", CPM_IN_THE_FIELD)
def test_the_field_of_a_parameter_counts_only_without_a_link_into_it(
    builtin_registry: NodeRegistry, tmp_path: Path, field: str
) -> None:
    values = CPM_IN_THE_FIELD[field]

    assert _violations(_normalized_into_deseq2(linked=False, **values), builtin_registry, tmp_path) == ["cpm"]
    assert _violations(_normalized_into_deseq2(linked=True, **values), builtin_registry, tmp_path) == []


class _Trim:
    """Its default says ``yes``, which breaks the contract below."""

    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"data": ("FILE",)}, "optional": {"strict": ("STRING", {"default": "yes"})}}


class _Raw:
    RETURN_NAMES = ("out", "word")

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}}


class _Registry:
    def get(self, node_type: str) -> type | None:
        return {"raw": _Raw, "trim": _Trim}.get(node_type)


def _library(*, clauses: tuple[Clause, ...] = (), guarantees: tuple[Guarantee, ...] = ()) -> SemanticContractLibrary:
    return SemanticContractLibrary(
        dimensions=(SemanticDimension(name="state", values=("unknown", "raw", "clean")),),
        contracts=(
            NodeSemanticContract(
                node_type="raw", outputs={"out": [Guarantee(dimension="state", op="set", value="raw")], "word": []}
            ),
            NodeSemanticContract(
                node_type="trim", inputs={"data": list(clauses)}, outputs={"out": list(guarantees)}
            ),
        ),
    )


def _raw_into_trim(*, linked: bool) -> dict[str, Any]:
    edges = [_link("raw", "out", "trim", "data")]
    if linked:
        edges.append(_link("raw", "word", "trim", "strict"))
    return {"nodes": [_node("raw", "raw"), _node("trim", "trim")], "edges": edges}


def test_an_assumption_that_a_linked_parameter_decides_is_unverified_and_said_so() -> None:
    """The default of ``strict`` asks for clean data and the data is raw."""
    library = _library(
        clauses=(Clause(dimension="state", operator="param_map", param="strict", param_map={"yes": "clean"}),)
    )

    by_default = check_workflow_semantics(_raw_into_trim(linked=False), library, registry=_Registry())
    linked = check_workflow_semantics(_raw_into_trim(linked=True), library, registry=_Registry())

    assert [violation.required_value for violation in by_default.violations] == ["clean"]
    assert linked.ok and linked.violations == []
    assert "node 'trim' has an unresolved state assumption parameter 'strict'; the assumption is unverified" in (
        linked.warnings
    )


@pytest.mark.parametrize(
    "guarantee",
    [
        Guarantee(dimension="state", op="param_map", param="strict", param_map={"yes": "clean"}),
        Guarantee(dimension="state", op="param_tuple_map", params=("strict",), param_map={"yes": "clean"}),
    ],
    ids=["one parameter", "several parameters"],
)
def test_what_a_step_hands_on_is_unknown_when_a_linked_parameter_decides_it(guarantee: Guarantee) -> None:
    library = _library(guarantees=(guarantee,))

    states = {
        linked: check_workflow_semantics(_raw_into_trim(linked=linked), library, registry=_Registry()).node_states
        for linked in (False, True)
    }

    assert states[False]["trim"]["out"] == {"state": "clean"}
    assert states[True]["trim"]["out"] == {"state": "unknown"}
