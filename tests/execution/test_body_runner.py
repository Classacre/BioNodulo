"""A node in the body of a loop or try/catch node runs like a node of the outer graph.

A body node goes through the same stages as any other node, on the state of
the pass it runs in: a retry policy reaches it, its outputs are validated, its
previews are shown, its threads are scaled, a failure it is allowed to survive
is survived, and a control node among the body nodes runs a body of its own.
What a construct adds is what it iterates over and what a failed pass means.

The other half is what a body hands back: the value its result link carried,
or the output of its last step, and nothing otherwise. Nothing is not an empty
value: such a pass is left out of the results, and a link that leaves a body
carries nothing outside it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.contract.run_events import NodeScope
from bionodulo.execution import events as engine_events
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry

CALLS: list[tuple[str, Any]] = []
DIRS: list[Path] = []


class Tool:
    """A step that records what it ran on and where; it fails on the value ``bad``."""

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("out",)
    REQUIRED_EXECUTABLES = ["samtools"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {"reference": ("STRING", {"default": "none"})}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, reference: str = "none", **_: Any) -> dict[str, Any]:
        CALLS.append((context.node_id, value))
        DIRS.append(context.node_dir)
        if value == "bad":
            raise RuntimeError(f"{context.node_id} cannot read bad")
        suffix = "" if reference == "none" else f"@{reference}"
        return {"outputs": {"out": f"{context.node_id}({value}){suffix}"}}


class Flaky:
    """Fails the first time it sees a value."""

    RETURN_NAMES = ("out",)
    seen: set[Any] = set()

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        CALLS.append((context.node_id, value))
        if value not in Flaky.seen:
            Flaky.seen.add(value)
            raise RuntimeError("temporary failure")
        return {"outputs": {"out": f"flaky({value})"}}


class Policy:
    """Sets a retry policy for what reads from it, and passes its value on."""

    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        context.run_metadata.setdefault("retry_policies", []).append(
            {"node_id": context.node_id, "max_retries": 1, "delay_seconds": 0.0, "retry_on": "all"}
        )
        return {"outputs": {"out": value}}


class Threaded:
    """A tool with a threads setting."""

    RETURN_NAMES = ("threads",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {"threads": ("INT", {"default": 1})}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, threads: int = 1, **_: Any) -> dict[str, Any]:
        return {"outputs": {"threads": threads}}


class Writer:
    """Writes the file it returns and shows a plot of its own."""

    RETURN_NAMES = ("file",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        table = Path(context.node_dir) / f"{value}.tsv"
        table.write_text("not-fasta\n", encoding="utf-8")
        plot = Path(context.node_dir) / f"{value}.png"
        plot.write_bytes(b"png")
        context.register_preview(plot, label=f"plot {value}")
        return {"outputs": {"file": str(table)}}


class Counted:
    """Returns the pass number a loop hands the nodes that declare it."""

    RETURN_NAMES = ("index",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {"_iteration": ("INT", {})}}

    async def run(self, context: Any, value: Any = None, _iteration: Any = "not given", **_: Any) -> dict[str, Any]:
        return {"outputs": {"index": _iteration}}


class Trim:
    """Reads in, reads out: bypassed, it passes its reads on."""

    RETURN_TYPES = ("FASTQ",)
    RETURN_NAMES = ("trimmed",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"reads": ("FASTQ", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, reads: Any = None, **_: Any) -> dict[str, Any]:
        CALLS.append((context.node_id, reads))
        return {"outputs": {"trimmed": f"trimmed({reads})"}}


class Constant:
    """A source: no inputs, one value."""

    RETURN_NAMES = ("value",)
    runs = 0

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"text": ("STRING", {"default": "hg38"})}, "hidden": {}}

    async def run(self, context: Any, text: str = "hg38", **_: Any) -> dict[str, Any]:
        Constant.runs += 1
        return {"outputs": {"value": text}}


class Registry:
    """The stubs above and the real loop, if/else and try/catch nodes."""

    STUBS: dict[str, type] = {
        "tool": Tool,
        "flaky": Flaky,
        "policy": Policy,
        "threaded": Threaded,
        "writer": Writer,
        "counted": Counted,
        "constant": Constant,
        "trim": Trim,
    }

    def __init__(self) -> None:
        self._real = NodeRegistry.create_isolated()

    def get(self, node_type: str) -> type | None:
        return self.STUBS.get(node_type) or self._real.get(node_type)


class Store:
    """Keeps the durable run events."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def append_event(self, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        self.events.append((event_type, payload))


@pytest.fixture(autouse=True)
def _fresh_records() -> None:
    CALLS.clear()
    DIRS.clear()
    Flaky.seen = set()
    Constant.runs = 0


