"""A password a person typed into a workflow is in no file that a run writes about itself.

Those files lie among the results of the run, which everybody in the team can
read. The workflow a Sub-Workflow step prepared is the one exception: it stays
as it is on disk, because the application reads there which values to hide.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine import run_state
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.known_credentials import TypedCredentials, inner_run_credentials
from tests.support.builtin_registry import builtin_node_class
from tests.support.executor_doubles import StubRegistry

PREPARED = "sub_workflow_prepared.json"


class Write:
    """A step that takes a key and writes a file."""

    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"api_key": ("STRING", {}), "after": ("ANY", {})}, "hidden": {}}

    def run(self, context: Any, **_: Any) -> dict[str, Any]:
        path = Path(context.node_dir) / "made.txt"
        path.write_text("made", encoding="utf-8")
        return {"outputs": {"out": str(path)}}


def node(node_id: str, node_type: str = "write", **params: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "params": params, "outputs": {}}


def saved(tmp_path: Path, name: str, nodes: list[dict[str, Any]]) -> str:
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps({"name": name, "nodes": nodes, "edges": []}), encoding="utf-8")
    return str(path)


def files_with(folder: Path, text: str) -> list[str]:
    found = []
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            data = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
            if text.encode() in data:
                found.append(path.relative_to(folder).as_posix())
    return found


async def run(tmp_path: Path, workflow: dict[str, Any], **parameters: Any) -> tuple[Path, dict[str, Any]]:
    names = ("sub_workflow", "checkpoint", "batch_submitter")
    registry = StubRegistry({"write": Write, **{name: builtin_node_class(name) for name in names}})
    workspace = tmp_path / "workspace"
    executor = WorkflowExecutor(workspace_dir=workspace, cache_dir=tmp_path / "cache", registry=registry)
    events: list[dict[str, Any]] = []
    result = await executor.execute(
        "run", workflow, options={"parameters": parameters}, emit=lambda _event, data: events.append(data)
    )
    assert result["status"] == "completed", result
    return workspace / "runs", {**result, "events": events}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "inputs",
    [
        {"item": "typed-as-item", "password": "typed-as-password"},
        '{"item": "typed-as-item", "password": "typed-as-password"}',
    ],
    ids=["values", "JSON text"],
)
async def test_what_is_handed_to_a_sub_workflow(tmp_path: Path, inputs: Any) -> None:
    """``password`` says what it is. ``item`` does not, but the inner workflow uses it as a key."""
    inner = saved(tmp_path, "inner", [node("make", api_key="{{item}}"), node("keep", "checkpoint", input="x")])
    workflow = {"nodes": [node("call", "sub_workflow", workflow_path=inner, inputs=inputs)], "edges": []}
    runs, result = await run(tmp_path, workflow)

    assert files_with(runs, "typed-as-item") == [f"run/call/{PREPARED}"]
    # Nobody in the inner workflow asks for it, so it is not even there.
    assert files_with(runs, "typed-as-password") == []
    record = json.loads((runs / "run" / "call" / "sub_workflow_metadata.json").read_text(encoding="utf-8"))
    assert record["inputs"] == record["executor_metadata"]["workflow_parameters"] == {"item": "***", "password": "***"}
    assert record["status"] == "completed" and (runs / record["sub_run_id"] / "make" / "made.txt").is_file()
    assert "typed-as" not in json.dumps([event for event in result["events"] if "executor_metadata" in event])
    # What hides them in a log for a program still finds them.
    assert "typed-as-item" in inner_run_credentials(runs, "run")


@pytest.mark.asyncio
async def test_one_sub_workflow_inside_another_and_inside_a_group(tmp_path: Path) -> None:
    inner = saved(tmp_path, "inner", [node("make", api_key="{{item}}")])
    middle = saved(tmp_path, "middle", [node("deeper", "sub_workflow", workflow_path=inner, inputs={"item": "typed-in-the-middle"})])
    group = node("g", "subgraph", input_ports=[], output_ports=[])
    group["params"]["workflow"] = {
        "nodes": [node("in", "sub_workflow", workflow_path=inner, inputs={"item": "typed-in-the-group"})], "edges": [],
    }
    runs, _ = await run(tmp_path, {"nodes": [node("nested", "sub_workflow", workflow_path=middle), group], "edges": []})
    assert files_with(runs, "typed-in-the-group") == [f"run/g/in/{PREPARED}"]
    assert files_with(runs, "typed-in-the-middle") == [f"run/nested/{PREPARED}", f"run_sub_nested/deeper/{PREPARED}"]


@pytest.mark.asyncio
async def test_the_parameters_of_a_run(tmp_path: Path) -> None:
    workflow = {
        "nodes": [node("make", api_key="{{other}}"), node("keep", "checkpoint", input="x")],
        "edges": [],
        "parameters": [
            {"name": "db_password", "type": "STRING"}, {"name": "other", "type": "STRING"},
            {"name": "their_password", "type": "STRING", "default": "typed-as-default"},
            {"name": "sample", "type": "STRING", "default": "S1"},
        ],
    }
    runs, result = await run(tmp_path, workflow, db_password="typed-by-name", other="typed-by-use")
    assert not [name for text in ("typed-by-name", "typed-by-use", "typed-as-default") for name in files_with(runs, text)]
    record = json.loads((runs / "run" / "run_metadata.json").read_text(encoding="utf-8"))
    assert record["workflow_parameters"] == {"db_password": "***", "other": "***", "their_password": "***", "sample": "S1"}
    # The run itself still has them.
    assert result["metadata"]["workflow_parameters"]["db_password"] == "typed-by-name"
    crate = json.loads((runs / "run" / "ro-crate" / "workflow" / "bionodulo-workflow.json").read_text(encoding="utf-8"))
    assert [one.get("default") for one in crate["parameters"]] == [None, None, "***", "S1"]


@pytest.mark.asyncio
async def test_the_log_of_a_batch_names_no_password(tmp_path: Path) -> None:
    template = json.dumps({"nodes": [node("make", api_key="{{item}}")], "edges": []})
    matrix = json.dumps([{"item": "typed-as-item", "password": "typed-as-password", "sample": "S1"}])
    batch = node("batch", "batch_submitter", workflow_template=template, param_matrix=matrix)
    runs, _ = await run(tmp_path, {"nodes": [batch], "edges": []})
    log = json.loads((runs / "run" / "batch" / "batch_submitter_log.json").read_text(encoding="utf-8"))
    assert log["jobs"][0]["params"] == {"item": "***", "password": "***", "sample": "S1"}
    # The workflow of the job is what the step is for: it is ready to run.
    assert files_with(runs / "run" / "batch", "typed-as-item") == ["batch_job_0.json"]


def test_a_workflow_that_cannot_be_read_still_goes_by_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fails(*_args: Any, **_kwargs: Any) -> Any:
        raise ValueError("quotes a-long-secret")

    monkeypatch.setattr("bionodulo.execution.known_credentials.run_credentials", fails)
    typed = TypedCredentials({"nodes": []}, {}, None, tmp_path, "run")
    record = {"workflow_parameters": {"password": "a-long-secret", "sample": "S1"}, "nodes": {"a": {"status": "completed"}}}
    assert typed.without_them(record) == {
        "workflow_parameters": {"password": "***", "sample": "S1"}, "nodes": {"a": {"status": "completed"}},
    }
    assert "ValueError" in caplog.text and "a-long-secret" not in caplog.text


@pytest.mark.asyncio
async def test_the_record_of_a_cancelled_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    stop = asyncio.Event()
    stop.set()
    written: list[dict[str, Any]] = []
    monkeypatch.setattr(run_state, "write_metadata", lambda _root, _run, record, meta_dir=None: written.append(record))
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=StubRegistry({"write": Write}))
    options = {"parameters": {"db_password": "typed-by-name"}}
    workflow = {"nodes": [node("make")], "edges": [], "parameters": [{"name": "db_password", "type": "STRING"}]}
    result = await executor.execute("run", workflow, options=options, cancel_event=stop)
    assert result["status"] == "cancelled"
    assert [record["workflow_parameters"] for record in written] == [{"db_password": "***"}]
