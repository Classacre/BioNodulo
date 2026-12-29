"""What the assistant's model reads of a workflow: a secret is "set" or "empty", never its value.

A person's tokens, passwords, webhook addresses and the credential members of request headers sit in node fields.
Every tool answer that carries workflow or run content goes through the one name rule (``redact_tree``) before the
model reads it, and a value the rule hid is hidden wherever else it appears in that answer. The draft the person
applies is built from the real values: a mask the model writes back means "unchanged".
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.ai import tools as tools_module
from bionodulo.ai.assistant import BIONODULO_SYSTEM_PROMPT, chat_with_tools
from bionodulo.ai.tools import ALL_TOOLS, ToolContext, execute_tool, tool_result_for_model
from bionodulo.core.credentials import REDACTED

BEARER = "SECRET-BEARER-1234567"
BASIC_PASSWORD = "SECRET-BASIC-PW-0001"
HEADER_KEY = "SECRET-HEADER-KEY-456"
QUERY_KEY = "SECRET-QUERY-KEY-789"
WEBHOOK = "https://hooks.slack.com/services/T0AAA/B0BBB/SECRETHOOK789"
SMTP_PASSWORD = "SECRET-SMTP-PW-000"
NESTED_KEY = "sk-nested-SECRET-0042"
PLANTED = (BEARER, BASIC_PASSWORD, HEADER_KEY, QUERY_KEY, WEBHOOK, "SECRETHOOK789", SMTP_PASSWORD, NESTED_KEY)


def _workflow() -> dict[str, Any]:
    return {
        "id": "wf-secrets",
        "name": "Secrets",
        "nodes": [
            {
                "id": "fetch",
                "type": "http_request",
                "params": {
                    "url": "https://api.example.org/v1/items",
                    "auth_mode": "bearer",
                    "bearer_token": BEARER,
                    "username": "",
                    "password": "",
                    "headers": json.dumps({"X-API-Key": HEADER_KEY, "Accept": "application/json"}),
                    "query_params": json.dumps({"api_key": QUERY_KEY, "q": "BRCA1"}),
                },
                "ui": {"title": "Fetch items"},
            },
            {
                "id": "notify",
                "type": "notification",
                "params": {
                    "channel": "slack",
                    "webhook_url": WEBHOOK,
                    "secret_key": "SLACK_TEAM_HOOK",
                    "smtp_password": SMTP_PASSWORD,
                },
            },
            {
                "id": "inner",
                "type": "subgraph",
                "params": {"workflow": {"nodes": [{"id": "llm", "type": "ai_text", "params": {"api_key": NESTED_KEY}}],
                                        "edges": []}},
            },
        ],
        "edges": [],
    }


class _Registry:
    """The two node types the drafts below add, as the catalogue describes them."""

    def object_info(self, node_type: str | None = None) -> Any:
        data = {
            "http_request": {
                "display_name": "HTTP Request",
                "category": "api",
                "input": {"required": {"url": ["STRING", {"default": ""}]},
                          "optional": {"bearer_token": ["STRING", {"default": ""}],
                                       "auth_mode": ["STRING", {"default": "none"}]}},
                "output": ["FILE", "JSON"],
                "output_name": ["response_body", "metadata"],
            },
        }
        return data if node_type is None else data.get(node_type)


def _model(*turns: tuple[str, dict[str, Any]] | str):
    """A model that plays ``turns`` and records every message list it is sent."""
    script = list(turns)
    seen: list[list[dict[str, Any]]] = []

    async def acompletion(**kwargs: Any) -> SimpleNamespace:
        seen.append(json.loads(json.dumps(kwargs["messages"], default=str)))
        step = script.pop(0)
        if isinstance(step, str):
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=step, tool_calls=[]))])
        name, arguments = step
        call = SimpleNamespace(id=f"call_{len(script)}", type="function",
                               function=SimpleNamespace(name=name, arguments=json.dumps(arguments)))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[call]))])

    return acompletion, seen


async def _chat(monkeypatch: pytest.MonkeyPatch, *turns: tuple[str, dict[str, Any]] | str,
                workflow: dict[str, Any] | None = None):
    acompletion, seen = _model(*turns)
    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=acompletion))
    response = await chat_with_tools(
        "Why does my workflow fail?", workflow=workflow or _workflow(), history=[], workflow_id="wf-secrets",
        registry=_Registry(), api_key="sk-test",
    )
    return response, seen


def _tool_messages(seen: list[list[dict[str, Any]]]) -> dict[str, list[Any]]:
    """The tool answers the model was sent, parsed, by tool name, in order."""
    answers: dict[str, list[Any]] = {}
    for message in seen[-1]:
        if message.get("role") == "tool":
            answers.setdefault(message["name"], []).append(json.loads(message["content"]))
    return answers


def _node(workflow: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(node for node in workflow["nodes"] if node["id"] == node_id)


@pytest.mark.asyncio
async def test_the_model_never_reads_a_secret_of_the_workflow_and_sees_which_ones_are_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response, seen = await _chat(
        monkeypatch,
        ("get_workflow_summary", {"full": True}), ("get_workflow_summary", {}),
        ("update_node", {"node_id": "fetch", "params": {"url": "https://api.example.org/v2/items"}}),
        "The address changed.",
    )

    sent = json.dumps(seen)
    for value in PLANTED:
        assert value not in sent, value
    full = _tool_messages(seen)["get_workflow_summary"][0]["result"]["workflow"]
    fetch, notify = _node(full, "fetch")["params"], _node(full, "notify")["params"]
    # Set secrets read as set, empty ones as empty; what is not a secret reads as it is.
    assert fetch["bearer_token"] == REDACTED and fetch["password"] == "" and fetch["username"] == ""
    assert fetch["auth_mode"] == "bearer" and fetch["url"] == "https://api.example.org/v1/items"
    assert json.loads(fetch["headers"]) == {"X-API-Key": REDACTED, "Accept": "application/json"}
    assert json.loads(fetch["query_params"]) == {"api_key": REDACTED, "q": "BRCA1"}
    assert notify["webhook_url"] == REDACTED and notify["smtp_password"] == REDACTED
    # The Notification node's secret_key is the name a stored secret is kept under, not the secret.
    assert notify["secret_key"] == "SLACK_TEAM_HOOK"
    inner = _node(full, "inner")["params"]["workflow"]["nodes"][0]["params"]
    assert inner["api_key"] == REDACTED
    # The draft the person applies holds the real values.
    proposed = response.proposed_workflow
    assert proposed is not None
    assert _node(proposed, "fetch")["params"]["bearer_token"] == BEARER
    assert _node(proposed, "fetch")["params"]["url"] == "https://api.example.org/v2/items"
    assert _node(proposed, "notify")["params"]["webhook_url"] == WEBHOOK


@pytest.mark.asyncio
async def test_an_apply_after_a_masked_read_keeps_every_real_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    # The model copies what it read, masks included, into the fields it edits.
    response, seen = await _chat(
        monkeypatch,
        ("get_workflow_summary", {"full": True}),
        ("update_node", {"node_id": "fetch", "params": {
            "bearer_token": REDACTED, "auth_mode": "bearer",
            "headers": json.dumps({"X-API-Key": REDACTED, "Accept": "text/csv"}),
            "query_params": json.dumps({"api_key": REDACTED, "q": "TP53"}),
        }}),
        ("update_node", {"node_id": "notify", "params": {"webhook_url": REDACTED, "smtp_password": REDACTED,
                                                         "secret_key": "SLACK_TEAM_HOOK"}}),
        ("update_node", {"node_id": "inner", "params": {"workflow": {
            "nodes": [{"id": "llm", "type": "ai_text", "params": {"api_key": REDACTED, "model": "small"}}],
            "edges": []}}}),
        "Done.",
    )

    proposed = response.proposed_workflow
    assert proposed is not None
    fetch, notify = _node(proposed, "fetch")["params"], _node(proposed, "notify")["params"]
    assert fetch["bearer_token"] == BEARER
    assert json.loads(fetch["headers"]) == {"X-API-Key": HEADER_KEY, "Accept": "text/csv"}
    assert json.loads(fetch["query_params"]) == {"api_key": QUERY_KEY, "q": "TP53"}
    assert notify["webhook_url"] == WEBHOOK and notify["smtp_password"] == SMTP_PASSWORD
    assert notify["secret_key"] == "SLACK_TEAM_HOOK"
    inner = _node(proposed, "inner")["params"]["workflow"]["nodes"][0]["params"]
    assert inner == {"api_key": NESTED_KEY, "model": "small"}
    assert REDACTED not in json.dumps(proposed)
    for value in PLANTED:
        assert value not in json.dumps(seen), value


@pytest.mark.asyncio
async def test_a_secret_the_model_is_given_is_written_and_then_read_back_masked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The model writes a new secret only when it passes one (from the person's message); "" clears it."""
    response, seen = await _chat(
        monkeypatch,
        ("update_node", {"node_id": "fetch", "params": {"bearer_token": "NEW-TOKEN-FROM-USER-1", "password": ""}}),
        ("update_node", {"node_id": "notify", "params": {"smtp_password": ""}}),
        ("get_workflow_summary", {"full": True}),
        "Updated.",
    )

    proposed = response.proposed_workflow
    assert proposed is not None
    assert _node(proposed, "fetch")["params"]["bearer_token"] == "NEW-TOKEN-FROM-USER-1"
    assert _node(proposed, "notify")["params"]["smtp_password"] == ""
    # What the model reads afterwards is the draft, masked: the new token is "set", the cleared password "empty".
    answers = _tool_messages(seen)
    draft = answers["get_workflow_summary"][0]["result"]["workflow"]
    assert _node(draft, "fetch")["params"]["bearer_token"] == REDACTED
    assert _node(draft, "notify")["params"]["smtp_password"] == ""
    assert "NEW-TOKEN-FROM-USER-1" not in json.dumps(answers)


