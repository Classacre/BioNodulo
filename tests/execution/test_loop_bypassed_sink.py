"""A bypassed last step does not skip its loop, and an item's result never comes from another step.

Two loop cases went wrong once loop bodies were judged by their sinks:

- A body whose last step is bypassed and passes nothing on (a BAM to HTML
  report, say) was taken for a body that could hand back nothing, so the whole
  loop was skipped, the working steps before the report never ran, and the
  run said "completed" without a warning. The loop runs again; only when a
  bypass or a mute really keeps the body from running is it skipped, and the
  run then names the step and every node skipped because of it.
- Without an edge into the loop's result, the step whose output is an item's
  result was picked per item: an item for which an if/else in the body did not
  reach the main step handed back the output of an always-running side step
  (a QC report) as its result. The step is now chosen once per loop, the last
  sink of the body, and such an item hands back an empty result, as it did
  before the step was picked per item.

The cases run in fresh interpreters with ``PYTHONHASHSEED`` 0 to 5 and must
give one outcome in all of them. Run as a script, this module prints that
outcome as JSON.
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
from bionodulo.execution.engine.mute_bypass import body_result_source
from bionodulo.execution.engine.plan import (
    body_nodes_in_workflow_order,
    body_sinks,
    find_loop_body,
    loop_body_edge_map,
    loop_body_order,
)
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry

SEEDS = range(6)
CALLS: list[tuple[str, Any]] = []


class Tool:
    """A step that records what it was run on: a main step, a side step, or a step behind the loop."""

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        CALLS.append((context.node_id, value))
        return {"outputs": {"out": f"{context.node_id}({value})"}}


class Align:
    """Turns a sample into alignments."""

    RETURN_TYPES = ("BAM",)
    RETURN_NAMES = ("bam",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        CALLS.append((context.node_id, value))
        return {"outputs": {"bam": f"{value}.bam"}}


class Report:
    """BAM in, HTML out: bypassed, it has nothing to pass on."""

    RETURN_TYPES = ("HTML",)
    RETURN_NAMES = ("report",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"bam": ("BAM", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, bam: Any = None, **_: Any) -> dict[str, Any]:
        CALLS.append((context.node_id, bam))
        return {"outputs": {"report": f"{bam}.html"}}


class Upload:
    """BAM in, no output at all."""

    RETURN_TYPES: tuple[str, ...] = ()
    RETURN_NAMES: tuple[str, ...] = ()

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"bam": ("BAM", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, bam: Any = None, **_: Any) -> dict[str, Any]:
        CALLS.append((context.node_id, bam))
        return {"outputs": {}}


class Registry:
    """The stubs above and the real loop, if/else and try/catch nodes."""

    STUBS: dict[str, type] = {"tool": Tool, "align": Align, "report": Report, "upload": Upload}

    def __init__(self) -> None:
        self._real = NodeRegistry.create_isolated()

    def get(self, node_type: str) -> type | None:
        return self.STUBS.get(node_type) or self._real.get(node_type)


def _node(node_id: str, node_type: str, inputs: dict[str, Any] | None = None, **ui: Any) -> dict[str, Any]:
    node: dict[str, Any] = {"id": node_id, "type": node_type, "position": [0, 0], "params": {}}
    if inputs:
        node["inputs"] = {name: {"value": value} for name, value in inputs.items()}
    if ui:
        node["ui"] = ui
    return node


def _edge(source: str, output: str, target: str, port: str) -> dict[str, Any]:
    return {"id": f"{source}.{output}-{target}.{port}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


def _loop_ending_in(last: dict[str, Any]) -> dict[str, Any]:
    """``foreach`` over S1 and S2: ``align -> last``; nothing is wired to the loop's result input."""
    return {
        "nodes": [
            _node("loop", "foreach", {"items": ["S1", "S2"]}),
            _node("align", "align"),
            last,
            _node("after", "tool"),
            _node("collect", "tool"),
        ],
        "edges": [
            _edge("loop", "iteration", "align", "value"),
            _edge("align", "bam", "last", "bam"),
            _edge("loop", "count", "after", "value"),
            _edge("loop", "results", "collect", "value"),
        ],
    }


