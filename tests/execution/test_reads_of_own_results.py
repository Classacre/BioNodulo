"""No step runs on less than its links promise without a word.

A step in a branch of a Try/Catch cannot read what that Try/Catch hands on
when it has ended, and an input that gathers a list does not hide a link that
can never bring anything: Validate, the plan, the run and the dry run refuse
both with one sentence. A link that brings nothing only because of what
happened in the run (its step failed and the run went on, or did not make
that output) is a warning in the log of the step that reads it, live and
stored. ``test_loop_own_results.py`` holds the same rule for loops.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.execution.engine.plan import PlanError, build_execution_plan
from bionodulo.workflow.validation import validate_workflow
from tests.execution.test_loop_values import CALLS, FLAKY_CALLS, Registry, Step, _calls, _dry, _edge, _node, _run

ATTEMPT = "use output 'try' of 'guard', the value this attempt starts from"
CAUGHT = "use output 'catch' of 'guard', the input and the error the try branch ended with"


class Gather(Step):
    """Takes the values of all its links on ``files``."""

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"files": ("STRING", {"multiple": True})},
            "optional": {"value": ("ANY", {}), "ref": ("ANY", {"default": "-"})},
            "hidden": {},
        }

    async def run(self, context: Any, files: Any = None, **_: Any) -> dict[str, Any]:
        CALLS.append((context.node_id, files))
        return {"outputs": {"out": f"{context.node_id}{files}"}}


class Partly(Step):
    """Makes one of its two outputs."""

    RETURN_NAMES = ("out", "extra")


@pytest.fixture(autouse=True)
def _stubs(monkeypatch: pytest.MonkeyPatch) -> None:
    CALLS.clear()
    FLAKY_CALLS["count"] = 0
    monkeypatch.setitem(Registry.STUBS, "gather", Gather)
    monkeypatch.setitem(Registry.STUBS, "partly", Partly)


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry()


def _workflow(nodes: list[dict[str, Any]], *edges: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": nodes, "edges": list(edges)}


def guarded(*edges: dict[str, Any], nodes: tuple[dict[str, Any], ...] = (), caught: str = "step") -> dict[str, Any]:
    """``risky`` fails in the try branch of ``guard`` and ``rescue`` runs in its catch branch, with *edges* on top."""
    return _workflow(
        [
            _node("guard", "try_catch", try_input="boom", retry_delay=0),
            _node("risky", "step"),
            _node("rescue", caught),
            *nodes,
        ],
        _edge("guard", "try", "risky"),
        _edge("risky", "out", "guard", "_try_result"),
        _edge("guard", "catch", "rescue"),
        _edge("rescue", "out", "guard", "_catch_result"),
        *edges,
    )


def _too_early(reader: str, output: str, place: str, instead: str) -> str:
    return (
        f"Node '{reader}' is {place} of 'guard' and reads its output '{output}', which exists only after 'guard' has "
        f"ended: {instead}, or move '{reader}' behind 'guard'"
    )


def _other_branch(reader: str, output: str, own: str, instead: str) -> str:
    return (
        f"Node '{reader}' is in the {own} branch of 'guard' and reads its output '{output}', which only the steps of "
        f"the {output} branch get: {instead}, or move '{reader}' to the {output} branch"
    )


def loop_in_the_catch_branch() -> dict[str, Any]:
    """``w`` is a step of the loop ``L``, which runs in the catch branch."""
    return _workflow(
        [
            _node("guard", "try_catch", try_input="boom", retry_delay=0),
            _node("risky", "step"),
            _node("L", "foreach", items=["c"]),
            _node("w", "step"),
        ],
        _edge("guard", "try", "risky"),
        _edge("risky", "out", "guard", "_try_result"),
        _edge("guard", "catch", "L", "collect_mode"),
        _edge("L", "iteration", "w"),
        _edge("w", "out", "L", "body_result"),
        _edge("L", "results", "guard", "_catch_result"),
        _edge("guard", "error_info", "w", "ref"),
    )


def shared_step() -> dict[str, Any]:
    """``s`` hands a value back from either branch."""
    return _workflow(
        [_node("guard", "try_catch", try_input="a", retry_delay=0), _node("s", "step")],
        _edge("guard", "try", "s"),
        _edge("guard", "catch", "s"),
        _edge("s", "out", "guard", "_try_result"),
        _edge("s", "out", "guard", "_catch_result"),
        _edge("guard", "error_info", "s", "ref"),
    )


def gathered_in_a_loop(*edges: dict[str, Any]) -> dict[str, Any]:
    return _workflow(
        [_node("O", "foreach", items=["a", "b"]), _node("x", "gather")],
        _edge("O", "iteration", "x", "files"),
        *edges,
        _edge("x", "out", "O", "body_result"),
    )


REPORT = _node("report", "step")

REFUSED: dict[str, tuple[dict[str, Any], str, str]] = {
    **{
        f"{output} in the {branch} branch": (
            guarded(_edge("guard", output, reader, "ref")),
            reader,
            _too_early(reader, output, f"in the {branch} branch", instead),
        )
        for output in ("output", "succeeded", "error_info", "retry_count", "default")
        for reader, branch, instead in (("risky", "try", ATTEMPT), ("rescue", "catch", CAUGHT))
    },
    "a required input": (
        guarded(_edge("rescue", "out", "report", "ref"), _edge("guard", "error_info", "report"), nodes=(REPORT,)),
        "report",
        _too_early("report", "error_info", "in the catch branch", CAUGHT),
    ),
    "a gathering input that another link feeds": (
        guarded(_edge("guard", "catch", "rescue", "files"), _edge("guard", "error_info", "rescue", "files"), caught="gather"),
        "rescue",
        _too_early("rescue", "error_info", "in the catch branch", CAUGHT),
    ),
    "a step of a loop in the branch": (
        loop_in_the_catch_branch(), "w", _too_early("w", "error_info", "in the catch branch", CAUGHT)
    ),
    "a step of both branches": (
        shared_step(), "s", _too_early("s", "error_info", "in both branches", f"{ATTEMPT} or {CAUGHT.removeprefix('use ')}")
    ),
    "the other branch's output, in try": (
        guarded(_edge("guard", "catch", "risky", "ref")), "risky", _other_branch("risky", "catch", "try", ATTEMPT)
    ),
    "the other branch's output, in catch": (
        guarded(_edge("guard", "try", "rescue", "ref")), "rescue", _other_branch("rescue", "try", "catch", CAUGHT)
    ),
    "a loop's results into a list the pass feeds": (
        gathered_in_a_loop(_edge("O", "results", "x", "files")),
        "x",
        "Node 'x' is inside the loop 'O' and reads its output 'results', which exists only after the last pass: use "
        "output 'iteration' of 'O', the item or value of the current pass, or move 'x' behind the loop",
    ),
}
# A branch that hands a result back is only what that result is made from.
REFUSED["a required input"][0]["edges"].append(_edge("report", "out", "guard", "_catch_result"))


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", REFUSED)
async def test_validate_the_plan_the_run_and_the_dry_run_refuse_it_with_one_sentence(
    tmp_path: Path, registry: Registry, shape: str
) -> None:
    workflow, reader, sentence = REFUSED[shape]

    checked = validate_workflow(workflow, registry)
    assert checked.node_errors == {reader: [{"code": "cycle", "message": sentence}]}
    assert checked.graph_errors == []
    with pytest.raises(PlanError) as refusal:
        build_execution_plan(workflow, {}, registry)
    assert str(refusal.value) == sentence

    result, _events = await _run(tmp_path / "run", workflow)
    plan = await _dry(tmp_path / "plan", workflow)
    assert (result["status"], result["error"]) == ("failed", sentence)
    assert (plan["status"], plan["error"]) == ("failed", sentence)
    assert CALLS == []


# ---------------------------------------------------------------------------
# What a branch and a list may read
# ---------------------------------------------------------------------------


async def _runs(
    tmp_path: Path, registry: Registry, workflow: dict[str, Any]
) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    """Validate accepts *workflow* and it runs to its end; returns the result and the warnings of the log."""
    checked = validate_workflow(workflow, registry)
    assert checked.valid, checked.errors
    result, events = await _run(tmp_path, workflow)
    assert result["status"] == "completed", result.get("error")
    warned = [data for event, data in events if event == "log" and data.get("level") == "warn"]
    return result, [(data["node_id"], data["message"]) for data in warned]


@pytest.mark.asyncio
async def test_the_catch_branch_reads_the_error_on_catch_and_a_step_behind_reads_every_result(
    tmp_path: Path, registry: Registry
) -> None:
    workflow = guarded(
        _edge("guard", "error_info", "after"), _edge("guard", "retry_count", "after", "ref"), nodes=(_node("after", "step"),)
    )

    _result, warned = await _runs(tmp_path, registry, workflow)

    ((_name, caught, _ref),) = _calls("rescue")
    assert "cannot read boom" in caught["error"] and caught["input"] == "boom"
    ((_name, error, retries),) = _calls("after")
    assert "cannot read boom" in error and retries == 0
    assert warned == []


@pytest.mark.asyncio
@pytest.mark.parametrize("caught_on", ["value", "ref"])
async def test_a_step_of_both_branches_may_read_the_output_of_either(
    tmp_path: Path, registry: Registry, caught_on: str
) -> None:
    workflow = shared_step()
    workflow["edges"][1] = _edge("guard", "catch", "s", caught_on)
    del workflow["edges"][-1]

    _result, warned = await _runs(tmp_path, registry, workflow)

    assert CALLS == [("s", "a", "-")]
    assert warned == []


@pytest.mark.asyncio
async def test_an_input_for_one_value_that_the_branch_fills_as_well_gets_that_value(
    tmp_path: Path, registry: Registry
) -> None:
    workflow = guarded(_edge("guard", "try", "rescue"), _edge("guard", "error_info", "rescue"))

    _result, warned = await _runs(tmp_path, registry, workflow)

    ((_name, caught, _ref),) = _calls("rescue")
    assert caught["input"] == "boom"
    assert warned == []


@pytest.mark.asyncio
@pytest.mark.parametrize("flag", ["muted", "bypassed"])
async def test_a_step_that_does_not_run_reads_nothing(tmp_path: Path, registry: Registry, flag: str) -> None:
    workflow = guarded(
        _edge("guard", "error_info", "aside", "ref"), _edge("rescue", "out", "aside"), nodes=(_node("aside", "step"),)
    )
    workflow["edges"].remove(_edge("rescue", "out", "guard", "_catch_result"))
    assert not validate_workflow(workflow, registry).valid

    workflow["nodes"][-1]["ui"] = {flag: True}
    await _runs(tmp_path, registry, workflow)

    assert _calls("aside") == []


# ---------------------------------------------------------------------------
# What only the run can know
# ---------------------------------------------------------------------------


def _failing(node_id: str, **more: Any) -> dict[str, Any]:
    return {**_node(node_id, "step", value="boom"), "meta": {"continue_on_fail": True}, **more}


def _nothing_from(node_id: str, output: str = "out", why: str = ", because that step failed") -> str:
    return f"the link from '{node_id}' (step), output '{output}', carried nothing{why}"


SHORT = f"The list in input 'files' is not complete: {_nothing_from('bad')}."
OWN_VALUE = f"Input 'ref' got nothing: {_nothing_from('bad')}. The step uses the value of its own field, or its default."


@pytest.mark.asyncio
async def test_a_list_that_a_failed_step_leaves_short_is_a_warning_in_the_log(tmp_path: Path, registry: Registry) -> None:
    workflow = _workflow(
        [_node("good", "step", value="g"), _failing("bad"), _node("all", "gather")],
        _edge("good", "out", "all", "files"),
        _edge("bad", "out", "all", "files"),
    )

    result, warned = await _runs(tmp_path, registry, workflow)

    assert _calls("all") == [("all", ["good<g|->"])]
    assert warned == [("all", SHORT)]
    assert result["metadata"]["links_without_a_value"] == [{"node_id": "all", "message": SHORT}]


@pytest.mark.asyncio
async def test_an_input_that_a_failed_step_leaves_empty_is_a_warning_too(tmp_path: Path, registry: Registry) -> None:
    kept = _workflow([_failing("bad"), _node("x", "step", value="v", ref="own")], _edge("bad", "out", "x", "ref"))
    # A step that lists its outputs hands on None for each of them.
    without = _workflow(
        [_failing("bad", outputs={"out": {}}), _node("x", "step", value="v", ref="own")], _edge("bad", "out", "x", "ref")
    )

    _result, own = await _runs(tmp_path / "own", registry, kept)
    _result, none = await _runs(tmp_path / "none", registry, without)

    assert _calls("x") == [("x", "v", "own"), ("x", "v", None)]
    assert own == [("x", OWN_VALUE)]
    assert none == [("x", f"Input 'ref' got nothing: {_nothing_from('bad')}. The step runs without it.")]


@pytest.mark.asyncio
async def test_a_step_in_a_loop_is_warned_in_every_pass_and_once_in_the_record(tmp_path: Path, registry: Registry) -> None:
    """Also behind a loop's own results: the check lets them pass, because the failed step was to fill the input."""
    workflow = _workflow(
        [
            _node("src", "source", text="s"),
            _node("O", "foreach", items=["a", "b"]),
            _failing("bad"),
            _failing("inner"),
            _node("x", "step"),
            _node("y", "gather"),
        ],
        # Behind another step, so that the loop does not pull it into its body: it fails before the first pass.
        _edge("src", "value", "bad", "extra"),
        _edge("O", "iteration", "x"),
        _edge("bad", "out", "x", "ref"),
        _edge("O", "results", "x", "ref"),
        _edge("O", "iteration", "inner", "extra"),
        _edge("O", "iteration", "y", "files"),
        _edge("inner", "out", "y", "files"),
        _edge("y", "out", "x", "extra"),
        _edge("x", "out", "O", "body_result"),
    )

    result, warned = await _runs(tmp_path, registry, workflow)

    expected = [
        ("y", f"The list in input 'files' is not complete: {_nothing_from('inner')}."),
        (
            "x",
            f"Input 'ref' got nothing: {_nothing_from('bad')}, and the link from 'O' (For Each), output 'results', "
            "carried nothing. The step uses the value of its own field, or its default.",
        ),
    ]
    assert len(_calls("bad")) == 1 and len(_calls("inner")) == 2
    assert sorted(warned) == sorted(expected * 2)
    assert sorted(
        (note["node_id"], note["message"]) for note in result["metadata"]["links_without_a_value"]
    ) == sorted(expected)


