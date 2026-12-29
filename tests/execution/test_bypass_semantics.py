"""A connection that carries nothing skips its consumer, everywhere.

A muted node, a bypassed node's unfilled output and a skipped node hand
nothing on. Whatever is connected to them is skipped with ``inactive_branch``;
it never runs on its own default in place of the connection. These tests pin
that rule inside subgraphs and inside loop and try/catch bodies, and that the
dry run and the semantic check take the same decisions as the run. They also
cover what a run records for later: no secret in ``run_metadata.json``, and
``INPUT_TYPES`` asked again for every run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.core.credentials import redact_secret_text
from bionodulo.execution.engine import artifacts, node_policy
from bionodulo.execution.engine.subgraph import subgraph_seed
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry

DEFAULT_REFERENCE = "builtin_phiX.fa"


class Const:
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("STRING", {"default": "hg38"})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: str, **_: Any) -> dict[str, Any]:
        return {"outputs": {"value": value}}


class Ref:
    """A reference genome: the input a muted provider withholds in these tests."""

    RETURN_TYPES = ("FASTA",)
    RETURN_NAMES = ("fasta",)
    calls: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"build": ("STRING", {"default": "hg38"})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, build: str, **_: Any) -> dict[str, Any]:
        Ref.calls.append(context.node_id)
        return {"outputs": {"fasta": f"{build}.fa"}}


class Align:
    """Runs on a default reference when nothing is connected: the substitute that must not happen."""

    RETURN_TYPES = ("ANY", "INT")
    RETURN_NAMES = ("out", "count")
    REQUIRED_EXECUTABLES = ["bwa"]
    REQUIRES_GPU = True
    calls: list[tuple[str, Any, Any]] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"value": ("ANY", {})},
            "optional": {"reference": ("FASTA", {"default": DEFAULT_REFERENCE})},
            "hidden": {},
        }

    async def run(self, context: Any, value: Any = None, reference: Any = None, **_: Any) -> dict[str, Any]:
        Align.calls.append((context.node_id, value, reference))
        return {"outputs": {"out": f"aligned({value} vs {reference})", "count": len(Align.calls)}}


class Fail:
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        raise RuntimeError("the tool exploded")


class Trim:
    RETURN_TYPES = ("FASTQ", "HTML")
    RETURN_NAMES = ("trimmed", "report")
    REQUIRED_EXECUTABLES = ["fastp"]
    calls: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"reads": ("FASTQ", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, reads: Any = None, **_: Any) -> dict[str, Any]:
        Trim.calls.append(context.node_id)
        return {"outputs": {"trimmed": f"trimmed({reads})", "report": "report.html"}}


class Call:
    RETURN_TYPES = ("VCF",)
    RETURN_NAMES = ("vcf",)
    REQUIRED_EXECUTABLES = ["bcftools"]
    calls: list[dict[str, Any]] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"reads": ("FASTQ", {})}, "optional": {"known_sites": ("FASTQ", {})}, "hidden": {}}

    async def run(self, context: Any, reads: Any = None, known_sites: Any = None, **_: Any) -> dict[str, Any]:
        Call.calls.append({"reads": reads, "known_sites": known_sites})
        return {"outputs": {"vcf": f"called({reads}, known_sites={known_sites})"}}


class Reads:
    RETURN_TYPES = ("FASTQ",)
    RETURN_NAMES = ("reads",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: Path) -> dict[str, Path]:
        return {"reads": output_dir / "sample_R1.fastq"}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        return {"outputs": {"reads": "sample_R1.fastq"}}


class UnplannedReads:
    """A source that says nothing about its outputs before it runs, like most nodes."""

    RETURN_TYPES = ("FASTQ",)
    RETURN_NAMES = ("reads",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        return {"outputs": {"reads": "unplanned.fastq"}}


STUBS: dict[str, type] = {
    "const": Const,
    "ref": Ref,
    "align": Align,
    "fail": Fail,
    "trim": Trim,
    "call": Call,
    "reads": Reads,
    "unplanned_reads": UnplannedReads,
}


class Registry:
    """The stubs above, plus the real flow-control and alignment classes by name."""

    def __init__(self, extra: dict[str, type] | None = None) -> None:
        self._stubs = {**STUBS, **(extra or {})}
        self._real = NodeRegistry.create_isolated()

    def get(self, node_type: str) -> type | None:
        return self._stubs.get(node_type) or self._real.get(node_type)


@pytest.fixture(autouse=True)
def _reset_calls() -> None:
    Ref.calls = []
    Align.calls = []
    Trim.calls = []
    Call.calls = []


def _node(node_id: str, node_type: str, params: dict[str, Any] | None = None, **ui: Any) -> dict[str, Any]:
    """A node as the editor saves it."""
    node: dict[str, Any] = {"id": node_id, "type": node_type, "position": [0, 0], "params": params or {}}
    if ui:
        node["ui"] = ui
    return node


def _edge(source: str, output: str, target: str, port: str) -> dict[str, Any]:
    return {"id": f"{source}.{output}-{target}.{port}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


def _executor(tmp_path: Path, extra: dict[str, type] | None = None) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry(extra))


async def _run(
    tmp_path: Path, workflow: dict[str, Any], extra: dict[str, type] | None = None, **options: Any
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    result = await _executor(tmp_path, extra).execute(
        "run", workflow, force=True, options=options or None, emit=lambda event, data: events.append((event, data))
    )
    return result, events


def _statuses(result: dict[str, Any]) -> dict[str, str]:
    return {node_id: entry["status"] for node_id, entry in result["node_results"].items()}


def _skips(events: list[tuple[str, dict[str, Any]]], node_id: str) -> list[dict[str, Any]]:
    return [data for event, data in events if event == "node_skip" and data["node_id"] == node_id]


def _warn_events(events: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    """Every warning the run sent to its log, from the outer graph and from inside subgraphs."""
    return [data for event, data in events if event == "log" and data.get("level") == "warn"]


# ---------------------------------------------------------------------------
# Inside a subgraph
# ---------------------------------------------------------------------------


def _subgraph_workflow(**inner_ui: Any) -> dict[str, Any]:
    port = {"innerNodeId": "t", "type": "FASTQ"}
    subgraph = _node(
        "sub",
        "subgraph",
        {
            "workflow": {"nodes": [_node("t", "trim", None, **inner_ui)], "edges": []},
            "input_ports": [{"name": "reads", "innerSlot": "reads", **port}],
            "output_ports": [{"name": "trimmed", "innerSlot": "trimmed", **port}],
        },
    )
    return {
        "nodes": [_node("src", "reads"), subgraph, _node("call", "call")],
        "edges": [
            _edge("src", "reads", "call", "reads"),
            _edge("src", "reads", "sub", "reads"),
            _edge("sub", "trimmed", "call", "known_sites"),
        ],
    }


@pytest.mark.asyncio
async def test_a_muted_node_inside_a_subgraph_skips_the_consumer_of_the_exported_port(tmp_path: Path) -> None:
    result, events = await _run(tmp_path, _subgraph_workflow(muted=True))

    assert result["status"] == "completed"
    # The optional input was connected; running without it would be a
    # different analysis that looks the same.
    assert Call.calls == []
    assert Trim.calls == []
    assert "trimmed" not in result["node_results"]["sub"]["outputs"]
    assert result["node_results"]["call"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "sub", "source_output": "trimmed"},
    }
    warning = result["metadata"]["warnings"][0]
    assert warning["node_id"] == "sub" and warning["cause"] == "subgraph"
    assert warning["message"] == (
        'Subgraph "sub" left its output trimmed empty (inner node "t" was muted).'
        " 1 node was skipped because of it: call."
    )
    assert ("log", {"run_id": "run", "node_id": "sub", "level": "warn", "message": warning["message"]}) in events


@pytest.mark.asyncio
async def test_a_subgraph_with_all_inner_nodes_active_still_exports_the_value(tmp_path: Path) -> None:
    result, _events = await _run(tmp_path, _subgraph_workflow())

    assert Call.calls == [{"reads": "sample_R1.fastq", "known_sites": "trimmed(sample_R1.fastq)"}]
    assert "warnings" not in result["metadata"]


@pytest.mark.asyncio
async def test_a_bypassed_node_inside_a_subgraph_exports_what_it_passes_on(tmp_path: Path) -> None:
    result, _events = await _run(tmp_path, _subgraph_workflow(bypassed=True))

    assert Trim.calls == []
    assert Call.calls == [{"reads": "sample_R1.fastq", "known_sites": "sample_R1.fastq"}]
    assert _statuses(result) == {"src": "completed", "sub": "completed", "call": "completed"}


def _nested_subgraph_workflow(**inner_ui: Any) -> dict[str, Any]:
    """Like :func:`_subgraph_workflow`, with the trim step one subgraph deeper: sub > inner > t."""
    workflow = _subgraph_workflow(**inner_ui)
    sub = workflow["nodes"][1]
    port = {"innerNodeId": "inner", "type": "FASTQ"}
    sub["params"] = {
        "workflow": {"nodes": [_node("inner", "subgraph", sub["params"])], "edges": []},
        "input_ports": [{"name": "reads", "innerSlot": "reads", **port}],
        "output_ports": [{"name": "trimmed", "innerSlot": "trimmed", **port}],
    }
    return workflow


@pytest.mark.asyncio
async def test_a_muted_node_two_subgraphs_deep_skips_the_consumer_of_the_exported_port(tmp_path: Path) -> None:
    result, events = await _run(tmp_path, _nested_subgraph_workflow(muted=True))

    # The inner subgraph completed, but with its exported port empty. The outer
    # subgraph must not hand that on as None.
    assert result["status"] == "completed"
    assert Call.calls == []
    assert Trim.calls == []
    assert "trimmed" not in result["node_results"]["sub"]["outputs"]
    assert result["node_results"]["call"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "sub", "source_output": "trimmed"},
    }
    warning = result["metadata"]["warnings"][0]
    assert warning["node_id"] == "sub" and warning["cause"] == "subgraph"
    assert warning["empty_outputs"] == ["trimmed"] and warning["skipped_nodes"] == ["call"]
    assert warning["message"] == (
        'Subgraph "sub" left its output trimmed empty (inner node "inner" left trimmed empty).'
        " 1 node was skipped because of it: call."
    )
    assert ("log", {"run_id": "run", "node_id": "sub", "level": "warn", "message": warning["message"]}) in events


@pytest.mark.asyncio
async def test_the_dry_run_skips_the_consumer_behind_a_muted_node_two_subgraphs_deep(tmp_path: Path) -> None:
    plan = await _executor(tmp_path).dry_run("plan", _nested_subgraph_workflow(muted=True))

    entries = {entry["node_id"]: entry for entry in plan["nodes"]}
    assert entries["sub/inner/t"]["status"] == "muted"
    assert entries["sub/inner"]["inactive_outputs"] == ["trimmed"]
    assert entries["sub"]["inactive_outputs"] == ["trimmed"]
    assert entries["call"]["status"] == "skipped"
    assert entries["call"]["reason"] == "inactive_branch"
    assert entries["call"]["upstream"] == {"source_node": "sub", "source_output": "trimmed"}
    assert entries["call"]["command"] is None
    # Neither fastp (muted) nor bcftools (skipped) is needed.
    assert plan["requirements"]["executables"] == []


@pytest.mark.asyncio
async def test_two_nested_subgraphs_with_all_inner_nodes_active_still_export_the_value(tmp_path: Path) -> None:
    workflow = _nested_subgraph_workflow()
    executor = _executor(tmp_path)

    plan = await executor.dry_run("plan", workflow)
    result = await executor.execute("run", workflow, force=True)

    assert Call.calls == [{"reads": "sample_R1.fastq", "known_sites": "trimmed(sample_R1.fastq)"}]
    assert "warnings" not in result["metadata"]
    assert "inactive_outputs" not in result["node_results"]["sub"]
    assert not any("status" in entry or "inactive_outputs" in entry for entry in plan["nodes"])


def _routed_subgraph_workflow() -> dict[str, Any]:
    """A subgraph that exports both outputs of an if/else: ``src -> sub(gate) -> call`` on the branch not taken."""
    gate = {
        "id": "gate",
        "type": "if_condition",
        "inputs": {"condition_mode": {"value": "not_empty"}, "compare_to": {"value": ""}},
    }
    port = {"innerNodeId": "gate", "type": "FASTQ"}
    subgraph = _node(
        "sub",
        "subgraph",
        {
            "workflow": {"nodes": [gate], "edges": []},
            "input_ports": [{"name": "reads", "innerSlot": "value", **port}],
            "output_ports": [
                {"name": "kept", "innerSlot": "true", **port},
                {"name": "dropped", "innerSlot": "false", **port},
            ],
        },
    )
    return {
        "nodes": [_node("src", "reads"), subgraph, _node("call", "call"), _node("aln", "align")],
        "edges": [
            _edge("src", "reads", "sub", "reads"),
            _edge("src", "reads", "call", "reads"),
            _edge("sub", "dropped", "call", "known_sites"),
            _edge("sub", "kept", "aln", "value"),
        ],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("replayed", [False, True], ids=["first run", "inner node from the cache"])
async def test_a_branch_not_taken_inside_a_subgraph_skips_the_consumer_of_that_port(
    tmp_path: Path, replayed: bool
) -> None:
    executor = _executor(tmp_path)
    workflow = _routed_subgraph_workflow()
    if replayed:
        first = await executor.execute("first", workflow)
        assert first["status"] == "completed"
        assert Call.calls == []

    events: list[tuple[str, dict[str, Any]]] = []
    result = await executor.execute("run", workflow, emit=lambda event, data: events.append((event, data)))

    assert result["status"] == "completed"
    # A replayed if/else must still say which branch it did not take.
    inner_hits = [data["node_id"] for event, data in events if event == "node_cache_hit" and data.get("subgraph_path")]
    assert inner_hits == (["gate"] if replayed else [])
    # Only the consumer of the branch that was taken has run; the other one
    # did not run with None in place of the connection.
    assert Call.calls == []
    assert Align.calls == [("aln", "sample_R1.fastq", DEFAULT_REFERENCE)]
    assert result["node_results"]["aln"]["status"] == ("cached" if replayed else "completed")
    assert result["node_results"]["sub"]["outputs"]["kept"] == "sample_R1.fastq"
    assert "dropped" not in result["node_results"]["sub"]["outputs"]
    assert result["node_results"]["sub"]["inactive_outputs"] == ["dropped"]
    assert result["node_results"]["call"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "sub", "source_output": "dropped"},
    }
    # A branch that was not taken is ordinary control flow: the skip says why,
    # and the run does not warn about it.
    assert "warnings" not in result["metadata"]
    assert _warn_events(events) == []
    assert "withheld_outputs" not in result["node_results"]["sub"]


@pytest.mark.asyncio
async def test_a_merge_behind_a_subgraph_runs_on_the_branch_that_was_taken(tmp_path: Path) -> None:
    workflow = _routed_subgraph_workflow()
    workflow["nodes"] = [node for node in workflow["nodes"] if node["id"] not in ("call", "aln")]
    workflow["nodes"].append({"id": "join", "type": "merge", "inputs": {"strategy": {"value": "first_valid"}}})
    workflow["edges"] = [
        _edge("src", "reads", "sub", "reads"),
        _edge("sub", "dropped", "join", "input_0"),
        _edge("sub", "kept", "join", "input_1"),
    ]

    result, events = await _run(tmp_path, workflow)

    # Merge is the one consumer that accepts an input that carries nothing.
    assert _statuses(result) == {"src": "completed", "sub": "completed", "join": "completed"}
    assert result["node_results"]["join"]["outputs"] == {"merged": "sample_R1.fastq", "received_count": 1}
    # The port is empty for a branch that was not taken: nothing to warn about.
    assert result["node_results"]["sub"]["inactive_outputs"] == ["dropped"]
    assert "warnings" not in result["metadata"]
    assert _warn_events(events) == []


# Why a subgraph's port is empty decides whether the run warns: a muted or
# bypassed node behind it does, a branch that was not taken does not.


def _exporting(
    inner_nodes: list[dict[str, Any]], inner_edges: list[dict[str, Any]], fed: str, read: str
) -> dict[str, Any]:
    """``src -> sub -> call.known_sites``: the port feeds ``<node>.<slot>`` *fed* and exports *read*."""
    fed_node, fed_slot = fed.split(".")
    read_node, read_slot = read.split(".")
    subgraph = _node(
        "sub",
        "subgraph",
        {
            "workflow": {"nodes": inner_nodes, "edges": inner_edges},
            "input_ports": [{"name": "reads", "innerNodeId": fed_node, "innerSlot": fed_slot, "type": "FASTQ"}],
            "output_ports": [{"name": "trimmed", "innerNodeId": read_node, "innerSlot": read_slot, "type": "ANY"}],
        },
    )
    return {
        "nodes": [_node("src", "reads"), subgraph, _node("call", "call")],
        "edges": [
            _edge("src", "reads", "call", "reads"),
            _edge("src", "reads", "sub", "reads"),
            _edge("sub", "trimmed", "call", "known_sites"),
        ],
    }


def _one_deeper(workflow: dict[str, Any], *exported: str) -> dict[str, Any]:
    """Put the subgraph of *workflow* inside one more subgraph that exports the same ports."""
    sub = workflow["nodes"][1]
    port = {"innerNodeId": "inner", "type": "FASTQ"}
    sub["params"] = {
        "workflow": {"nodes": [_node("inner", "subgraph", sub["params"])], "edges": []},
        "input_ports": [{"name": "reads", "innerSlot": "reads", **port}],
        "output_ports": [{"name": name, "innerSlot": name, **port} for name in exported],
    }
    return workflow


def _if_else() -> dict[str, Any]:
    """An if/else named ``gate`` that sends any value it gets to ``true`` and leaves ``false`` empty."""
    return {
        "id": "gate",
        "type": "if_condition",
        "inputs": {"condition_mode": {"value": "not_empty"}, "compare_to": {"value": ""}},
    }


# name: (workflow, the reason the warning gives, or None when the run must not warn)
EMPTY_PORTS: dict[str, tuple[dict[str, Any], str | None]] = {
    "bypassed node that cannot fill the port": (
        _exporting([_node("t", "trim", None, bypassed=True)], [], "t.reads", "t.report"),
        'inner node "t" was bypassed',
    ),
    "bypassed node two subgraphs deep": (
        _one_deeper(_exporting([_node("t", "trim", None, bypassed=True)], [], "t.reads", "t.report"), "trimmed"),
        'inner node "inner" left trimmed empty',
    ),
    "node skipped behind a muted node": (
        _exporting(
            [_node("t", "trim", None, muted=True), _node("x", "align")],
            [_edge("t", "trimmed", "x", "value")],
            "t.reads",
            "x.out",
        ),
        'inner node "x" was skipped',
    ),
    "node skipped behind a bypassed node": (
        _exporting(
            [_node("t", "trim", None, bypassed=True), _node("x", "align")],
            [_edge("t", "report", "x", "value")],
            "t.reads",
            "x.out",
        ),
        'inner node "x" was skipped',
    ),
    "node skipped behind a muted node, two subgraphs deep": (
        _one_deeper(
            _exporting(
                [_node("t", "trim", None, muted=True), _node("x", "align")],
                [_edge("t", "trimmed", "x", "value")],
                "t.reads",
                "x.out",
            ),
            "trimmed",
        ),
        'inner node "inner" left trimmed empty',
    ),
    "node skipped for a branch not taken": (
        _exporting([_if_else(), _node("x", "align")], [_edge("gate", "false", "x", "value")], "gate.value", "x.out"),
        None,
    ),
    "node skipped for a branch not taken, two subgraphs deep": (
        _one_deeper(
            _exporting([_if_else(), _node("x", "align")], [_edge("gate", "false", "x", "value")], "gate.value", "x.out"),
            "trimmed",
        ),
        None,
    ),
    "branch not taken, two subgraphs deep": (
        _one_deeper(_exporting([_if_else()], [], "gate.value", "gate.false"), "trimmed"),
        None,
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(EMPTY_PORTS))
async def test_a_subgraph_port_left_empty_is_warned_about_only_for_a_mute_or_bypass(tmp_path: Path, name: str) -> None:
    workflow, reason = EMPTY_PORTS[name]

    result, events = await _run(tmp_path, workflow)

    # Whatever the cause, the consumer is skipped and never runs on None.
    assert result["status"] == "completed"
    assert Call.calls == []
    assert result["node_results"]["sub"]["inactive_outputs"] == ["trimmed"]
    assert result["node_results"]["call"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "sub", "source_output": "trimmed"},
    }
    outer_warnings = [data for data in _warn_events(events) if "subgraph_path" not in data]
    if reason is None:
        assert "warnings" not in result["metadata"]
        assert _warn_events(events) == []
        assert "withheld_outputs" not in result["node_results"]["sub"]
    else:
        message = f'Subgraph "sub" left its output trimmed empty ({reason}). 1 node was skipped because of it: call.'
        assert [warning["message"] for warning in result["metadata"]["warnings"]] == [message]
        assert outer_warnings == [{"run_id": "run", "node_id": "sub", "level": "warn", "message": message}]
        assert result["node_results"]["sub"]["withheld_outputs"] == ["trimmed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("depth", [1, 2])
async def test_a_muted_node_and_a_branch_not_taken_in_one_subgraph_give_one_warning(tmp_path: Path, depth: int) -> None:
    workflow = _routed_subgraph_workflow()
    params = workflow["nodes"][1]["params"]
    params["workflow"]["nodes"].append(_node("t", "trim", None, muted=True))
    params["input_ports"].append({"name": "more", "innerNodeId": "t", "innerSlot": "reads", "type": "FASTQ"})
    params["output_ports"].append({"name": "trimmed", "innerNodeId": "t", "innerSlot": "trimmed", "type": "FASTQ"})
    workflow["nodes"].append(_node("qc", "align"))
    workflow["edges"].append(_edge("sub", "trimmed", "qc", "value"))
    if depth == 2:
        _one_deeper(workflow, "kept", "dropped", "trimmed")

    result, events = await _run(tmp_path, workflow)

    # Two ports are empty and both consumers are skipped the same way ...
    assert result["node_results"]["sub"]["inactive_outputs"] == ["dropped", "trimmed"]
    for consumer, port in (("call", "dropped"), ("qc", "trimmed")):
        assert result["node_results"][consumer] == {
            "status": "skipped",
            "reason": "inactive_branch",
            "upstream": {"source_node": "sub", "source_output": port},
        }
    assert [call[0] for call in Align.calls] == ["aln"]
    # ... but only the muted node is something the user switched off.
    assert result["node_results"]["sub"]["withheld_outputs"] == ["trimmed"]
    why = 'inner node "t" was muted' if depth == 1 else 'inner node "inner" left trimmed empty'
    message = f'Subgraph "sub" left its output trimmed empty ({why}). 1 node was skipped because of it: qc.'
    warning = result["metadata"]["warnings"]
    assert [(entry["message"], entry["empty_outputs"], entry["skipped_nodes"]) for entry in warning] == [
        (message, ["trimmed"], ["qc"])
    ]
    assert _warn_events(events) == [{"run_id": "run", "node_id": "sub", "level": "warn", "message": message}]


@pytest.mark.asyncio
async def test_a_branch_not_taken_in_the_outer_graph_gives_no_warning(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("src", "reads"), _if_else(), _node("call", "call"), _node("aln", "align")],
        "edges": [
            _edge("src", "reads", "gate", "value"),
            _edge("src", "reads", "call", "reads"),
            _edge("gate", "false", "call", "known_sites"),
            _edge("gate", "true", "aln", "value"),
        ],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["node_results"]["call"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "gate", "source_output": "false"},
    }
    assert "warnings" not in result["metadata"]
    assert _warn_events(events) == []


# ---------------------------------------------------------------------------
# Inside loop and try/catch bodies
# ---------------------------------------------------------------------------

# For each control node: its type, its saved inputs, the port its body result
# returns to, the output of the body node wired back, and the output a later
# node reads.
BODIES: dict[str, tuple[str, dict[str, Any], str, str, str]] = {
    "try_catch": (
        "try",
        {"try_input": "sample.bam", "max_retries": 0, "retry_delay": 0, "catch_errors": ""},
        "_try_result",
        "out",
        "output",
    ),
    "foreach": ("iteration", {"items": ["S1", "S2"]}, "body_result", "out", "results"),
    "parallel_for": ("iteration", {"items": ["S1", "S2"]}, "_parallel_results", "out", "results"),
    "while_loop": (
        "iteration",
        {"condition_mode": "numeric_less", "value": 0, "compare_to": "2", "max_iterations": 5},
        "value",
        "count",
        "results",
    ),
}


def _body_workflow(kind: str, *, provider_is_source: bool, **provider_ui: Any) -> dict[str, Any]:
    """``ref`` feeds the reference of ``aln``, which sits in the body of a *kind* node.

    A foreach, parallel_for or while pulls a provider without inputs into its
    body and reads any other provider from outside; both ways are covered.
    """
    body_port, control_inputs, return_port, returned, read_by_after = BODIES[kind]
    nodes = [
        _node("ref", "ref", None, **provider_ui),
        {"id": "control", "type": kind, "inputs": {name: {"value": value} for name, value in control_inputs.items()}},
        _node("aln", "align"),
        _node("after", "align"),
    ]
    edges = [
        _edge("control", body_port, "aln", "value"),
        _edge("ref", "fasta", "aln", "reference"),
        _edge("aln", returned, "control", return_port),
        _edge("control", read_by_after, "after", "value"),
    ]
    if not provider_is_source:
        nodes.append(_node("build", "const", {"value": "hg38"}))
        edges.append(_edge("build", "value", "ref", "build"))
    return {"nodes": nodes, "edges": edges}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", sorted(BODIES))
@pytest.mark.parametrize("provider_is_source", [True, False])
async def test_a_body_node_reads_the_connected_provider_not_its_default(
    tmp_path: Path, kind: str, provider_is_source: bool
) -> None:
    result, _events = await _run(tmp_path, _body_workflow(kind, provider_is_source=provider_is_source))

    assert result["status"] == "completed"
    body_calls = [call for call in Align.calls if call[0] == "aln"]
    assert body_calls and {reference for _node_id, _value, reference in body_calls} == {"hg38.fa"}
    assert _statuses(result)["control"] == "completed"
    assert "warnings" not in result["metadata"]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", sorted(BODIES))
@pytest.mark.parametrize("provider_is_source", [True, False])
@pytest.mark.parametrize("flag", ["muted", "bypassed"])
async def test_a_provider_that_carries_nothing_skips_the_body_node_and_what_depends_on_it(
    tmp_path: Path, kind: str, provider_is_source: bool, flag: str
) -> None:
    workflow = _body_workflow(kind, provider_is_source=provider_is_source, **{flag: True})
    if flag == "bypassed" and not provider_is_source:
        # A bypassed ref with a connected build would have an input to offer;
        # a STRING is not a FASTA, so its output is empty either way.
        assert Ref.RETURN_TYPES == ("FASTA",)

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    # Neither the body node nor the node behind the control node ran, least
    # of all on the default reference.
    assert Align.calls == []
    assert Ref.calls == []
    assert _skips(events, "aln")[0]["reason"] == "inactive_branch"
    assert _skips(events, "aln")[0]["upstream"] == {"source_node": "ref", "source_output": "fasta"}
    assert result["node_results"]["control"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "aln", "source_output": BODIES[kind][3]},
    }
    assert result["node_results"]["after"]["status"] == "skipped"
    assert result["node_results"]["after"]["upstream"]["source_node"] == "control"
    warning = result["metadata"]["warnings"][0]
    assert (warning["node_id"], warning["cause"]) == ("ref", flag)
    assert warning["empty_outputs"] == ["fasta"]
    assert warning["skipped_nodes"] == ["aln", "control", "after"]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["foreach", "parallel_for"])
async def test_a_side_branch_without_input_is_skipped_while_the_body_still_returns(tmp_path: Path, kind: str) -> None:
    body_port, control_inputs, return_port, returned, _read_by_after = BODIES[kind]
    workflow = {
        "nodes": [
            _node("build", "const"),
            _node("ref", "ref", None, muted=True),
            {"id": "control", "type": kind, "inputs": {name: {"value": value} for name, value in control_inputs.items()}},
            _node("main", "align", {"reference": "chosen.fa"}),
            _node("side", "align"),
        ],
        "edges": [
            _edge("build", "value", "ref", "build"),
            _edge("control", body_port, "main", "value"),
            _edge("main", returned, "control", return_port),
            _edge("main", "out", "side", "value"),
            _edge("ref", "fasta", "side", "reference"),
        ],
    }

    result, events = await _run(tmp_path, workflow)

    assert _statuses(result)["control"] == "completed"
    assert {node_id for node_id, _value, _reference in Align.calls} == {"main"}
    skips = _skips(events, "side")
    assert skips and all(skip["reason"] == "inactive_branch" for skip in skips)
    assert all(skip["upstream"] == {"source_node": "ref", "source_output": "fasta"} for skip in skips)
    assert all(skip["loop_parent"] == "control" and skip["iteration"] in (1, 2) for skip in skips)
    assert result["metadata"]["warnings"][0]["skipped_nodes"] == ["side"]


@pytest.mark.asyncio
async def test_a_muted_node_in_a_loop_body_is_not_run(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            {"id": "control", "type": "foreach", "inputs": {"items": {"value": ["S1", "S2"]}}},
            _node("first", "align", {"reference": "chosen.fa"}),
            _node("second", "align", {"reference": "chosen.fa"}, muted=True),
        ],
        "edges": [
            _edge("control", "iteration", "first", "value"),
            _edge("first", "out", "second", "value"),
            _edge("second", "out", "control", "body_result"),
        ],
    }

    result, events = await _run(tmp_path, workflow)

    # The step before the muted one runs for every item; the loop has no
    # results, because the link into its result carried nothing.
    assert Align.calls == [("first", "S1", "chosen.fa"), ("first", "S2", "chosen.fa")]
    assert [skip["reason"] for skip in _skips(events, "second")] == ["muted", "muted"]
    control = result["node_results"]["control"]
    assert control["status"] == "completed"
    assert control["outputs"]["count"] == 2
    assert control["inactive_outputs"] == ["iteration", "results"]
    assert control["withheld_outputs"] == ["results"]


@pytest.mark.asyncio
async def test_a_catch_branch_that_cannot_run_leaves_the_failure_standing(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("ref", "ref", None, muted=True),
            {
                "id": "guard",
                "type": "try_catch",
                "inputs": {
                    "try_input": {"value": "sample.bam"},
                    "max_retries": {"value": 0},
                    "retry_delay": {"value": 0},
                    "catch_errors": {"value": ""},
                },
            },
            _node("risky", "fail"),
            _node("rescue", "align"),
        ],
        "edges": [
            _edge("guard", "try", "risky", "value"),
            _edge("risky", "out", "guard", "_try_result"),
            _edge("guard", "catch", "rescue", "value"),
            _edge("ref", "fasta", "rescue", "reference"),
            _edge("rescue", "out", "guard", "_catch_result"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    # The handler never ran on the default reference, and the node does not
    # report a made-up empty catch result as a success.
    assert Align.calls == []
    assert result["status"] == "failed"
    assert "the tool exploded" in result["node_results"]["guard"]["error"]
    assert "catch branch cannot run" in result["node_results"]["guard"]["error"]


# ---------------------------------------------------------------------------
# The dry run plans what the run does
# ---------------------------------------------------------------------------


def _plan_statuses(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The planned outer nodes that will not run, as the run records them."""
    return {
        entry["node_id"]: {key: entry[key] for key in ("status", "reason", "upstream") if key in entry}
        for entry in plan["nodes"]
        if entry.get("status") in ("muted", "skipped", "bypassed") and "subgraph_path" not in entry
    }