def test_a_node_the_model_adds_with_a_copied_mask_keeps_its_default() -> None:
    ctx = ToolContext(workflow={"id": "wf", "nodes": [], "edges": []}, workflow_id="wf", registry=_Registry())
    added = execute_tool("add_node", {"node_type": "http_request", "params": {
        "bearer_token": REDACTED, "auth_mode": "bearer", "url": "https://api.example.org"}}, ctx)
    assert added["status"] == "ok"
    params = ctx.workflow["nodes"][0]["params"]
    assert params == {"url": "https://api.example.org", "bearer_token": "", "auth_mode": "bearer"}


def _queue_with_a_failed_run(tmp_path: Path) -> Any:
    record = {
        "run_id": "run_1", "workflow_id": "wf-secrets", "workflow_name": "Secrets", "status": "failed",
        "workflow": _workflow(),
        "result": {"error": f"POST {WEBHOOK} answered 404",
                   "node_results": {"notify": {"status": "error", "error": "webhook refused",
                                               "inputs": {"webhook_url": WEBHOOK, "message": "done"}}}},
        "node_statuses": [{"node_id": "notify", "status": "error", "error": f"Bearer {BEARER} was refused"}],
    }

    class Queue:
        executor = SimpleNamespace(workspace_dir=tmp_path)

        def list_runs(self) -> list[dict[str, Any]]:
            return []

        def list_history(self) -> list[dict[str, Any]]:
            return [record]

        def get_run(self, run_id: str) -> dict[str, Any] | None:
            return record if run_id == "run_1" else None

        def get_run_events(self, run_id: str, limit: int) -> list[dict[str, Any]]:
            return [{"seq": 1, "type": "node_start", "payload": {"node_id": "fetch", "inputs": {
                "bearer_token": BEARER, "headers": json.dumps({"X-API-Key": HEADER_KEY})}}}]

    log_dir = tmp_path / "runs" / "run_1" / "notify"
    log_dir.mkdir(parents=True)
    (log_dir / "stderr.log").write_text(f"posting to {WEBHOOK}\nusing key {HEADER_KEY}\n", encoding="utf-8")
    return Queue()


