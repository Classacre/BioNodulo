"""The workflow check names a Retry or Filter Rows step whose setting names a step or a folder that is not there.

The sentences of tests/fixtures/names_without_a_step.json are read by the
editor's tests too (web/src/test/namesWithoutAStep.test.tsx), which turn them
into rows of the issue list.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.workflow.validation import validate_selection, validate_workflow
from tests.support.builtin_registry import shared_builtin_registry

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "names_without_a_step.json").read_text(encoding="utf-8"))
TEMPLATES = sorted((ROOT / "templates").glob("*.json"))


def _warnings(workflow: dict[str, Any]) -> list[str]:
    result = validate_workflow(workflow, shared_builtin_registry())
    return [warning for warning in result.warnings if " names no " in warning]


def _node(node_id: str, node_type: str, **params: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "params": params}


def _group(node_id: str, *nodes: dict[str, Any], **ports: Any) -> dict[str, Any]:
    return _node(node_id, "subgraph", workflow={"nodes": list(nodes), "edges": []}, input_ports=[], output_ports=[], **ports)


def _retry(value: Any) -> dict[str, Any]:
    return _node("again", "retry", only_retry_specific_nodes=value)


def _rows(value: str, **more: Any) -> dict[str, Any]:
    return _node("rows", "filter_rows", **{"table": "t.tsv", "column": "subgraph", "operator": "startswith", "value": value, **more})


def _of(*nodes: dict[str, Any], edges: list[Any] | None = None) -> dict[str, Any]:
    return {"nodes": list(nodes), "edges": edges or []}


def _as_opened_by_an_older_version(template: dict[str, Any]) -> dict[str, Any]:
    """The template with new ids for the steps of its first level, as the gallery gave them, and the settings as they were."""
    workflow = copy.deepcopy(template)
    new = {node["id"]: f"{node['type']}_{number:08x}" for number, node in enumerate(workflow["nodes"], 1)}
    for node in workflow["nodes"]:
        node["id"] = new[node["id"]]
        if "parentId" in node:
            node["parentId"] = new[node["parentId"]]
    for link in workflow["edges"]:
        for end in ("from", "to"):
            link[end]["node"] = new[link[end]["node"]]
    return workflow


def test_the_sentences_are_those_the_editor_reads() -> None:
    assert _warnings(FIXTURE["workflow"]) == FIXTURE["warnings"]


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda path: path.stem)
def test_no_template_names_a_step_it_does_not_have(path: Path) -> None:
    assert _warnings(json.loads(path.read_text(encoding="utf-8"))) == []


@pytest.mark.parametrize(
    ("template", "named"),
    [
        ("assembly_pipeline", ["spades_001"]),
        ("metagenomics_pipeline", ["kraken2_001", "humann_001"]),
        ("variant_calling_pipeline", ["gatk_001"]),
        ("robust_designer", ["e1/fe_pairs/", "e2/fe_b1/"] * 4 + ["e1/fe_pairs/"]),
    ],
)
def test_a_copy_opened_by_an_older_version_is_named(template: str, named: list[str]) -> None:
    workflow = json.loads((ROOT / "templates" / f"{template}.json").read_text(encoding="utf-8"))
    result = validate_workflow(_as_opened_by_an_older_version(workflow), shared_builtin_registry())

    assert result.valid
    warnings = [warning for warning in result.warnings if " names no " in warning]
    assert [warning.split(" with '")[1].split("'")[0] for warning in warnings] == named


@pytest.mark.parametrize(
    ("value", "missing"),
    [
        ("", []), (None, []), ([], []), (" , ", []),
        ("trim", []), (" trim , call", []), (["trim", "call"], []),
        ("Trim", ["Trim"]), ("trim,gone", ["gone"]), (["gone", "gone"], ["gone"]),
        # What went into a group stays in the list beside it, for when the group is unpacked.
        ("inside, group", []), ("deeper, group", []), ("inside", ["inside"]), ("inside, trim", ["inside"]),
        ("{{which}}", []),
    ],
)
def test_the_list_of_a_retry_step(value: Any, missing: list[str]) -> None:
    group = _group("group", _node("inside", "note"), _group("inner", _node("deeper", "note")))
    found = _warnings(_of(_node("trim", "note"), _node("call", "note"), group, _retry(value)))

    assert len(found) == bool(missing)
    if missing:
        assert "with " + ", ".join(f"'{name}'" for name in missing) + ", so" in found[0]


def test_a_retry_step_inside_a_group_does_not_reach_the_steps_around_it() -> None:
    inside = _group("group", _node("trim", "note"), _retry("trim, call"))
    assert [warning.partition(" Enter")[0] for warning in _warnings(_of(_node("call", "note"), inside))] == [
        "Subgraph 'group': Node 'again' (retry): 'only_retry_specific_nodes' names no step beside this one with 'call', "
        "so nothing is tried again for it."
    ]


def _with_loops(rows: dict[str, Any], **of_the_table: Any) -> dict[str, Any]:
    loop = _node("fe_pairs", "foreach", items=["a"])
    return _of(_group("e1", loop, _group("deep", copy.deepcopy(loop))), _node("Top", "foreach", items=["a"]),
               _node("table", "campaign_results_builder", **of_the_table), rows)


@pytest.mark.parametrize(
    ("value", "is_there"),
    [
        ("e1/fe_pairs/", True), ("e1/fe_pairs", True), ("e1/", True), ("e1", True), ("e1/deep/fe_pairs/", True),
        ("top/iterations/0001/x", True), ("e1-run2/fe_pairs/", True), ("e1/fe_", True), ("", True), ("{{which}}/", True),
        ("e1/fe_/", False), ("e2/fe_pairs/", False), ("fe_pairs/", False), ("e1/fe_pairs_2/", False), ("e1/deep/x/", False),
    ],
)
def test_the_folder_a_filter_rows_step_picks(value: str, is_there: bool) -> None:
    assert len(_warnings(_with_loops(_rows(value)))) == (not is_there)


def test_the_second_condition_and_a_whole_name_are_looked_at_too() -> None:
    second = _rows("e1/", column_2="subgraph", operator_2="==", value_2="e9/fe_pairs")
    assert ["'value_2' names no group or loop" in warning for warning in _warnings(_with_loops(second))] == [True]
    assert len(_warnings(_with_loops(_rows("e1/fe_", operator="equals")))) == 1


@pytest.mark.parametrize("more", [{"column": "sample"}, {"operator": "contains"}, {"operator": "not_equals"}, {"operator": "regex"}])
def test_another_column_or_a_condition_that_names_no_folder_is_not_judged(more: dict[str, Any]) -> None:
    assert _warnings(_with_loops(_rows("e9/", **more))) == []


def test_only_a_table_of_this_run_holds_its_folders() -> None:
    """Any other table can have a column of that name, and a table of another run has the folders of another workflow."""
    assert _warnings(_of(_rows("e9/"))) == []
    assert _warnings(_with_loops(_rows("e9/"), run_dir="/data/runs/other")) == []


def test_nothing_is_said_of_a_step_that_does_not_run_or_a_value_a_link_brings() -> None:
    for step in (_retry("gone"), _rows("e9/")):
        workflow = _with_loops(step)
        assert len(_warnings(workflow)) == 1
        assert _warnings(_with_loops({**step, "ui": {"muted": True}})) == []
        fed = "only_retry_specific_nodes" if step["type"] == "retry" else "value"
        link = {"from": {"node": "text", "output": "value"}, "to": {"node": step["id"], "input": fed}}
        assert _warnings({**workflow, "nodes": [*workflow["nodes"], _node("text", "string")], "edges": [link]}) == []


def test_a_check_of_selected_steps_does_not_miss_the_steps_it_does_not_see() -> None:
    workflow = _of(_node("call", "string", value="x"), _retry("call"))
    result, _scope = validate_selection(workflow, shared_builtin_registry(), ["again"])
    assert not [warning for warning in result.warnings if " names no " in warning]