@pytest.mark.asyncio
async def test_an_output_that_was_not_made_is_named_and_the_error_output_of_a_good_step_is_not(
    tmp_path: Path, registry: Registry
) -> None:
    """A step behind the error output of another one learns from the empty input that nothing failed."""
    partly = {**_node("part", "partly", value="p"), "meta": {"continue_on_fail": True}}
    workflow = _workflow(
        [partly, _node("reads", "step", value="v"), _node("reports", "step", value="v")],
        _edge("part", "extra", "reads", "ref"),
        _edge("part", "error_message", "reports", "ref"),
    )

    _result, warned = await _runs(tmp_path, registry, workflow)

    assert warned == [
        (
            "reads",
            "Input 'ref' got nothing: the link from 'part' (partly), output 'extra', carried nothing. "
            "The step uses the value of its own field, or its default.",
        )
    ]


@pytest.mark.asyncio
async def test_a_loop_that_hands_its_value_on_and_a_branch_that_was_not_taken_are_no_gaps(
    tmp_path: Path, registry: Registry
) -> None:
    workflow = _workflow(
        [
            _node("O", "foreach", items=["a"]),
            _node("L", "while_loop", max_iterations=2),
            _node("w", "step"),
            _node("if", "if_condition", value=True),
            _node("yes", "step"),
            _node("no", "step"),
            _node("both", "merge"),
        ],
        _edge("O", "iteration", "L"),
        _edge("L", "iteration", "w"),
        _edge("w", "out", "L", "value"),
        _edge("w", "out", "L", "body_result"),
        _edge("L", "results", "O", "body_result"),
        _edge("if", "true", "yes"),
        _edge("if", "false", "no"),
        _edge("yes", "out", "both", "input_1"),
        _edge("no", "out", "both", "input_2"),
    )

    result, warned = await _runs(tmp_path, registry, workflow)

    assert result["node_results"]["no"]["status"] == "skipped"
    assert warned == []
    assert "links_without_a_value" not in result["metadata"]