@pytest.mark.asyncio
@pytest.mark.parametrize("call", [
    ("get_run_status", {"run_id": "run_1"}),
    ("explain_last_failure", {}),
    ("get_run_events", {"run_id": "run_1"}),
    ("read_run_logs", {"run_id": "run_1"}),
    ("get_run_history", {}),
    ("validate_workflow", {}),
])
async def test_run_records_events_and_logs_reach_the_model_masked(
    call: tuple[str, dict[str, Any]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    queue = _queue_with_a_failed_run(tmp_path)
    acompletion, seen = _model(call, "Here is what failed.")
    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=acompletion))
    monkeypatch.setattr(tools_module, "_validate_workflow", lambda ctx, **kwargs: {
        "valid": False, "errors": [f"notify: webhook_url {WEBHOOK} is not reachable"], "warnings": []})
    await chat_with_tools("What failed?", workflow=_workflow(), history=[], workflow_id="wf-secrets",
                          registry=_Registry(), api_key="sk-test", run_queue=queue)

    answer = _tool_messages(seen)[call[0]][0]
    assert answer["status"] == "ok", answer
    for value in PLANTED:
        assert value not in json.dumps(seen), (call[0], value)


# Every tool of the assistant, what it answers and whether the model reads that answer masked. A tool that only
# describes the node catalogue, the literature, skills or this computer is read as it is: masking a schema by name
# would hide which parameters a node has (``api_key``: ["STRING", ...]).
READ_AS_IS = {
    "list_available_nodes", "get_node_info", "list_flow_control_nodes", "list_workflow_templates",
    "list_environments", "get_system_stats", "search_literature", "get_paper", "citation_lookup", "list_skills",
    "load_skill",
}


