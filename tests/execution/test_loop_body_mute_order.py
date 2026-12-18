"""A loop with a muted step runs the same way after every server start.

A loop's body is found as a set of node ids. Its iteration order follows
Python's string hashing, which is seeded anew for every process, and that
order used to decide which of two independent body nodes counted as "the last
one": with a muted QC step beside the working step and no explicit loop
result, the whole loop ran after one backend start and was skipped after the
next. The cases below therefore run in fresh interpreters with
``PYTHONHASHSEED`` 0 to 5 and must give one outcome, the right one, in all of
them. Run as a script, this module prints that outcome as JSON.

The right outcome: a muted step never keeps the steps beside or before it
from running, so the loop runs as long as one body node does. Without a link
into the loop's result, the result of an item is the output of the body's
last step, which follows from the graph alone. When that step is the muted
one, no item has a result: the loop still counts its items, the node that
reads its results is skipped, and the run warns about it. It never hands on
another step's output in its place.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution import executor as executor_module
from bionodulo.execution.engine.plan import body_nodes_in_workflow_order, body_sinks
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry

SEEDS = range(6)


class Tool:
    """A step that records what it was run on."""

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("out",)
    REQUIRED_EXECUTABLES = ["samtools"]
    calls: list[tuple[str, Any]] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        Tool.calls.append((context.node_id, value))
        return {"outputs": {"out": f"{context.node_id}({value})"}}


class Registry:
    """The stub above and the real loop node."""

    def __init__(self) -> None:
        self._real = NodeRegistry.create_isolated()

    def get(self, node_type: str) -> type | None:
        return Tool if node_type == "tool" else self._real.get(node_type)


def _tool(node_id: str, **ui: Any) -> dict[str, Any]:
    node: dict[str, Any] = {"id": node_id, "type": "tool", "position": [0, 0], "params": {}}
    if ui:
        node["ui"] = ui
    return node


def _edge(source: str, output: str, target: str, port: str = "value") -> dict[str, Any]:
    return {"id": f"{source}.{output}-{target}.{port}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


def _loop_over_two_samples(body: list[dict[str, Any]], body_edges: list[dict[str, Any]]) -> dict[str, Any]:
    """``foreach`` over S1 and S2 with *body*; nothing is wired to the loop's result input.

    ``after`` reads how many items were processed and ``collect`` what the
    loop handed back, as steps behind a loop do.
    """
    return {
        "nodes": [
            {"id": "loop", "type": "foreach", "inputs": {"items": {"value": ["S1", "S2"]}}},
            *body,
            _tool("after"),
            _tool("collect"),
        ],
        "edges": [*body_edges, _edge("loop", "count", "after"), _edge("loop", "results", "collect")],
    }


CASES: dict[str, dict[str, Any]] = {
    "muted side step listed before the working step": _loop_over_two_samples(
        [_tool("qc", muted=True), _tool("align")],
        [_edge("loop", "iteration", "qc"), _edge("loop", "iteration", "align")],
    ),
    "muted side step listed after the working step": _loop_over_two_samples(
        [_tool("align"), _tool("qc", muted=True)],
        [_edge("loop", "iteration", "align"), _edge("loop", "iteration", "qc")],
    ),
    "muted leaf deeper than the working branch": _loop_over_two_samples(
        [_tool("align"), _tool("prepare"), _tool("report", muted=True)],
        [_edge("loop", "iteration", "align"), _edge("loop", "iteration", "prepare"), _edge("prepare", "out", "report")],
    ),
    "the only body node muted": _loop_over_two_samples(
        [_tool("align", muted=True)],
        [_edge("loop", "iteration", "align")],
    ),
    "every end of the body muted": _loop_over_two_samples(
        [_tool("align"), _tool("save", muted=True), _tool("qc", muted=True)],
        [_edge("loop", "iteration", "align"), _edge("align", "out", "save"), _edge("loop", "iteration", "qc")],
    ),
}

RAN = {"loop": "completed", "after": "completed", "collect": "completed"}
NO_RESULTS = {"loop": "completed", "after": "completed", "collect": "skipped inactive_branch"}
SKIPPED = {"loop": "skipped inactive_branch", "after": "skipped inactive_branch", "collect": "skipped inactive_branch"}
ALIGNED = ["align(S1)", "align(S2)"]

# "body" is what ran inside the loop, in order; "behind" is what the two steps
# behind the loop were handed (they run side by side, in no fixed order).
EXPECTED: dict[str, dict[str, Any]] = {
    # The working step is the last one of the body: its output is the result.
    "muted side step listed before the working step": {
        "run": RAN,
        "body": [["align", "S1"], ["align", "S2"]],
        "behind": {"after": 2, "collect": ALIGNED},
        "plan": {"qc": "muted"},
        "warnings": [],
    },
    # The muted step is the last one: the loop runs and has no results.
    "muted side step listed after the working step": {
        "run": NO_RESULTS,
        "body": [["align", "S1"], ["align", "S2"]],
        "behind": {"after": 2},
        "plan": {"qc": "muted", "collect": "skipped"},
        "warnings": [["loop", ["collect"]]],
    },
    "muted leaf deeper than the working branch": {
        "run": NO_RESULTS,
        "body": [["align", "S1"], ["prepare", "S1"], ["align", "S2"], ["prepare", "S2"]],
        "behind": {"after": 2},
        "plan": {"report": "muted", "collect": "skipped"},
        "warnings": [["loop", ["collect"]]],
    },
    "the only body node muted": {
        "run": SKIPPED,
        "body": [],
        "behind": {},
        "plan": {"loop": "skipped", "after": "skipped", "collect": "skipped"},
        "warnings": [["align", ["loop", "after", "collect"]]],
    },
    # The step before the muted ends still runs for every item.
    "every end of the body muted": {
        "run": NO_RESULTS,
        "body": [["align", "S1"], ["align", "S2"]],
        "behind": {"after": 2},
        "plan": {"qc": "muted", "save": "muted", "collect": "skipped"},
        "warnings": [["loop", ["collect"]]],
    },
}


async def _outcome(name: str, workspace: Path) -> dict[str, Any]:
    """Run and plan one case; return what happened in a form that survives JSON."""
    Tool.calls = []
    executor = WorkflowExecutor(workspace_dir=workspace, cache_dir=workspace / "cache", registry=Registry())
    result = await executor.execute("run", CASES[name], force=True)
    behind = {node_id: value for node_id, value in Tool.calls if node_id in ("after", "collect")}
    body = [[node_id, value] for node_id, value in Tool.calls if node_id not in behind]
    plan = await executor.dry_run("plan", CASES[name])
    return {
        "run": {
            node_id: " ".join(str(entry[key]) for key in ("status", "reason") if key in entry)
            for node_id, entry in result["node_results"].items()
        },
        "body": body,
        "behind": behind,
        "plan": {entry["node_id"]: entry["status"] for entry in plan["nodes"] if "status" in entry},
        "warnings": sorted(
            [warning["node_id"], warning["skipped_nodes"]] for warning in result["metadata"].get("warnings", [])
        ),
    }


def _all_outcomes(workspace: Path) -> dict[str, Any]:
    return {
        name: asyncio.run(_outcome(name, workspace / f"case{index}")) for index, name in enumerate(sorted(CASES))
    }


@pytest.mark.parametrize("seed", SEEDS)
def test_a_loop_with_a_muted_step_gives_one_outcome_for_every_hash_seed(tmp_path: Path, seed: int) -> None:
    # The interpreter under test must import the same engine as this one.
    source_root = Path(executor_module.__file__).resolve().parents[2]
    completed = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), str(tmp_path)],
        env={
            **os.environ,
            "PYTHONHASHSEED": str(seed),
            "PYTHONPATH": str(source_root),
            "BIONODULO_ROOT": str(tmp_path / "root"),
        },
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr[-2000:]
    assert json.loads(completed.stdout.strip().splitlines()[-1]) == EXPECTED


def test_a_body_is_ordered_by_the_workflow_not_by_the_set() -> None:
    all_nodes = {node_id: {"id": node_id} for node_id in ("loop", "fastqc", "align_and_save", "multiqc", "after")}
    body = {"multiqc", "align_and_save", "fastqc"}

    ordered = body_nodes_in_workflow_order(body, all_nodes)

    assert list(ordered) == ["fastqc", "align_and_save", "multiqc"]
    # An id the workflow no longer has is left out, as before.
    assert list(body_nodes_in_workflow_order(body | {"gone"}, all_nodes)) == list(ordered)


def test_the_sinks_of_a_body_are_the_nodes_no_other_body_node_reads() -> None:
    edges = [
        _edge("loop", "iteration", "align"),
        _edge("align", "out", "save"),
        _edge("loop", "iteration", "qc"),
        _edge("save", "out", "after"),
    ]

    assert body_sinks(["align", "qc", "save"], edges) == ["qc", "save"]


if __name__ == "__main__":
    print(json.dumps(_all_outcomes(Path(sys.argv[1]))))