def _main_step_on_one_branch(loop_type: str, body_order: list[str]) -> dict[str, Any]:
    """A loop over S1 and S2 whose if/else reaches ``main`` for S1 only; ``side`` runs for every item.

    Nothing is wired to the loop's result input. *body_order* is the order of
    the three body nodes in the workflow's node list.
    """
    body = {
        "cond": _node("cond", "if_condition", {"condition_mode": "string_equal", "compare_to": "S1"}),
        "main": _node("main", "tool"),
        "side": _node("side", "tool"),
    }
    loop_inputs: dict[str, Any] = {"items": ["S1", "S2"]}
    if loop_type == "parallel_for":
        loop_inputs["max_concurrency"] = 1
    return {
        "nodes": [_node("loop", loop_type, loop_inputs), *(body[name] for name in body_order), _node("collect", "tool")],
        "edges": [
            _edge("loop", "iteration", "cond", "value"),
            _edge("cond", "true", "main", "value"),
            _edge("loop", "iteration", "side", "value"),
            _edge("loop", "results", "collect", "value"),
        ],
    }


CASES: dict[str, dict[str, Any]] = {
    "bypassed report ends the body": _loop_ending_in(_node("last", "report", bypassed=True)),
    "bypassed step without outputs ends the body": _loop_ending_in(_node("last", "upload", bypassed=True)),
    "muted report ends the body": _loop_ending_in(_node("last", "report", muted=True)),
    "bypassed step that passes nothing feeds the last one": {
        "nodes": [
            _node("loop", "foreach", {"items": ["S1", "S2"]}),
            _node("convert", "report", bypassed=True),
            _node("align", "align"),
            _node("after", "tool"),
            _node("collect", "tool"),
        ],
        "edges": [
            _edge("loop", "iteration", "convert", "bam"),
            _edge("convert", "report", "align", "value"),
            _edge("loop", "count", "after", "value"),
            _edge("loop", "results", "collect", "value"),
        ],
    },
    "foreach, main step listed last": _main_step_on_one_branch("foreach", ["cond", "side", "main"]),
    "foreach, side step listed last": _main_step_on_one_branch("foreach", ["cond", "main", "side"]),
    "parallel_for, main step listed last": _main_step_on_one_branch("parallel_for", ["cond", "side", "main"]),
    "parallel_for, side step listed last": _main_step_on_one_branch("parallel_for", ["cond", "main", "side"]),
    "try/catch whose main step is not reached": {
        "nodes": [
            _node("try", "try_catch", {"try_input": "S2"}),
            _node("cond", "if_condition", {"condition_mode": "string_equal", "compare_to": "S1"}),
            _node("side", "tool"),
            _node("main", "tool"),
            _node("collect", "tool"),
        ],
        "edges": [
            _edge("try", "try", "cond", "value"),
            _edge("cond", "true", "main", "value"),
            _edge("try", "try", "side", "value"),
            _edge("try", "output", "collect", "value"),
        ],
    },
}

RAN = {"loop": "completed", "after": "completed", "collect": "completed"}
SKIPPED = {"loop": "skipped inactive_branch", "after": "skipped inactive_branch", "collect": "skipped inactive_branch"}
REPORT_LINE = "Bypassed last: passed nothing on (main input bam is BAM, output report needs HTML); left empty: report"
# An item hands back the main step's output, or an empty result when the
# if/else did not reach it: never the side step's output.
MAIN_OR_EMPTY = {
    "run": {"loop": "completed", "collect": "completed"},
    "body": [["side", "S1"], ["main", "S1"], ["side", "S2"]],
    "behind": {"collect": ["main(S1)", {}]},
    "lines": [],
    "warnings": [],
}