@pytest.mark.asyncio
async def test_inside_a_subgraph_the_list_a_port_feeds_is_judged_with_the_links_inside(
    tmp_path: Path, registry: Registry
) -> None:
    inner = _workflow(
        [_failing("bad"), _node("all", "gather"), _node("x", "step", value="v")],
        _edge("bad", "out", "all", "files"),
        _edge("bad", "out", "x", "ref"),
    )
    ports = [
        {"name": "files", "innerNodeId": "all", "innerSlot": "files"},
        {"name": "ref", "innerNodeId": "x", "innerSlot": "ref"},
    ]
    workflow = _workflow(
        [
            _node("src", "source", text="s"),
            _node("sub", "subgraph", workflow=inner, input_ports=ports, output_ports=[]),
        ],
        _edge("src", "value", "sub", "files"),
        _edge("src", "value", "sub", "ref"),
    )

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result.get("error")
    assert _calls("all") == [("all", "s")] and _calls("x") == [("x", "v", "s")]
    assert [data["message"] for event, data in events if event == "log" and data.get("level") == "warn"] == [SHORT]
    assert [
        (note["host"], note["node_id"], note["level"], note["message"]) for note in result["metadata"]["subgraph_notes"]
    ] == [("sub", "all", "warn", SHORT)]


def test_the_stored_log_of_a_run_shows_the_warning_on_the_step(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    run_dir = tmp_path / "runs" / "short"
    (run_dir / "all").mkdir(parents=True)
    note = {"node_id": "all", "message": SHORT}
    meta = {"run_id": "short", "status": "completed", "nodes": {"all": {"type": "gather", "status": "completed"}}}
    (run_dir / "run_metadata.json").write_text(json.dumps({**meta, "links_without_a_value": [note]}), encoding="utf-8")

    with TestClient(create_app()) as client:
        lines = client.get("/api/runs/short/logs").json()["logs"]

    assert ("all", "warn", SHORT) in [(line["node_id"], line["level"], line["message"]) for line in lines]
