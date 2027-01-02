from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from bionodulo.ai.assistant import chat_with_tools
from bionodulo.ai.hosted import HOSTED_MODEL, HOSTED_PROVIDER, hosted_api_base
from bionodulo.ai.tools import ALL_TOOLS, ToolContext, execute_tool
from tests.support.builtin_registry import shared_builtin_registry


class DummyRegistry:
    def object_info(self, node_type: str | None = None):
        data = {
            "input_fastq": {
                "display_name": "Input FASTQ",
                "category": "Input",
                "description": "FASTQ input",
                "input_types": {"required": {}, "optional": {"path": {"type": "STRING", "default": ""}}},
                "return_types": ["FASTQ"],
                "return_names": ["fastq"],
            },
            "fastqc": {
                "display_name": "FastQC",
                "category": "QC",
                "description": "Quality control",
                "input_types": {"required": {"fastq": {"type": "FASTQ"}}},
                "return_types": ["HTML"],
                "return_names": ["report"],
                "requires_external_tools": ["fastqc"],
            },
        }
        return data if node_type is None else data.get(node_type)


def test_ai_graph_tools_preserve_workflow_id_and_validate_edges():
    ctx = ToolContext(
        workflow={"id": "wf-local", "nodes": [], "edges": []},
        workflow_id="wf-local",
        registry=DummyRegistry(),
    )

    first = execute_tool("add_node", {"node_type": "input_fastq"}, ctx)
    second = execute_tool("add_node", {"node_type": "fastqc"}, ctx)
    nodes = ctx.workflow["nodes"]
    edge = execute_tool(
        "add_edge",
        {
            "from_node": nodes[0]["id"],
            "from_output": "fastq",
            "to_node": nodes[1]["id"],
            "to_input": "fastq",
        },
        ctx,
    )

    assert first["status"] == "ok"
    assert second["status"] == "ok"
    assert edge["status"] == "ok"
    assert ctx.workflow["id"] == "wf-local"
    assert len(ctx.workflow["edges"]) == 1


def test_ai_graph_tools_reject_unknown_slots():
    ctx = ToolContext(
        workflow={"id": "wf-local", "nodes": [], "edges": []},
        workflow_id="wf-local",
        registry=DummyRegistry(),
    )
    execute_tool("add_node", {"node_type": "input_fastq"}, ctx)
    execute_tool("add_node", {"node_type": "fastqc"}, ctx)
    nodes = ctx.workflow["nodes"]

    result = execute_tool(
        "add_edge",
        {
            "from_node": nodes[0]["id"],
            "from_output": "not_a_real_output",
            "to_node": nodes[1]["id"],
            "to_input": "fastq",
        },
        ctx,
    )

    assert result["status"] == "error"
    assert "not_a_real_output" in result["error"]


@pytest.mark.asyncio
async def test_ai_chat_uses_litellm_native_tool_calls(monkeypatch):
    calls = []
    live_steps = []

    async def fake_acompletion(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="",
                            tool_calls=[
                                SimpleNamespace(
                                    id="call_1",
                                    type="function",
                                    function=SimpleNamespace(
                                        name="get_workflow_summary",
                                        arguments="{}",
                                    ),
                                )
                            ],
                        )
                    )
                ]
            )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="The workflow is empty.", tool_calls=[]))]
        )

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_acompletion))

    response = await chat_with_tools(
        "What is on the canvas?",
        workflow={"id": "wf-local", "nodes": [], "edges": []},
        history=[],
        workflow_id="wf-local",
        registry=DummyRegistry(),
        api_key="sk-test",
        on_step=live_steps.append,
    )

    assert calls[0]["tools"]
    assert "tool_choice" in calls[0]
    assert any(step.type == "tool_call" and step.name == "get_workflow_summary" for step in response.steps)
    assert response.reply == "The workflow is empty."
    assert [step.type for step in live_steps] == [step.type for step in response.steps]
    tool_call = next(step for step in live_steps if step.type == "tool_call")
    tool_result = next(step for step in live_steps if step.type == "tool_result")
    assert tool_call.id == tool_result.id == "call_1"
    assert tool_call.status == "running" and tool_result.status == "completed"
    assert tool_result.duration_ms is not None


@pytest.mark.asyncio
async def test_ai_chat_reports_malformed_tool_arguments_without_running_tool(monkeypatch):
    calls = []

    async def fake_acompletion(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
                content="", tool_calls=[SimpleNamespace(id="bad_args", type="function", function=SimpleNamespace(
                    name="get_workflow_summary", arguments="{bad json"
                ))],
            ))])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Please retry.", tool_calls=[]))])

    async def forbidden_tool(*args, **kwargs):
        raise AssertionError("Malformed tool arguments must not execute")

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_acompletion))
    monkeypatch.setattr("bionodulo.ai.assistant.aexecute_tool", forbidden_tool)
    response = await chat_with_tools("check", workflow=None, history=[], api_key="sk-test")

    result = next(step for step in response.steps if step.type == "tool_result")
    assert result.id == "bad_args"
    assert result.status == "error"
    assert "valid JSON" in result.result["error"]
    assert response.reply == "Please retry."