def test_every_tool_answer_is_masked_unless_it_only_describes_the_catalogue_literature_or_machine() -> None:
    names = {tool.name for tool in ALL_TOOLS}
    assert READ_AS_IS <= names
    assert tools_module.TOOL_RESULTS_READ_AS_IS == READ_AS_IS
    ctx = ToolContext(workflow=_workflow(), workflow_id="wf-secrets")
    answer = {"status": "ok", "result": {"workflow": _workflow(), "note": f"see {WEBHOOK}",
                                         "inputs": {"api_key": NESTED_KEY}}}
    for name in sorted(names - READ_AS_IS):
        seen = json.dumps(tool_result_for_model(name, answer, ctx))
        for value in PLANTED:
            assert value not in seen, (name, value)
    for name in sorted(READ_AS_IS):
        assert tool_result_for_model(name, answer, ctx) == answer, name


def test_a_schema_a_node_carries_is_read_as_a_schema() -> None:
    workflow = _workflow()
    _node(workflow, "fetch")["node_info"] = {"input": {"optional": {"bearer_token": ["STRING", {"default": ""}]}}}
    ctx = ToolContext(workflow=workflow, workflow_id="wf-secrets")
    seen = tool_result_for_model("get_workflow_summary", {"status": "ok", "result": {"workflow": workflow}}, ctx)
    node = _node(seen["result"]["workflow"], "fetch")
    assert node["node_info"] == {"input": {"optional": {"bearer_token": ["STRING", {"default": ""}]}}}
    assert node["params"]["bearer_token"] == REDACTED


def test_a_short_secret_is_hidden_where_it_is_a_whole_value_and_not_inside_other_words() -> None:
    workflow = {"id": "wf", "nodes": [{"id": "db", "type": "beacon2_gene", "params": {"db_password": "pw1"}}],
                "edges": []}
    ctx = ToolContext(workflow=workflow, workflow_id="wf")
    seen = tool_result_for_model("read_run_logs", {"status": "ok", "result": {
        "log_tail": ["sample pw1x done", "pw1"], "echo": "pw1"}}, ctx)
    assert seen["result"] == {"log_tail": ["sample pw1x done", REDACTED], "echo": REDACTED}


def test_the_system_prompt_tells_the_model_how_masked_secrets_read_and_write() -> None:
    prompt = " ".join(BIONODULO_SYSTEM_PROMPT.split())
    assert "`***`" in prompt and "never see" in prompt
    assert "leave it out or pass `***`" in prompt