# "body" is what ran inside the loop, in order; "behind" is what the steps
# behind it were handed.
EXPECTED: dict[str, dict[str, Any]] = {
    "bypassed report ends the body": {
        "run": RAN,
        "body": [["align", "S1"], ["align", "S2"]],
        "behind": {"after": 2, "collect": [{}, {}]},
        "lines": [REPORT_LINE],
        "warnings": [],
    },
    "bypassed step without outputs ends the body": {
        "run": RAN,
        "body": [["align", "S1"], ["align", "S2"]],
        "behind": {"after": 2, "collect": [{}, {}]},
        "lines": ["Bypassed last: passed nothing on (it has no outputs)"],
        "warnings": [],
    },
    # A muted last step still keeps its loop from running, and says so.
    "muted report ends the body": {
        "run": SKIPPED,
        "body": [],
        "behind": {},
        "lines": [],
        "warnings": [["last", ["loop", "after", "collect"]]],
    },
    "bypassed step that passes nothing feeds the last one": {
        "run": SKIPPED,
        "body": [],
        "behind": {},
        "lines": ["Bypassed convert: passed nothing on (main input bam is BAM, output report needs HTML); left empty: report"],
        "warnings": [["convert", ["align", "loop", "after", "collect"]]],
    },
    "foreach, main step listed last": MAIN_OR_EMPTY,
    "foreach, side step listed last": MAIN_OR_EMPTY,
    "parallel_for, main step listed last": MAIN_OR_EMPTY,
    "parallel_for, side step listed last": MAIN_OR_EMPTY,
    "try/catch whose main step is not reached": {
        "run": {"try": "completed", "collect": "completed"},
        "body": [["side", "S2"]],
        "behind": {"collect": {}},
        "lines": [],
        "warnings": [],
    },
}


async def _outcome(name: str, workspace: Path) -> dict[str, Any]:
    """Run one case; return what happened in a form that survives JSON."""
    CALLS.clear()
    events: list[tuple[str, dict[str, Any]]] = []
    executor = WorkflowExecutor(workspace_dir=workspace, cache_dir=workspace / "cache", registry=Registry())
    result = await executor.execute("run", CASES[name], force=True, emit=lambda event, data: events.append((event, data)))
    behind = {node_id: value for node_id, value in CALLS if node_id in ("after", "collect")}
    return {
        "run": {
            node_id: " ".join(str(entry[key]) for key in ("status", "reason") if key in entry)
            for node_id, entry in result["node_results"].items()
        },
        "body": [[node_id, value] for node_id, value in CALLS if node_id not in behind],
        "behind": behind,
        "lines": [data["message"] for event, data in events if event == "log" and data.get("level") == "info"],
        "warnings": [
            [warning["node_id"], warning["skipped_nodes"]] for warning in result["metadata"].get("warnings", [])
        ],
    }


def _all_outcomes(workspace: Path) -> dict[str, Any]:
    return {
        name: asyncio.run(_outcome(name, workspace / f"case{index}")) for index, name in enumerate(sorted(CASES))
    }


@pytest.mark.parametrize("seed", SEEDS)
def test_loops_with_a_bypassed_or_unreached_last_step_give_one_outcome_for_every_hash_seed(
    tmp_path: Path, seed: int
) -> None:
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


@pytest.mark.asyncio
async def test_the_result_step_is_chosen_once_from_the_body_and_skips_what_never_runs(tmp_path: Path) -> None:
    """The last sink of the body, passing over a muted one and a bypassed one that fills nothing."""
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())
    all_nodes = {
        node_id: _node(node_id, node_type, **ui)
        for node_id, node_type, ui in (
            ("start", "tool", {}),
            ("reference", "tool", {}),
            ("loop", "foreach", {}),
            ("align", "align", {}),
            ("qc", "tool", {"muted": True}),
            ("report", "report", {"bypassed": True}),
            ("main", "tool", {}),
        )
    }
    edges = [
        _edge("start", "out", "reference", "value"),
        _edge("loop", "iteration", "align", "value"),
        _edge("loop", "iteration", "qc", "value"),
        _edge("align", "bam", "report", "bam"),
        _edge("loop", "iteration", "main", "value"),
        _edge("reference", "out", "main", "reference"),
    ]
    body_ids = find_loop_body(executor.registry, "loop", edges, all_nodes)
    body_nodes = body_nodes_in_workflow_order(body_ids, all_nodes)
    body_order = loop_body_order(body_nodes, edges)

    def source(skipped: set[str]) -> str | None:
        return body_result_source(
            executor.registry,
            "loop",
            body_nodes,
            loop_body_edge_map(body_ids, edges),
            body_order,
            skipped,
            {},
            all_nodes,
            edges,
        )

    assert body_sinks(body_order, edges) == ["qc", "main", "report"]
    assert source(set()) == "main"
    # A step the enclosing scope keeps from running is known before the loop starts too.
    assert source({"reference"}) is None


if __name__ == "__main__":
    print(json.dumps(_all_outcomes(Path(sys.argv[1]))))
