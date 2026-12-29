"""A stored result keeps its own files when its step runs again with another key, or with none.

A result stays good for its key as long as its files exist, and other steps and
runs may be reading them. Every case here runs a step again where it ran before
and then compares each stored result with the bytes it was stored with.
"""

from __future__ import annotations

import asyncio
import copy
import json
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.cache import CacheStore
from bionodulo.execution.executor import WorkflowExecutor
from tests.support.builtin_registry import builtin_node_class
from tests.support.executor_doubles import StubRegistry

WAIT_SECONDS = 20


class Step:
    """A step whose work each test gives as a function of its folder and inputs."""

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


class Policy(Step):
    """Lets the step or group its ``targets`` name be tried again."""

    EXECUTOR_CACHE_POLICY = "always_run"
    targets = ("A",)
    retries = 1

    def run(self, context: Any, **_: Any) -> dict[str, Any]:
        context.run_metadata.setdefault("retry_policies", []).append(
            {
                "node_id": context.node_id,
                "max_retries": self.retries,
                "delay_seconds": 0.0,
                "retry_on": "all",
                "target_nodes": list(self.targets),
            }
        )
        return {"outputs": {"out": "set"}}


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
            "output_ports": [{"name": port, "innerNodeId": inner, "innerSlot": "out"} for port, inner in shown.items()],
        },
        "outputs": {port: {} for port in shown},
    }


