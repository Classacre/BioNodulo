"""A text that names one of the numbers an input lets a person choose from counts as that number.

The editor stored a choice as the text of its option, so a saved workflow can
hold "64" where the node takes 64, and the node's check of its inputs refuses
every text in a number field.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.converter.cwl_node_runner import _coerce_inputs
from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.inputs import without_empty_numbers
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.command_node import CommandNode, render_command_for_run
from bionodulo.workflow.validation import validate_workflow
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry
from tests.support.made_up_inputs import as_the_engine_gives_them, declared_inputs, made_up_inputs

RULES = Path(__file__).resolve().parents[1] / "fixtures" / "node_library_rules.json"


class Quality(CommandNode):
    """Numbers to choose from, of every kind."""

    NODE_ID = "quality"
    RETURN_TYPES = ("TXT",)
    RETURN_NAMES = ("report",)
    STDOUT_OUTPUT_INDEX = 0

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"offset": ("INT", {"default": 33, "options": [33, 64]})},
            "optional": {
                "ratio": ("FLOAT", {"default": 0.5, "options": [0.5, 1.0, 2, 0.00001]}),
                "written": ("INT", {"default": 1, "options": ["1", "2", True]}),
                "free": ("INT", {"default": 1}),
                "mode": ("STRING", {"default": "1", "options": ["1", "2"]}),
            },
            "hidden": {},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        return ["measure", *(f"--{name}={inputs[name]!r}" for name in ("offset", "ratio", "mode"))]


class Registry:
    def get(self, node_type: str) -> type | None:
        return Quality if node_type == "quality" else shared_builtin_registry().get(node_type)


@pytest.fixture(autouse=True)
def commands(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The commands the steps would start; none is started, only the file that takes what it prints is written."""
    started: list[Any] = []

    async def run_command(self: ExecutionContext, cmd: Any, **kwargs: Any) -> dict[str, Any]:
        started.append(cmd)
        Path(kwargs["stdout_path"]).write_text("made up\n", encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(ExecutionContext, "run_command", run_command)
    monkeypatch.setenv("BIONODULO_MAX_THREADS", "4")
    return started


def _executor(tmp_path: Path) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=Registry())


def _workflow(params: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": [{"id": "step", "type": "quality", "params": params}], "edges": []}


def _number_choices() -> dict[str, tuple[type, str, list[Any]]]:
    return {
        f"{node_id}.{name}": (node_class, name, options["options"])
        for node_id, node_class in sorted(shared_builtin_registry().all().items())
        for _section, name, kind, options in declared_inputs(node_class)
        if kind in ("INT", "FLOAT") and options.get("options")
    }


def test_every_choice_of_a_number_in_the_library_passes_the_check_as_text_too(tmp_path: Path) -> None:
    found = _number_choices()
    assert {
        "bbtools_bbnorm.bits", "chromeister.kmer", "comet.decoy_search", "flash.phred_offset", "msfragger.calibrate_mass",
    } <= found.keys()
    extra = json.loads(RULES.read_text(encoding="utf-8"))["extra_inputs"]
    for label, (node_class, name, numbers) in found.items():
        inputs = made_up_inputs(node_class, tmp_path / "data", extra.get(label.split(".")[0]))
        folder = {"output": (tmp_path / label).as_posix(), "output_dir": (tmp_path / label).as_posix()}
        for number in numbers:
            assert type(number) in (int, float), label
            by_number, by_text = (
                as_the_engine_gives_them(node_class, inputs | {name: value}) for value in (number, str(number))
            )
            assert by_text == by_number, label
            assert type(by_text[name]) is type(number), label
            assert node_class.VALIDATE_INPUTS(by_text) is True, label
            command = [render_command_for_run(node_class, given | folder)[0] for given in (by_number, by_text)]
            assert command[0] == command[1], label


@pytest.mark.asyncio
async def test_a_saved_text_runs_as_the_number_in_the_run_the_dry_run_and_the_check(
    tmp_path: Path, commands: list[Any]
) -> None:
    workflow = _workflow({"offset": "64", "ratio": "1", "mode": "2"})
    expected = ["measure", "--offset=64", "--ratio=1.0", "--mode='2'"]

    assert validate_workflow(workflow, Registry()).errors == []
    plan = await _executor(tmp_path).dry_run("plan", workflow)
    result = await _executor(tmp_path).execute("run", workflow, options={"embed_provenance": False})

    assert plan["nodes"][0]["command"] == expected
    assert result["node_results"]["step"].get("error") is None
    assert result["status"] == "completed"
    assert commands == [expected]


@pytest.mark.asyncio
async def test_a_number_that_is_no_choice_is_still_refused_as_text(tmp_path: Path, commands: list[Any]) -> None:
    result = await _executor(tmp_path).execute("run", _workflow({"offset": "50"}), options={"embed_provenance": False})

    assert "Input 'offset' must be an integer" in result["node_results"]["step"]["error"]
    assert commands == []


@pytest.mark.parametrize(("name", "text", "number"), [
    ("offset", "33", 33), ("offset", "64", 64),
    ("ratio", "0.5", 0.5), ("ratio", "1", 1.0), ("ratio", "1.0", 1.0), ("ratio", "2", 2),
    ("ratio", "0.00001", 0.00001), ("ratio", "1e-5", 0.00001), ("ratio", "1e-05", 0.00001),
])
def test_a_text_that_names_a_choice_is_that_number(name: str, text: str, number: float) -> None:
    given = {name: text}
    changed = without_empty_numbers(Quality, given)
    assert changed == {name: number} and type(changed[name]) is type(number)
    assert given == {name: text}


@pytest.mark.parametrize(("name", "value"), [
    ("offset", "50"), ("offset", " 64"), ("offset", "64\n"), ("offset", "064"), ("offset", "64.0"), ("offset", "+64"),
    ("offset", "6_4"), ("offset", "\u0666\u0664"), ("offset", "abc"), ("offset", 50), ("offset", ["64"]), ("offset", None),
    ("ratio", "0.6"), ("ratio", " 0.5"), ("ratio", "nan"), ("ratio", "0.5x"), ("ratio", "2.0"),
    ("written", "1"), ("written", "True"), ("free", "1"), ("mode", "1"), ("not_declared", "64"),
])
def test_no_other_value_is_changed(name: str, value: Any) -> None:
    given = {name: value}
    assert without_empty_numbers(Quality, given) is given


def test_the_cwl_runner_reads_a_choice_like_the_run() -> None:
    flash = builtin_node_class("flash")
    assert _coerce_inputs(flash, {"phred_offset": "64"}) == {"phred_offset": 64}


@pytest.mark.asyncio
async def test_a_step_keeps_the_key_of_its_stored_result(tmp_path: Path) -> None:
    """The digests were recorded before the rule existed: no result stored until then is lost."""
    for params, key in (
        ({}, "b0ca806aa08d72d658b0c6d452a8a3fa57603b06dca04f7afaaf0c1603bdf62c"),
        ({"offset": 64, "ratio": 1.0}, "0ecf13d95638951e56719ccefb02967f71b6b6532f5e0d792bbff1d3345cc04b"),
        ({"offset": "64", "ratio": "1"}, "a31671e81586c241b76e4fd7cfb82f041ebac45a805d425f8052b57146fa6572"),
    ):
        plan = await _executor(tmp_path).dry_run("plan", _workflow(params))
        result = await _executor(tmp_path).execute("run", _workflow(params), options={"embed_provenance": False})
        assert plan["nodes"][0]["cache"]["key"] == key
        assert result["metadata"]["nodes"]["step"]["cache_key"] == key
