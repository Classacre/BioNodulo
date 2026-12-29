"""The workflow check names a text in a number field on which the run would stop, and never one the step can read.

The sentences of tests/fixtures/number_texts.json are read by the editor's
tests too (web/src/test/numberTexts.test.tsx), which turn them into rows of the
issue list.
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
FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "number_texts.json").read_text(encoding="utf-8"))
TEMPLATES = sorted((ROOT / "templates").glob("*.json"))


class Counts(BaseNode):
    """Asks its own check when it runs, as the tool steps do, and looks for the file it is given."""

    NODE_ID = "counts"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)
    asked: list[dict[str, Any]] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"table": ("FILE", {}), "depth": ("INT", {"default": 10, "min": 1, "max": 100})},
            "optional": {
                "ratio": ("FLOAT", {"default": ""}), "sizes": ("INT", {"multiple": True}), "threads": ("INT", {"default": 1}),
                "offset": ("INT", {"default": 33, "options": [33, 64]}), "note": ("STRING", {}), "strict": ("BOOLEAN", {}),
            },
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        cls.asked.append(dict(inputs))
        checked = super().VALIDATE_INPUTS(inputs)
        if checked is True and not 1 <= inputs.get("depth", 1) <= 100:
            return "Input 'depth' must be between 1 and 100"
        return checked

    async def run(self, **given: Any) -> tuple[str]:
        given.pop("context", None)
        checked = self.VALIDATE_INPUTS(given)
        if checked is not True:
            raise ValueError(checked)
        return ("counted",)


class ExtendsTheRun(Counts):
    NODE_ID = "extends"

    async def run(self, **given: Any) -> tuple[str]:
        return await super().run(**given)


class ReadsAnyNumber(Counts):
    """Makes a number of whatever it is given, as many steps in the app's own Python do."""

    NODE_ID = "lenient"

    async def run(self, **given: Any) -> tuple[str]:
        return (str(int(given["depth"])),)


class SaysItItsOwnWay(Counts):
    NODE_ID = "own_words"

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        return True if not isinstance(inputs.get("depth"), str) else "depth: a whole number, please"


class Registry:
    CLASSES: dict[str, type] = {node.NODE_ID: node for node in (Counts, ExtendsTheRun, ReadsAnyNumber, SaysItItsOwnWay)}

    def get(self, node_type: str) -> type | None:
        return self.CLASSES.get(node_type) or shared_builtin_registry().get(node_type)


def _workflow(node_type: str = "counts", **params: Any) -> dict[str, Any]:
    return {"nodes": [{"id": "n", "type": node_type, "params": {"table": "t.tsv", **params}}], "edges": []}


def _named(workflow: dict[str, Any], **options: Any) -> list[str]:
    """The inputs the check names."""
    result = validate_workflow(workflow, Registry(), **options)
    assert not any("number" in error for error in result.errors)
    return [text.split("'")[3] for text in result.warnings if "holds a text where this step takes a number" in text]


def test_the_sentences_are_those_the_editor_reads() -> None:
    result = validate_workflow(FIXTURE["workflow"], Registry())

    assert [text for text in result.warnings if "holds a text where" in text] == FIXTURE["warnings"]
    assert result.valid
    # It never stands in the way of a run.
    assert validate_for_run(FIXTURE["workflow"], Registry(), check_semantics=None) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("params", "named"), [
    ({"depth": "50"}, ["depth"]),
    ({"depth": "deep"}, ["depth"]),
    ({"ratio": "0.5"}, ["ratio"]),
    ({"sizes": ["10", 20]}, ["sizes"]),
    ({"offset": "50"}, ["offset"]),
    # The editor used to store a choice as text, and the engine reads it as the number.
    ({"offset": "64"}, []),
    # No number given.
    ({"depth": "", "ratio": ""}, []),
    ({"depth": 50, "ratio": 0.5, "sizes": [1, 2]}, []),
    # The engine raises it to the cores of the machine, and makes a number of it.
    ({"threads": "1"}, []),
    ({"note": "50"}, []),
])
async def test_what_it_names_is_what_the_run_refuses(tmp_path: Path, params: dict[str, Any], named: list[str]) -> None:
    workflow = _workflow(**params)
    executor = WorkflowExecutor(workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("run", copy.deepcopy(workflow))

    assert _named(workflow) == named
    assert result["node_results"]["n"]["status"] == ("failed" if named else "completed"), result["node_results"]["n"]
    executor.cache.close()


@pytest.mark.parametrize(("node_type", "named"), [("extends", ["depth"]), ("own_words", ["depth"]), ("lenient", [])])
def test_the_step_itself_decides(node_type: str, named: list[str]) -> None:
    assert _named(_workflow(node_type, depth="50")) == named


def test_a_number_the_step_refuses_as_a_number_too_is_not_called_a_text() -> None:
    class Bounded(Counts):
        @classmethod
        def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
            return True if int(inputs["depth"]) <= 100 else "Input 'depth' must be at most 100"

    class Only:
        def get(self, _node_type: str) -> type:
            return Bounded

    for depth in ("50", "500"):
        assert not any("holds a text" in text for text in validate_workflow(_workflow(depth=depth), Only()).warnings)


def test_nothing_is_said_of_a_value_the_run_brings_or_of_a_step_that_does_not_run() -> None:
    assert _named({**_workflow(depth="{{depth}}"), "parameters": [{"name": "depth", "type": "number", "value": 5}]}) == []
    for flag in ("muted", "bypassed"):
        still = _workflow(depth="50")
        still["nodes"][0]["ui"] = {flag: True}
        assert _named(still) == []
    linked = _workflow(depth="50")
    linked["nodes"].append({"id": "five", "type": "integer_primitive", "params": {"value": 5}})
    linked["edges"].append({"from": {"node": "five", "output": "value"}, "to": {"node": "n", "input": "depth"}})
    assert _named(linked) == []


def test_the_check_of_a_step_is_not_given_the_folders_of_the_workflow() -> None:
    """It may look for the file it is given, and nothing outside is looked for before a run."""
    Counts.asked.clear()
    workflow = _workflow(depth="50", table="//server/share/t.tsv", note="C:\\Users\\me\\n.txt")

    assert _named(workflow) == ["depth"]
    assert Counts.asked and {(given["table"], given["note"]) for given in Counts.asked} == {("t.tsv", "n.txt")}


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda path: path.stem)
def test_no_template_holds_such_a_text(path: Path) -> None:
    template = json.loads(path.read_text(encoding="utf-8"))
    workflow = template.get("workflow", template)

    assert not any("holds a text where" in text for text in validate_workflow(workflow, Registry()).warnings)
