from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from bionodulo.nodes.builtin.ml_design_family import CampaignResultsBuilderNode
from tests.execution.test_stored_results_keep_their_files import (
    Contents,
    Policy,
    as_step,
    edge,
    executor_for,
    fails_until,
    node,
    step,
    subgraph as subgraph_node,
)
from tests.support.builtin_registry import builtin_node_class

SUBGRAPHS = ("sub_a", "sub_b")
ITERATIONS = ("0000", "0001", "0002")


def _context(tmp_path: Path, name: str = "run") -> SimpleNamespace:
    node_dir = tmp_path / name
    node_dir.mkdir(parents=True, exist_ok=True)
    return SimpleNamespace(node_dir=node_dir)


def _build_tree(run_dir: Path) -> None:
    for subgraph in SUBGRAPHS:
        for index, iteration in enumerate(ITERATIONS):
            iteration_dir = run_dir / subgraph / "iterations" / iteration
            optimizer_dir = iteration_dir / "group_relative_optimizer"
            optimizer_dir.mkdir(parents=True, exist_ok=True)
            best = 10.0 + index + (0.5 if subgraph == "sub_b" else 0.0)
            (optimizer_dir / "elites.json").write_text(
                json.dumps(
                    {
                        "elites": [],
                        "best": {"id": "cand_0000", "composite": best},
                        "stats": {
                            "mean": best - 1.0,
                            "std": 0.25,
                            "best_composite": best,
                            "improvement_vs_prev": None if index == 0 else 0.5,
                        },
                    }
                ),
                encoding="utf-8",
            )
            (optimizer_dir / "policy_table.json").write_text(
                json.dumps(
                    {
                        "positions": {
                            "0": {"AAA": 0.5, "AAG": 0.5},
                            "1": {"CCC": 1.0},
                        }
                    }
                ),
                encoding="utf-8",
            )
            evaluator_dir = iteration_dir / "gc_evaluator"
            evaluator_dir.mkdir(parents=True, exist_ok=True)
            (evaluator_dir / "table.tsv").write_text(
                "id\tgc\nE1\t0.5\nE2\t0.4\nE3\t0.6\n",
                encoding="utf-8",
            )


@pytest.mark.asyncio
async def test_two_subgraphs_three_iterations(tmp_path: Path) -> None:
    run_dir = tmp_path / "campaign"
    _build_tree(run_dir)
    node = CampaignResultsBuilderNode()
    results_path, summary_path, per_subgraph_path = await node.run(run_dir=str(run_dir), context=_context(tmp_path))

    with Path(results_path).open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 30
    by_key = {(row["subgraph"], row["iteration"], row["evaluator"], row["metric"]): row["value"] for row in rows}
    assert by_key[("sub_a", "2", "elites", "best_composite")] == "12.000000"
    assert by_key[("sub_b", "0", "elites", "best_composite")] == "10.500000"
    assert by_key[("sub_a", "1", "elites", "mean")] == "10.000000"
    assert by_key[("sub_a", "0", "elites", "improvement_vs_prev")] == ""
    assert by_key[("sub_a", "2", "elites", "improvement_vs_prev")] == "0.500000"
    expected_entropy = (math.log(2.0) + 0.0) / 2
    assert float(by_key[("sub_b", "1", "policy_table", "mean_entropy")]) == pytest.approx(expected_entropy, abs=1e-6)
    assert float(by_key[("sub_a", "0", "table", "gc")]) == pytest.approx(0.5)

    summary = json.loads(Path(summary_path).read_text(encoding="utf-8"))
    assert summary["n_subgraphs"] == 2
    assert summary["n_iterations"] == 6
    assert summary["n_rows"] == 30
    by_subgraph = {entry["subgraph"]: entry for entry in summary["subgraphs"]}
    assert by_subgraph["sub_a"]["iterations"] == [0, 1, 2]
    assert by_subgraph["sub_a"]["best_composite_overall"] == pytest.approx(12.0)
    assert by_subgraph["sub_a"]["best_composite_final"] == pytest.approx(12.0)
    assert by_subgraph["sub_b"]["best_composite_overall"] == pytest.approx(12.5)
    assert by_subgraph["sub_b"]["best_composite_final"] == pytest.approx(12.5)