def _run_statuses(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        node_id: {key: entry[key] for key in ("status", "reason", "upstream") if key in entry}
        for node_id, entry in result["node_results"].items()
        if entry["status"] in ("muted", "skipped", "bypassed")
    }


DRY_RUN_WORKFLOWS: dict[str, dict[str, Any]] = {
    "muted in the middle": {
        "nodes": [_node("src", "reads"), _node("trim", "trim", None, muted=True), _node("aln", "align"), _node("call", "call")],
        "edges": [
            _edge("src", "reads", "trim", "reads"),
            _edge("trim", "trimmed", "aln", "value"),
            _edge("src", "reads", "call", "reads"),
        ],
    },
    "bypassed with an empty output": {
        "nodes": [_node("src", "reads"), _node("trim", "trim", None, bypassed=True), _node("aln", "align"), _node("qc", "align")],
        "edges": [
            _edge("src", "reads", "trim", "reads"),
            _edge("trim", "trimmed", "aln", "value"),
            _edge("trim", "report", "qc", "value"),
        ],
    },
    "muted inside a subgraph": _subgraph_workflow(muted=True),
    "muted two subgraphs deep": _nested_subgraph_workflow(muted=True),
    "loop whose body gets no input": _body_workflow("foreach", provider_is_source=False, muted=True),
    "try whose body gets no input": _body_workflow("try_catch", provider_is_source=True, bypassed=True),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(DRY_RUN_WORKFLOWS))
