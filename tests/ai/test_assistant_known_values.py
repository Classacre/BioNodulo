"""What the assistant's model reads of a run: no password or key the application knows, however the step printed it."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio

from bionodulo.ai.tools import ToolContext, aexecute_tool, tool_result_for_model
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.known_credentials import (
    application_credentials,
    inner_run_credentials,
    run_and_those_around,
    run_credentials,
)
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore
from tests.support.executor_doubles import execution_settings
from tests.support.printing_step import (
    NESTED,
    OPTIONS,
    PARAMETER,
    PASSWORD,
    REGISTRY,
    RESUMED,
    SECRETS,
    STORED_KEY,
    VARIABLE,
    VARIABLE_KEY,
    PrintingStep,
    nested_workflow,
    run_from_a_checkpoint,
    shows,
    workflow,
)


@pytest_asyncio.fixture
async def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[ToolContext]:
    """A chat over an empty workflow, after a run of another one failed: only the run holds its passwords."""
    monkeypatch.setenv(VARIABLE, VARIABLE_KEY)
    settings = execution_settings()
    settings.api_secrets, settings.project_root = {"tool_key": STORED_KEY}, tmp_path
    queue = RunQueue(
        executor=WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=REGISTRY, settings=settings),
        store=RunStore(tmp_path / "store.sqlite"),
    )
    await queue.submit(workflow(), run_id="r1", options=OPTIONS)
    await queue.drain()
    yield ToolContext(workflow={}, settings=settings, run_queue=queue)
    await queue.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize(("tool", "arguments"), [
    ("read_run_logs", {"run_id": "r1"}),
    ("read_run_logs", {"run_id": "r1", "node_id": "say", "tail": 1}),
    ("read_run_logs", {"run_id": "r1", "tail": 2}),
    ("get_run_status", {"run_id": "r1"}),
    ("get_run_events", {"run_id": "r1"}),
    ("explain_last_failure", {}),
    ("read_workspace_file", {"path": "runs/r1/say/stdout.log"}),
])
async def test_the_model_reads_no_known_value(ctx: ToolContext, tool: str, arguments: dict[str, Any]) -> None:
    result = await aexecute_tool(tool, arguments, ctx)
    assert result["status"] == "ok", result

    read = tool_result_for_model(tool, result["result"], ctx)

    assert shows(json.dumps(read, ensure_ascii=False)) == []
    texts = [read] if isinstance(read, str) else [*read.get("log_tail", []), read.get("content", "")]
    assert [text for text in texts if shows(text)] == []
    assert "***" in json.dumps(read)


@pytest.mark.asyncio
@pytest.mark.parametrize(("tool", "arguments"), [
    ("read_run_logs", {"run_id": "R1"}),
    ("read_run_logs", {"run_id": "r1."}),
    ("read_run_logs", {"run_id": "R1", "node_id": "SAY"}),
    ("read_workspace_file", {"path": "runs/R1/say/stdout.log"}),
    ("read_workspace_file", {"path": "RUNS/r1./SAY/stdout.log"}),
])
async def test_another_spelling_of_the_run_shows_no_known_value(ctx: ToolContext, tool: str, arguments: dict[str, Any]) -> None:
    """The ids and paths come from the model; Windows and macOS open the folder of r1 under some of these."""
    result = await aexecute_tool(tool, arguments, ctx)

    read = json.dumps(tool_result_for_model(tool, result["result"], ctx), ensure_ascii=False)

    assert shows(read) == []
    assert "error" in result["result"] or "plain *** end" in read


@pytest.mark.asyncio
@pytest.mark.parametrize("where", NESTED)
async def test_the_model_reads_no_password_of_a_workflow_that_a_step_runs(ctx: ToolContext, tmp_path: Path, where: str) -> None:
    """Nor of one that such a workflow runs: the queue knows neither, and the run around them repeats their errors."""
    await ctx.run_queue.submit(nested_workflow(tmp_path, where), run_id="r2", options=OPTIONS)
    await ctx.run_queue.drain()
    inner = NESTED[where]
    calls = [
        ("get_run_status", {"run_id": "r2"}), ("get_run_events", {"run_id": "r2"}), ("explain_last_failure", {}),
        *(("read_run_logs", {"run_id": name}) for name in ("r2", *inner)),
        ("read_run_logs", {"run_id": inner[-1], "node_id": "say", "tail": 1}),
        ("read_workspace_file", {"path": f"runs/{inner[-1]}/say/stdout.log"}),
        ("read_workspace_file", {"path": f"runs/{inner[-1]}/run_metadata.json"}),
    ]
    for tool, arguments in calls:
        # A turn of its own: what one call learns would hide the values from the next.
        turn = ToolContext(workflow={}, settings=ctx.settings, run_queue=ctx.run_queue)
        result = await aexecute_tool(tool, arguments, turn)
        assert result["status"] == "ok", result

        read = json.dumps(tool_result_for_model(tool, result["result"], turn), ensure_ascii=False)

        assert shows(read) == [], (tool, arguments)
        assert "plain *** end" in read or tool != "read_run_logs" or arguments.get("tail") or arguments["run_id"] != inner[-1]


@pytest.mark.asyncio
@pytest.mark.parametrize("how", RESUMED)
async def test_the_model_reads_no_password_of_the_run_whose_checkpoint_a_run_started_from(
    ctx: ToolContext, tmp_path: Path, how: str
) -> None:
    """The restored step hands on what the earlier run printed."""
    run_id = await run_from_a_checkpoint(ctx.run_queue, tmp_path, how)
    printed = False
    for tool, arguments in (
        ("get_run_status", {"run_id": run_id}), ("get_run_events", {"run_id": run_id}), ("explain_last_failure", {}),
        ("read_run_logs", {"run_id": run_id}), ("read_workspace_file", {"path": f"runs/{run_id}/run_metadata.json"}),
    ):
        turn = ToolContext(workflow={}, settings=ctx.settings, run_queue=ctx.run_queue)
        result = await aexecute_tool(tool, arguments, turn)
        assert result["status"] == "ok", result
        # The engine leaves what this run was given itself out of its error, and does not know what the earlier one was.
        printed |= PASSWORD in shows(json.dumps(result["result"], ensure_ascii=False))

        assert shows(json.dumps(tool_result_for_model(tool, result["result"], turn), ensure_ascii=False)) == [], tool
    assert printed


@pytest.mark.asyncio
@pytest.mark.parametrize("named", [None, 5, ["r1"], "", "gone", "..", "r1\0", "r9"], ids=range(8))
async def test_a_checkpoint_that_names_no_run_of_the_history_keeps_nothing_else_from_being_known(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch, named: Any
) -> None:
    """The request for a run can bring any description of a checkpoint, also one that names the run itself."""
    run = SimpleNamespace(workflow=workflow(), options={**OPTIONS, "resume_checkpoint": {"run_id": named}})
    find = ctx.run_queue._find
    monkeypatch.setattr(ctx.run_queue, "_find", lambda run_id: run if run_id == "r9" else find(run_id))

    assert ctx.run_queue.credentials_of("r9") == {PASSWORD, PARAMETER}


def test_a_run_is_asked_again_when_the_turn_reads_it_again() -> None:
    """A run that goes on starts further workflows, with passwords of their own."""
    known = iter([{"first-1111"}, {"second-2222"}])
    ctx = ToolContext(workflow={}, run_queue=SimpleNamespace(credentials_of=lambda run_id: next(known)))

    ctx.remember_run("r1")
    assert ctx.known_values().read_text("first-1111 second-2222") == "*** second-2222"
    ctx.remember_run("r1")

    assert ctx.known_values().read_text("first-1111 second-2222") == "*** ***"


@pytest.mark.asyncio
@pytest.mark.parametrize(("folder", "shown"), [("say-run2", "newer"), ("../other", "older"), (None, "older")])
async def test_the_log_of_a_step_comes_from_the_folder_it_worked_in(
    ctx: ToolContext, tmp_path: Path, folder: str | None, shown: str
) -> None:
    """The folder with the step's own name can hold the files of an older result."""
    run_dir = tmp_path / "runs" / "r1"
    for place, text in ((run_dir / "say", "older"), (run_dir / "say-run2", "newer"), (tmp_path / "runs" / "other", "none of its")):
        place.mkdir(exist_ok=True)
        (place / "stdout.log").write_text(f"{text}\n", encoding="utf-8")
        (place / "stderr.log").unlink(missing_ok=True)
    record = json.loads((run_dir / "run_metadata.json").read_text(encoding="utf-8"))
    record["nodes"]["say"]["folder"] = folder
    (run_dir / "run_metadata.json").write_text(json.dumps(record), encoding="utf-8")

    result = await aexecute_tool("read_run_logs", {"run_id": "r1", "node_id": "say"}, ctx)

    assert [line.partition("] ")[2] for line in result["result"]["log_tail"]] == [shown]


