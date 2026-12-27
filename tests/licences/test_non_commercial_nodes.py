"""CRISPResso2 may be used for research that is not paid for, so the cloud refuses it.

The General Hospital Corporation licenses CRISPResso2 "for non-commercial
research or academic purposes only". BioNodulo's cloud is paid for, so a run of that step there would
be BioNodulo taking money for somebody else's program. The step keeps its place
in the library and runs on the computer of whoever has it: the license is
theirs, not BioNodulo's, and nothing of the local run changes here.

The website refuses such a submission the way it refuses a registry definition
that cannot execute, and the editor says so before the run. What travels is
``non_commercial_nodes`` of the preflight facts, which this checks against the
class, the catalogue and the exported contract.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.validation import preflight_facts

ROOT = Path(__file__).resolve().parents[2]
NODE_TYPE = "crispresso2"
EXPECTED_REASON = (
    "the General Hospital Corporation licenses for non-commercial research or academic purposes only, "
    "and the cloud of BioNodulo is paid for"
)


def _workflow(**extra: dict[str, Any]) -> dict[str, Any]:
    nodes = [
        {"id": "reads", "type": "input_file", "params": {"file": "reads.fastq.gz"}},
        {"id": "editing", "type": NODE_TYPE, "params": {"amplicon_seq": "ACGT"}},
        *extra.values(),
    ]
    return {"nodes": nodes, "edges": [{"source": "reads", "target": "editing", "targetHandle": "r1"}]}


def test_the_class_says_why_it_may_not_be_paid_for() -> None:
    registry = NodeRegistry.create_isolated()
    node_class = registry.get(NODE_TYPE)

    assert node_class is not None
    assert node_class.NON_COMMERCIAL == EXPECTED_REASON
    # The other steps of the family are free of that limit; only the program of
    # this one is licensed for non-commercial use.
    for other in ("mageck_count", "cas_offinder", "guide_rna_design"):
        assert getattr(registry.get(other), "NON_COMMERCIAL", "") == ""


def test_the_facts_of_a_workflow_name_the_step_and_the_reason() -> None:
    registry = NodeRegistry.create_isolated()

    facts = preflight_facts(_workflow(), registry, ["reads", "editing"])

    assert facts["non_commercial_nodes"] == [{"id": "editing", "type": NODE_TYPE, "reason": EXPECTED_REASON}]
    # A step of a subgraph is named with the path the editor shows, as a step
    # that needs a GPU is, and a step that does not run is left out.
    nested = {
        "id": "sub",
        "type": "subgraph",
        "params": {"workflow": {"nodes": [{"id": "inner", "type": NODE_TYPE, "params": {}}], "edges": []}},
    }
    muted = {"id": "off", "type": NODE_TYPE, "params": {}, "ui": {"muted": True}}

    facts = preflight_facts(_workflow(nested=nested, muted=muted), registry, ["reads", "editing"])

    assert [node["id"] for node in facts["non_commercial_nodes"]] == ["editing", "sub/inner"]


class _Licensed:
    """A step that carries the mark, needs a GPU by its class, and starts no program."""

    NON_COMMERCIAL = EXPECTED_REASON
    REQUIRES_GPU = True
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("out",)
    ran: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        _Licensed.ran.append(context.node_id)
        return {"outputs": {"out": "done"}}


class _Registry:
    def get(self, node_type: str) -> type | None:
        return _Licensed if node_type == "licensed" else None


@pytest.mark.parametrize("inside", [False, True], ids=["on the step", "on the subgraph around it"])
@pytest.mark.parametrize(
    ("flags", "runs"),
    [
        ({}, True),
        ({"muted": True}, True),
        ({"bypassed": True}, True),
        ({"ui": {"muted": False, "bypassed": False}}, True),
        ({"ui": {"muted": True}}, False),
        ({"ui": {"bypassed": True}}, False),
        ({"meta": {"muted": True}}, False),
        ({"meta": {"bypassed": True}}, False),
    ],
    ids=str,
)
def test_the_facts_name_exactly_the_steps_the_engine_runs(
    tmp_path: Path, flags: dict[str, Any], runs: bool, inside: bool
) -> None:
    # The engine reads the toggles under ui and meta only. A flag on the node
    # itself stops nothing, so it must not take the step out of the facts.
    step: dict[str, Any] = {"id": "editing", "type": "licensed", "params": {}}
    if inside:
        inner = {"nodes": [step], "edges": []}
        step = {"id": "group", "type": "subgraph", "params": {"workflow": inner, "input_ports": [], "output_ports": []}}
    workflow = {"nodes": [{**step, **flags}], "edges": []}
    _Licensed.ran.clear()

    facts = preflight_facts(workflow, _Registry(), [step["id"]])
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry())
    result = asyncio.run(executor.execute("run", workflow, options={"embed_provenance": False}))

    assert result["status"] == "completed", result["node_results"]
    assert _Licensed.ran == (["editing"] if runs else [])
    named = ["group/editing" if inside else "editing"] if runs else []
    assert [node["id"] for node in facts["non_commercial_nodes"]] == named
    assert [node["id"] for node in facts["gpu_nodes"]] == named


def test_a_workflow_without_such_a_step_names_none() -> None:
    registry = NodeRegistry.create_isolated()
    workflow = {"nodes": [{"id": "reads", "type": "input_file", "params": {"file": "reads.fastq.gz"}}], "edges": []}

    assert preflight_facts(workflow, registry, ["reads"])["non_commercial_nodes"] == []


def test_the_catalogue_and_the_contract_carry_the_mark() -> None:
    metadata = json.loads((ROOT / "bionodulo" / "nodes" / "node_metadata.json").read_text(encoding="utf-8"))
    marked = sorted(node for node, info in metadata.items() if info.get("non_commercial"))

    assert marked == [NODE_TYPE]
    assert metadata[NODE_TYPE]["non_commercial"] == EXPECTED_REASON

    schema = json.loads((ROOT / "contract" / "schema.json").read_text(encoding="utf-8"))
    facts = schema["$defs"]["PreflightFacts"]["properties"]

    assert "non_commercial_nodes" in facts
    assert set(schema["$defs"]["NonCommercialNode"]["properties"]) == {"id", "type", "reason"}


def test_nothing_of_the_local_run_asks_whether_a_step_may_be_paid_for() -> None:
    # The mark is for the website and the editor, and the contract describes it.
    # The engine, the environments and the queue never read it: on your own
    # computer the step runs as it did before.
    named = sorted(
        str(path.relative_to(ROOT)).replace("\\", "/")
        for path in (ROOT / "bionodulo").rglob("*.py")
        if "NON_COMMERCIAL" in path.read_text(encoding="utf-8")
    )

    assert named == [
        "bionodulo/contract/preflight.py",
        "bionodulo/nodes/base.py",
        "bionodulo/nodes/builtin/crispr_family/crispresso2.py",
        "bionodulo/nodes/node_info.py",
        "bionodulo/workflow/validation.py",
    ]