async def test_the_dry_run_lists_the_nodes_the_run_does_not_execute(tmp_path: Path, name: str) -> None:
    workflow = DRY_RUN_WORKFLOWS[name]
    executor = _executor(tmp_path)

    plan = await executor.dry_run("plan", workflow)
    result = await executor.execute("run", workflow, force=True)

    assert plan["status"] == "dry_run"
    assert _plan_statuses(plan) == _run_statuses(result)
    assert _plan_statuses(plan), "every case has at least one node that does not run"


def _bypassed_inner_subgraph() -> dict[str, Any]:
    """``sub > inner > t`` with the inner subgraph itself bypassed: its port input goes straight to its output."""
    workflow = _nested_subgraph_workflow()
    workflow["nodes"][1]["params"]["workflow"]["nodes"][0]["ui"] = {"bypassed": True}
    return workflow


def _bypassed_behind_an_inner_source(source_type: str) -> dict[str, Any]:
    """``sub(r -> t bypassed)``: the bypassed node is fed by a node inside the subgraph, not by a port."""
    workflow = _exporting(
        [_node("r", source_type), _node("t", "trim", None, bypassed=True)],
        [_edge("r", "reads", "t", "reads")],
        "t.reads",
        "t.trimmed",
    )
    workflow["nodes"][1]["params"]["input_ports"] = []
    workflow["edges"] = [edge for edge in workflow["edges"] if edge["to"]["node"] != "sub"]
    return workflow