def _node(node_id: str, node_type: str, inputs: dict[str, Any] | None = None, **ui: Any) -> dict[str, Any]:
    node: dict[str, Any] = {"id": node_id, "type": node_type, "position": [0, 0], "params": {}}
    if inputs:
        node["inputs"] = {name: {"value": value} for name, value in inputs.items()}
    if ui:
        node["ui"] = ui
    return node


def _edge(source: str, output: str, target: str, port: str = "value") -> dict[str, Any]:
    return {"id": f"{source}.{output}-{target}.{port}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


def _subgraph(node_id: str, inner: dict[str, Any], inputs: dict[str, str], outputs: dict[str, str]) -> dict[str, Any]:
    """A subgraph node; *inputs* and *outputs* map a port name to ``inner node.slot``."""

    def ports(mapping: dict[str, str]) -> list[dict[str, str]]:
        return [
            {"name": name, "innerNodeId": target.split(".")[0], "innerSlot": target.split(".")[1]}
            for name, target in mapping.items()
        ]

    return {
        "id": node_id,
        "type": "subgraph",
        "position": [0, 0],
        "params": {"workflow": inner, "input_ports": ports(inputs), "output_ports": ports(outputs)},
    }


async def _run(
    tmp_path: Path, workflow: dict[str, Any], *, store: Store | None = None, **options: Any
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    executor = WorkflowExecutor(
        workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry(), run_store=store
    )
    result = await executor.execute(
        "run", workflow, force=True, options=options, emit=lambda event, data: events.append((event, data))
    )
    return result, events


def _of(events: list[tuple[str, dict[str, Any]]], name: str, node_id: str) -> list[dict[str, Any]]:
    return [data for event, data in events if event == name and data.get("node_id") == node_id]


def _foreach(body: list[dict[str, Any]], edges: list[dict[str, Any]], items: Any = ("a", "b"), **inputs: Any) -> dict[str, Any]:
    """``loop`` over *items* with *body*; ``after`` reads the loop's results."""
    return {
        "nodes": [_node("loop", "foreach", {"items": list(items), **inputs}), *body, _node("after", "tool")],
        "edges": [*edges, _edge("loop", "results", "after")],
    }


def _results(result: dict[str, Any], node_id: str = "loop") -> Any:
    return result["node_results"][node_id]["outputs"]["results"]


# ---------------------------------------------------------------------------
# The stages a body node goes through
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["in the body", "before the loop"])
async def test_a_retry_policy_reaches_a_node_in_a_loop_body(tmp_path: Path, where: str) -> None:
    if where == "in the body":
        workflow = _foreach(
            [_node("policy", "policy"), _node("flaky", "flaky")],
            [
                _edge("loop", "iteration", "policy"),
                _edge("policy", "out", "flaky"),
                _edge("flaky", "out", "loop", "body_result"),
            ],
        )
    else:
        workflow = _foreach(
            [_node("flaky", "flaky")],
            [_edge("loop", "iteration", "flaky"), _edge("flaky", "out", "loop", "body_result")],
        )
        workflow["nodes"].insert(0, _node("policy", "policy", {"value": ["a", "b"]}))
        workflow["edges"].append(_edge("policy", "out", "loop", "items"))

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert _results(result) == ["flaky(a)", "flaky(b)"]
    assert [call for call in CALLS if call[0] == "flaky"] == [("flaky", "a"), ("flaky", "a"), ("flaky", "b"), ("flaky", "b")]
    retries = _of(events, "node_retry", "flaky")
    assert [(retry["attempt"], retry["scope"], retry["scoped_id"]) for retry in retries] == [
        (2, "loop_body", "loop@0001/flaky"),
        (2, "loop_body", "loop@0002/flaky"),
    ]


@pytest.mark.asyncio
async def test_a_retry_policy_behind_a_body_node_does_not_reach_back_to_it(tmp_path: Path) -> None:
    """The link that hands the result back to the loop is not a way a policy travels."""
    workflow = _foreach(
        [_node("flaky", "flaky"), _node("policy", "policy")],
        [
            _edge("loop", "iteration", "flaky"),
            _edge("flaky", "out", "policy"),
            _edge("policy", "out", "loop", "body_result"),
        ],
        stop_on_error=False,
    )

    result, _events = await _run(tmp_path, workflow)

    # Every item fails once and is not tried again: the policy is set behind
    # the failing step, also in the pass after the one that set it.
    assert [call for call in CALLS if call[0] == "flaky"] == [("flaky", "a"), ("flaky", "b")]
    assert [entry["iteration"] for entry in _results(result)] == [1, 2]


@pytest.mark.asyncio
async def test_the_outputs_of_a_body_node_are_validated(tmp_path: Path) -> None:
    writer = _node("write", "writer", validation={"outputs": {"file": {"expected_format": "fasta", "min_records": 1}}})
    workflow = _foreach([writer], [_edge("loop", "iteration", "write"), _edge("write", "file", "loop", "body_result")])

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "failed"
    assert "Data validation failed" in result["node_results"]["loop"]["error"]
    failed = _of(events, "node_error", "write")
    assert failed and failed[0]["scope"] == "loop_body" and "Data validation failed" in failed[0]["error"]


@pytest.mark.asyncio
async def test_a_body_node_shows_its_previews(tmp_path: Path) -> None:
    workflow = _foreach([_node("write", "writer")], [_edge("loop", "iteration", "write")])

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    shown = {Path(preview["path"]).name for preview in result["previews"] if preview["node_id"] == "write"}
    # The file it returns, and the plot it registered itself, once per pass.
    assert shown == {"a.tsv", "b.tsv", "a.png", "b.png"}
    assert {Path(data["path"]).name for data in _of(events, "preview", "write")} == {"a.png", "b.png"}
    # The record says which pass each is of, in the words of the events, so that the pictures of one pass are known.
    passes = {
        Path(entry["path"]).name: entry.get("scoped_id") for entry in result["previews"] if entry["node_id"] == "write"
    }
    assert passes["a.png"] == passes["a.tsv"] != passes["b.png"] == passes["b.tsv"]
    told = {Path(data["path"]).name: data["scoped_id"] for data in _of(events, "preview", "write")}
    assert told == {name: passes[name] for name in told}


@pytest.mark.asyncio
async def test_threads_are_scaled_for_a_body_node(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_MAX_THREADS", "7")
    workflow = _foreach(
        [_node("tool", "threaded")], [_edge("loop", "iteration", "tool"), _edge("tool", "threads", "loop", "body_result")]
    )

    result, _events = await _run(tmp_path, workflow)

    assert _results(result) == [7, 7]


@pytest.mark.asyncio
async def test_a_muted_body_node_is_skipped_in_every_pass(tmp_path: Path) -> None:
    workflow = _foreach(
        [_node("qc", "tool", muted=True), _node("work", "tool")],
        [_edge("loop", "iteration", "qc"), _edge("loop", "iteration", "work"), _edge("work", "out", "loop", "body_result")],
    )

    result, events = await _run(tmp_path, workflow)

    assert _results(result) == ["work(a)", "work(b)"]
    assert [call[0] for call in CALLS if call[0] != "after"] == ["work", "work"]
    assert [(skip["reason"], skip["iteration"]) for skip in _of(events, "node_skip", "qc")] == [("muted", 1), ("muted", 2)]


@pytest.mark.asyncio
async def test_a_body_node_that_may_fail_hands_on_its_error_and_the_pass_goes_on(tmp_path: Path) -> None:
    risky = {**_node("risky", "tool"), "continueOnFail": True, "outputs": {"out": {}, "error_message": {}}}
    workflow = _foreach(
        [risky, _node("report", "tool")],
        [
            _edge("loop", "iteration", "risky"),
            _edge("risky", "error_message", "report"),
            _edge("report", "out", "loop", "body_result"),
        ],
        items=["bad"],
    )

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert _results(result) == ["report(risky cannot read bad)"]


@pytest.mark.asyncio
async def test_a_loop_hands_its_pass_number_to_body_nodes_and_a_try_catch_does_not(tmp_path: Path) -> None:
    in_a_loop = _foreach(
        [_node("count", "counted")], [_edge("loop", "iteration", "count"), _edge("count", "index", "loop", "body_result")]
    )
    in_a_try = {
        "nodes": [_node("guard", "try_catch", {"try_input": "x"}), _node("count", "counted")],
        "edges": [_edge("guard", "try", "count"), _edge("count", "index", "guard", "_try_result")],
    }

    looped, _events = await _run(tmp_path / "loop", in_a_loop)
    tried, _events = await _run(tmp_path / "try", in_a_try)

    assert _results(looped) == [0, 1]
    assert tried["node_results"]["guard"]["outputs"]["output"] == "not given"


# ---------------------------------------------------------------------------
# A control node in a body runs its own body
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_foreach_nested_in_a_parallel_for_runs_its_body_for_every_item(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("fan", "parallel_for", {"items": [["a", "b"], ["c"]], "max_concurrency": 1}),
            _node("each", "foreach"),
            _node("work", "tool"),
        ],
        "edges": [
            _edge("fan", "iteration", "each", "items"),
            _edge("each", "iteration", "work"),
            _edge("work", "out", "each", "body_result"),
            _edge("each", "results", "fan", "_parallel_results"),
        ],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert CALLS == [("work", "a"), ("work", "b"), ("work", "c")]
    assert _results(result, "fan") == [["work(a)", "work(b)"], ["work(c)"]]
    assert [start["scoped_id"] for start in _of(events, "node_start", "work")] == [
        "fan@0001/each@0001/work",
        "fan@0001/each@0002/work",
        "fan@0002/each@0001/work",
    ]
    run_dir = tmp_path / "runs" / "run" / "fan" / "parallel"
    assert DIRS == [
        run_dir / "0001" / "each" / "iterations" / "0001" / "work",
        run_dir / "0001" / "each" / "iterations" / "0002" / "work",
        run_dir / "0002" / "each" / "iterations" / "0001" / "work",
    ]


@pytest.mark.asyncio
async def test_a_loop_nested_in_a_try_branch_runs_once_per_item(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("guard", "try_catch", {"try_input": ["a", "b"]}),
            _node("each", "foreach"),
            _node("work", "tool"),
        ],
        "edges": [
            _edge("guard", "try", "each", "items"),
            _edge("each", "iteration", "work"),
            _edge("work", "out", "each", "body_result"),
            _edge("each", "results", "guard", "_try_result"),
        ],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    # Once per item, each with its item: never once more as a node of the branch.
    assert CALLS == [("work", "a"), ("work", "b")]
    assert result["node_results"]["guard"]["outputs"]["output"] == ["work(a)", "work(b)"]
    assert [start["scoped_id"] for start in _of(events, "node_start", "work")] == [
        "guard@try-1/each@0001/work",
        "guard@try-1/each@0002/work",
    ]


@pytest.mark.asyncio
async def test_a_try_catch_nested_in_a_loop_catches_per_item(tmp_path: Path) -> None:
    workflow = _foreach(
        [_node("guard", "try_catch", {"retry_delay": 0}), _node("risky", "tool"), _node("rescue", "tool")],
        [
            _edge("loop", "iteration", "guard", "try_input"),
            _edge("guard", "try", "risky"),
            _edge("risky", "out", "guard", "_try_result"),
            _edge("guard", "catch", "rescue"),
            _edge("rescue", "out", "guard", "_catch_result"),
            _edge("guard", "output", "loop", "body_result"),
        ],
        items=["a", "bad"],
    )

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert [call for call in CALLS if call[0] == "risky"] == [("risky", "a"), ("risky", "bad")]
    assert [call[0] for call in CALLS if call[0] == "rescue"] == ["rescue"]
    results = _results(result)
    assert results[0] == "risky(a)" and results[1].startswith("rescue(")
    assert [start["scoped_id"] for start in _of(events, "node_start", "rescue")] == ["loop@0002/guard@catch/rescue"]


@pytest.mark.asyncio
async def test_what_reads_a_nested_loop_runs_in_the_body_around_it(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("outer", "foreach", {"items": [["a", "b"], ["c"]]}),
            _node("inner", "foreach"),
            _node("work", "tool"),
            _node("summary", "tool"),
        ],
        "edges": [
            _edge("outer", "iteration", "inner", "items"),
            _edge("inner", "iteration", "work"),
            _edge("work", "out", "inner", "body_result"),
            _edge("inner", "count", "summary"),
            _edge("summary", "out", "outer", "body_result"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert _results(result, "outer") == ["summary(2)", "summary(1)"]


# ---------------------------------------------------------------------------
# What a failed pass means
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("stop_on_error", [True, False])
async def test_a_failed_foreach_pass_ends_the_loop_or_is_collected(tmp_path: Path, stop_on_error: bool) -> None:
    workflow = _foreach(
        [_node("work", "tool")],
        [_edge("loop", "iteration", "work"), _edge("work", "out", "loop", "body_result")],
        items=["a", "bad", "c"],
        stop_on_error=stop_on_error,
    )

    result, events = await _run(tmp_path, workflow)

    failed = _of(events, "node_error", "work")
    assert [(event["scope"], event["scoped_id"]) for event in failed] == [("loop_body", "loop@0002/work")]
    if stop_on_error:
        assert result["status"] == "failed"
        assert [call for call in CALLS if call[0] == "work"] == [("work", "a"), ("work", "bad")]
    else:
        assert result["status"] == "completed"
        outputs = result["node_results"]["loop"]["outputs"]
        assert outputs["results"] == ["work(a)", {"iteration": 2, "error": "work cannot read bad"}, "work(c)"]
        assert (outputs["count"], outputs["all_succeeded"]) == (3, False)


@pytest.mark.asyncio
async def test_a_failed_parallel_pass_is_a_failed_chunk(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("fan", "parallel_for", {"items": ["a", "bad", "c"], "max_concurrency": 1}), _node("work", "tool")],
        "edges": [_edge("fan", "iteration", "work"), _edge("work", "out", "fan", "_parallel_results")],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    outputs = result["node_results"]["fan"]["outputs"]
    assert outputs["results"] == ["work(a)", None, "work(c)"]
    assert (outputs["completed_count"], outputs["all_succeeded"]) == (2, False)


@pytest.mark.asyncio
async def test_a_failed_while_pass_fails_the_loop(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("loop", "while_loop", {"condition_mode": "boolean_is_true", "condition": True, "value": "bad"}),
            _node("work", "tool"),
        ],
        "edges": [_edge("loop", "iteration", "work"), _edge("work", "out", "loop", "value")],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "failed"
    assert "work cannot read bad" in result["node_results"]["loop"]["error"]


@pytest.mark.asyncio
async def test_a_failed_try_pass_goes_to_the_catch_branch(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("guard", "try_catch", {"try_input": "bad", "retry_delay": 0}),
            _node("risky", "tool"),
            _node("rescue", "tool"),
        ],
        "edges": [
            _edge("guard", "try", "risky"),
            _edge("risky", "out", "guard", "_try_result"),
            _edge("guard", "catch", "rescue"),
            _edge("rescue", "out", "guard", "_catch_result"),
        ],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    outputs = result["node_results"]["guard"]["outputs"]
    assert outputs["succeeded"] is False and outputs["output"].startswith("rescue(")
    assert "risky cannot read bad" in outputs["error_info"]
    assert [(event["scope"], event["scoped_id"], event["branch"]) for event in _of(events, "node_error", "risky")] == [
        ("try_catch", "guard@try-1/risky", "try")
    ]


@pytest.mark.asyncio
async def test_a_catch_branch_without_a_result_still_handles_the_failure(tmp_path: Path) -> None:
    """A handler that only notifies has run: the node reports the failure and has no output."""
    workflow = {
        "nodes": [
            _node("guard", "try_catch", {"try_input": "bad", "retry_delay": 0}),
            _node("risky", "tool"),
            _node("notify", "tool", muted=True),
            _node("log", "tool"),
            _node("after", "tool"),
        ],
        "edges": [
            _edge("guard", "try", "risky"),
            _edge("risky", "out", "guard", "_try_result"),
            _edge("guard", "catch", "log"),
            _edge("log", "out", "notify"),
            _edge("notify", "out", "guard", "_catch_result"),
            _edge("guard", "output", "after"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    guard = result["node_results"]["guard"]
    assert "risky cannot read bad" in guard["outputs"]["error_info"]
    assert "output" in guard["inactive_outputs"] and guard["withheld_outputs"] == ["output"]
    assert result["node_results"]["after"]["status"] == "skipped"
    warnings = {warning["node_id"]: warning for warning in result["metadata"]["warnings"]}
    assert (warnings["guard"]["cause"], warnings["guard"]["skipped_nodes"]) == ("body", ["after"])
    assert warnings["guard"]["message"].startswith('"guard" left its output output empty (its step "notify" is muted).')


# ---------------------------------------------------------------------------
# Where a body node works, and what its events say
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_body_nodes_in_a_subgraph_in_a_loop_work_in_a_folder_of_their_own_per_pass(tmp_path: Path) -> None:
    inner = {
        "nodes": [_node("guard", "try_catch"), _node("work", "tool")],
        "edges": [_edge("guard", "try", "work"), _edge("work", "out", "guard", "_try_result")],
    }
    workflow = _foreach(
        [_subgraph("sg", inner, {"sample": "guard.try_input"}, {"result": "guard.output"})],
        [_edge("loop", "iteration", "sg", "sample"), _edge("sg", "result", "loop", "body_result")],
    )

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert _results(result) == ["work(a)", "work(b)"]
    run_dir = tmp_path / "runs" / "run"
    assert [directory for directory in DIRS if directory.name == "work"] == [
        run_dir / "loop" / "iterations" / "0001" / "sg" / "guard" / "try_catch" / "try-1" / "work",
        run_dir / "loop" / "iterations" / "0002" / "sg" / "guard" / "try_catch" / "try-1" / "work",
    ]
    starts = _of(events, "node_start", "work")
    assert [(start["scope"], start["scoped_id"], start["subgraph_path"]) for start in starts] == [
        ("try_catch", "loop@0001/sg/guard@try-1/work", "sg"),
        ("try_catch", "loop@0002/sg/guard@try-1/work", "sg"),
    ]
    # The step the subgraph's own graph runs is neither a step of the run nor a body node.
    assert {(start["scope"], start["scoped_id"]) for start in _of(events, "node_start", "guard")} == {
        ("subgraph", "loop@0001/sg/guard"),
        ("subgraph", "loop@0002/sg/guard"),
    }


@pytest.mark.asyncio
async def test_node_events_say_where_the_node_runs(tmp_path: Path) -> None:
    store = Store()
    workflow = _foreach([_node("work", "tool")], [_edge("loop", "iteration", "work"), _edge("work", "out", "loop", "body_result")])

    _result, events = await _run(tmp_path, workflow, store=store)

    node_events = [(event, data) for event, data in events if event in engine_events.NODE_EVENTS]
    assert node_events and all(data["scope"] in {scope.value for scope in NodeScope} for _event, data in node_events)
    for event, data in node_events:
        if data["node_id"] == "work":
            assert data["scope"] == engine_events.SCOPE_LOOP_BODY
            assert data["scoped_id"] == f"loop@{data['iteration']:04d}/work" and data["loop_parent"] == "loop"
            # A position among the steps of the run is for the run's own steps.
            assert "progress" not in data
        else:
            assert data["scope"] == engine_events.SCOPE_OUTER and "scoped_id" not in data
    assert [data["progress"] for data in _of(events, "node_start", "loop") + _of(events, "node_start", "after")] == ["1/2", "2/2"]
    # The durable log says the same.
    stored = [(event, payload) for event, payload in store.events if payload["node_id"] == "work"]
    assert [(event, payload["scoped_id"]) for event, payload in stored] == [
        ("node_start", "loop@0001/work"),
        ("node_finished", "loop@0001/work"),
        ("node_start", "loop@0002/work"),
        ("node_finished", "loop@0002/work"),
    ]
    assert {payload["scope"] for _event, payload in store.events if payload["node_id"] in ("loop", "after")} == {"outer"}


@pytest.mark.asyncio
async def test_a_workflow_without_control_flow_has_one_start_and_one_end_per_step(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("first", "tool", {"value": "x"}), _node("second", "tool"), _node("off", "tool", muted=True)],
        "edges": [_edge("first", "out", "second"), _edge("first", "out", "off")],
    }

    _result, events = await _run(tmp_path, workflow)

    outer = [(event, data["node_id"]) for event, data in events if data.get("scope") == "outer"]
    assert sorted(outer) == [
        ("node_complete", "first"),
        ("node_complete", "second"),
        ("node_skip", "off"),
        ("node_start", "first"),
        ("node_start", "off"),
        ("node_start", "second"),
    ]
    assert not [data for _event, data in events if data.get("scope") not in (None, "outer")]


# ---------------------------------------------------------------------------
# What a body hands back
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_pass_whose_result_link_carried_nothing_is_left_out(tmp_path: Path) -> None:
    """The port of a condition that was not taken is not a result, and neither is another body node's output."""
    workflow = _foreach(
        [
            _node("cond", "if_condition", {"condition_mode": "string_equal", "compare_to": "a"}),
            _node("side", "tool"),
        ],
        [
            _edge("loop", "iteration", "cond"),
            _edge("loop", "iteration", "side"),
            _edge("cond", "true", "loop", "body_result"),
        ],
    )

    result, _events = await _run(tmp_path, workflow)

    assert _results(result) == ["a"]
    assert result["node_results"]["loop"]["outputs"]["count"] == 2
    assert ("after", ["a"]) in CALLS
    assert "warnings" not in result["metadata"]


@pytest.mark.asyncio
async def test_a_loop_without_any_result_leaves_its_results_empty_and_skips_what_reads_them(tmp_path: Path) -> None:
    workflow = _foreach(
        [_node("cond", "if_condition", {"condition_mode": "string_equal", "compare_to": "nobody"})],
        [_edge("loop", "iteration", "cond"), _edge("cond", "true", "loop", "body_result")],
    )
    workflow["nodes"].append(_node("counted", "tool"))
    workflow["edges"].append(_edge("loop", "count", "counted"))

    result, _events = await _run(tmp_path, workflow)

    loop = result["node_results"]["loop"]
    assert loop["status"] == "completed" and loop["inactive_outputs"] == ["iteration", "results"]
    assert result["node_results"]["after"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "loop", "source_output": "results"},
    }
    # The other outputs stay live, and a branch not taken is no reason to warn.
    assert ("counted", 2) in CALLS
    assert "withheld_outputs" not in loop and "warnings" not in result["metadata"]


@pytest.mark.asyncio
async def test_a_loop_over_nothing_hands_on_an_empty_list(tmp_path: Path) -> None:
    workflow = _foreach(
        [_node("work", "tool")], [_edge("loop", "iteration", "work"), _edge("work", "out", "loop", "body_result")], items=[]
    )

    result, _events = await _run(tmp_path, workflow)

    assert CALLS == [("after", [])]
    assert result["node_results"]["loop"]["inactive_outputs"] == ["iteration"]


@pytest.mark.asyncio
async def test_a_muted_node_in_a_subgraph_in_a_loop_body_gives_no_result_and_a_warning(tmp_path: Path) -> None:
    """The loop does not collect the subgraph's folder in place of the result the muted node did not make."""
    inner = {"nodes": [_node("align", "tool", muted=True)], "edges": []}
    workflow = _foreach(
        [_subgraph("sg", inner, {"sample": "align.value"}, {"bam": "align.out"})],
        [_edge("loop", "iteration", "sg", "sample"), _edge("sg", "bam", "loop", "body_result")],
    )

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert [call for call in CALLS if call[0] == "after"] == []
    assert result["node_results"]["loop"]["withheld_outputs"] == ["results"]
    warnings = {warning["node_id"]: warning for warning in result["metadata"]["warnings"]}
    # The loop was told about the subgraph's empty port, and says what follows from it.
    assert warnings["sg"]["cause"] == "subgraph" and warnings["sg"]["empty_outputs"] == ["bam"]
    assert warnings["loop"]["skipped_nodes"] == ["after"]


@pytest.mark.asyncio
async def test_a_value_fed_into_a_subgraph_reaches_a_node_in_a_loop_body_of_that_subgraph(tmp_path: Path) -> None:
    inner = _foreach(
        [_node("work", "tool")], [_edge("loop", "iteration", "work"), _edge("work", "out", "loop", "body_result")]
    )
    workflow = {
        "nodes": [
            _node("ref", "constant"),
            _subgraph("sg", inner, {"reference": "work.reference"}, {"results": "loop.results"}),
        ],
        "edges": [_edge("ref", "value", "sg", "reference")],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert result["node_results"]["sg"]["outputs"]["results"] == ["work(a)@hg38", "work(b)@hg38"]


# ---------------------------------------------------------------------------
# A link that leaves a body
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_node_outside_a_body_that_reads_a_body_node_is_skipped_and_the_run_says_so(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("guard", "try_catch", {"try_input": "x"}),
            _node("fetch", "tool"),
            _node("parse", "tool"),
            _node("report", "tool", {"value": "its own default"}),
            _node("after", "tool"),
        ],
        "edges": [
            _edge("guard", "try", "fetch"),
            _edge("fetch", "out", "parse"),
            _edge("parse", "out", "guard", "_try_result"),
            # Not part of what the branch hands back, so not part of the branch.
            _edge("fetch", "out", "report"),
            _edge("report", "out", "after"),
        ],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    plan = await executor.dry_run("plan", workflow)
    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert result["node_results"]["guard"]["outputs"]["output"] == "parse(fetch(x))"
    # It never runs on its own value in place of the connection.
    assert [call for call in CALLS if call[0] in ("report", "after")] == []
    assert result["node_results"]["report"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "fetch", "source_output": "out"},
    }
    warning = result["metadata"]["warnings"][0]
    assert (warning["node_id"], warning["cause"], warning["skipped_nodes"]) == ("fetch", "inner", ["report", "after"])
    assert warning["message"].startswith('Node "fetch" runs inside "guard": its output out cannot be read outside it.')
    planned = {entry["node_id"]: entry.get("status") for entry in plan["nodes"]}
    assert (planned["report"], planned["after"], planned["fetch"]) == ("skipped", "skipped", None)


@pytest.mark.asyncio
async def test_a_source_a_loop_pulled_into_its_body_still_feeds_a_node_outside(tmp_path: Path) -> None:
    workflow = _foreach(
        [_node("ref", "constant"), _node("work", "tool")],
        [
            _edge("loop", "iteration", "work"),
            _edge("ref", "value", "work", "reference"),
            _edge("work", "out", "loop", "body_result"),
        ],
    )
    workflow["nodes"].append(_node("index", "tool"))
    workflow["edges"].append(_edge("ref", "value", "index"))

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed", result["node_results"]
    assert _results(result) == ["work(a)@hg38", "work(b)@hg38"]
    assert ("index", "hg38") in CALLS
    assert "warnings" not in result["metadata"]


# ---------------------------------------------------------------------------
# When a control node runs at all, and what the dry run plans
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_bypassed_body_node_that_passes_its_input_on_keeps_its_loop_running(tmp_path: Path) -> None:
    workflow = _foreach(
        [_node("trim", "trim", bypassed=True)],
        [_edge("loop", "iteration", "trim", "reads"), _edge("trim", "trimmed", "loop", "body_result")],
    )

    result, events = await _run(tmp_path, workflow)

    assert _results(result) == ["a", "b"]
    assert [call for call in CALLS if call[0] == "trim"] == []
    # Announced for the passes that happen, with what it passed in each.
    assert [(bypass["iteration"], bypass["passed"], bypass["outputs"]) for bypass in _of(events, "node_bypass", "trim")] == [
        (1, {"trimmed": "reads"}, {"trimmed": "a"}),
        (2, {"trimmed": "reads"}, {"trimmed": "b"}),
    ]


@pytest.mark.asyncio
async def test_a_loop_is_skipped_only_when_no_node_of_its_body_would_run(tmp_path: Path) -> None:
    """A bypassed step that fits nothing is all there is: the loop is skipped, and no bypass claims to have passed data."""
    workflow = _foreach(
        [_node("only", "tool", bypassed=True)],
        [_edge("loop", "iteration", "only"), _edge("only", "out", "loop", "body_result")],
    )

    result, events = await _run(tmp_path, workflow)

    assert result["node_results"]["loop"]["status"] == "skipped"
    assert [call for call in CALLS] == []
    assert [(bypass["passed"], bypass["outputs"]) for bypass in _of(events, "node_bypass", "only")] == [({}, {})]
    (warning,) = result["metadata"]["warnings"]
    assert (warning["node_id"], warning["cause"], warning["skipped_nodes"]) == ("only", "bypassed", ["loop", "after"])


# ---------------------------------------------------------------------------
# Which connection a skip names
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("untaken_first", [True, False])
async def test_a_node_with_two_empty_inputs_names_the_one_a_mute_emptied(tmp_path: Path, untaken_first: bool) -> None:
    """A branch not taken beside it is ordinary control flow and must not hide the mute."""
    edges = [_edge("cond", "false", "join"), _edge("off", "out", "join", "reference")]
    workflow = {
        "nodes": [
            _node("src", "constant"),
            _node("cond", "if_condition", {"condition_mode": "string_equal", "compare_to": "hg38"}),
            _node("off", "tool", muted=True),
            _node("join", "tool"),
        ],
        "edges": [
            _edge("src", "value", "cond"),
            _edge("src", "value", "off"),
            *(edges if untaken_first else reversed(edges)),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["node_results"]["join"]["upstream"] == {"source_node": "off", "source_output": "out"}
    (warning,) = result["metadata"]["warnings"]
    assert (warning["node_id"], warning["skipped_nodes"]) == ("off", ["join"])


@pytest.mark.asyncio
async def test_a_merge_names_the_port_a_subgraph_left_empty_for_a_mute_inside_it(tmp_path: Path) -> None:
    inner = {"nodes": [_node("align", "tool", muted=True)], "edges": []}
    workflow = {
        "nodes": [
            _node("src", "constant"),
            _node("cond", "if_condition", {"condition_mode": "string_equal", "compare_to": "hg38"}),
            _subgraph("sg", inner, {"sample": "align.value"}, {"bam": "align.out"}),
            _node("merge", "merge", {"num_inputs": 2}),
            _node("after", "tool"),
        ],
        "edges": [
            _edge("src", "value", "cond"),
            _edge("src", "value", "sg", "sample"),
            # The branch not taken comes first.
            _edge("cond", "false", "merge", "input_0"),
            _edge("sg", "bam", "merge", "input_1"),
            _edge("merge", "merged", "after"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["node_results"]["merge"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "sg", "source_output": "bam"},
    }
    (warning,) = result["metadata"]["warnings"]
    assert (warning["node_id"], warning["cause"], warning["skipped_nodes"]) == ("sg", "subgraph", ["merge", "after"])


@pytest.mark.asyncio
async def test_the_dry_run_plans_the_nodes_of_a_body(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("loop", "foreach", {"items": ["a"]}),
            _node("guard", "try_catch"),
            _node("work", "tool"),
            _node("off", "tool", muted=True),
        ],
        "edges": [
            _edge("loop", "iteration", "guard", "try_input"),
            _edge("guard", "try", "work"),
            _edge("work", "out", "guard", "_try_result"),
            _edge("guard", "output", "loop", "body_result"),
            _edge("loop", "iteration", "off"),
        ],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    plan = await executor.dry_run("plan", workflow)

    assert plan["status"] == "dry_run"
    assert plan["execution_order"] == ["loop"]
    entries = {entry["node_id"]: entry for entry in plan["nodes"]}
    assert (entries["guard"]["scope"], entries["guard"]["loop_parent"]) == ("loop_body", "loop")
    assert (entries["off"]["status"], entries["off"]["loop_parent"]) == ("muted", "loop")
    work = entries["work"]
    assert (work["scope"], work["try_catch_parent"], work["branch"]) == ("try_catch", "guard", "try")
    assert work["cache"] == {"key": None, "hit": False, "forced": True}
    assert work["required_executables"] == ["samtools"]
    # The tool of a body node is a requirement of the run.
    assert plan["requirements"]["executables"] == ["samtools"]
    assert "scope" not in entries["loop"]
