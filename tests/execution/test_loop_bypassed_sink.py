"""A bypassed or muted last step does not skip its loop, and an item's result never comes from another step.

Two loop cases went wrong once loop bodies were judged by their sinks:

- A body whose last step is bypassed and passes nothing on (a BAM to HTML
  report, say), or is muted, was taken for a body that could hand back
  nothing, so the whole loop was skipped, the working steps before the report
  never ran, and the run said "completed" without a warning. The loop runs;
  it is skipped only when no node of its body would run at all, and the run
  then names the step and every node skipped because of it.
- Without an edge into the loop's result, the step whose output is an item's
  result was picked per item: an item for which an if/else in the body did not
  reach the main step handed back the output of an always-running side step
  (a QC report) as its result. The step is chosen once per loop, the last
  sink of the body, and an item for which it did not run has no result: it
  is left out of the loop's results. When no item has one, the nodes that
  read the results are skipped, with a warning when a mute or a bypass is
  the reason.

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
from bionodulo.execution.engine.control_flow import body_of
from bionodulo.execution.engine.plan import build_execution_plan
from bionodulo.execution.engine.run_state import start_run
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

NO_RESULTS = {"loop": "completed", "after": "completed", "collect": "skipped inactive_branch"}
SKIPPED = {"loop": "skipped inactive_branch", "after": "skipped inactive_branch", "collect": "skipped inactive_branch"}
REPORT_LINE = "Bypassed last: passed nothing on (main input bam is BAM, output report needs HTML); left empty: report"
# An item hands back the main step's output, and nothing when the if/else did
# not reach that step: never the side step's output, and no empty stand-in.
MAIN_ONLY = {
    "run": {"loop": "completed", "collect": "completed"},
    "body": [["side", "S1"], ["main", "S1"], ["side", "S2"]],
    "behind": {"collect": ["main(S1)"]},
    # Two steps end the body and neither is wired to the result: the log says which one is taken.
    "lines": ['No link hands a result back to "loop": it takes the output of "main", the last step of its body.'],
    "warnings": [],
}

# "body" is what ran inside the loop, in order; "behind" is what the steps
# behind it were handed.
EXPECTED: dict[str, dict[str, Any]] = {
    # The steps before the report run for every item; no item has a result.
    "bypassed report ends the body": {
        "run": NO_RESULTS,
        "body": [["align", "S1"], ["align", "S2"]],
        "behind": {"after": 2},
        "lines": [REPORT_LINE],
        "warnings": [["loop", ["collect"]]],
    },
    # A last step without outputs has no result either, bypassed or not.
    "bypassed step without outputs ends the body": {
        "run": NO_RESULTS,
        "body": [["align", "S1"], ["align", "S2"]],
        "behind": {"after": 2},
        "lines": ["Bypassed last: passed nothing on (it has no outputs)"],
        "warnings": [],
    },
    "muted report ends the body": {
        "run": NO_RESULTS,
        "body": [["align", "S1"], ["align", "S2"]],
        "behind": {"after": 2},
        "lines": [],
        "warnings": [["loop", ["collect"]]],
    },
    "bypassed step that passes nothing feeds the last one": {
        "run": SKIPPED,
        "body": [],
        "behind": {},
        "lines": ["Bypassed convert: passed nothing on (main input bam is BAM, output report needs HTML); left empty: report"],
        "warnings": [["convert", ["align", "loop", "after", "collect"]]],
    },
    "foreach, main step listed last": MAIN_ONLY,
    "foreach, side step listed last": MAIN_ONLY,
    "parallel_for, main step listed last": MAIN_ONLY,
    "parallel_for, side step listed last": MAIN_ONLY,
    # A branch not taken is ordinary control flow: no output, no warning.
    "try/catch whose main step is not reached": {
        "run": {"try": "completed", "collect": "skipped inactive_branch"},
        "body": [["side", "S2"]],
        "behind": {},
        "lines": ['No link hands a result back to "try": it takes the output of "main", the last step of its try branch.'],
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


@pytest.mark.parametrize("flags", [{}, {"qc": {"muted": True}, "report": {"bypassed": True}}])
def test_the_result_step_follows_from_the_graph_of_the_body_alone(tmp_path: Path, flags: dict[str, Any]) -> None:
    """The last sink of the body in the order it runs, whatever is muted or bypassed."""
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())
    workflow = {
        "nodes": [
            _node(node_id, node_type, **flags.get(node_id, {}))
            for node_id, node_type in (
                ("start", "tool"),
                ("reference", "tool"),
                ("loop", "foreach"),
                ("align", "align"),
                ("qc", "tool"),
                ("report", "report"),
                ("main", "tool"),
            )
        ],
        "edges": [
            _edge("start", "out", "reference", "value"),
            _edge("loop", "iteration", "align", "value"),
            _edge("loop", "iteration", "qc", "value"),
            _edge("align", "bam", "report", "bam"),
            _edge("loop", "iteration", "main", "value"),
            _edge("reference", "out", "main", "reference"),
        ],
    }
    plan = build_execution_plan(workflow, {}, executor.registry)
    state = start_run(
        executor,
        "run",
        workflow,
        plan,
        semantics={},
        force=True,
        force_nodes=set(),
        options={},
        cancel_event=asyncio.Event(),
        emit=lambda event, data: None,
        input_overrides={},
        run_root=tmp_path / "runs" / "run",
        subgraph_path="",
    )

    body = body_of(state, "loop", plan.loop_bodies["loop"])

    assert body.sinks == ["qc", "main", "report"]
    assert body.result_source == "report"


def test_the_stored_run_log_says_which_step_a_loop_took_as_its_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The line of the live log is in the log read after a reload: on the loop, and on a subgraph around one."""
    from fastapi.testclient import TestClient

    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    loop = CASES["foreach, main step listed last"]
    workflow = {
        "nodes": [
            *loop["nodes"],
            _node("sub", "subgraph"),
        ],
        "edges": loop["edges"],
    }
    workflow["nodes"][-1]["params"] = {"workflow": loop, "input_ports": [], "output_ports": []}
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())
    result = asyncio.run(executor.execute("run_result_step", workflow, force=True))
    assert result["status"] == "completed"

    with TestClient(create_app()) as client:
        only_loop = client.get("/api/runs/run_result_step/logs", params={"node_id": "loop"}).json()
        only_sub = client.get("/api/runs/run_result_step/logs", params={"node_id": "sub"}).json()

    line = 'No link hands a result back to "loop": it takes the output of "main", the last step of its body.'
    assert [(entry["level"], entry["message"]) for entry in only_loop["logs"]] == [
        ("info", "Node completed"),
        ("info", line),
    ]
    assert [
        (entry["level"], entry["message"], entry["subgraph_path"], entry["inner_node_id"])
        for entry in only_sub["logs"]
        if "subgraph_path" in entry
    ] == [("info", line, "sub", "loop")]


if __name__ == "__main__":
    print(json.dumps(_all_outcomes(Path(sys.argv[1]))))
