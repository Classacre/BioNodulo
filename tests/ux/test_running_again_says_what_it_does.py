"""A workflow whose steps were put into subgraphs runs, a mismatched link is named before the run, and a retry says why.

What the editor makes of the sentences and the events is tested in
``web/src/test`` (``linkTypes.test.ts``, ``retriedSteps.test.tsx``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.api.routes.run_logs import _failed_attempt
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.workflow.link_types import types_disagree
from bionodulo.workflow.validation import validate_workflow
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.templates import levels, load_template, template_paths

LINK_TYPES = json.loads((Path(__file__).parents[1] / "fixtures" / "link_types.json").read_text(encoding="utf-8"))
TEMPLATES = [path.stem for path in template_paths()]


def _link(source: str, output: str, target: str, input_name: str) -> dict[str, Any]:
    return {"from": {"node": source, "output": output}, "to": {"node": target, "input": input_name}}


def _in_a_group(workflow: dict[str, Any], node_ids: list[str], group: str = "group") -> dict[str, Any]:
    """*workflow* with these steps in one subgraph, as Convert to subgraph makes it: every link across is a port."""
    inside = set(node_ids)
    inputs: dict[str, dict[str, str]] = {}
    outputs: dict[str, dict[str, str]] = {}
    inner_edges, outer_edges = [], []
    for edge in workflow["edges"]:
        start, end = edge["from"], edge["to"]
        if start["node"] in inside and end["node"] in inside:
            inner_edges.append(edge)
            continue
        if end["node"] in inside:
            name = f"in__{end['node']}__{end['input']}"
            inputs[name] = {"name": name, "type": "ANY", "innerNodeId": end["node"], "innerSlot": end["input"]}
            edge = {**edge, "to": {"node": group, "input": name}}
        elif start["node"] in inside:
            name = f"out__{start['node']}__{start['output']}"
            outputs[name] = {"name": name, "type": "ANY", "innerNodeId": start["node"], "innerSlot": start["output"]}
            edge = {**edge, "from": {"node": group, "output": name}}
        outer_edges.append(edge)
    host = {"id": group, "type": "subgraph", "params": {
        "workflow": {"nodes": [node for node in workflow["nodes"] if node["id"] in inside], "edges": inner_edges},
        "input_ports": list(inputs.values()), "output_ports": list(outputs.values()),
    }}
    return {**workflow, "nodes": [*(node for node in workflow["nodes"] if node["id"] not in inside), host], "edges": outer_edges}


def _missing(workflow: dict[str, Any]) -> list[str]:
    result = validate_workflow(workflow, shared_builtin_registry())
    return [error for error in result.errors if "missing required input" in error]


# --- Steps in a subgraph ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", TEMPLATES)
def test_every_step_of_a_template_still_has_its_inputs_in_a_subgraph(name: str) -> None:
    workflow = load_template(name)
    assert _missing(workflow) == []

    for node in list(workflow["nodes"]):
        if node["type"] != "subgraph":
            workflow = _in_a_group(workflow, [node["id"]], f"group_{node['id']}")

    assert _missing(workflow) == []


def test_the_two_previews_of_the_protein_template_run_from_a_subgraph() -> None:
    workflow = load_template("protein_structure_database_workflow")
    previews = [node["id"] for node in workflow["nodes"] if node["type"] in ("table_preview", "text_preview")][:2]

    result = validate_workflow(_in_a_group(workflow, previews), shared_builtin_registry())

    assert len(previews) == 2
    assert result.valid, result.errors


def _all_inputs_through_ports(node_type: str, required: list[str], *, linked: bool, **host: Any) -> dict[str, Any]:
    ports = [{"name": f"p_{name}", "type": "ANY", "innerNodeId": "step", "innerSlot": name} for name in required]
    links = [_link("source", "passthrough", "group", port["name"]) for port in ports] if linked else []
    return {
        "nodes": [
            {"id": "source", "type": "retry", "params": {"input": "x"}},
            {"id": "group", "type": "subgraph", **host, "params": {
                "workflow": {"nodes": [{"id": "step", "type": node_type, "params": {}}], "edges": []},
                "input_ports": ports, "output_ports": [],
            }},
        ],
        "edges": links,
    }


def test_an_input_of_any_kind_that_a_port_feeds_counts_as_filled() -> None:
    """Every step of the library with all its required inputs behind ports, so every kind of input."""
    registry = shared_builtin_registry()
    refused: list[str] = []
    checked = 0
    for node_type, node_class in sorted(registry.all().items()):
        required = list(node_class.INPUT_TYPES().get("required") or {})
        if not required:
            continue
        checked += 1
        refused += _missing(_all_inputs_through_ports(node_type, required, linked=True))

    assert checked > 1000
    assert refused == []


def test_an_input_behind_a_port_that_nothing_feeds_is_still_missing() -> None:
    workflow = _all_inputs_through_ports("fastqc", ["reads"], linked=False)

    assert _missing(workflow) == ["Subgraph 'group': Node 'step' (fastqc) missing required input 'reads'"]


@pytest.mark.parametrize("flag", ["muted", "bypassed"])
def test_what_a_port_would_feed_is_not_missing_in_a_subgraph_that_does_not_run(flag: str) -> None:
    assert _missing(_all_inputs_through_ports("fastqc", ["reads"], linked=True, ui={flag: True})) == []


def test_a_step_two_subgraphs_deep_gets_its_input_through_both() -> None:
    workflow = _all_inputs_through_ports("fastqc", ["reads"], linked=True)

    assert _missing(_in_a_group(workflow, ["group"], "around")) == []


def test_the_body_of_a_loop_in_a_subgraph_reads_the_item() -> None:
    workflow = {
        "nodes": [
            {"id": "loop", "type": "foreach", "params": {"items": ["a.fastq"]}},
            {"id": "check", "type": "fastqc", "params": {}},
            {"id": "report", "type": "multiqc", "params": {}},
        ],
        "edges": [
            _link("loop", "iteration", "check", "reads"),
            _link("check", "report_dir", "report", "reports"),
            _link("report", "report", "loop", "body_result"),
        ],
    }
    assert _missing(workflow) == []

    assert _missing(_in_a_group(workflow, ["check", "report"])) == []
    assert _missing(_in_a_group(workflow, ["check"])) == []


@pytest.mark.asyncio
async def test_a_step_in_a_subgraph_runs_with_what_the_port_brings(tmp_path: Path) -> None:
    table = tmp_path / "genes.tsv"
    table.write_text("gene\tcount\nTP53\t10\nMYC\t300\n", encoding="utf-8", newline="\n")
    workflow = {
        "nodes": [
            {"id": "file", "type": "input_file", "params": {"source": "local", "file": str(table)}},
            {"id": "rows", "type": "filter_rows", "params": {"column": "gene", "operator": "equals", "value": "MYC"}},
            {"id": "again", "type": "filter_rows", "params": {"column": "count", "operator": ">", "value": "5"}},
        ],
        "edges": [_link("file", "file", "rows", "table"), _link("rows", "filtered_table", "again", "table")],
    }
    grouped = _in_a_group(workflow, ["rows", "again"])
    registry = shared_builtin_registry()
    assert validate_workflow(grouped, registry).valid

    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry)
    result = await executor.execute("grouped", grouped, emit=lambda *_: None)

    assert result["status"] == "completed", result
    written = list((tmp_path / "runs").glob("grouped/group/**/*.tsv"))
    assert any(path.read_text(encoding="utf-8") == "gene\tcount\nMYC\t300\n" for path in written), written


# --- Links whose types do not match ----------------------------------------------------------------


def _about_types(workflow: dict[str, Any]) -> list[str]:
    result = validate_workflow(workflow, shared_builtin_registry())
    return [warning for warning in result.warnings if "but the link from" in warning]


def test_a_link_that_brings_another_kind_of_data_is_a_warning_and_no_error() -> None:
    """The editor reads the same sentences (linkTypes.test.ts)."""
    assert _about_types(LINK_TYPES["workflow"]) == LINK_TYPES["warnings"]
    assert validate_workflow(LINK_TYPES["workflow"], shared_builtin_registry()).valid


@pytest.mark.parametrize("name", TEMPLATES)
def test_no_shipped_template_gets_a_warning_about_types(name: str) -> None:
    assert _about_types(load_template(name)) == []
    # Inside a subgraph a link is read the same way.
    assert all(_about_types(level) == [] for level in levels(load_template(name)))


@pytest.mark.parametrize(("brings", "takes", "disagree"), [
    ("GFF_GTF", "FASTQ_LIST", True),
    ("TSV", "INT", True),
    ("FILE", "FLOAT", True),
    ("INT", "BAM", True),
    ("VCF", "BAM", True),
    ("IMAGE", "FASTA", True),
    ("BAI", "BAM", True),
    # Of one family, or often taken for each other.
    ("FASTQ_PAIRED", "FASTQ", False),
    ("FASTA", "FASTQ", False),
    ("TSV", "BED", False),
    ("BAM", "FASTQ_LIST", False),
    ("BAM", "BED", False),
    ("INT", "FLOAT", False),
    # One end does not say what it holds.
    ("FILE", "BAM", False),
    ("TSV", "FILE", False),
    ("JSON", "INT", False),
    ("STRING", "INT", False),
    ("ANY", "BAM", False),
    ("GFF", "FASTQ|FILE", False),
    ("", "BAM", False),
])
def test_types_disagree_only_where_both_ends_are_known(brings: str, takes: str, disagree: bool) -> None:
    def names(text: str) -> frozenset[str]:
        return frozenset(name for name in text.split("|") if name)

    assert types_disagree(names(brings), names(takes)) is disagree


# --- A step that is tried again --------------------------------------------------------------------


class _Refuses:
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"input": ("ANY", {})}, "optional": {"api_key": ("STRING", {"default": ""})}}

    def run(self, context: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError(f"refused with {kwargs['api_key']}")


class _RetryBeside:
    """The shipped steps, and one that always fails."""

    def __init__(self) -> None:
        self.base = shared_builtin_registry()

    def get(self, node_type: str) -> Any:
        return _Refuses if node_type == "refuses" else self.base.get(node_type)


@pytest.mark.asyncio
async def test_a_retry_says_why_the_attempt_failed_and_when_the_next_one_starts(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            {"id": "again", "type": "retry", "params": {"input": "x", "max_retries": 2, "delay_seconds": 0.01}},
            {"id": "step", "type": "refuses", "params": {"api_key": "made-up-value-1234"}},
        ],
        "edges": [_link("again", "passthrough", "step", "input")],
    }
    events: list[tuple[str, dict[str, Any]]] = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_RetryBeside())

    await executor.execute("tries", workflow, emit=lambda event, data: events.append((event, data)))

    retries = [data for event, data in events if event == "node_retry"]
    assert [(data["attempt"], data["max_attempts"]) for data in retries] == [(2, 3), (3, 3)]
    assert all(data["delay_seconds"] > 0 for data in retries)
    # As in the error of the step, a password that somebody typed is left out.
    assert [data["error"] for data in retries] == ["refused with ***"] * 2


def test_the_stored_log_has_a_line_for_each_failed_attempt() -> None:
    line = _failed_attempt("step", {
        "attempt": 2, "max_attempts": 3, "delay_seconds": 3.0, "error": "Execution failed for step: no such column",
    })
    assert line == "Attempt 1 of 3 failed, tried again 3 s later: no such column"
    # Stored before the event had a reason.
    assert _failed_attempt("step", {"attempt": 3, "max_attempts": 3}) == "Attempt 2 of 3 failed, tried again"
