"""A subgraph that is tried again leaves the files its finished steps made.

The result of an inner step is stored as soon as the step finishes, so another
part of the run may be working with its files when the subgraph around it fails
and starts over. Only what an unfinished step left is cleared, and a finished
step that has to run again finds a clean folder where nobody else can know its
files.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from tests.support.builtin_registry import builtin_node_class
from tests.support.executor_doubles import StubRegistry

WAIT_SECONDS = 20


class Step:
    """A step whose work each test gives as a function of its context and inputs."""

    RETURN_NAMES = ("out",)
    work: Callable[..., Any]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {},
            "optional": {"value": ("ANY", {}), "file": ("FILE", {}), "after": ("ANY", {})},
            "hidden": {},
        }

    def run(self, context: Any, **inputs: Any) -> dict[str, Any]:
        return {"outputs": {"out": type(self).work(Path(context.node_dir), **inputs)}}


def step(work: Callable[..., Any], *, stored: bool = True) -> type[Step]:
    policy = {} if stored else {"EXECUTOR_CACHE_POLICY": "always_run"}
    return type(work.__name__, (Step,), {"work": staticmethod(work), **policy})


def policy_for(*targets: str, retries: int = 1) -> type[Step]:
    class Policy(Step):
        EXECUTOR_CACHE_POLICY = "always_run"

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            context.run_metadata.setdefault("retry_policies", []).append(
                {
                    "node_id": context.node_id,
                    "max_retries": retries,
                    "delay_seconds": 0.0,
                    "retry_on": "all",
                    "target_nodes": list(targets),
                }
            )
            return {"outputs": {"out": "set"}}

    return Policy


def node(node_id: str, node_type: str | None = None, **params: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type or node_id, "params": params, "outputs": {"out": {}}}


def edge(source: str, target: str, port: str = "value", out: str = "out") -> dict[str, Any]:
    return {"source_node": source, "target_node": target, "source_output": out, "target_input": port}


def subgraph(node_id: str, nodes: list[dict[str, Any]], edges: list[dict[str, Any]], **shown: str) -> dict[str, Any]:
    """A subgraph node; *shown* names its output ports and the inner step each one shows."""
    return {
        "id": node_id,
        "type": "subgraph",
        "params": {
            "workflow": {"nodes": nodes, "edges": edges},
            "input_ports": [],
            "output_ports": [
                {"name": port, "innerNodeId": inner, "innerSlot": "out"} for port, inner in shown.items()
            ],
        },
        "outputs": {port: {} for port in shown},
    }


async def run(
    tmp_path: Path, classes: dict[str, Any], nodes: list[dict[str, Any]], edges: list[dict[str, Any]], **options: Any
) -> dict[str, Any]:
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=StubRegistry(classes))
    return await executor.execute("run", {"nodes": nodes, "edges": edges}, **options)


def seen(event: threading.Event) -> str:
    assert event.wait(WAIT_SECONDS), "the other step never got there"
    return "seen"


class Aligner:
    """Reads its index over and over until it is told to stop, as a tool that maps a whole sample does."""

    def __init__(self) -> None:
        self.reading = threading.Event()
        self.may_stop = threading.Event()

    def __call__(self, folder: Path, file: Any = None, **_: Any) -> str:
        give_up = time.monotonic() + WAIT_SECONDS
        while not self.may_stop.is_set() and time.monotonic() < give_up:
            assert Path(file).read_text(encoding="utf-8") == "INDEX"
            self.reading.set()
            time.sleep(0.005)
        return "aligned"


class SharedIndex:
    """Two subgraphs with the same index step: B replays the index A made and works with that file."""

    def __init__(self) -> None:
        self.runs = 0
        self.made = threading.Event()
        self.aligner = Aligner()

    def index(self, folder: Path, **_: Any) -> str:
        self.runs += 1
        time.sleep(0 if self.runs == 1 else 0.3)  # Long enough for B to miss a file that was taken away.
        (folder / "genome.idx").write_text("INDEX", encoding="utf-8")
        return str(folder / "genome.idx")

    def classes(self, flaky: Callable[..., Any], **more: Any) -> dict[str, Any]:
        def align(folder: Path, **inputs: Any) -> str:
            return self.aligner(folder, **inputs)

        def gate(folder: Path, **_: Any) -> str:
            return seen(self.made)

        def index(folder: Path, **inputs: Any) -> str:
            return self.index(folder, **inputs)

        return {
            "policy": policy_for("A"),
            "index": step(index),
            "flaky": step(flaky, stored=False),
            "gate": step(gate, stored=False),
            "align": step(align, stored=False),
            **more,
        }

    @staticmethod
    def group_b() -> dict[str, Any]:
        return subgraph("B", [node("index"), node("align")], [edge("index", "align", "file")], out="align", idx="index")

    def edges(self) -> list[dict[str, Any]]:
        return [edge("policy", "A"), edge("policy", "gate"), edge("gate", "B")]


@pytest.mark.asyncio
async def test_a_file_another_subgraph_replayed_stays_while_the_first_one_starts_over(tmp_path: Path) -> None:
    shared, attempts = SharedIndex(), []

    def flaky(folder: Path, **_: Any) -> str:
        attempts.append(sorted(path.name for path in folder.iterdir()))
        (folder / "half.bam").write_text("half", encoding="utf-8")
        if len(attempts) == 1:
            shared.made.set()
            seen(shared.aligner.reading)
            raise RuntimeError("transient failure")
        shared.aligner.may_stop.set()
        return "ok"

    group_a = subgraph("A", [node("index"), node("flaky")], [edge("index", "flaky")], out="flaky")
    result = await run(
        tmp_path,
        shared.classes(flaky),
        [node("policy"), node("gate"), group_a, SharedIndex.group_b()],
        shared.edges(),
    )

    assert result["status"] == "completed", result
    assert result["outputs"]["B"]["out"] == "aligned"
    # A's second attempt took its index from the cache; what the failed step left was cleared.
    assert shared.runs == 1
    assert attempts == [[], []]


@pytest.mark.asyncio
async def test_a_second_attempt_that_fails_early_takes_no_result_from_another_step(tmp_path: Path) -> None:
    shared, checks = SharedIndex(), []

    def check(folder: Path, **_: Any) -> str:
        checks.append(folder)
        if len(checks) == 2:
            raise RuntimeError("fails before the index is made again")
        return "ok"

    def flaky(folder: Path, **_: Any) -> str:
        shared.made.set()
        seen(shared.aligner.reading)
        shared.aligner.may_stop.set()
        raise RuntimeError("fails after the index was made")

    group_a = subgraph(
        "A",
        [node("check"), node("index"), node("flaky")],
        [edge("check", "index", "after"), edge("index", "flaky")],
        out="flaky",
    )
    group_b = subgraph(
        "B",
        [node("check", "passes"), node("index"), node("align")],
        [edge("check", "index", "after"), edge("index", "align", "file")],
        out="align",
        idx="index",
    )
    more = {"check": step(check, stored=False), "passes": step(lambda folder, **_: "ok", stored=False)}
    result = await run(
        tmp_path,
        shared.classes(flaky, **more),
        [node("policy"), node("gate"), group_a, group_b],
        shared.edges(),
    )

    assert result["node_results"]["A"]["status"] == "failed"
    assert result["node_results"]["B"]["status"] == "completed", result["node_results"]["B"]
    assert len(checks) == 2 and shared.runs == 1
    assert Path(result["outputs"]["B"]["idx"]).read_text(encoding="utf-8") == "INDEX"


@pytest.mark.asyncio
@pytest.mark.parametrize("construct", ["foreach", "try_catch", "subgraph"])
async def test_what_finished_deeper_inside_a_failed_construct_stays_too(tmp_path: Path, construct: str) -> None:
    """The construct around the index failed, but the index in it finished."""
    runs: list[Path] = []
    failures: list[Path] = []

    def index(folder: Path, **_: Any) -> str:
        runs.append(folder)
        (folder / "genome.idx").write_text("INDEX", encoding="utf-8")
        (folder / "build.log").write_text("built", encoding="utf-8")
        return str(folder / "genome.idx")

    def flaky(folder: Path, **_: Any) -> str:
        (folder / "work").mkdir()
        (folder / "work" / "tool.log").write_text(f"failure {len(failures) + 1}", encoding="utf-8")
        failures.append(folder)
        if len(failures) == 1:
            raise RuntimeError("transient failure")
        assert (runs[0] / "genome.idx").exists()
        return "ok"

    inner = subgraph("deep", [node("index"), node("flaky")], [edge("index", "flaky")], out="flaky")
    if construct == "subgraph":
        nodes, edges = [subgraph("outer", [inner], [], out="deep")], []
        nodes[0]["params"]["output_ports"][0]["innerSlot"] = "out"
    elif construct == "foreach":
        nodes = [{"id": "loop", "type": "foreach", "params": {"items": ["a"]}}, inner]
        edges = [edge("loop", "deep", "value", "iteration"), edge("deep", "loop", "body_result")]
    else:
        nodes = [{"id": "guard", "type": "try_catch", "params": {"try_input": "a", "catch_errors": "timeout"}}, inner]
        edges = [edge("guard", "deep", "value", "try"), edge("deep", "guard", "_try_result")]
    classes = {"policy": policy_for("A"), "index": step(index), "flaky": step(flaky, stored=False)}
    if construct != "subgraph":
        classes[construct] = builtin_node_class(construct)

    result = await run(
        tmp_path, classes, [node("policy"), subgraph("A", nodes, edges)], [edge("policy", "A")]
    )

    assert result["status"] == "completed", result
    assert len(runs) == 1 and len(failures) == 2
    # The failed step's log went to the subgraph's folder for its first attempt, the finished step's own stayed.
    group = tmp_path / "runs" / "run" / "A"
    log = group / "attempt-1" / failures[0].relative_to(group) / "work" / "tool.log"
    assert log.read_text(encoding="utf-8") == "failure 1"
    assert (runs[0] / "build.log").read_text(encoding="utf-8") == "built"


def _refuses_its_folder(runs: list[Path]) -> Callable[..., Any]:
    def assemble(folder: Path, value: Any = None, **_: Any) -> str:
        runs.append(folder)
        # As megahit does: it will not write into a folder it did not make.
        (folder / "assembly").mkdir()
        contigs = folder / "assembly" / "contigs.fa"
        contigs.write_text(f">{value}", encoding="utf-8")
        return str(contigs)

    return assemble


def _fails_first(calls: list[Any]) -> Callable[..., Any]:
    def report(folder: Path, value: Any = None, **_: Any) -> Any:
        calls.append(value)
        if len(calls) == 1:
            raise RuntimeError("transient failure")
        return value

    return report


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["the run is forced", "it stands in a loop"])
async def test_a_finished_step_that_must_run_again_finds_a_clean_folder(tmp_path: Path, why: str) -> None:
    runs: list[Path] = []
    calls: list[Any] = []
    classes: dict[str, Any] = {
        "policy": policy_for("A"),
        "assemble": step(_refuses_its_folder(runs)),
        "report": step(_fails_first(calls)),
    }
    if why == "it stands in a loop":
        classes["foreach"] = builtin_node_class("foreach")
        nodes = [{"id": "loop", "type": "foreach", "params": {"items": ["a", "b"]}}, node("assemble"), node("report")]
        edges = [
            edge("loop", "assemble", "value", "iteration"),
            edge("assemble", "loop", "body_result"),
            edge("loop", "report", "value", "results"),
        ]
    else:
        nodes, edges = [node("assemble"), node("report")], [edge("assemble", "report")]

    result = await run(
        tmp_path,
        classes,
        [node("policy"), subgraph("A", nodes, edges, out="report")],
        [edge("policy", "A")],
        force=why == "the run is forced",
    )

    assert result["status"] == "completed", result
    passes = 2 if why == "it stands in a loop" else 1
    assert runs == runs[:passes] * 2
    assert all((folder / "assembly" / "contigs.fa").exists() for folder in runs)


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["path", "link"])
async def test_files_a_stored_result_leads_to_are_not_cleared_for_the_step_that_made_them(
    tmp_path: Path, how: str
) -> None:
    """The step that made the files is never stored itself; the one behind it hands on its path, or a link to it."""
    present: list[bool] = []
    calls: list[Any] = []

    def make(folder: Path, **_: Any) -> str:
        reads = folder / "reads.fq"
        present.append(reads.exists())
        reads.write_text("@read", encoding="utf-8")
        return str(reads)

    def collect(folder: Path, file: Any = None, **_: Any) -> str:
        if how == "path":
            return str(file)
        try:
            os.symlink(file, folder / "collected.fq")
        except OSError:
            pytest.skip("this account may not make links")
        return str(folder / "collected.fq")

    classes = {
        "policy": policy_for("A"),
        "make": step(make, stored=False),
        "collect": step(collect),
        "report": step(_fails_first(calls), stored=False),
    }
    group = subgraph(
        "A",
        [node("make"), node("collect"), node("report")],
        [edge("make", "collect", "file"), edge("collect", "report")],
        out="report",
    )
    result = await run(tmp_path, classes, [node("policy"), group], [edge("policy", "A")])

    assert result["status"] == "completed", result
    # The step that made them wrote its files again somewhere else; the result behind it still leads to the first ones.
    assert present == [False, False]
    assert (tmp_path / "runs" / "run" / "A" / "make" / "reads.fq").exists()
    assert Path(result["outputs"]["A"]["out"]).read_text(encoding="utf-8") == "@read"


@pytest.mark.asyncio
async def test_a_subgraph_without_a_workflow_fails_with_its_own_reason_under_a_policy(tmp_path: Path) -> None:
    broken = {"id": "A", "type": "subgraph", "params": {}, "outputs": {}}
    result = await run(tmp_path, {"policy": policy_for("A")}, [node("policy"), broken], [edge("policy", "A")])

    assert result["status"] == "failed"
    assert "missing its embedded workflow" in str(result)