@pytest.mark.asyncio
async def test_every_length_of_the_tail_hides_a_value_split_over_a_line_end(ctx: ToolContext) -> None:
    for tail in range(1, 60):
        result = await aexecute_tool("read_run_logs", {"run_id": "r1", "tail": tail}, ctx)
        read = tool_result_for_model("read_run_logs", result["result"], ctx)["log_tail"]

        assert len(read) == len(result["result"]["log_tail"])
        assert shows("\n".join(line.partition("] ")[2] for line in read)) == [], tail


@pytest.mark.asyncio
async def test_the_answer_the_person_sees_keeps_the_real_lines(ctx: ToolContext) -> None:
    result = await aexecute_tool("read_run_logs", {"run_id": "r1", "tail": 500}, ctx)
    given = json.dumps(result["result"], ensure_ascii=False)

    tool_result_for_model("read_run_logs", result["result"], ctx)

    assert json.dumps(result["result"], ensure_ascii=False) == given
    assert shows("\n".join(result["result"]["log_tail"])) == list(SECRETS)


def test_the_credentials_of_a_run_are_those_its_steps_were_given() -> None:
    registry = SimpleNamespace(get=lambda node_type: PrintingStep if node_type == "printing_step" else None)
    nodes = [
        {"id": "a", "type": "printing_step", "params": {"password": PASSWORD, "token": "{{db_password}}", "note": "plain"}},
        # A column under a name that reads like a secret's, and a step inside another one.
        {"id": "b", "type": "csvtk_gather", "params": {"key": "treatment_group"}},
        {"id": "c", "type": "subgraph", "params": {"workflow": {"nodes": [
            {"id": "d", "type": "http_request", "params": {"url": "https://ada:ffff-5555@h/x", "headers": {"X-Api-Key": "gggg-6666"}}}]}}},
    ]

    found = run_credentials(
        {"nodes": nodes, "parameters": [{"name": "db_password"}]},
        {"parameters": {"db_password": PARAMETER, "threads": 4}, "api_secrets": {"mine": "hhhh-7777"}}, registry)

    assert {PASSWORD, PARAMETER, "ffff-5555", "gggg-6666", "hhhh-7777"} <= found
    assert not {"plain", "treatment_group", "4", "{{db_password}}"} & found
    # A parameter the workflow asks for and nobody gave: the run is refused, and what is known is still hidden.
    asked = [{"name": "x", "required": True}, {"name": "login", "default": "kkkk-1212"}]
    named = {"id": "e", "type": "printing_step", "params": {"password": "{{ login }}"}}
    found = run_credentials({"nodes": [*nodes, named], "parameters": asked}, OPTIONS)
    assert found >= {PASSWORD, PARAMETER, "kkkk-1212"}


