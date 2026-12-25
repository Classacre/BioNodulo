"""An empty text where a node takes a number counts as no number given.

The engine fills in the defaults of all inputs, and the default of many
optional numbers is the empty text. A node's check of its inputs takes an
absent number as "not given" and refuses a text, so such a node could not start
until a person typed a number they did not want to give.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.inputs import without_empty_numbers
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.command_node import CommandNode, render_command_for_run
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry
from tests.support.made_up_inputs import RANDOM_NAME, as_the_engine_gives_them, declared_inputs, made_up_inputs

SEEN: list[dict[str, Any]] = []


class Depth(CommandNode):
    """Numbers of every kind of default, and a tool that is given each of them it has."""

    NODE_ID = "depth"
    RETURN_TYPES = ("TXT",)
    RETURN_NAMES = ("report",)
    STDOUT_OUTPUT_INDEX = 0

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"level": ("INT", {"default": 3})},
            "optional": {
                "depth": ("INT", {"default": 10}),
                "ratio": ("FLOAT", {"default": 0.5}),
                "empty_default": ("FLOAT", {"default": ""}),
                "none_default": ("INT", {"default": None}),
                "no_default": ("INT", {}),
                "bare": "INT",
                "threads": ("INT", {"default": 1}),
                "label": ("STRING", {"default": ""}),
            },
            "hidden": {},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        names = [name for section in ("required", "optional") for name in cls.INPUT_TYPES()[section]]
        return ["measure", *(f"--{name}={inputs[name]}" for name in names if inputs.get(name) is not None)]

    async def run(self, **kwargs: Any) -> Any:
        SEEN.append({name: value for name, value in kwargs.items() if name != "context"})
        return await super().run(**kwargs)


class NeedsANumber(Depth):
    NODE_ID = "needs_a_number"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"count": ("INT", {"default": ""})}, "optional": {}, "hidden": {}}


class Says:
    """Hands on what it holds."""

    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"value": ("ANY", {})}, "hidden": {}}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], _folder: Path) -> dict[str, Any]:
        return {"out": inputs.get("value")}

    def run(self, context: Any, value: Any = None) -> dict[str, Any]:
        return {"outputs": {"out": value}}


class Registry:
    CLASSES: dict[str, type] = {"depth": Depth, "needs_a_number": NeedsANumber, "says": Says}

    def get(self, node_type: str) -> type | None:
        return self.CLASSES.get(node_type) or shared_builtin_registry().get(node_type)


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
    SEEN.clear()
    return started


def _executor(tmp_path: Path) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=Registry())


async def _run(tmp_path: Path, *nodes: dict[str, Any], edges: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return await _executor(tmp_path).execute(
        "run", {"nodes": list(nodes), "edges": edges or []}, options={"embed_provenance": False}
    )


# What the Depth node runs on when its numbers are empty: the engine raised its threads to the cores.
NOTHING_SET = {"level": 3, "depth": 10, "ratio": 0.5, "threads": 4, "label": ""}
WHOLE_COMMAND = ["measure", "--level=3", "--depth=10", "--ratio=0.5", "--threads=4", "--label="]
NUMBERS = ("level", "depth", "ratio", "empty_default", "none_default", "no_default", "bare", "threads")


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [{}, {"overlap": ""}, {"overlap": "", "overlap_b": ""}])
async def test_bedtools_intersect_runs_with_its_two_files_only(
    tmp_path: Path, commands: list[Any], stored: dict[str, Any]
) -> None:
    files = {}
    for name in ("inputA", "inputB"):
        files[name] = str(tmp_path / f"{name}.bed")
        Path(files[name]).write_text("chr1\t1\t10\n", encoding="utf-8")

    result = await _run(tmp_path, {"id": "step", "type": "bedtools_intersectbed", "params": {**files, **stored}})

    assert result["node_results"]["step"].get("error") is None
    assert result["status"] == "completed"
    (command,) = commands
    assert command[:2] == ["bedtools", "intersect"]
    assert "-f" not in command and "-F" not in command and "" not in command


@pytest.mark.asyncio
@pytest.mark.parametrize("place", ["params", "widgets", "inputs"])
async def test_a_stored_empty_text_is_the_declared_default_or_no_value_at_all(
    tmp_path: Path, commands: list[Any], place: str
) -> None:
    untouched = await _run(tmp_path, {"id": "step", "type": "depth"})
    stored = await _run(tmp_path, {"id": "emptied", "type": "depth", place: dict.fromkeys(NUMBERS, "")})

    for node_id, result in (("step", untouched), ("emptied", stored)):
        assert result["node_results"][node_id].get("error") is None
    assert SEEN == [NOTHING_SET | {"none_default": None}, NOTHING_SET]
    assert commands == [WHOLE_COMMAND] * 2


@pytest.mark.asyncio
async def test_an_empty_text_that_comes_over_a_link_counts_the_same(tmp_path: Path, commands: list[Any]) -> None:
    links = [
        {"source_node": "text", "source_output": "out", "target_node": "step", "target_input": name} for name in NUMBERS
    ]
    result = await _run(
        tmp_path, {"id": "text", "type": "says", "params": {"value": ""}}, {"id": "step", "type": "depth"}, edges=links
    )

    assert result["status"] == "completed"
    assert commands == [WHOLE_COMMAND]


@pytest.mark.asyncio
@pytest.mark.parametrize("linked", [False, True])
async def test_the_dry_run_shows_the_command_the_run_starts(tmp_path: Path, linked: bool) -> None:
    step: dict[str, Any] = {"id": "step", "type": "depth", "params": {} if linked else dict.fromkeys(NUMBERS, "")}
    workflow: dict[str, Any] = {"nodes": [{"id": "text", "type": "says", "params": {"value": ""}}, step], "edges": []}
    if linked:
        workflow["edges"] = [
            {"source_node": "text", "source_output": "out", "target_node": "step", "target_input": name}
            for name in NUMBERS
        ]

    plan = await _executor(tmp_path).dry_run("plan", workflow)

    (entry,) = [entry for entry in plan["nodes"] if entry["node_id"] == "step"]
    assert entry["command"] == WHOLE_COMMAND
    assert entry["params"] == NOTHING_SET


@pytest.mark.asyncio
async def test_a_required_number_without_a_default_is_still_refused(tmp_path: Path, commands: list[Any]) -> None:
    for node_id, params in {"unset": {}, "emptied": {"count": ""}}.items():
        result = await _run(tmp_path, {"id": node_id, "type": "needs_a_number", "params": params})
        assert result["status"] == "failed"
        assert "Input 'count' must be an integer" in result["node_results"][node_id]["error"]
    assert commands == []


@pytest.mark.parametrize("value", [" ", "\t", "abc", "0", 0, 0.0, False, None, [], [""]])
def test_only_the_empty_text_counts_as_no_number(value: Any) -> None:
    given = {"level": value, "depth": value, "no_default": value, "label": value, "not_declared": ""}
    assert without_empty_numbers(Depth, given) is given


def test_what_it_was_given_stays_as_it_was() -> None:
    given = {"depth": "", "no_default": "", "label": "", "not_declared": ""}
    assert without_empty_numbers(Depth, given) == {"depth": 10, "label": "", "not_declared": ""}
    assert given == {"depth": "", "no_default": "", "label": "", "not_declared": ""}
    assert without_empty_numbers(None, given) is given


def test_a_default_that_is_no_number_is_not_filled_in() -> None:
    class Odd:
        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {
                "required": {"needed": ("INT", {"default": True})},
                "optional": {"yes": ("INT", {"default": True}), "text": ("FLOAT", {"default": "auto"}), "none": ()},
                "hidden": {"_count": ("INT", {"default": 2})},
            }

    given = {"needed": "", "yes": "", "text": "", "none": "", "_count": ""}
    assert without_empty_numbers(Odd, given) == {"needed": "", "none": "", "_count": ""}


@pytest.mark.asyncio
async def test_a_step_that_stores_an_empty_number_keeps_the_key_of_its_stored_result(tmp_path: Path) -> None:
    """The digests were recorded before the rule existed: no result stored until then is lost."""
    for node_id, params, key in (
        ("unset", {}, "555ac8508392d1d658a4f3601dcef4d7ab3d6082d7140c4d521f67cf45135cec"),
        ("emptied", dict.fromkeys(NUMBERS, ""), "dcad0b0d6db1480b21e367cc8b79bad3117c1a1dc6f806bc88ae0d67555c1fd7"),
    ):
        node = {"id": node_id, "type": "depth", "params": params}
        result = await _run(tmp_path, node)
        plan = await _executor(tmp_path).dry_run("plan", {"nodes": [node], "edges": []})
        assert result["metadata"]["nodes"][node_id]["cache_key"] == key
        assert plan["nodes"][0]["cache"]["key"] == key


def _numbers(node_class: Any, section: str) -> dict[str, dict[str, Any]]:
    """The inputs of one section that take one number, with their options."""
    return {
        name: options for part, name, kind, options in declared_inputs(node_class)
        if part == section and kind in ("INT", "FLOAT") and options.get("multiple") is not True
    }


def _rendered(node_class: Any, inputs: dict[str, Any]) -> Any:
    """The command as text, or the refusal."""
    try:
        return RANDOM_NAME.sub("-RANDOM", str(render_command_for_run(node_class, dict(inputs))[0]))
    except Exception as exc:  # noqa: BLE001 - a node that refuses must refuse both ways
        return type(exc), str(exc)


def test_every_builtin_node_runs_the_same_whether_a_number_is_unset_or_emptied(tmp_path: Path) -> None:
    checked = 0
    for number, (node_id, node_class) in enumerate(sorted(shared_builtin_registry().all().items())):
        # A required number without a default has nothing to fall back on.
        numbers = {
            **{name: options for name, options in _numbers(node_class, "required").items()
               if isinstance(options.get("default"), (int, float))},
            **_numbers(node_class, "optional"),
        }
        if not numbers:
            continue
        given = {name: value for name, value in made_up_inputs(node_class, tmp_path / "data").items() if name not in numbers}
        unset = as_the_engine_gives_them(node_class, given)
        emptied = as_the_engine_gives_them(node_class, given | dict.fromkeys(numbers, ""))
        # A number whose default is None is handed over as None when it is unset, and left out when it is emptied.
        assert emptied == {
            name: value for name, value in unset.items() if value is not None or name not in numbers
        }, node_id
        step = {"output": (tmp_path / str(number)).as_posix(), "output_dir": (tmp_path / str(number)).as_posix()}
        assert _answer(node_class, emptied | step) == _answer(node_class, unset | step), node_id
        checked += len(numbers)
    assert checked > 3000


def _answer(node_class: Any, inputs: dict[str, Any]) -> Any:
    """What the node says to its inputs: its refusal, or the command."""
    try:
        refusal = node_class.VALIDATE_INPUTS(dict(inputs))
    except Exception as exc:  # noqa: BLE001 - a check that fails must fail both ways
        return type(exc), str(exc)
    return refusal if refusal is not True or not hasattr(node_class, "render_command") else _rendered(node_class, inputs)


def test_leaving_out_an_empty_number_never_changes_a_builtin_command(tmp_path: Path) -> None:
    compared = 0
    for node_id, node_class in sorted(shared_builtin_registry().all().items()):
        empty = [name for name, options in _numbers(node_class, "optional").items() if options.get("default") == ""]
        if not empty or not hasattr(node_class, "render_command"):
            continue
        folder = tmp_path / node_id
        folder.mkdir()
        without = as_the_engine_gives_them(node_class, made_up_inputs(node_class, tmp_path)) | {"output": str(folder)}
        assert not set(empty) & set(without), node_id
        with_the_text, without_it = _rendered(node_class, without | dict.fromkeys(empty, "")), _rendered(node_class, without)
        if isinstance(with_the_text, tuple) and with_the_text != without_it:
            # Some nodes check their inputs again while they render: then the text is refused there too.
            assert re.search(r"must be an? (integer|number)", with_the_text[1]), node_id
            continue
        assert with_the_text == without_it, node_id
        compared += 1
    # Every node that still shows the empty text as the default of an optional
    # number is read here. CP-153 counted 146 of them; that number falls as the
    # shown default is replaced with the tool's own (CP-160 did so for 36 nodes,
    # CP-165 for one more), so this floor follows it down. It is a floor on the
    # reach of the test, not on the fault: 96 nodes are compared now.
    assert compared > 90, compared


@pytest.mark.parametrize("values", [[50, 90], (50, 90), [], 50])
def test_an_input_that_takes_several_numbers_takes_a_list_of_them(tmp_path: Path, values: Any) -> None:
    amber = builtin_node_class("cami_amber")
    given = as_the_engine_gives_them(amber, made_up_inputs(amber, tmp_path) | {"min_completeness": values})
    assert amber.VALIDATE_INPUTS(given) is True


def test_each_number_of_a_list_keeps_to_the_rule_of_one_number() -> None:
    class Thresholds(Depth):
        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {
                "required": {},
                "optional": {
                    "counts": ("INT", {"default": [], "multiple": True}),
                    "ratios": ("FLOAT", {"default": [], "multiple": True}),
                    "ratio": ("FLOAT", {"default": 0.5, "multiple": False}),
                },
            }

    accepted: list[dict[str, Any]] = [
        {}, {"counts": [1, 2]}, {"counts": (1, 2)}, {"counts": 1}, {"ratios": [0.5, 1]}, {"ratios": 1}, {"ratio": 1},
    ]
    for inputs in accepted:
        assert Thresholds.VALIDATE_INPUTS(inputs) is True, inputs
    for value in (["a"], [1, ""], [1, [2]], [None], [0.5], "1", {"1": 1}):
        assert Thresholds.VALIDATE_INPUTS({"counts": value}) == "Input 'counts' must be an integer", value
    for value in (["a"], [0.5, ""], "0.5"):
        assert Thresholds.VALIDATE_INPUTS({"ratios": value}) == "Input 'ratios' must be a number", value
    assert Thresholds.VALIDATE_INPUTS({"ratio": [0.5]}) == "Input 'ratio' must be a number"


def test_a_list_is_refused_where_one_number_belongs() -> None:
    assert Depth.VALIDATE_INPUTS({"level": 3, "depth": [10]}) == "Input 'depth' must be an integer"
    assert Depth.VALIDATE_INPUTS({"level": 3, "ratio": [0.5]}) == "Input 'ratio' must be a number"