class Stored:
    """The bytes every result had when it was stored."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.files: dict[str, dict[Path, bytes]] = {}
        write_marker = CacheStore.write_marker

        def noted(cache: CacheStore, cache_key: str, outputs: dict[str, Any], *args: Any, **kwargs: Any) -> None:
            self.files[cache_key] = {
                Path(value): Path(value).read_bytes()
                for value in outputs.values()
                if isinstance(value, str) and Path(value).is_file()
            }
            write_marker(cache, cache_key, outputs, *args, **kwargs)

        monkeypatch.setattr(CacheStore, "write_marker", noted)

    def changed(self, cache: CacheStore) -> dict[str, tuple[bytes, bytes]]:
        """The files of results that are still found and no longer hold what was stored."""
        return {
            path.as_posix(): (before, path.read_bytes())
            for key, files in self.files.items()
            # Not read_marker: it no longer hands on a result whose files were changed.
            if cache.stored(key) is not None and all(path.exists() for path in files)
            for path, before in files.items()
            if path.read_bytes() != before
        }


@pytest.fixture
def stored(monkeypatch: pytest.MonkeyPatch) -> Stored:
    return Stored(monkeypatch)


def executor_for(tmp_path: Path, classes: dict[str, Any]) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=StubRegistry(classes))


class Contents:
    """A step that is never stored and gives other content each time it runs, the last one from then on."""

    def __init__(self, *contents: str) -> None:
        self.contents = contents
        self.runs = 0

    def __call__(self, folder: Path, **_: Any) -> str:
        self.runs += 1
        return self.contents[min(self.runs, len(self.contents)) - 1]


def write_result(folder: Path, value: Any = None, **_: Any) -> str:
    """Two files, the second after a while: a reader of both can meet a half written pair."""
    (folder / "tool").mkdir(exist_ok=True)
    result = folder / "tool" / "result.txt"
    result.write_text(str(value), encoding="utf-8")
    time.sleep(0.1)
    (folder / "tool" / "result.idx").write_text(str(value), encoding="utf-8")
    return str(result)


def read_result(folder: Path, file: Any = None, **_: Any) -> str:
    return Path(file).read_text(encoding="utf-8")


def fails_until(attempt: int) -> Callable[..., str]:
    calls: list[Any] = []

    def flaky(folder: Path, **_: Any) -> str:
        calls.append(folder)
        if len(calls) < attempt:
            raise RuntimeError(f"failure {len(calls)}")
        return "ok"

    return flaky


def as_step(work: Callable[..., Any], *, stored: bool) -> type[Step]:
    """A step for a callable object, which would be bound like a method as a class attribute."""

    def call(folder: Path, **inputs: Any) -> Any:
        return work(folder, **inputs)

    return step(call, stored=stored)


def group_classes(first: Contents, *, attempts: int = 2, **more: Any) -> dict[str, Any]:
    return {
        "policy": type("Retries", (Policy,), {"retries": attempts - 1}),
        "first": as_step(first, stored=False),
        "write": step(write_result),
        "read": step(read_result, stored=False),
        "flaky": step(fails_until(attempts), stored=False),
        **more,
    }


GROUP_STEPS = [node("first"), node("write"), node("read"), node("flaky")]
GROUP_EDGES = [edge("first", "write"), edge("write", "read", "file"), edge("read", "flaky", "after")]


@pytest.mark.asyncio
async def test_a_retried_group_leaves_the_first_result_of_a_step_as_it_was(tmp_path: Path, stored: Stored) -> None:
    executor = executor_for(tmp_path, group_classes(Contents("one", "two")))
    group = subgraph("A", GROUP_STEPS, GROUP_EDGES, text="read", file="write")
    result = await executor.execute("run", {"nodes": [node("policy"), group], "edges": [edge("policy", "A")]})

    assert result["status"] == "completed", result
    assert result["outputs"]["A"]["text"] == "two"
    assert len(stored.files) == 2
    assert stored.changed(executor.cache) == {}
    # The older result is found again by whoever has its key, with its own content.
    again = await executor.execute(
        "later", {"nodes": [node("write", value="two"), node("read")], "edges": [edge("write", "read", "file")]}
    )
    assert again["outputs"]["read"]["out"] == "two"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("contents", "folder"), [(("one", "two"), "write-run2"), (("one", "two", "one"), None)], ids=["second", "first"]
)
async def test_the_record_of_a_replayed_step_names_the_folder_with_its_files(
    tmp_path: Path, contents: tuple[str, ...], folder: str | None
) -> None:
    """The third attempt of the group replays the result of an earlier one, and that one worked in a folder of its own."""
    executor = executor_for(tmp_path, group_classes(Contents(*contents), attempts=3))
    group = subgraph("A", GROUP_STEPS, GROUP_EDGES, text="read", file="write")
    result = await executor.execute("run", {"nodes": [node("policy"), group], "edges": [edge("policy", "A")]})

    assert result["status"] == "completed", result
    place = tmp_path / "runs" / "run" / "A"
    written = json.loads((place / "run_metadata.json").read_text(encoding="utf-8"))["nodes"]["write"]
    assert (written["status"], written.get("folder")) == ("cached", folder)
    assert Path(result["outputs"]["A"]["file"]).is_relative_to(place / (folder or "write"))
    assert result["outputs"]["A"]["text"] == contents[-1]


@pytest.mark.asyncio
async def test_a_file_in_the_folder_of_another_step_does_not_make_it_the_folder_of_a_replayed_one(tmp_path: Path) -> None:
    """The step ``pass`` hands on a file that ``pass-run2`` made, which is another step and not its second run."""
    classes = {"make": step(write_result), "pass": step(lambda folder, file=None, **_: str(file))}
    workflow = {"nodes": [node("pass-run2", "make", value="x"), node("pass")], "edges": [edge("pass-run2", "pass", "file")]}
    for _start in range(2):  # The second one begins again in the folder of the first.
        result = await executor_for(tmp_path, classes).execute("run", workflow)
        assert result["status"] == "completed", result

    steps = json.loads((tmp_path / "runs" / "run" / "run_metadata.json").read_text(encoding="utf-8"))["nodes"]
    assert (steps["pass"]["status"], steps["pass"].get("folder")) == ("cached", None)


@pytest.mark.asyncio
async def test_a_reader_of_the_first_result_never_meets_the_second_one(tmp_path: Path, stored: Stored) -> None:
    """Another branch replayed the first result and reads both of its files over and over while the group runs again."""
    first_is_stored, first_is_read, second_is_made = threading.Event(), threading.Event(), threading.Event()
    seen: set[tuple[str, str]] = set()
    read: list[Path] = []
    calls: list[Path] = []

    def flaky(folder: Path, **_: Any) -> str:
        calls.append(folder)
        if len(calls) == 1:
            first_is_stored.set()
            assert first_is_read.wait(WAIT_SECONDS)
            raise RuntimeError("transient failure")
        second_is_made.set()
        return "ok"

    def gate(folder: Path, **_: Any) -> str:
        assert first_is_stored.wait(WAIT_SECONDS)
        return "one"

    def reader(folder: Path, file: Any = None, **_: Any) -> str:
        read.append(Path(file))
        give_up = time.monotonic() + WAIT_SECONDS
        while not second_is_made.is_set() and time.monotonic() < give_up:
            seen.add(tuple(Path(file).with_suffix(ending).read_text(encoding="utf-8") for ending in (".txt", ".idx")))
            first_is_read.set()
        return "read"

    classes = group_classes(
        Contents("one", "two"),
        flaky=step(flaky, stored=False),
        gate=step(gate, stored=False),
        reader=step(reader, stored=False),
    )
    group = subgraph("A", GROUP_STEPS, GROUP_EDGES, text="read")
    other = subgraph(
        "B",
        [node("first", "gate"), node("write"), node("reader")],
        [edge("first", "write"), edge("write", "reader", "file")],
        out="reader",
    )
    executor = executor_for(tmp_path, classes)
    result = await executor.execute("run", {"nodes": [node("policy"), group, other], "edges": [edge("policy", "A")]})

    assert result["status"] == "completed", result
    assert result["outputs"]["A"]["text"] == "two"
    assert read == [tmp_path / "runs" / "run" / "A" / "write" / "tool" / "result.txt"]
    assert seen == {("one", "one")}
    assert stored.changed(executor.cache) == {}


@pytest.mark.asyncio
async def test_a_group_inside_a_loop_keeps_the_results_of_every_pass(tmp_path: Path, stored: Stored) -> None:
    """The steps of a group in a loop are stored. The loop stands in a group that is tried again."""
    first = Contents("a1", "b1", "a2", "b2")
    inner = subgraph("each", [node("first"), node("write"), node("read")], GROUP_EDGES[:2], text="read")
    group = subgraph(
        "A",
        [{"id": "loop", "type": "foreach", "params": {"items": ["a", "b"]}}, inner, node("flaky")],
        [
            edge("loop", "each", "value", "iteration"),
            edge("each", "loop", "body_result", "text"),
            edge("loop", "flaky", "after", "results"),
        ],
        out="loop",
    )
    group["params"]["output_ports"][0]["innerSlot"] = "results"
    executor = executor_for(tmp_path, group_classes(first, foreach=builtin_node_class("foreach")))
    result = await executor.execute("run", {"nodes": [node("policy"), group], "edges": [edge("policy", "A")]})

    assert result["status"] == "completed", result
    assert result["outputs"]["A"]["out"] == ["a2", "b2"]
    assert len(stored.files) == 4
    assert stored.changed(executor.cache) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("loop", ["foreach", "parallel_for"])
async def test_a_sub_workflow_in_a_loop_gives_every_item_files_of_its_own(
    tmp_path: Path, stored: Stored, loop: str
) -> None:
    """Every pass starts a run of the same id, one after the other or side by side."""
    items = ["a", "b", "c", "d"]
    steps = [node("write", value="{{item}}"), node("last", "write_unstored", value="{{item}}")]
    inner = {"name": "inner", "nodes": steps, "edges": []}
    (tmp_path / "workflows").mkdir()
    (tmp_path / "workflows" / "inner.json").write_text(json.dumps(inner), encoding="utf-8")
    classes = {
        loop: builtin_node_class(loop),
        "sub_workflow": builtin_node_class("sub_workflow"),
        "write": step(write_result),
        "write_unstored": step(write_result, stored=False),
        "item": as_step(lambda folder, value=None, **_: {"item": value}, stored=False),
    }
    call = {"id": "call", "type": "sub_workflow", "params": {"workflow_path": "inner"}, "outputs": {"outputs": {}}}
    workflow = {
        "nodes": [{"id": "loop", "type": loop, "params": {"items": items, "max_concurrency": 4}}, node("item"), call],
        "edges": [
            edge("loop", "item", "value", "iteration"),
            edge("item", "call", "inputs"),
            edge("call", "loop", "body_result" if loop == "foreach" else "_parallel_results", "outputs"),
        ],
    }
    executor = executor_for(tmp_path, classes)
    result = await executor.execute("run", workflow)

    assert result["status"] == "completed", result
    assert stored.changed(executor.cache) == {}
    outputs = [json.loads(text) for text in result["outputs"]["loop"]["results"]]
    for name in ("write", "last"):
        files = [Path(each[name]["out"]) for each in outputs]
        assert [path.read_text(encoding="utf-8").strip("[]'") for path in files] == items
        assert [path.with_name("result.idx").read_text(encoding="utf-8").strip("[]'") for path in files] == items


async def _loop_over_a_sub_workflow(
    tmp_path: Path, items: list[str], inner: dict[str, Any], classes: dict[str, Any], **call: Any
) -> dict[str, Any]:
    (tmp_path / "workflows").mkdir(exist_ok=True)
    (tmp_path / "workflows" / "inner.json").write_text(json.dumps({"name": "inner", **inner}), encoding="utf-8")
    classes = {
        "foreach": builtin_node_class("foreach"),
        "sub_workflow": builtin_node_class("sub_workflow"),
        "item": as_step(lambda folder, value=None, **_: {"item": value}, stored=False),
        **classes,
    }
    sub_workflow = {
        "id": "call", "type": "sub_workflow", "params": {"workflow_path": "inner"}, "outputs": {"outputs": {}}, **call
    }  # fmt: skip
    return await executor_for(tmp_path, classes).execute(
        "run",
        {
            "nodes": [{"id": "loop", "type": "foreach", "params": {"items": items}}, node("item"), sub_workflow],
            "edges": [
                edge("loop", "item", "value", "iteration"),
                edge("item", "call", "inputs"),
                edge("call", "loop", "body_result", "outputs"),
            ],
        },
    )


@pytest.mark.asyncio
async def test_a_step_that_looks_for_the_folder_of_its_run_finds_the_one_of_its_item(tmp_path: Path) -> None:
    """As the campaign results step does when it is given no folder."""

    class ReadsItsRun(Step):
        EXECUTOR_CACHE_POLICY = "always_run"

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            made = Path(context.workspace_dir) / "runs" / context.run_id / "write" / "tool" / "result.txt"
            return {"outputs": {"out": made.read_text(encoding="utf-8")}}

    inner = {"nodes": [node("write", value="{{item}}"), node("read")], "edges": [edge("write", "read", "after")]}
    result = await _loop_over_a_sub_workflow(
        tmp_path, ["a", "b", "c"], inner, {"write": step(write_result), "read": ReadsItsRun}
    )

    assert result["status"] == "completed", result
    outputs = [json.loads(text) for text in result["outputs"]["loop"]["results"]]
    assert [each["read"]["out"].strip("[]'") for each in outputs] == ["a", "b", "c"]


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["run", "global"])
async def test_an_item_that_failed_is_not_taken_for_one_that_got_through(tmp_path: Path, scope: str) -> None:
    """Cache Control skips work only where the record of the run that did it says no step failed."""
    worked: list[str] = []

    def work(folder: Path, value: Any = None, **_: Any) -> str:
        worked.append(str(value).strip("[]'"))
        if len(worked) == 2:
            raise RuntimeError("the second item fails")
        return "done"

    control = {
        "id": "control", "type": "cache_control", "params": {"input": "{{item}}", "cache_scope": scope},
        "outputs": {"output": {}},
    }  # fmt: skip
    result = await _loop_over_a_sub_workflow(
        tmp_path,
        ["a", "b", "b"],
        {"nodes": [control, node("work")], "edges": [edge("control", "work", "value", "output")]},
        {"cache_control": builtin_node_class("cache_control"), "work": step(work, stored=False)},
        meta={"continue_on_fail": True},
    )

    assert result["status"] == "completed", result
    assert worked == ["a", "b", "b"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failing", "said", "skips"),
    [
        (2, "as written", False),
        (1, "as written", True),
        (None, "as written", True),
        (None, "no run", False),
        (None, "a path", False),
    ],
)
async def test_cache_control_judges_the_run_the_last_attempt_of_a_sub_workflow_made(
    tmp_path: Path, failing: int | None, said: str, skips: bool
) -> None:
    """A retried group starts its Sub-Workflow twice. Only the second run says whether the work may be skipped later."""
    worked: list[Path] = []

    def work(folder: Path, **_: Any) -> str:
        worked.append(folder)
        if len(worked) == failing:
            raise RuntimeError("the run goes on without this step")
        return "done"

    (tmp_path / "workflows").mkdir()
    inner = {"name": "inner", "nodes": [node("work") | {"meta": {"continue_on_fail": True}}], "edges": []}
    (tmp_path / "workflows" / "inner.json").write_text(json.dumps(inner), encoding="utf-8")
    call = {"id": "call", "type": "sub_workflow", "params": {"workflow_path": "inner"}, "outputs": {"outputs": {}}}
    group = subgraph("A", [call, node("flaky")], [edge("call", "flaky", "after", "outputs")], out="flaky")
    group["params"]["input_ports"] = [{"name": "go", "innerNodeId": "flaky", "innerSlot": "value"}]
    control = {
        "id": "control", "type": "cache_control", "params": {"input": "x", "cache_scope": "global"},
        "outputs": {"output": {}},
    }  # fmt: skip
    classes = {
        "policy": Policy,
        "sub_workflow": builtin_node_class("sub_workflow"),
        "cache_control": builtin_node_class("cache_control"),
        "work": step(work, stored=False),
        "flaky": step(fails_until(2), stored=False),
    }
    workflow = {
        "nodes": [node("policy"), control, group],
        "edges": [edge("policy", "A"), edge("control", "A", "go", "output")],
    }
    executor = executor_for(tmp_path, classes)
    first = await executor.execute("one", workflow)
    assert first["status"] == "completed", first
    assert len(worked) == 2

    if said != "as written":
        place = next((tmp_path / "runs" / "one" / "A").glob("call*/sub_workflow_metadata.json"))
        written = json.loads(place.read_text(encoding="utf-8"))
        run_id = written["executor_metadata"].pop("run_id")
        if said == "a path":  # It leads to the same good record, but by a way out of the folder with the runs.
            written["executor_metadata"]["run_id"] = f"../runs/{run_id}"
        place.write_text(json.dumps(written), encoding="utf-8")

    second = await executor.execute("two", workflow)
    assert second["status"] == "completed", second
    assert second["node_results"]["A"]["status"] == ("skipped" if skips else "completed")
    assert len(worked) == (2 if skips else 3)


@pytest.mark.asyncio
async def test_items_of_a_restarted_run_never_take_the_files_of_each_other(tmp_path: Path, stored: Stored) -> None:
    """The cloud worker brings the cache and the run's own folder to the new machine, not those of its Sub-Workflows.

    The items of a parallel loop come in another order there, so one item
    writes where the stored result of another says its file was.
    """
    inner = {"nodes": [node("write", value="{{item}}"), node("read")], "edges": [edge("write", "read", "file")]}
    classes = {"write": step(write_result), "read": step(read_result, stored=False)}
    result = await _loop_over_a_sub_workflow(tmp_path, ["a", "b"], inner, classes)
    assert result["status"] == "completed", result
    lost = list((tmp_path / "runs").glob("run_sub_*"))
    assert len(lost) == 2
    for folder in lost:
        shutil.rmtree(folder)

    result = await _loop_over_a_sub_workflow(tmp_path, ["b", "a"], inner, classes)
    assert result["status"] == "completed", result
    outputs = [json.loads(text) for text in result["outputs"]["loop"]["results"]]
    assert [each["read"]["out"].strip("[]'") for each in outputs] == ["b", "a"]


CHAIN = {
    "nodes": [node("first"), node("write"), node("read")],
    "edges": [edge("first", "write", out="passthrough"), edge("write", "read", "file")],
}


def _checkpoint(tmp_path: Path, content: str) -> dict[str, Any]:
    file = tmp_path / "checkpoint.json"
    file.write_text(json.dumps({"data": content}), encoding="utf-8")
    return {"node_id": "first", "checkpoint_path": str(file)}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "how", ["a normal run", "a run to a chosen step", "a run from a chosen step", "a forced run", "a forced step"]
)
@pytest.mark.parametrize("where", ["the same executor", "a new one, as after a reclaimed machine"])
async def test_a_run_of_the_same_id_leaves_the_results_of_the_one_before(
    tmp_path: Path, stored: Stored, how: str, where: str
) -> None:
    contents = {"now": "one"}

    class First(Step):
        """Its output has the name a checkpoint gives it."""

        EXECUTOR_CACHE_POLICY = "always_run"

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            return {"outputs": {"passthrough": "same" if how.startswith("a forced") else contents["now"]}}

    def write(folder: Path, value: Any = None, **_: Any) -> str:
        return write_result(folder, f"{value} {contents['now']}" if how.startswith("a forced") else value)

    classes = {
        "first": First,
        "write": step(write),
        "read": step(read_result, stored=False),
    }
    executor = executor_for(tmp_path, classes)
    before = await executor.execute("run", CHAIN)
    assert before["status"] == "completed", before

    contents["now"] = "two"
    options: dict[str, Any] = {
        "a run to a chosen step": {"options": {"target_nodes": ["read"]}},
        "a run from a chosen step": {"options": {"resume_checkpoint": _checkpoint(tmp_path, "two")}},
        "a forced run": {"force": True},
        "a forced step": {"force_nodes": {"write"}},
    }.get(how, {})
    if where != "the same executor":
        executor.cache.close()
        executor = executor_for(tmp_path, classes)
    after = await executor.execute("run", CHAIN, **options)

    assert after["status"] == "completed", after
    assert after["outputs"]["read"]["out"].endswith("two")
    assert before["outputs"]["read"]["out"].endswith("one")
    assert stored.changed(executor.cache) == {}


@pytest.mark.asyncio
async def test_a_result_that_only_hands_on_a_file_keeps_that_file_too(tmp_path: Path, stored: Stored) -> None:
    """The step that writes the file is never stored; the one behind it is, and names the file."""
    first = Contents("one", "two")

    def write_unstored(folder: Path, **_: Any) -> str:
        return write_result(folder, first(folder))

    classes = {
        "policy": Policy,
        "make": step(write_unstored, stored=False),
        "hand_on": step(lambda folder, file=None, **_: str(file)),
        "read": step(read_result, stored=False),
        "flaky": step(fails_until(2), stored=False),
    }
    steps = [node("make"), node("hand_on"), node("read"), node("flaky")]
    links = [edge("make", "hand_on", "file"), edge("hand_on", "read", "file"), edge("read", "flaky", "after")]
    executor = executor_for(tmp_path, classes)
    result = await executor.execute(
        "run", {"nodes": [node("policy"), subgraph("A", steps, links, text="read")], "edges": [edge("policy", "A")]}
    )
    assert result["outputs"]["A"]["text"] == "two"
    assert stored.changed(executor.cache) == {}

    # The same on another machine, where only the stored result says whose the file is.
    executor.cache.close()
    first.contents = ("one", "two", "three")
    executor = executor_for(tmp_path, classes)
    result = await executor.execute("run", {"nodes": steps[:3], "edges": links[:2]})
    assert result["status"] == "completed", result
    result = await executor_for(tmp_path, classes).execute("run", {"nodes": steps[:3], "edges": links[:2]})
    assert result["status"] == "completed", result
    assert stored.changed(executor.cache) == {}


@pytest.mark.asyncio
async def test_a_tool_that_refuses_its_old_folder_gets_a_new_one_beside_it(tmp_path: Path) -> None:
    """A finished step that is not stored runs again in every attempt, also where a stored result came after it."""
    folders: list[Path] = []

    def assemble(folder: Path, **_: Any) -> str:
        folders.append(folder)
        (folder / "assembly").mkdir()  # As megahit does: it will not write into a folder it did not make.
        (folder / "assembly" / "contigs.fa").write_text(">1", encoding="utf-8")
        return str(folder / "assembly" / "contigs.fa")

    classes = {
        "policy": type("Twice", (Policy,), {"retries": 3}),
        "assemble": step(assemble, stored=False),
        "count": step(lambda folder, file=None, **_: 1),
        "flaky": step(fails_until(4), stored=False),
    }
    group = subgraph(
        "A", [node("assemble"), node("count"), node("flaky")],
        [edge("assemble", "count", "file"), edge("count", "flaky")], out="flaky", contigs="assemble",
    )  # fmt: skip
    executor = executor_for(tmp_path, classes)
    result = await executor.execute("run", {"nodes": [node("policy"), group], "edges": [edge("policy", "A")]})

    assert result["status"] == "completed", result
    # Nothing was stored after the second attempt's files, so the later attempts take their place.
    assert [folder.name for folder in folders] == ["assemble", "assemble-run2", "assemble-run2", "assemble-run2"]
    assert Path(result["outputs"]["A"]["contigs"]) == folders[-1] / "assembly" / "contigs.fa"
    record = json.loads((tmp_path / "runs" / "run" / "A" / "run_metadata.json").read_text(encoding="utf-8"))
    assert record["nodes"]["assemble"]["folder"] == "assemble-run2"
    assert "folder" not in record["nodes"]["flaky"]


@pytest.mark.asyncio
async def test_the_new_folder_never_has_the_name_of_another_step(tmp_path: Path, stored: Stored) -> None:
    steps = [*GROUP_STEPS, node("Write-RUN2", "write", value="its own")]
    executor = executor_for(tmp_path, group_classes(Contents("one", "two")))
    group = subgraph("A", steps, GROUP_EDGES, text="read", file="write", other="Write-RUN2")
    result = await executor.execute("run", {"nodes": [node("policy"), group], "edges": [edge("policy", "A")]})

    assert result["status"] == "completed", result
    assert Path(result["outputs"]["A"]["file"]).parent.parent.name == "write-run3"
    assert Path(result["outputs"]["A"]["other"]).read_text(encoding="utf-8") == "its own"
    assert stored.changed(executor.cache) == {}


@pytest.mark.asyncio
async def test_a_step_that_made_no_file_keeps_its_folder(tmp_path: Path) -> None:
    folders: list[str] = []

    def number(folder: Path, **_: Any) -> int:
        folders.append(folder.name)
        return len(folders)

    classes = {**group_classes(Contents("one")), "first": step(number, stored=False)}
    group = subgraph("A", GROUP_STEPS, GROUP_EDGES, text="read")
    result = await executor_for(tmp_path, classes).execute(
        "run", {"nodes": [node("policy"), group], "edges": [edge("policy", "A")]}
    )
    assert result["outputs"]["A"]["text"] == "2"
    assert folders == ["first", "first"]


@pytest.mark.asyncio
async def test_nothing_is_added_to_the_folder_of_a_result_that_is_replayed_from_it(tmp_path: Path) -> None:
    """A result may name its whole folder, and what is in it is part of the key of the steps that read it."""
    executor = executor_for(tmp_path, group_classes(Contents("one")))
    group = subgraph("A", GROUP_STEPS, GROUP_EDGES, text="read")
    workflow = {"nodes": [node("policy"), group], "edges": [edge("policy", "A")]}
    result = await executor.execute("run", workflow)
    assert result["status"] == "completed", result

    write = tmp_path / "runs" / "run" / "A" / "write"
    assert sorted(path.name for path in write.iterdir()) == ["tool"]
    # A run of its own shows where the files are instead.
    await executor.execute("next", workflow)
    pointer = tmp_path / "runs" / "next" / "A" / "write" / "replay.json"
    assert json.loads(pointer.read_text(encoding="utf-8"))["outputs"]["out"] == str(write / "tool" / "result.txt")


def test_the_folders_stored_results_lead_into(tmp_path: Path) -> None:
    root = tmp_path / "runs" / "run"
    (root / "made" / "tool").mkdir(parents=True)
    (root / "made" / "tool" / "out.txt").write_text("x", encoding="utf-8")
    cache = CacheStore(tmp_path / "cache")
    cache.write_marker("1", outputs={"out": str(root / "made" / "tool" / "out.txt"), "text": "made/\0", "count": 3})
    cache.write_marker("2", outputs={"files": [{"bam": str(root / "gone" / "x.bam")}], "path": root / "G" / "kept"})
    cache.write_marker("3", outputs={"word": "other", "out": str(tmp_path / "runs" / "run2" / "other" / "x")})

    assert cache.folders_in_use(root) == {
        root / "made", root / "made" / "tool", root / "made" / "tool" / "out.txt",
        root / "gone", root / "gone" / "x.bam", root / "G", root / "G" / "kept",
    }  # fmt: skip


def test_a_bare_word_is_no_folder_of_the_run_the_app_was_started_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cloud worker starts in the folder of the run."""
    monkeypatch.chdir(tmp_path)
    cache = CacheStore(tmp_path / "cache")
    cache.write_marker("1", outputs={"sample": "align", "relative": "align/out.bam"})
    assert cache.folders_in_use(tmp_path) == {tmp_path / "align", tmp_path / "align" / "out.bam"}
    cache.write_marker("1", outputs={"sample": "align"})
    assert cache.folders_in_use(tmp_path) == frozenset()