@pytest.mark.asyncio
async def test_subgraph_path_is_relative_branch(tmp_path: Path) -> None:
    run_dir = tmp_path / "nested"
    _build_tree(run_dir)
    node = CampaignResultsBuilderNode()
    results_path, _, _ = await node.run(run_dir=str(run_dir), context=_context(tmp_path, "nested"))
    with Path(results_path).open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert {row["subgraph"] for row in rows} == {"sub_a", "sub_b"}
    assert {int(row["iteration"]) for row in rows} == {0, 1, 2}


@pytest.mark.asyncio
async def test_empty_and_missing_run_dirs(tmp_path: Path) -> None:
    node = CampaignResultsBuilderNode()
    with pytest.raises(ValueError, match="not an existing directory"):
        await node.run(run_dir=str(tmp_path / "nowhere"), context=_context(tmp_path))
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="No iterations"):
        await node.run(run_dir=str(empty), context=_context(tmp_path, "empty"))


def _build_best_so_far_tree(run_dir: Path) -> None:
    """A baseline loop without an optimizer: best_so_far best.json per iteration."""
    for index in range(2):
        iteration_dir = run_dir / "fe_b1" / "iterations" / f"{index:04d}"
        best_dir = iteration_dir / "best_so_far"
        best_dir.mkdir(parents=True, exist_ok=True)
        (best_dir / "best.json").write_text(
            json.dumps(
                {
                    "id": "cand_0001",
                    "composite": 5.0 + index,
                    "per_objective": {"scores_1": 0.4, "scores_4": 12.5},
                }
            ),
            encoding="utf-8",
        )


@pytest.mark.asyncio
async def test_per_subgraph_rows_capture_best_so_far_baselines(tmp_path: Path) -> None:
    run_dir = tmp_path / "campaign_b1"
    _build_best_so_far_tree(run_dir)
    node = CampaignResultsBuilderNode()

    results_path, summary_path, per_subgraph_path = await node.run(
        run_dir=str(run_dir), after=["/runs/x/e1"], context=_context(tmp_path)
    )

    lines = Path(per_subgraph_path).read_text(encoding="utf-8").splitlines()
    header = lines[0].split("\t")
    assert header[:6] == [
        "subgraph",
        "n_iterations",
        "best_composite_overall",
        "best_composite_final",
        "best_id",
        "best_cds",
    ]
    assert header[6:] == [f"best_scores_{index}" for index in range(1, 7)]
    row = dict(zip(header, lines[1].split("\t"), strict=True))
    assert row["subgraph"] == "fe_b1"
    assert row["n_iterations"] == "2"
    assert row["best_composite_overall"] == "6.000000"
    assert row["best_composite_final"] == "6.000000"
    assert row["best_id"] == "cand_0001"
    assert row["best_scores_1"] == "0.400000"
    assert row["best_scores_4"] == "12.500000"
    assert row["best_scores_2"] == ""

    summary = json.loads(Path(summary_path).read_text(encoding="utf-8"))
    assert summary["after"] == ["/runs/x/e1"]
    assert summary["run_dir"] == str(run_dir)
    assert summary["subgraphs"][0]["best_composite_overall"] == pytest.approx(6.0)
    with Path(results_path).open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert {(row["evaluator"], row["metric"]) for row in rows} == {("best_so_far", "composite")}


