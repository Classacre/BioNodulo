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
from bionodulo.execution.known_credentials import application_credentials, run_credentials
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore
from tests.support.executor_doubles import execution_settings
from tests.support.printing_step import (
    OPTIONS,
    PARAMETER,
    PASSWORD,
    REGISTRY,
    SECRETS,
    STORED_KEY,
    VARIABLE,
    VARIABLE_KEY,
    PrintingStep,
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
    assert run_credentials({"nodes": nodes, "parameters": [{"name": "x", "required": True}]}, OPTIONS) >= {PASSWORD, PARAMETER}


def test_the_keys_of_the_application_come_from_its_settings_and_its_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VARIABLE, VARIABLE_KEY)
    monkeypatch.setenv("DATABASE_URL", "postgresql://ada:iiii-8888@db/x")
    monkeypatch.setenv("PWD", "/work/of/ada")
    monkeypatch.setenv("SOME_NOTE", "password=jjjj-9999")
    manager = SimpleNamespace(get_all=lambda: {"bionodulo.llm.apiKey": "kkkk-1010", "bionodulo.theme": "dark-theme"})

    found = application_credentials(SimpleNamespace(api_secrets={"tool": STORED_KEY}), manager)

    assert {VARIABLE_KEY, "iiii-8888", STORED_KEY, "kkkk-1010"} <= found
    assert not {"/work/of/ada", "jjjj-9999", "dark-theme"} & found