@pytest.mark.asyncio
@pytest.mark.parametrize(("model", "headers"), [
    (HOSTED_MODEL, {}), ("bionodulo-private-claude-opus", {"X-Team-Id": "team-1"}),
])
async def test_hosted_model_label_has_explicit_litellm_provider(monkeypatch, model, headers):
    import litellm

    captured = {}

    async def fake_acompletion(**kwargs):
        captured.update(kwargs)
        # Resolve the opaque model exactly as LiteLLM does before making any
        # network request. Without the explicit provider, this raises.
        assert litellm.get_llm_provider(
            kwargs["model"], custom_llm_provider=kwargs.get("custom_llm_provider")
        )[1] == "openai"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ready", tool_calls=[]))])

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    response = await chat_with_tools(
        "hello", workflow=None, history=[], provider=HOSTED_PROVIDER,
        model=model, api_key="signed-in-user-token", api_base=hosted_api_base(), extra_headers=headers,
    )
    assert response.reply == "ready"
    assert captured["model"] == f"openai/{model}"
    assert captured.get("extra_headers", {}) == headers
    assert captured["custom_llm_provider"] == "openai"
    assert captured["api_base"] == hosted_api_base()


# --- Run and workspace tool tests (no live LLM required) -------------------
# Queueing a run, explaining a failure and the debug loop are covered in
# tests/ai/test_run_tools.py; the code-tool switch in tests/ai/test_tool_gating.py.

from bionodulo.ai.tools import aexecute_tool  # noqa: E402


def test_read_run_logs_tool_returns_tail(tmp_path):
    node_dir = tmp_path / "runs" / "r1" / "nodeA"
    node_dir.mkdir(parents=True)
    (node_dir / "stdout.log").write_text("line one\nline two\n")
    (node_dir / "stderr.log").write_text("boom: something failed\n")
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    result = execute_tool("read_run_logs", {"run_id": "r1"}, ctx)

    assert result["status"] == "ok"
    tail = result["result"]["log_tail"]
    assert any("line two" in line for line in tail)
    assert any("boom" in line for line in tail)


@pytest.mark.asyncio
async def test_get_run_history_tool_reads_queue():
    queue = SimpleNamespace(
        list_history=lambda: [
            {"run_id": "r2", "workflow_name": "Second", "status": "failed"},
            {"run_id": "r1", "workflow_name": "First", "status": "completed"},
        ]
    )
    ctx = ToolContext(workflow={}, run_queue=queue)

    result = await aexecute_tool("get_run_history", {"limit": 5}, ctx)

    assert result["status"] == "ok"
    assert result["result"]["runs"][0] == {"run_id": "r2", "name": "Second", "status": "failed"}
    assert result["result"]["count"] == 2


def test_workflow_summary_includes_the_full_graph_only_on_request():
    workflow = {"id": "wf", "name": "Demo", "nodes": [{"id": "n1", "type": "fastqc", "params": {"threads": 4}}],
                "edges": []}
    ctx = ToolContext(workflow=workflow, registry=DummyRegistry())

    summary = execute_tool("get_workflow_summary", {}, ctx)["result"]
    full = execute_tool("get_workflow_summary", {"full": True}, ctx)["result"]

    assert summary["node_count"] == 1 and "workflow" not in summary
    assert full["workflow"]["nodes"][0]["params"] == {"threads": 4}


def test_read_workspace_file_tool_is_traversal_safe(tmp_path):
    (tmp_path / "data.txt").write_text("payload-here")
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    ok = execute_tool("read_workspace_file", {"path": "data.txt"}, ctx)
    assert ok["status"] == "ok"
    assert "payload-here" in ok["result"]["content"]

    escape = execute_tool("read_workspace_file", {"path": "../../../etc/passwd"}, ctx)
    assert escape["status"] == "error"


def _wired_ctx(target_type: str) -> ToolContext:
    """Two file inputs, the first linked into `target`, with the shipped catalogue."""
    return ToolContext(
        workflow={
            "id": "wf-gather",
            "nodes": [
                {"id": "one", "type": "input_file", "position": [0, 0], "params": {}},
                {"id": "two", "type": "input_file", "position": [0, 200], "params": {}},
                {"id": "target", "type": target_type, "position": [300, 0], "params": {}},
            ],
            "edges": [],
        },
        workflow_id="wf-gather",
        registry=shared_builtin_registry(),
    )


def _add_link(ctx: ToolContext, source: str, target_input: str) -> dict:
    return execute_tool(
        "add_edge", {"from_node": source, "from_output": "file", "to_node": "target", "to_input": target_input}, ctx
    )


def test_an_input_that_gathers_takes_a_second_link_after_the_first():
    ctx = _wired_ctx("multiqc")

    assert _add_link(ctx, "one", "reports")["status"] == "ok"
    second = _add_link(ctx, "two", "reports")

    assert second["status"] == "ok", second
    assert [edge["from"]["node"] for edge in ctx.workflow["edges"]] == ["one", "two"]

    again = _add_link(ctx, "one", "reports")
    assert again["status"] == "error"
    assert again["error"] == "That edge already exists"
    assert len(ctx.workflow["edges"]) == 2


def test_an_input_for_one_value_still_refuses_a_second_link():
    ctx = _wired_ctx("data_validator")

    assert _add_link(ctx, "one", "input")["status"] == "ok"
    second = _add_link(ctx, "two", "input")

    assert second["status"] == "error"
    assert second["error"] == "Input 'input' on node 'target' is already connected"
    assert len(ctx.workflow["edges"]) == 1


def test_without_node_classes_a_second_link_is_refused_as_before():
    ctx = _wired_ctx("multiqc")
    ctx.registry = None

    assert _add_link(ctx, "one", "reports")["status"] == "ok"

    assert _add_link(ctx, "two", "reports")["error"] == "Input 'reports' on node 'target' is already connected"


def test_the_assistant_is_told_which_inputs_take_several_links():
    description = next(tool for tool in ALL_TOOLS if tool.name == "add_edge").description

    assert "takes several links" in description
    assert "in the order they were added" in description