@pytest.mark.asyncio
async def test_runs_of_one_id_side_by_side_get_an_id_and_a_folder_of_their_own(tmp_path: Path) -> None:
    folders: list[Path] = []

    class Where(Step):
        EXECUTOR_CACHE_POLICY = "always_run"

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            folders.append(Path(context.node_dir))
            assert Path(context.node_dir).parent == tmp_path / "runs" / context.run_id
            return {"outputs": {"out": "x"}}

    executor = executor_for(tmp_path, {"where": Where})
    workflow = {"nodes": [node("where")], "edges": []}
    # A Sub-Workflow that is not to have the app's secrets starts its run on a copy of the executor.
    results = await asyncio.gather(
        *(each.execute(run_id, workflow) for each, run_id in (
            (executor, "run"), (copy.copy(executor), "RUN"), (executor, "run-run2"), (copy.copy(executor), "run"),
        ))
    )  # fmt: skip

    assert [result["status"] for result in results] == ["completed"] * 4, results
    run_ids = [result["run_id"] for result in results]
    assert run_ids[0] == "run"
    assert len({run_id.casefold() for run_id in run_ids}) == len({str(folder).casefold() for folder in folders}) == 4
    for run_id in run_ids:
        record = json.loads((tmp_path / "runs" / run_id / "run_metadata.json").read_text(encoding="utf-8"))
        assert record["run_id"] == run_id