def _bypassed_behind_the_seed_port() -> dict[str, Any]:
    """The subgraph hands its own seed to a port named ``seed``, connected or not."""
    workflow = _exporting([_node("t", "align", None, bypassed=True)], [], "t.value", "t.out")
    workflow["nodes"][1]["params"]["input_ports"][0]["name"] = "seed"
    workflow["edges"] = [edge for edge in workflow["edges"] if edge["to"]["node"] != "sub"]
    return workflow


def _bypassed_without_a_connected_port(**subgraph_params: Any) -> dict[str, Any]:
    """Nothing is connected to the subgraph's input port; *subgraph_params* are values set on the subgraph node."""
    workflow = _subgraph_workflow(bypassed=True)
    workflow["nodes"][1]["params"].update(subgraph_params)
    workflow["edges"] = [edge for edge in workflow["edges"] if edge["to"]["node"] != "sub"]
    return workflow


# A bypassed node inside a subgraph passes on what the subgraph's port or an
# inner node feeds it. name: (workflow, what ``call`` gets as known_sites, or
# None when the bypassed node leaves the exported port empty and ``call`` is
# skipped).
BYPASSED_IN_A_SUBGRAPH: dict[str, tuple[dict[str, Any], Any]] = {
    "fed by the subgraph's port": (_subgraph_workflow(bypassed=True), "sample_R1.fastq"),
    "two subgraphs deep": (_nested_subgraph_workflow(bypassed=True), "sample_R1.fastq"),
    "three subgraphs deep": (_one_deeper(_nested_subgraph_workflow(bypassed=True), "trimmed"), "sample_R1.fastq"),
    "a bypassed subgraph inside a subgraph": (_bypassed_inner_subgraph(), "sample_R1.fastq"),
    "fed by an inner node that plans its outputs": (_bypassed_behind_an_inner_source("reads"), "sample_R1.fastq"),
    "fed by an inner node that plans nothing": (
        _bypassed_behind_an_inner_source("unplanned_reads"),
        "unplanned.fastq",
    ),
    "fed by a value set on the subgraph node": (_bypassed_without_a_connected_port(reads="typed.fastq"), "typed.fastq"),
    "fed by the subgraph's seed": (_bypassed_behind_the_seed_port(), subgraph_seed({}, "sub")),
    "port not connected": (_bypassed_without_a_connected_port(), None),
    "exported output it cannot fill": (
        _exporting([_node("t", "trim", None, bypassed=True)], [], "t.reads", "t.report"),
        None,
    ),
    "exported output it does not declare": (
        _exporting([_node("t", "trim", None, bypassed=True)], [], "t.reads", "t.no_such_output"),
        None,
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(BYPASSED_IN_A_SUBGRAPH))
async def test_the_dry_run_plans_a_bypassed_node_inside_a_subgraph_like_the_run(tmp_path: Path, name: str) -> None:
    workflow, known_sites = BYPASSED_IN_A_SUBGRAPH[name]
    executor = _executor(tmp_path)

    plan = await executor.dry_run("plan", workflow)
    result = await executor.execute("run", workflow, force=True)

    assert plan["status"] == "dry_run" and result["status"] == "completed"
    assert Trim.calls == []
    assert _plan_statuses(plan) == _run_statuses(result)
    entries = {entry["node_id"]: entry for entry in plan["nodes"]}
    if known_sites is None:
        assert Call.calls == []
        assert _plan_statuses(plan) == {
            "call": {
                "status": "skipped",
                "reason": "inactive_branch",
                "upstream": {"source_node": "sub", "source_output": "trimmed"},
            }
        }
        assert entries["sub"]["inactive_outputs"] == ["trimmed"]
        assert entries["call"]["command"] is None
        assert "bcftools" not in plan["requirements"]["executables"]
    else:
        # The step behind the subgraph runs, on what the bypass passed on ...
        assert Call.calls == [{"reads": "sample_R1.fastq", "known_sites": known_sites}]
        # ... so the plan lists it as running and asks for its tool.
        assert _plan_statuses(plan) == {}
        assert "status" not in entries["call"]
        assert "inactive_outputs" not in entries["sub"]
        assert "bcftools" in plan["requirements"]["executables"]
    # The bypassed step itself is never asked for.
    assert "fastp" not in plan["requirements"]["executables"]


@pytest.mark.asyncio
async def test_a_port_fed_bypass_plans_no_value_and_leaves_the_inner_plan_as_it_was(tmp_path: Path) -> None:
    workflow = _subgraph_workflow(bypassed=True)
    # A value typed into the bypassed node's own widget is not what it passes on.
    workflow["nodes"][1]["params"]["workflow"]["nodes"][0]["params"] = {"reads": "typed_into_the_widget.fastq"}

    plan = await _executor(tmp_path).dry_run("plan", workflow)

    inner = {entry["node_id"]: entry for entry in plan["nodes"]}["sub/t"]
    assert inner["status"] == "bypassed"
    assert inner["inactive_outputs"] == ["report"]
    # What the port will carry is not known before the run.
    assert inner["planned_outputs"] == {}
    assert inner["inputs"] == {} and inner["cache"] == {"key": None, "hit": False, "forced": False}


@pytest.mark.asyncio
async def test_the_dry_run_leaves_nodes_that_do_not_run_out_of_the_requirements(tmp_path: Path) -> None:
    plan = await _executor(tmp_path).dry_run("plan", DRY_RUN_WORKFLOWS["muted in the middle"])

    entries = {entry["node_id"]: entry for entry in plan["nodes"]}
    for node_id in ("trim", "aln"):
        entry = entries[node_id]
        assert entry["command"] is None
        assert entry["required_executables"] == [] and entry["requires_gpu"] is False
        assert entry["cache"] == {"key": None, "hit": False, "forced": False}
    # Only the variant caller still runs: fastp, bwa and the GPU are not needed.
    assert plan["requirements"] == {"gpu": False, "gpu_nodes": [], "executables": ["bcftools"]}
    assert "status" not in entries["call"]


@pytest.mark.asyncio
async def test_the_dry_run_plans_what_a_bypassed_node_passes_on(tmp_path: Path) -> None:
    plan = await _executor(tmp_path).dry_run("plan", DRY_RUN_WORKFLOWS["bypassed with an empty output"])

    entries = {entry["node_id"]: entry for entry in plan["nodes"]}
    assert entries["trim"]["status"] == "bypassed"
    assert entries["trim"]["command"] is None
    assert entries["trim"]["inactive_outputs"] == ["report"]
    # The planned path of the read file upstream is what the bypass hands on.
    assert entries["trim"]["planned_outputs"] == {"trimmed": entries["src"]["planned_outputs"]["reads"]}
    assert entries["trim"]["planned_outputs"]["trimmed"].endswith("sample_R1.fastq")
    # The aligner behind the filled output is planned as running.
    assert "status" not in entries["aln"]
    assert plan["requirements"]["executables"] == ["bwa"]
    assert plan["requirements"]["gpu_nodes"] == ["aln"]


# ---------------------------------------------------------------------------
# The semantic check follows a bypass like the run does
# ---------------------------------------------------------------------------


def _alignment_chain(**sort_ui: Any) -> dict[str, Any]:
    """An aligner's unsorted output, a sort step, and a consumer that needs coordinate order."""
    return {
        "nodes": [_node("align", "hisat2_align"), _node("sort", "samtools_sort", None, **sort_ui), _node("index", "samtools_index")],
        "edges": [
            _edge("align", "alignment", "sort", "alignment"),
            _edge("sort", "sorted_bam", "index", "bam"),
        ],
    }


@pytest.mark.asyncio
async def test_a_run_is_blocked_when_bypassing_a_step_exposes_a_contract_violation(tmp_path: Path) -> None:
    executor = _executor(tmp_path)

    direct = executor.check_semantics(
        {
            "nodes": [_node("align", "hisat2_align"), _node("index", "samtools_index")],
            "edges": [_edge("align", "alignment", "index", "bam")],
        }
    )
    active = executor.check_semantics(_alignment_chain())
    bypassed = executor.check_semantics(_alignment_chain(bypassed=True))
    muted = executor.check_semantics(_alignment_chain(muted=True))

    # Bypassing the sort hands the aligner's unsorted output to the indexer,
    # which is exactly the direct connection.
    assert not direct.ok and not bypassed.ok
    assert [(v.dimension, v.observed_value, v.required_value) for v in bypassed.violations] == [
        (v.dimension, v.observed_value, v.required_value) for v in direct.violations
    ]
    assert bypassed.violations[0].dimension == "sort_order"
    assert active.ok
    # A muted sort passes nothing on: the indexer will be skipped, not fed.
    assert muted.ok

    result = await executor.execute("run", _alignment_chain(bypassed=True), force=True)
    assert result["status"] == "failed"
    assert "sort_order" in result["error"]


# ---------------------------------------------------------------------------
# What a run records: no secrets, and INPUT_TYPES of this run
# ---------------------------------------------------------------------------

TOKEN = "sk-" + "Zx9Qw7Er5Ty3Ui1Op0As2Df4"
SIGNED_URL = "https://bucket.s3.amazonaws.com/reads/s1.fastq.gz?X-Amz-Signature=0a1b2c3d4e5f&X-Amz-Credential=AKIAEXAMPLE"
HEX_KEY = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"


def test_secret_shapes_are_masked_and_ordinary_text_is_kept() -> None:
    assert redact_secret_text(TOKEN) == "***"
    assert redact_secret_text(SIGNED_URL) == "https://bucket.s3.amazonaws.com/reads/s1.fastq.gz?***"
    assert redact_secret_text("postgres://admin:hunter2@db.internal:5432/app") == "postgres://***@db.internal:5432/app"
    assert redact_secret_text(HEX_KEY) == "***"
    assert redact_secret_text("wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY") == "***"
    assert redact_secret_text("curl -H 'Authorization: Bearer abcdef0123456789' https://api.example") == (
        "curl -H 'Authorization: ***' https://api.example"
    )
    for ordinary in (
        "S7.fastq",
        "trimmed(sample_R1.fastq)",
        "/data/runs/run_ab12cd34ef56/fastp_1794978112908_k3j9x/sample_R1_001_trimmed_paired.fastq.gz",
        "D:\\\\AI\\\\workspace\\\\runs\\\\run_ab12cd34ef56\\\\aln\\\\out.bam",
        "/workspace/runs/123e4567-e89b-12d3-a456-426614174000/aln/out.bam",
        "GCA_000001405.15_GRCh38_no_alt_analysis_set.fna.gz",
        "MKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQAPILSRVGDGTQDNLSGAEKAVQVKVKALPDAQFEVV",
        "ACGT" * 40,
        "https://ftp.ensembl.org/pub/release-110/fasta/homo_sapiens/dna/",
    ):
        assert redact_secret_text(ordinary) == ordinary
    # Only the random-looking part of a path goes.
    assert redact_secret_text(f"/cache/{HEX_KEY}/out.bam") == "/cache/***/out.bam"


@pytest.mark.asyncio
async def test_run_metadata_holds_no_secret_from_a_node_output_or_error(tmp_path: Path) -> None:
    class ReadToken:
        RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING", "INT")
        # An output named for what it is (signed_url) is masked whole by its name; this one is read by
        # the text rules, which mask the signature in its query.
        RETURN_NAMES = ("text", "download_url", "digest", "label", "count")

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, **_: Any) -> dict[str, Any]:
            return {
                "outputs": {
                    "text": TOKEN,
                    "download_url": SIGNED_URL,
                    "digest": f"padding {HEX_KEY} " + "x" * 400,
                    "label": "sample_R1",
                    "count": 3,
                }
            }

    class Upload:
        RETURN_TYPES = ("STRING",)
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"text": ("STRING", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, text: str = "", **_: Any) -> dict[str, Any]:
            raise RuntimeError(f"Command failed: curl -H 'Authorization: Bearer {text}' {SIGNED_URL}")

    workflow = {
        "nodes": [_node("tok", "read_token"), {**_node("up", "upload"), "continueOnFail": True}],
        "edges": [_edge("tok", "text", "up", "text")],
    }

    result, _events = await _run(tmp_path, workflow, {"read_token": ReadToken, "upload": Upload}, stop_on_error=False)

    stored_text = (tmp_path / "runs" / "run" / "run_metadata.json").read_text(encoding="utf-8")
    for secret in (TOKEN, "X-Amz-Signature", "0a1b2c3d4e5f", HEX_KEY):
        assert secret not in stored_text
    stored = json.loads(stored_text)["nodes"]
    summary = stored["tok"]["output_summary"]
    assert summary["text"] == "***"
    assert summary["download_url"] == "https://bucket.s3.amazonaws.com/reads/s1.fastq.gz?***"
    assert summary["digest"].startswith("padding *** xxxx") and len(summary["digest"]) == 200
    assert summary["label"] == "sample_R1" and summary["count"] == 3
    assert stored["up"]["status"] == "failed"
    assert "Command failed: curl -H 'Authorization: ***'" in stored["up"]["error"]
    # The run's own result is not rewritten: the consumer got the real value.
    assert result["node_results"]["tok"]["outputs"]["text"] == TOKEN