def test_the_runs_around_an_inner_run_are_read_from_its_id() -> None:
    assert run_and_those_around("r1") == ["r1"]
    # The step a_sub of r1 and the step b in it; that there is also r1_sub_a cannot be told from the id.
    assert run_and_those_around("r1_sub_a_sub-run2_sub_b") == ["r1", "r1_sub_a_sub-run2", "r1_sub_a_sub-run2_sub_b"]
    assert "r1_sub_a_sub" in run_and_those_around("r1_sub_a_sub_sub_b")


@pytest.mark.parametrize("step_id", ["my step", "étape", "a" * 90])
def test_an_inner_run_is_found_under_every_name_a_step_can_have(tmp_path: Path, step_id: str) -> None:
    """More than a run id of a request may hold; a file of such a run is read by its path."""
    between = {"nodes": [{"id": step_id, "type": "sub_workflow", "params": {}}]}
    for run_id, prepared in (("r1", between), (f"r1_sub_{step_id}", workflow())):
        folder = tmp_path / run_id / step_id
        folder.mkdir(parents=True)
        (folder / "sub_workflow_prepared.json").write_text(json.dumps(prepared), encoding="utf-8")

    assert PASSWORD in inner_run_credentials(tmp_path, "r1") & inner_run_credentials(tmp_path, f"r1_sub_{step_id}")


@pytest.mark.parametrize("written", [
    "", "{", "[]", '{"nodes": 5}', '{"nodes": {"a": 3}, "parameters": {"a": 1}}', '{"nodes": [[1]], "parameters": [1]}',
    "[" * 100_000, '{"nodes": [{"id": [], "type": {}, "params": [1]}]}', '{"a": "\\ud800"}',
], ids=range(9))
def test_a_step_that_writes_over_the_workflow_of_another_keeps_no_other_from_being_read(tmp_path: Path, written: str) -> None:
    """Any program of a run can write into its folder."""
    for step_id, text in (("a", written), ("b", json.dumps(workflow()))):
        (tmp_path / "r1" / step_id).mkdir(parents=True)
        (tmp_path / "r1" / step_id / "sub_workflow_prepared.json").write_text(text, encoding="utf-8")

    assert PASSWORD in inner_run_credentials(tmp_path, "r1")
    assert all(inner_run_credentials(tmp_path / "r1", outside) == set() for outside in ("../r1", "..", "", ".", "r3"))


def test_the_keys_of_the_application_come_from_its_settings_and_its_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VARIABLE, VARIABLE_KEY)
    monkeypatch.setenv("DATABASE_URL", "postgresql://ada:iiii-8888@db/x")
    monkeypatch.setenv("PWD", "/work/of/ada")
    monkeypatch.setenv("SOME_NOTE", "password=jjjj-9999")
    manager = SimpleNamespace(get_all=lambda: {"bionodulo.llm.apiKey": "kkkk-1010", "bionodulo.theme": "dark-theme"})

    found = application_credentials(SimpleNamespace(api_secrets={"tool": STORED_KEY}), manager)

    assert {VARIABLE_KEY, "iiii-8888", STORED_KEY, "kkkk-1010"} <= found
    assert not {"/work/of/ada", "jjjj-9999", "dark-theme"} & found