@pytest.mark.asyncio
async def test_empty_run_dir_uses_execution_context_runs_root(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    run_dir = workspace / "runs" / "run-42"
    _build_best_so_far_tree(run_dir)
    context = SimpleNamespace(node_dir=tmp_path / "node", workspace_dir=workspace, run_id="run-42")
    node = CampaignResultsBuilderNode()

    _, summary_path, _ = await node.run(run_dir="", context=context)

    summary = json.loads(Path(summary_path).read_text(encoding="utf-8"))
    assert summary["run_dir"] == str(run_dir)
    assert summary["n_subgraphs"] == 1

    bare = SimpleNamespace(node_dir=tmp_path / "node2")
    with pytest.raises(ValueError, match="outside an execution context"):
        await node.run(run_dir="", context=bare)


def test_replayed_iterations_resolve_through_pointer_files(tmp_path):
    """Fully-cached branches materialise no elites.json/best.json under the
    new run; the executor writes replay.json pointers instead (seen live when
    LinearDesign's per-target rows came back empty in the campaign summary).
    The builder follows the pointers; direct scans keep priority when real
    files exist."""
    import json as _json

    from bionodulo.nodes.builtin.ml_design_family.campaign_results_builder import (
        CampaignResultsBuilderNode as CRB,
    )

    orig = tmp_path / "orig"
    orig.mkdir()
    (orig / "elites.json").write_text(
        _json.dumps({"stats": {"best_composite": 1.234}}), encoding="utf-8"
    )
    (orig / "best.json").write_text(
        _json.dumps({"composite": 1.234, "id": "cand_9", "best_cds": "ATGCCC"}),
        encoding="utf-8",
    )
    it = tmp_path / "run" / "branch" / "iterations" / "0001"
    (it / "group_relative_optimizer").mkdir(parents=True)
    (it / "best_so_far").mkdir(parents=True)
    (it / "group_relative_optimizer" / "replay.json").write_text(
        _json.dumps({"cache_key": "k1", "outputs": {"metrics": str(orig / "elites.json")}}),
        encoding="utf-8",
    )
    (it / "best_so_far" / "replay.json").write_text(
        _json.dumps({"cache_key": "k2", "outputs": {"best": str(orig / "best.json")}}),
        encoding="utf-8",
    )
    metrics = CRB._optimizer_metrics(it)
    assert metrics and metrics[0][1] == 1.234
    best = CRB._best_payload(it)
    assert best and best["best_cds"] == "ATGCCC"

    live = tmp_path / "live"
    (live / "group_relative_optimizer").mkdir(parents=True)
    (live / "group_relative_optimizer" / "elites.json").write_text(
        _json.dumps({"stats": {"best_composite": 9.9}}), encoding="utf-8"
    )
    assert CRB._optimizer_metrics(live)[0][1] == 9.9


def _optimize(folder: Path, value: object = None, **_: object) -> str:
    """Every file the results step looks for, and a table of its own, all with *value* in them."""
    composite = float(str(value))
    spread = {str(number): 1.0 for number in range(int(composite))}
    (folder / "best.json").write_text(json.dumps({"id": f"cand_{value}", "composite": composite}), encoding="utf-8")
    (folder / "policy_table.json").write_text(json.dumps({"positions": {"0": spread}}), encoding="utf-8")
    (folder / "log.tsv").write_text(f"loss\n{value}\n", encoding="utf-8")
    elites = folder / "elites.json"
    elites.write_text(json.dumps({"stats": {"best_composite": composite}}), encoding="utf-8")
    return str(elites)


def _evaluate(folder: Path, value: object = None, **_: object) -> str:
    table = folder / "scores.tsv"
    table.write_text(f"gc\n{value}\n", encoding="utf-8")
    return str(table)


CAMPAIGN_STEPS = [node("first"), node("group_relative_optimizer"), node("gc_evaluator")]
CAMPAIGN_EDGES = [edge("first", "group_relative_optimizer"), edge("first", "gc_evaluator")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("place", "contents", "last"),
    [
        ("in the pass", ("1", "2"), 2.0),
        ("in the pass", ("1", "2", "3"), 3.0),
        ("in a subgraph", ("1", "2"), 2.0),
        ("in a subgraph", ("1", "2", "2"), 2.0),
        ("in a subgraph", ("1", "2", "1"), 1.0),
    ],
)
async def test_only_the_last_attempt_of_a_retried_group_counts(
    tmp_path: Path, place: str, contents: tuple[str, ...], last: float
) -> None:
    """The attempts before it can leave their folders beside the ones that count, because a stored result uses them."""
    loop = {"id": "loop", "type": "foreach", "params": {"items": ["a"]}, "outputs": {"results": {}}}
    if place == "in a subgraph":
        loop["params"] = {}
        inner = [*CAMPAIGN_STEPS, node("flaky")]
        links = [*CAMPAIGN_EDGES, edge("group_relative_optimizer", "flaky", "after"), edge("gc_evaluator", "flaky", "value")]
        steps = [loop, subgraph_node("A", inner, links, out="flaky")]
        edges = [
            edge("policy", "loop", "items"),
            edge("loop", "A", "value", "iteration"),
            edge("A", "loop", "body_result"),
            edge("loop", "results", "after", "results"),
        ]
    else:
        inner = [loop, *CAMPAIGN_STEPS, node("join"), node("stored"), node("flaky")]
        links = [
            edge("loop", "first", "value", "iteration"),
            *CAMPAIGN_EDGES,
            edge("group_relative_optimizer", "join", "file"),
            edge("gc_evaluator", "join", "value"),
            edge("join", "loop", "body_result"),
            edge("loop", "stored", "value", "results"),
            edge("stored", "flaky", "after"),
        ]
        steps = [subgraph_node("A", inner, links, out="flaky")]
        edges = [edge("policy", "A"), edge("A", "results", "after")]
    classes = {
        "policy": type("Retries", (Policy,), {"retries": len(contents) - 1}),
        "foreach": builtin_node_class("foreach"),
        "campaign_results_builder": CampaignResultsBuilderNode,
        "first": as_step(Contents(*contents), stored=False),
        "group_relative_optimizer": step(_optimize),
        "gc_evaluator": step(_evaluate),
        "join": step(lambda folder, value=None, file=None, **_: f"{value} {file}", stored=False),
        "stored": step(lambda folder, value=None, **_: "stored"),
        "flaky": step(fails_until(len(contents)), stored=False),
    }
    results = {"id": "results", "type": "campaign_results_builder", "params": {}, "outputs": {}}
    result = await executor_for(tmp_path, classes).execute(
        "run", {"nodes": [node("policy"), *steps, results], "edges": edges}
    )

    assert result["status"] == "completed", result
    folders = {path.parent.name for path in (tmp_path / "runs" / "run").rglob("elites.json")}
    assert {"group_relative_optimizer", "group_relative_optimizer-run2"} <= folders
    table = next((tmp_path / "runs" / "run" / "results").rglob("campaign_results.csv"))
    with table.open(newline="", encoding="utf-8") as handle:
        rows = [(row["evaluator"], row["metric"], row["value"]) for row in csv.DictReader(handle) if row["value"]]
    assert sorted(rows) == [
        ("best_so_far", "composite", f"{last:.6f}"),
        ("elites", "best_composite", f"{last:.6f}"),
        ("policy_table", "mean_entropy", f"{math.log(last):.6f}"),
        ("scores", "gc", f"{last:.6f}"),
    ]


def test_two_steps_whose_ids_read_like_two_folders_of_one_step_both_count(tmp_path: Path) -> None:
    """The record of the run tells them apart: ``gc-run2`` is a step there and not the second folder of ``gc``."""
    inner = tmp_path / "iterations" / "0001" / "A"
    for name in ("gc", "gc-run2", "gc-run3"):
        (inner / name).mkdir(parents=True)
        (inner / name / f"{name}.tsv").write_text("gc\n1\n", encoding="utf-8")
    record = {"nodes": {"gc": {"status": "completed", "folder": "gc-run3"}, "gc-run2": {"status": "completed"}}}
    (inner / "run_metadata.json").write_text(json.dumps(record), encoding="utf-8")

    counted = [name for name, _column, _value in CampaignResultsBuilderNode._evaluator_metrics(inner.parent)]
    assert counted == ["gc-run2", "gc-run3"]
