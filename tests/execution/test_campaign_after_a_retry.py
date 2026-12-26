"""Campaign Results counts the passes of the attempt that succeeded, and no others.

A group that is tried again keeps the files of its first attempt, because a
stored result may lead to them. A design loop in it can make fewer passes the
second time, or take other steps in a pass, so the tables follow the record a
loop leaves of the passes of its last attempt.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.artifacts import PASS_RECORD, recorded_passes
from bionodulo.nodes.builtin.ml_design_family.campaign_results_builder import CampaignResultsBuilderNode
from tests.execution.test_stored_results_keep_their_files import (
    Policy,
    as_step,
    edge,
    executor_for,
    fails_until,
    node,
    step,
    subgraph,
)
from tests.support.builtin_registry import builtin_node_class

OPTIMIZER = "group_relative_optimizer"


class Tries:
    """What a step gives in the first, the second and each later attempt of the group around it."""

    def __init__(self, *values: Any) -> None:
        self.values = values
        self.runs = 0

    def __call__(self, folder: Path, **_: Any) -> Any:
        self.runs += 1
        return self.values[min(self.runs, len(self.values)) - 1]


def optimize(folder: Path, value: Any = None, **_: Any) -> str:
    """Every file the results step looks for, with the number of the pass in all of them."""
    composite = float(value)
    best = {"id": f"cand_{value}", "composite": composite, "best_cds": f"ATG{value}", "per_objective": {"scores_1": composite}}
    (folder / "best.json").write_text(json.dumps(best), encoding="utf-8")
    spread = {str(number): 1.0 for number in range(int(composite))}
    (folder / "policy_table.json").write_text(json.dumps({"positions": {"0": spread}}), encoding="utf-8")
    elites = folder / "elites.json"
    elites.write_text(json.dumps({"stats": {"best_composite": composite, "mean": composite - 1}}), encoding="utf-8")
    return str(elites)


def evaluate(folder: Path, value: Any = None, **_: Any) -> str:
    table = folder / "scores.tsv"
    table.write_text(f"gc\n{value}\n", encoding="utf-8")
    return str(table)


def join(folder: Path, value: Any = None, file: Any = None, **_: Any) -> str:
    return f"{value} {file}"


RESULTS = {"id": "results", "type": "campaign_results_builder", "params": {}, "outputs": {}}


def tables_of(run_dir: Path) -> dict[str, Any]:
    """The three tables of the results step, read back."""
    made = run_dir / "results"
    with next(made.rglob("campaign_results.csv")).open(newline="", encoding="utf-8") as handle:
        rows = [
            (row["subgraph"], int(row["iteration"]), row["evaluator"], row["metric"], float(row["value"]))
            for row in csv.DictReader(handle)
            if row["value"]
        ]
    with next(made.rglob("per_subgraph.tsv")).open(newline="", encoding="utf-8") as handle:
        branches = list(csv.DictReader(handle, delimiter="\t"))
    summary = json.loads(next(made.rglob("summary.json")).read_text(encoding="utf-8"))
    return {"rows": rows, "branches": branches, "summary": summary}


async def run_group(
    tmp_path: Path, inner: list[dict[str, Any]], links: list[dict[str, Any]], classes: dict[str, Any], out: str = "flaky"
) -> dict[str, Any]:
    """Run *inner* as a group that is tried again until it succeeds, with the results step behind it."""
    classes = {
        "policy": type("Retries", (Policy,), {"retries": 2}),
        "campaign_results_builder": CampaignResultsBuilderNode,
        "foreach": builtin_node_class("foreach"),
        "parallel_for": builtin_node_class("parallel_for"),
        "try_catch": builtin_node_class("try_catch"),
        "stored": step(lambda folder, value=None, **_: "stored"),
        "flaky": step(fails_until(2), stored=False),
        OPTIMIZER: step(optimize),
        "evaluator": step(evaluate),
        "join": step(join, stored=False),
        **classes,
    }
    group = subgraph("A", inner, links, out=out)
    result = await executor_for(tmp_path, classes).execute(
        "run",
        {"nodes": [node("policy"), group, RESULTS], "edges": [edge("policy", "A"), edge("A", "results", "after")]},
    )
    assert result["status"] == "completed", result
    return tables_of(tmp_path / "runs" / "run")


@pytest.mark.asyncio
@pytest.mark.parametrize("passes", [(3, 1), (1, 3), (2, 2), (3, 1, 2)], ids=lambda passes: "-then-".join(map(str, passes)))
async def test_every_table_counts_the_passes_of_the_last_attempt_only(tmp_path: Path, passes: tuple[int, ...]) -> None:
    items = [[str(10 * attempt + number) for number in range(1, count + 1)] for attempt, count in enumerate(passes, 1)]
    inner = [
        node("first"), {"id": "loop", "type": "foreach", "params": {}}, node(OPTIMIZER), node("evaluator"), node("join"),
        node("stored"), node("flaky"),
    ]  # fmt: skip
    links = [
        edge("first", "loop", "items"),
        edge("loop", OPTIMIZER, "value", "iteration"),
        edge("loop", "evaluator", "value", "iteration"),
        edge(OPTIMIZER, "join", "file"),
        edge("evaluator", "join"),
        edge("join", "loop", "body_result"),
        edge("loop", "stored", "value", "results"),
        edge("stored", "flaky", "after"),
    ]
    tables = await run_group(
        tmp_path,
        inner,
        links,
        {"first": as_step(Tries(*items), stored=False), "flaky": step(fails_until(len(passes)), stored=False)},
    )

    last = [float(value) for value in items[-1]]
    assert sorted(tables["rows"]) == sorted(
        row
        for number, value in enumerate(last, 1)
        for row in (
            ("A/loop", number, "elites", "best_composite", value),
            ("A/loop", number, "elites", "mean", value - 1),
            ("A/loop", number, "best_so_far", "composite", value),
            ("A/loop", number, "policy_table", "mean_entropy", round(math.log(value), 6)),
            ("A/loop", number, "scores", "gc", value),
        )
    )
    assert tables["summary"]["n_iterations"] == len(last)
    assert tables["summary"]["subgraphs"] == [
        {
            "subgraph": "A/loop",
            "iterations": list(range(1, len(last) + 1)),
            "best_composite_overall": max(last),
            "best_composite_final": last[-1],
        }
    ]
    [branch] = tables["branches"]
    assert (branch["n_iterations"], branch["best_id"]) == (str(len(last)), f"cand_{items[-1][-1]}")
    assert (float(branch["best_composite_overall"]), float(branch["best_scores_1"])) == (max(last), last[-1])
    # The files of the attempts before stay: a stored result may lead to them.
    kept = {path.name for path in (tmp_path / "runs" / "run" / "A" / "loop" / "iterations").iterdir()}
    assert kept == {f"{number:04d}" for number in range(1, max(passes) + 1)}


@pytest.mark.asyncio
async def test_a_parallel_for_in_a_pass_counts_the_chunks_of_the_last_attempt(tmp_path: Path) -> None:
    inner = [
        {"id": "loop", "type": "foreach", "params": {"items": ["1"]}}, node("first"),
        {"id": "fan", "type": "parallel_for", "params": {}}, node("evaluator"), node("stored"), node("flaky"),
    ]  # fmt: skip
    links = [
        edge("loop", "first", "value", "iteration"),
        edge("first", "fan", "items"),
        edge("fan", "evaluator", "value", "iteration"),
        edge("evaluator", "fan", "_parallel_results"),
        edge("fan", "loop", "body_result", "results"),
        edge("loop", "stored", "value", "results"),
        edge("stored", "flaky", "after"),
    ]
    tables = await run_group(
        tmp_path, inner, links, {"first": as_step(Tries(["11", "12", "13"], ["21"]), stored=False)}
    )

    assert tables["rows"] == [("A/loop", 1, "scores", "gc", 21.0)]


@pytest.mark.asyncio
@pytest.mark.parametrize("loop_is", ["around", "inside"])
async def test_an_attempt_of_a_try_catch_that_failed_is_not_in_the_tables(tmp_path: Path, loop_is: str) -> None:
    """Its first attempt leaves an evaluator table, or whole passes, and fails. The second one gets through."""
    guard = {"id": "guard", "type": "try_catch", "params": {"try_input": "x", "max_retries": 1, "retry_delay": 0}}
    loop = {"id": "loop", "type": "foreach", "params": {"items": ["1"]}}
    classes = {"score": as_step(Tries("11", "21"), stored=False), "risky": step(fails_until(2), stored=False)}
    if loop_is == "around":
        inner = [loop, guard, node("score"), node("evaluator"), node("risky")]
        links = [
            edge("loop", "guard", "try_input", "iteration"),
            edge("guard", "score", "after", "try"),
            edge("score", "evaluator"),
            edge("evaluator", "risky", "after"),
            edge("risky", "guard", "_try_result"),
            edge("guard", "loop", "body_result", "output"),
        ]
        out, place = "loop", "A/loop"
    else:
        inner = [guard, node("score"), loop, node("evaluator"), node("risky")]
        loop["params"] = {}
        links = [
            edge("guard", "score", "after", "try"),
            edge("score", "loop", "items"),
            edge("loop", "evaluator", "value", "iteration"),
            edge("evaluator", "loop", "body_result"),
            edge("loop", "risky", "after", "results"),
            edge("risky", "guard", "_try_result"),
        ]
        out, place = "guard", "A/guard/try_catch/try-2/loop"
    group_out = {"loop": "results", "guard": "output"}[out]
    group_class = subgraph("A", inner, links, out=out)
    group_class["params"]["output_ports"][0]["innerSlot"] = group_out
    all_classes = {
        "campaign_results_builder": CampaignResultsBuilderNode,
        "foreach": builtin_node_class("foreach"),
        "try_catch": builtin_node_class("try_catch"),
        "evaluator": step(evaluate),
        **classes,
    }
    result = await executor_for(tmp_path, all_classes).execute(
        "run", {"nodes": [group_class, RESULTS], "edges": [edge("A", "results", "after")]}
    )

    assert result["status"] == "completed", result
    assert len(list((tmp_path / "runs" / "run" / "A").rglob("scores.tsv"))) == 2
    assert tables_of(tmp_path / "runs" / "run")["rows"] == [(place, 1, "scores", "gc", 21.0)]


@pytest.mark.asyncio
async def test_a_step_the_last_attempt_did_not_take_is_not_in_the_tables(tmp_path: Path) -> None:
    """The pass runs again and a branch in it is not taken this time: the table the first attempt made there is old."""
    inner = [
        {"id": "loop", "type": "foreach", "params": {"items": ["1"]}}, node("first"),
        {"id": "if", "type": "if_condition", "params": {"condition_mode": "boolean"}},
        node("evaluator"), node(OPTIMIZER), node("stored"), node("flaky"),
    ]  # fmt: skip
    links = [
        edge("loop", "first", "value", "iteration"),
        edge("first", "if"),
        edge("if", "evaluator", "after", "true"),
        edge("loop", OPTIMIZER, "value", "iteration"),
        edge(OPTIMIZER, "loop", "body_result"),
        edge("loop", "stored", "value", "results"),
        edge("stored", "flaky", "after"),
    ]
    for step_node in inner:
        if step_node["id"] == "evaluator":
            step_node["params"] = {"value": "11"}
    tables = await run_group(
        tmp_path,
        inner,
        links,
        {"first": as_step(Tries(True, False), stored=False), "if_condition": builtin_node_class("if_condition")},
    )

    assert (tmp_path / "runs/run/A/loop/iterations/0001/evaluator/scores.tsv").is_file()
    assert {row[2] for row in tables["rows"]} == {"elites", "best_so_far", "policy_table"}


@pytest.mark.asyncio
async def test_a_loop_the_last_attempt_did_not_take_is_not_in_the_tables(tmp_path: Path) -> None:
    """The first attempt runs one loop and fails, the second one takes the other branch."""
    inner = [
        node("first"), {"id": "if", "type": "if_condition", "params": {"condition_mode": "boolean"}},
        {"id": "one", "type": "foreach", "params": {"items": ["11", "12"]}}, node("evaluator"),
        {"id": "other", "type": "foreach", "params": {"items": ["21"]}}, node("evaluator2", "evaluator"),
        {"id": "both", "type": "merge", "params": {}}, node("stored"), node("flaky"),
    ]  # fmt: skip
    links = [
        edge("first", "if"),
        edge("if", "one", "after", "true"),
        edge("if", "other", "after", "false"),
        edge("one", "evaluator", "value", "iteration"),
        edge("evaluator", "one", "body_result"),
        edge("other", "evaluator2", "value", "iteration"),
        edge("evaluator2", "other", "body_result"),
        edge("one", "both", "input_1", "results"),
        edge("other", "both", "input_2", "results"),
        edge("both", "stored", "value", "merged"),
        edge("stored", "flaky", "after"),
    ]
    tables = await run_group(
        tmp_path,
        inner,
        links,
        {
            "first": as_step(Tries(True, False), stored=False),
            "if_condition": builtin_node_class("if_condition"),
            "merge": builtin_node_class("merge"),
        },
    )

    assert (tmp_path / "runs/run/A/one/iterations/0002/evaluator/scores.tsv").is_file()
    assert tables["rows"] == [("A/other", 1, "scores", "gc", 21.0)]


@pytest.mark.asyncio
async def test_two_steps_of_a_pass_whose_ids_read_like_two_folders_of_one_step_both_count(tmp_path: Path) -> None:
    inner = [
        {"id": "loop", "type": "foreach", "params": {"items": ["1"]}},
        node("evaluator"), node("evaluator-run2", "evaluator"), node("join"),
    ]  # fmt: skip
    links = [
        edge("loop", "evaluator", "value", "iteration"),
        edge("loop", "evaluator-run2", "value", "iteration"),
        edge("evaluator", "join"),
        edge("evaluator-run2", "join", "file"),
        edge("join", "loop", "body_result"),
    ]
    classes = {
        "campaign_results_builder": CampaignResultsBuilderNode,
        "foreach": builtin_node_class("foreach"),
        "evaluator": step(evaluate),
        "join": step(join, stored=False),
    }
    result = await executor_for(tmp_path, classes).execute(
        "run", {"nodes": [*inner, RESULTS], "edges": [*links, edge("loop", "results", "after", "results")]}
    )

    assert result["status"] == "completed", result
    assert tables_of(tmp_path / "runs" / "run")["rows"] == [("loop", 1, "scores", "gc", 1.0)] * 2


@pytest.mark.asyncio
async def test_a_results_step_in_the_loop_counts_the_passes_so_far(tmp_path: Path) -> None:
    """It reads the record while the loop is at work, and its own pass has no list of steps yet."""
    results = {**RESULTS, "outputs": {"summary": {}}}
    loop = {"id": "loop", "type": "foreach", "params": {"items": ["11", "12"]}, "outputs": {"results": {}}}
    classes = {
        "campaign_results_builder": CampaignResultsBuilderNode,
        "foreach": builtin_node_class("foreach"),
        "evaluator": step(evaluate),
    }
    links = [
        edge("loop", "evaluator", "value", "iteration"),
        edge("evaluator", "results", "after"),
        edge("results", "loop", "body_result", "summary"),
    ]
    result = await executor_for(tmp_path, classes).execute("run", {"nodes": [loop, node("evaluator"), results], "edges": links})

    assert result["status"] == "completed", result
    summaries = [json.loads(Path(path).read_text(encoding="utf-8")) for path in result["outputs"]["loop"]["results"]]
    assert [summary["subgraphs"][0]["iterations"] for summary in summaries] == [[1], [1, 2]]


def test_a_run_from_before_the_record_shows_every_pass(tmp_path: Path) -> None:
    for number in ("0001", "0002"):
        (tmp_path / "loop" / "iterations" / number / "evaluator").mkdir(parents=True)
    assert recorded_passes(tmp_path / "loop") is None
    assert [path.name for path in CampaignResultsBuilderNode._iteration_dirs(tmp_path)] == ["0001", "0002"]


def test_a_record_cut_off_in_a_line_still_names_the_passes_before_it(tmp_path: Path) -> None:
    whole = '{"pass": "iterations/0001"}\n{"pass": "iterations/0001", "steps": {"a": "a-run2"}}\n{"pass": "iterations/0002"}\n'
    (tmp_path / PASS_RECORD).write_text(whole + '{"pass": "iterations/0002", "st', encoding="utf-8")
    assert recorded_passes(tmp_path) == {"iterations/0001": {"a": "a-run2"}, "iterations/0002": None}


@pytest.mark.parametrize("line", ["[]", "7", '"text"', "{}", '{"steps": {}}', "null"])
def test_a_line_that_is_no_pass_is_left_out(tmp_path: Path, line: str) -> None:
    (tmp_path / PASS_RECORD).write_text(line + "\n", encoding="utf-8")
    assert recorded_passes(tmp_path) == {}