def test_a_key_cut_by_the_summary_window_is_not_kept_in_part() -> None:
    window = artifacts.OUTPUT_SUMMARY_SCAN_CHARS
    # Everything before the token is masked or short, so the summary is not
    # full when it reaches the token, which starts ten characters before the
    # end of the searched window: too little of it to be recognised.
    masked = (HEX_KEY + " ") * 30
    value = masked + "k " * ((window - 10 - len(masked)) // 2) + TOKEN + " and the rest of a long output"
    assert value[:window].endswith(TOKEN[:10])

    summary = artifacts.output_summary({"text": value})["text"]

    assert summary.startswith("*** *** ") and summary.rstrip().endswith("k")
    assert TOKEN[:6] not in summary
    assert len(summary) < artifacts.OUTPUT_SUMMARY_MAX_CHARS


LATEST_MODEL = "model_v1"


class NewestModel:
    """A custom node whose default is looked up when INPUT_TYPES is called."""

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("out",)
    evaluations = 0
    seen: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        cls.evaluations += 1
        return {"required": {}, "optional": {"model": ("STRING", {"default": LATEST_MODEL})}, "hidden": {}}

    async def run(self, context: Any, model: str = "", **_: Any) -> dict[str, Any]:
        NewestModel.seen.append(model)
        return {"outputs": {"out": model}}


@pytest.mark.asyncio
async def test_an_input_types_default_follows_a_change_between_two_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    NewestModel.evaluations = 0
    NewestModel.seen = []
    executor = _executor(tmp_path, {"newest_model": NewestModel})
    workflow = {
        "nodes": [_node("a", "newest_model"), _node("b", "newest_model"), _node("c", "newest_model")],
        "edges": [],
    }

    first = await executor.execute("first", workflow, force=True)
    after_first = NewestModel.evaluations
    monkeypatch.setattr(f"{__name__}.LATEST_MODEL", "model_v2")
    second = await executor.execute("second", workflow, force=True)

    assert first["status"] == second["status"] == "completed"
    assert NewestModel.seen == ["model_v1"] * 3 + ["model_v2"] * 3
    # Three nodes of the class, yet one evaluation per run: the saving is
    # inside a run, and nothing is kept for the next one.
    assert after_first == 1
    assert NewestModel.evaluations == 2
    assert node_policy._RUN_INPUT_TYPES.get() is None


@pytest.mark.asyncio
async def test_the_dry_run_also_asks_input_types_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    NewestModel.evaluations = 0
    executor = _executor(tmp_path, {"newest_model": NewestModel})
    workflow = {"nodes": [_node("a", "newest_model"), _node("b", "newest_model")], "edges": []}

    first = await executor.dry_run("first", workflow)
    monkeypatch.setattr(f"{__name__}.LATEST_MODEL", "model_v3")
    second = await executor.dry_run("second", workflow)

    assert [entry["params"]["model"] for entry in first["nodes"]] == ["model_v1", "model_v1"]
    assert [entry["params"]["model"] for entry in second["nodes"]] == ["model_v3", "model_v3"]
    assert NewestModel.evaluations == 2


# ---------------------------------------------------------------------------
# The stored run log
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_run_log_of_a_finished_run_shows_the_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    workflow = {
        "nodes": [_node("src", "reads"), _node("trim", "trim", None, muted=True), _node("aln", "align")],
        "edges": [_edge("src", "reads", "trim", "reads"), _edge("trim", "trimmed", "aln", "value")],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())
    result = await executor.execute("run_muted", workflow, force=True)
    assert result["status"] == "completed"

    with TestClient(create_app()) as client:
        body = client.get("/api/runs/run_muted/logs").json()

    warnings = [line for line in body["logs"] if line["level"] == "warn"]
    assert warnings == [
        {
            "node_id": "trim",
            "level": "warn",
            "message": (
                'Muted node "trim" did not run: its output trimmed carries nothing.'
                " 1 node was skipped because of it: aln."
            ),
            "timestamp": body["finished_at"],
            "stream": "event",
        }
    ]
    # It sits before the line that says the run completed.
    assert body["logs"][-1]["message"] == "Workflow completed"
    assert body["logs"][-2] == warnings[0]
