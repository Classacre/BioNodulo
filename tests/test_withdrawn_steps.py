"""A step whose type was withdrawn is named by the workflow check, with the reason, and still runs.

The sentences of tests/fixtures/withdrawn_steps.json are read by the editor's
tests too (web/src/test/withdrawnSteps.test.tsx), which turn them into rows of
the issue list.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.base import BaseNode
from bionodulo.workflow.validation import validate_for_run, validate_workflow
from tests.support.builtin_registry import shared_builtin_registry

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "withdrawn_steps.json").read_text(encoding="utf-8"))
TEMPLATES = sorted((ROOT / "templates").glob("*.json"))


class Withdrawn(BaseNode):
    NODE_ID = "withdrawn"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)
    DEPRECATED = True
    DEPRECATION_MESSAGE = "Its tool is gone."

    async def run(self, **_kwargs: Any) -> tuple[str]:
        return ("ran",)


class WithdrawnWithoutAReason(Withdrawn):
    NODE_ID = "withdrawn_silently"
    DEPRECATION_MESSAGE = ""


class Registry:
    CLASSES: dict[str, type] = {node.NODE_ID: node for node in (Withdrawn, WithdrawnWithoutAReason)}

    def get(self, node_type: str) -> type | None:
        return self.CLASSES.get(node_type) or shared_builtin_registry().get(node_type)


def _said(workflow: dict[str, Any]) -> list[str]:
    return [text for text in validate_workflow(workflow, Registry()).warnings if "was withdrawn" in text]


def test_each_withdrawn_step_that_will_run_is_named_with_its_reason() -> None:
    assert _said(FIXTURE["workflow"]) == FIXTURE["warnings"]


def test_every_withdrawn_type_of_the_library_gives_its_reason() -> None:
    withdrawn = {name: node for name, node in shared_builtin_registry().all().items() if node.DEPRECATED}
    assert {"deepvariant", "emboss_eprimer32", "metaboanalyst_stats"} <= withdrawn.keys()
    for node_type, node_class in withdrawn.items():
        assert _said({"nodes": [{"id": "step", "type": node_type, "params": {}}], "edges": []}) == [
            f"Node 'step' ({node_type}) was withdrawn: {node_class.DEPRECATION_MESSAGE}"
        ]


def test_a_step_without_a_reason_is_named_all_the_same() -> None:
    assert _said({"nodes": [{"id": "step", "type": "withdrawn_silently"}], "edges": []}) == [
        "Node 'step' (withdrawn_silently) was withdrawn"
    ]


@pytest.mark.parametrize("flag", ["muted", "bypassed"])
@pytest.mark.parametrize("held", [False, True])
def test_a_step_that_does_not_run_is_not_named(flag: str, held: bool) -> None:
    workflow = copy.deepcopy(FIXTURE["workflow"])
    node = workflow["nodes"][4 if held else 0]
    node.setdefault("ui", {})[flag] = True
    workflow["nodes"] = [node]
    assert _said(workflow) == []


@pytest.mark.asyncio
async def test_the_warning_stops_no_run(tmp_path: Path) -> None:
    workflow = {"nodes": [{"id": "step", "type": "withdrawn"}], "edges": []}
    executor = WorkflowExecutor(workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=Registry())

    result = validate_workflow(workflow, Registry())
    assert (result.valid, result.errors) == (True, [])
    assert _said(workflow) == ["Node 'step' (withdrawn) was withdrawn: Its tool is gone."]
    assert validate_for_run(workflow, Registry(), check_semantics=executor.check_semantics) is None
    run = await executor.execute("run", workflow, options={"embed_provenance": False})
    assert run["status"] == "completed"
    assert run["node_results"]["step"]["outputs"] == {"value": "ran"}


@pytest.mark.parametrize("path", TEMPLATES, ids=[path.stem for path in TEMPLATES])
def test_no_shipped_template_holds_a_withdrawn_step(path: Path) -> None:
    template = json.loads(path.read_text(encoding="utf-8"))
    assert _said(template.get("workflow", template)) == []
