"""A credential inside a larger value (a URL, a request body, a command) never reaches the assistant's model.

The name rule hides what sits under a secret's name; the text rule the backend uses for logs and errors hides what
sits inside an ordinary value. Only the copy the model reads is masked: the draft, the applied workflow and what a run
gets keep the real values, and a masked text the model writes back never replaces the credential it stands for.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.ai.assistant import BIONODULO_SYSTEM_PROMPT, chat_with_tools
from bionodulo.ai.tools import ToolContext, execute_tool, tool_result_for_model
from bionodulo.core.credentials import (
    REDACTED,
    masked_pieces,
    read_view,
    redact_value_text,
    redact_value_tree,
    restore_masked,
)
from tests.support.timing import assert_scales_linearly

URL_PASSWORD = "URLPASS-0123456789"
URL_KEY = "URLQUERY-0123456789"
BODY_PASSWORD = "BODYJSON-0123456789"
COMMAND_TOKEN = "INLINE-CMD-SECRET-0123456789"
EXPORTED_KEY = "ENVTEXT-0123456789"
HEADER_TOKEN = "HEADERTEXT-0123456789"
PLANTED = (URL_PASSWORD, URL_KEY, BODY_PASSWORD, COMMAND_TOKEN, EXPORTED_KEY)

URL = f"https://user:{URL_PASSWORD}@api.example.org/v1/x?api_key={URL_KEY}&q=1"
URL_READ = "https://***@api.example.org/v1/x?***"
BODY = json.dumps({"password": BODY_PASSWORD, "user": "ada"})
COMMAND = f"curl -H 'Authorization: Bearer {COMMAND_TOKEN}' https://x && export API_KEY={EXPORTED_KEY}"
HEADERS = f"X-Custom: Bearer {HEADER_TOKEN}"
PLAIN_QUERY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=nuccore&id=NC_045512.2"
MD5_TEXT = "expected md5 9e107d9d372bb6826bd81d3542a419d6 for reads.fastq.gz"


def _workflow(**params: Any) -> dict[str, Any]:
    return {
        "id": "wf-inline",
        "name": "Inline",
        "description": MD5_TEXT,
        "nodes": [
            {"id": "fetch", "type": "http_request", "params": {"url": URL, "body": BODY, "method": "POST", **params}},
            {"id": "shell", "type": "generic_command", "params": {"command": COMMAND}},
            {"id": "entrez", "type": "http_request", "params": {"url": PLAIN_QUERY}},
        ],
        "edges": [],
    }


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
                workflow: dict[str, Any] | None = None, run_queue: Any = None):
    acompletion, seen = _model(*turns)
    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=acompletion))
    response = await chat_with_tools(
        "Why does my workflow fail?", workflow=workflow or _workflow(), history=[], workflow_id="wf-inline",
        registry=None, api_key="sk-test", run_queue=run_queue,
    )
    return response, seen


def _tool_answers(seen: list[list[dict[str, Any]]]) -> list[Any]:
    return [json.loads(message["content"]) for message in seen[-1] if message.get("role") == "tool"]


def _params(workflow: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(node for node in workflow["nodes"] if node["id"] == node_id)["params"]


def _context(workflow: dict[str, Any] | None = None) -> ToolContext:
    return ToolContext(workflow=workflow or _workflow(), workflow_id="wf-inline")


def _read(ctx: ToolContext) -> dict[str, Any]:
    """The workflow as the model reads it."""
    answer = tool_result_for_model("get_workflow_summary", execute_tool("get_workflow_summary", {"full": True}, ctx), ctx)
    return json.loads(json.dumps(answer))["result"]["workflow"]


def _write(ctx: ToolContext, node_id: str, **params: Any) -> dict[str, Any]:
    return execute_tool("update_node", {"node_id": node_id, "params": params}, ctx)


# What the model reads


@pytest.mark.asyncio
async def test_the_model_reads_a_mask_where_a_credential_stands_inside_a_value(monkeypatch: pytest.MonkeyPatch) -> None:
    response, seen = await _chat(
        monkeypatch,
        ("get_workflow_summary", {"full": True}),
        ("update_node", {"node_id": "fetch", "params": {"method": "PUT"}}),
        "The method changed.",
    )

    for value in PLANTED:
        assert value not in json.dumps(seen), value
    full = _tool_answers(seen)[0]["result"]["workflow"]
    assert _params(full, "fetch")["url"] == URL_READ
    assert json.loads(_params(full, "fetch")["body"]) == {"password": REDACTED, "user": "ada"}
    command = _params(full, "shell")["command"]
    assert "Authorization: ***" in command and "API_KEY=***" in command and command.startswith("curl -H")
    # What a failing request or a wrong file is debugged with stays readable.
    assert _params(full, "entrez")["url"] == PLAIN_QUERY
    assert full["description"] == MD5_TEXT
    # The draft the person applies holds the real values.
    proposed = response.proposed_workflow
    assert proposed is not None
    assert _params(proposed, "fetch") == {"url": URL, "body": BODY, "method": "PUT"}
    assert _params(proposed, "shell") == {"command": COMMAND}


def test_the_applied_workflow_and_the_draft_are_not_masked() -> None:
    ctx = _context()
    _read(ctx)
    for workflow in (ctx.applied_workflow, ctx.workflow):
        assert _params(workflow, "fetch") == {"url": URL, "body": BODY, "method": "POST"}
        assert _params(workflow, "shell") == {"command": COMMAND}


@pytest.mark.asyncio
@pytest.mark.parametrize("value", PLANTED)
async def test_a_credential_quoted_on_its_own_in_a_log_is_hidden(
    value: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    log_dir = tmp_path / "runs" / "run_1" / "fetch"
    log_dir.mkdir(parents=True)
    (log_dir / "stderr.log").write_text(f"the server refused {value} for nuccore\n", encoding="utf-8")
    queue = SimpleNamespace(executor=SimpleNamespace(workspace_dir=tmp_path))
    _, seen = await _chat(monkeypatch, ("read_run_logs", {"run_id": "run_1"}), "It was refused.", run_queue=queue)

    assert value not in json.dumps(seen)
    assert _tool_answers(seen)[0]["result"]["log_tail"] == ["[fetch/stderr] the server refused *** for nuccore"]


def test_the_plain_members_of_a_signed_query_are_not_hidden_elsewhere() -> None:
    url = f"https://api.example.org/x?api_key={URL_KEY}&db=nuccore&q=1"
    ctx = _context(_workflow(url=url))
    answer = {"status": "ok", "result": {"db": "nuccore", "threads": "1", "key": "nothing", "error": f"{URL_KEY} refused"}}
    read = tool_result_for_model("get_run_status", answer, ctx)["result"]
    assert read["db"] == "nuccore" and read["threads"] == "1" and read["error"] == "*** refused"


def test_the_whole_value_under_a_secret_name_also_hides_the_token_inside_it() -> None:
    ctx = _context(_workflow(headers=f"Authorization: Bearer {HEADER_TOKEN}", auth_header=f"Bearer {COMMAND_TOKEN}x"))
    read = tool_result_for_model("get_run_status", {"result": f"{HEADER_TOKEN} and {COMMAND_TOKEN}x"}, ctx)
    assert read["result"] == "*** and ***"


def test_a_credential_in_an_argument_list_is_masked_as_a_list_and_as_json_text() -> None:
    arguments = ["curl", "-u", "alice:LISTPASS-0123456789", "--token", "LISTTOKEN-0123456789", "https://x"]
    masked = ["curl", "-u", "alice:***", "--token", "***", "https://x"]
    ctx = _context(_workflow(arguments=arguments, text=json.dumps(arguments)))
    read = _params(_read(ctx), "fetch")
    assert read["arguments"] == masked and json.loads(read["text"]) == masked
    assert _write(ctx, "fetch", arguments=masked, text=read["text"], method="GET")["status"] == "ok"
    assert _params(ctx.workflow, "fetch")["arguments"] == arguments
    assert _params(ctx.workflow, "fetch")["text"] == json.dumps(arguments)


# The rule


TEXTS = (
    URL, BODY, COMMAND, HEADERS, PLAIN_QUERY, MD5_TEXT, "", "[]", "{", "***", "a *** banner ***",
    json.dumps({"request": BODY, "note": COMMAND}), json.dumps(["curl", "-u", "a:LISTPASS-1"]),
    "git clone https://ghp_0123456789abcdefghij@github.com/x/y", "curl -u 'al:it'\"'\"'s' https://h",
    'api_key = os.environ.get("NCBI_API_KEY")', "export API_KEY=$NCBI_KEY", "user=alice,password=x1,host=db",
    f"Command '['curl', '-u', 'alice:{URL_PASSWORD}', 'https://h']' returned 22",
    "token: 'ab12' password=\"two words 1\"; sshpass -p pw12 ssh h",
)


@pytest.mark.parametrize("text", TEXTS)
def test_masking_a_masked_text_changes_nothing(text: str) -> None:
    once = redact_value_text(text)
    assert redact_value_text(once) == once


@pytest.mark.parametrize("text", [PLAIN_QUERY, MD5_TEXT, '{"user":  "ada", "n": 1.50}', "[1, 2,3]", "plain words", ""])
def test_a_text_without_a_credential_is_returned_as_it_is(text: str) -> None:
    assert redact_value_text(text) == text


def test_the_tree_rule_keeps_keys_other_values_and_schemas() -> None:
    schema = {"input": {"optional": {"url": ["STRING", {"default": URL}]}}}
    value = {"url": URL, "n": 1, "on": True, "none": None, "list": [URL, 2], "node_info": schema}
    assert redact_value_tree(value, schema_keys=frozenset({"node_info"})) == {
        "url": URL_READ, "n": 1, "on": True, "none": None, "list": [URL_READ, 2], "node_info": schema,
    }
    assert value["url"] == URL


def _texts_inside_texts(count: int) -> str:
    text = f"password={BODY_PASSWORD}"
    for _ in range(count):
        text = "[" * 99 + json.dumps(text) + "]" * 99
    return text


def _nested(depth: int) -> str:
    return "[" * depth + f'"password={BODY_PASSWORD}"' + "]" * depth


@pytest.mark.parametrize(("name", "text"), [
    *(pytest.param(name, _nested(depth), id=f"{name}, {depth} levels")
      for name in ("x", "headers") for depth in (100, 101, 400, 1_000, 2_000, 5_000)),
    pytest.param("x", _nested(200_000), id="x, 200000 levels"),
    *(pytest.param(name, _texts_inside_texts(10), id=f"{name}, 10 texts of 99 levels inside each other")
      for name in ("x", "headers")),
])
def test_json_nested_deeper_than_python_can_walk_is_masked_as_text(name: str, text: str) -> None:
    assert BODY_PASSWORD not in redact_value_text(text)
    ctx = _context(_workflow(body="{}", **{name: text}))
    answer = {"r": text, "log": f"the server refused {BODY_PASSWORD}"}
    read = tool_result_for_model("read_run_logs", answer, ctx)
    assert BODY_PASSWORD not in json.dumps(read)
    assert read["log"] == "the server refused ***"


@pytest.mark.parametrize(("original", "pieces"), [
    (URL, {f"user:{URL_PASSWORD}", URL_PASSWORD, f"api_key={URL_KEY}&q=1", URL_KEY}),
    (COMMAND, {f"Bearer {COMMAND_TOKEN}", COMMAND_TOKEN, EXPORTED_KEY}),
    ("https://u:p%40ss@h/x", {"u:p%40ss", "p%40ss", "p@ss"}),
    # The same text around two credentials, and a credential that holds the text after another one.
    ("password=aa1\npassword=bb2\npassword=aa1", {"aa1", "bb2"}),
    ("*** start ***\nAPI_KEY=abc1\n*** end ***", {"abc1"}),
    (MD5_TEXT, set()),
])
def test_the_pieces_a_mask_stands_for(original: str, pieces: set[str]) -> None:
    assert masked_pieces(original, redact_value_text(original)) == pieces


def test_the_pieces_of_a_printed_list_whose_quoting_the_mask_changed_hold_the_password() -> None:
    original = r"""["curl", "-u", "al\u0069ce:LISTPASS-0123456789", "https://h"] failed"""
    masked = redact_value_text(original)
    assert "LISTPASS" not in masked
    assert "LISTPASS-0123456789" in masked_pieces(original, masked)


@pytest.mark.parametrize("name", ["headers", "request"])
def test_the_credential_behind_any_scheme_is_hidden_where_a_log_quotes_it_alone(name: str) -> None:
    ctx = _context(_workflow(**{name: {"Authorization": f"Token {HEADER_TOKEN}"}}))
    answer = {"log": f"the server refused {HEADER_TOKEN}"}
    assert tool_result_for_model("read_run_logs", answer, ctx) == {"log": "the server refused ***"}


def test_a_text_in_quotes_that_a_command_joins_to_a_variable_is_hidden_where_a_log_quotes_it_alone() -> None:
    ctx = _context(_workflow(script=f'mysql -p$PRE"{HEADER_TOKEN}" reads'))
    answer = {"log": f'the server refused "{HEADER_TOKEN}" for reads'}
    assert _params(_read(ctx), "fetch")["script"] == "mysql -p*** reads"
    assert tool_result_for_model("read_run_logs", answer, ctx) == {"log": 'the server refused "***" for reads'}


def test_a_short_value_of_a_cookie_is_not_hidden_elsewhere() -> None:
    script = f'curl -H "Cookie: lang=en; sid={HEADER_TOKEN}" https://x'
    ctx = _context(_workflow(script=script, language="en"))
    read = _params(_read(ctx), "fetch")
    assert read["script"] == 'curl -H "Cookie: lang=***; sid=***" https://x' and read["language"] == "en"
    assert tool_result_for_model("read_run_logs", {"log": f"{HEADER_TOKEN} en"}, ctx) == {"log": "*** en"}


@pytest.mark.parametrize("name", ["x", "headers"])
@pytest.mark.parametrize("count", [2, 11, 14])
def test_a_credential_in_many_json_texts_inside_each_other_is_hidden_and_the_answer_comes(name: str, count: int) -> None:
    ctx = _context(_workflow(**{name: _texts_inside_texts(count)}))
    read = _params(_read(ctx), "fetch")[name]
    assert read == "[" * 99 + f'"{REDACTED}"' + "]" * 99
    answer = tool_result_for_model("read_run_logs", {"log": f"refused {BODY_PASSWORD}"}, ctx)
    assert answer == {"log": "refused ***"}
    assert _write(ctx, "fetch", **{name: read, "method": "PUT"})["status"] == "ok"
    assert _params(ctx.workflow, "fetch")[name] == _texts_inside_texts(count)
    assert _write(ctx, "fetch", **{name: read.replace("[" * 99, "[1," + "[" * 98)})["status"] == "error"


def test_a_code_reference_is_masked_where_it_stands_and_not_hidden_elsewhere() -> None:
    script = 'api_key = os.environ.get("NCBI_API_KEY")\nhome = os.environ.get("HOME")\ncurl --token "${TOKEN_VALUE}" $X'
    read = _params(_read(_context(_workflow(script=script))), "fetch")["script"]
    assert 'home = os.environ.get("HOME")' in read


def test_masking_a_long_script_takes_no_longer_than_its_length_asks() -> None:
    def context_of(lines: int) -> ToolContext:
        script = "\n".join(f"password = tiger-{i:06d}\nx{i} = compute({i}, 'sample_{i}')" for i in range(lines))
        return _context(_workflow(script=script))

    # A character diff of the script and its masked text grows with the square of the length.
    read = assert_scales_linearly(
        lambda ctx: tool_result_for_model("get_run_status", {"error": "tiger-003999 refused"}, ctx),
        context_of, large=4_000,
    )
    assert read == {"error": "*** refused"}


def test_writing_to_a_long_list_takes_no_longer_than_its_length_asks() -> None:
    def write_of(count: int) -> tuple[ToolContext, list[Any]]:
        ctx = _context(_workflow(reads=[{"host": f"h{i}", "password": f"PW{i}-0123456789"} for i in range(count)]))
        return ctx, _params(_read(ctx), "fetch")["reads"]

    def append_and_remove(write: tuple[ToolContext, list[Any]]) -> tuple[str, str]:
        ctx, read = write
        removed = _write(ToolContext(workflow=ctx.workflow, workflow_id="wf-inline"), "fetch", reads=read[1:])
        added = _write(ToolContext(workflow=ctx.workflow, workflow_id="wf-inline"), "fetch", reads=[*read, NEW_HOST])
        return removed["status"], added["status"]

    assert assert_scales_linearly(append_and_remove, write_of, large=1_600) == ("error", "ok")


# What the model writes back


def test_a_masked_url_written_back_as_read_keeps_the_real_one() -> None:
    ctx = _context()
    assert _write(ctx, "fetch", url=_params(_read(ctx), "fetch")["url"])["status"] == "ok"
    assert _params(ctx.workflow, "fetch")["url"] == URL


def test_a_json_body_written_with_one_member_changed_keeps_the_masked_password() -> None:
    ctx = _context()
    assert _write(ctx, "fetch", body=json.dumps({"password": REDACTED, "user": "bob"}))["status"] == "ok"
    assert json.loads(_params(ctx.workflow, "fetch")["body"]) == {"password": BODY_PASSWORD, "user": "bob"}


@pytest.mark.parametrize(("stored", "written"), [(1, True), (0, False), (True, 1), (False, 0)])
@pytest.mark.parametrize("name", ["login", "body", "headers", "logins"])
def test_a_number_changed_to_a_boolean_beside_a_mask_is_saved(name: str, stored: Any, written: Any) -> None:
    def value(password: str, n: Any) -> Any:
        login = {"id": "a", "password": password, "n": n}
        return {"login": login, "logins": [login]}.get(name, json.dumps(login))

    ctx = _context(_workflow(**{name: value(BODY_PASSWORD, stored)}))
    assert _params(_read(ctx), "fetch")[name] == value(REDACTED, stored)
    assert _write(ctx, "fetch", **{name: value(REDACTED, written)})["status"] == "ok"
    assert repr(_params(ctx.workflow, "fetch")[name]) == repr(value(BODY_PASSWORD, written))


def test_a_stored_1_0_written_back_as_1_counts_as_written_as_read() -> None:
    stored = [{"password": f"HOST{name}-0123456789", "n": 1.0} for name in "AB"]
    ctx = _context(_workflow(hosts=stored))
    assert _write(ctx, "fetch", hosts=[{"password": REDACTED, "n": 1}] * 2)["status"] == "ok"
    assert repr(_params(ctx.workflow, "fetch")["hosts"]) == repr(stored)


HOST_A = {"host": "a.org", "password": "HOSTA-0123456789"}
HOST_B = {"host": "b.org", "password": "HOSTB-0123456789"}
READ_A, READ_B = ({**host, "password": REDACTED} for host in (HOST_A, HOST_B))
NEW_HOST = {"host": "c.org"}
PAIR_A = {"name": "api_key", "value": "HOSTA-0123456789"}
PAIR_B = {"name": "db_password", "value": "HOSTB-0123456789"}


@pytest.mark.parametrize(("stored", "changed"), [
    pytest.param([HOST_A, HOST_B], [READ_B], id="first entry removed"),
    pytest.param([HOST_A, HOST_B], [READ_B, READ_A], id="entries reversed"),
    pytest.param([HOST_A, HOST_B], [NEW_HOST, READ_A, READ_B], id="entry inserted in front"),
    pytest.param([HOST_A, HOST_B], [{**READ_A, "host": "c.org"}, READ_B], id="entry changed around its mask"),
    pytest.param({"hosts": [HOST_A, HOST_B]}, {"hosts": [READ_B]}, id="first entry of a list inside removed"),
    pytest.param([{"password": "A-1"}, {"password": "B-2"}], [{"password": REDACTED}], id="one of two that read the same"),
    pytest.param([{"id": "x", **HOST_A}, {"id": "x", **HOST_B}], [{"id": "x", **READ_B}], id="one of two with the same id"),
    pytest.param([{"id": "x", **HOST_A}], [{"id": "y", **READ_A}], id="entry with a new id"),
    pytest.param([{"id": "x", "type": "ftp", **HOST_A}], [{"id": "x", "type": "ssh", **READ_A}], id="entry with a new type"),
    pytest.param([PAIR_A, PAIR_B], [{"name": "api_token", "value": REDACTED}, PAIR_B], id="pair renamed in a list"),
    pytest.param(PAIR_A, {"name": "api_token", "value": REDACTED}, id="pair renamed"),
    pytest.param(["--token", "A-0123456789", "--password", "B-0123456789"],
                 ["--password", REDACTED, "--token", REDACTED], id="options of a command swapped"),
    pytest.param({"password": BODY_PASSWORD, "user": "ada"}, {"passwd": REDACTED, "user": "ada"}, id="masked key renamed"),
    pytest.param({"password": BODY_PASSWORD, "login": {}}, {"login": {"password": REDACTED}}, id="masked key moved"),
    pytest.param({"login": {"password": BODY_PASSWORD}}, {"password": REDACTED}, id="masked key moved out"),
    pytest.param({"password": "", "token": BODY_PASSWORD}, {"password": REDACTED, "token": REDACTED}, id="mask over an empty value"),
    pytest.param([HOST_A], HOST_A | {"password": REDACTED}, id="list made an object"),
    pytest.param({"inner": json.dumps([HOST_A, HOST_B])}, {"inner": json.dumps([READ_B])}, id="JSON text inside the JSON text"),
])
def test_a_json_text_whose_mask_has_no_certain_value_is_refused_and_changes_nothing(stored: Any, changed: Any) -> None:
    ctx = _context(_workflow(body=json.dumps(stored)))
    before = json.loads(json.dumps(ctx.workflow))
    answer = _write(ctx, "fetch", body=json.dumps(changed), method="PUT")
    assert answer["status"] == "error" and "'body'" in answer["error"]
    assert "0123456789" not in answer["error"]
    assert ctx.workflow == before


@pytest.mark.parametrize(("stored", "changed", "expected"), [
    pytest.param([HOST_A, HOST_B], [READ_A, READ_B, NEW_HOST], [HOST_A, HOST_B, NEW_HOST], id="entry added at the end"),
    pytest.param([HOST_A, HOST_B], [READ_A], [HOST_A], id="last entry removed"),
    pytest.param([HOST_A, HOST_B], [NEW_HOST, READ_B], [NEW_HOST, HOST_B], id="entry without a mask replaced"),
    pytest.param([{"id": "a", **HOST_A}, {"id": "b", **HOST_B}],
                 [{"id": "b", **READ_B, "port": 1}, {"id": "a", **READ_A}],
                 [{"id": "b", **HOST_B, "port": 1}, {"id": "a", **HOST_A}], id="entries with an id moved and changed"),
    pytest.param([PAIR_A, PAIR_B], [{**PAIR_B, "value": REDACTED}], [PAIR_B], id="first pair removed"),
    pytest.param({"hosts": [HOST_A, HOST_B], "n": 1}, {"hosts": [READ_A, READ_B], "n": 2},
                 {"hosts": [HOST_A, HOST_B], "n": 2}, id="member next to the list changed"),
    pytest.param({"inner": json.dumps(HOST_A), "n": 1}, {"inner": json.dumps(READ_A), "n": 2},
                 {"inner": json.dumps(HOST_A), "n": 2}, id="member next to a JSON text changed"),
    pytest.param([HOST_A, HOST_B], [HOST_B], [HOST_B], id="new credentials given in clear"),
])
def test_a_json_text_whose_masks_are_certain_keeps_each_credential_with_its_owner(
    stored: Any, changed: Any, expected: Any,
) -> None:
    ctx = _context(_workflow(body=json.dumps(stored)))
    assert _write(ctx, "fetch", body=json.dumps(changed))["status"] == "ok"
    assert json.loads(_params(ctx.workflow, "fetch")["body"]) == expected


READS_LINK = "https://portal.example.org/download?file=S1_R{0}.fastq.gz&token=READS{0}-0123456789"
SAME_VIEW = [READS_LINK.format(1), READS_LINK.format(2)]
SIGNED = [f"https://store.example.org/S1_R{n}.fastq.gz?X-Amz-Signature=SIGNED{n}0123456789" for n in (1, 2)]
JSON_ITEMS = [json.dumps(HOST_A), json.dumps(HOST_B)]
COMMAND_ITEMS = [{"host": f"{name}.org", "cmd": f"login --password HOST{name}-0123456789"} for name in "ab"]
LINK_PAIRS = [{"name": "link", "value": url} for url in SIGNED]
NEW_LINK = "https://zenodo.org/x.fastq.gz"


def _drop_first(read: list[Any]) -> list[Any]:
    return read[1:]


def _reverse(read: list[Any]) -> list[Any]:
    return read[::-1]


@pytest.mark.parametrize(("stored", "edit"), [
    pytest.param(stored, edit, id=f"{name}, {edit.__name__[1:]}")
    for name, stored in {
        "links that read alike": [*SAME_VIEW, SIGNED[0]], "links": SIGNED, "JSON texts": JSON_ITEMS,
        "objects with a command": COMMAND_ITEMS, "objects with a password": [HOST_A, HOST_B],
        "pairs of one name": LINK_PAIRS, "secret pairs of one name": [PAIR_A, {**PAIR_A, "value": "OTHER-0123456789"}, NEW_HOST],
        "objects of one id": [{"id": "x", **HOST_A}, {"id": "x", **HOST_B}],
        "lists": [["a", HOST_A], ["b", HOST_B]],
    }.items() for edit in (_drop_first, _reverse)
] + [
    pytest.param(SAME_VIEW, _drop_first, id="one of two links that read alike"),
    pytest.param([HOST_A, HOST_B], lambda read: [NEW_HOST, *read], id="entry inserted in front"),
    pytest.param([HOST_A, HOST_B], lambda read: [*read, read[0]], id="entry written twice"),
    pytest.param([HOST_A, HOST_B], lambda read: [{**read[0], "host": "c.org"}, read[1]], id="entry changed around its mask"),
    pytest.param([HOST_A], lambda read: [*read, {"host": "c.org", "password": REDACTED}], id="new entry with a mask"),
    pytest.param([{**HOST_A, "host": REDACTED}, HOST_B], _drop_first, id="entry removed where the person wrote asterisks"),
    pytest.param([PAIR_A, PAIR_B], lambda read: [{**read[0], "name": "api_token"}, read[1]], id="pair renamed"),
    pytest.param([{"id": "x", **HOST_A}], lambda read: [{**read[0], "id": "y"}], id="entry with a new id"),
    pytest.param(["login", "--token", "sk-0123456789abcdefgh"], lambda read: ["login", "--password", read[2]],
                 id="option of a command changed"),
])
@pytest.mark.parametrize("inside", [False, True], ids=["list", "list inside an object"])
def test_a_list_whose_mask_has_no_certain_entry_is_refused_and_changes_nothing(stored: Any, edit: Any, inside: bool) -> None:
    ctx = _context(_workflow(reads={"items": stored} if inside else stored))
    before = json.loads(json.dumps(ctx.workflow))
    read = _params(_read(ctx), "fetch")["reads"]
    changed = {"items": edit(read["items"])} if inside else edit(read)
    answer = _write(ctx, "fetch", reads=changed, method="PUT")
    assert answer["status"] == "error" and "'reads'" in answer["error"]
    assert "0123456789" not in answer["error"]
    assert ctx.workflow == before


@pytest.mark.parametrize("stored", [
    SAME_VIEW, SIGNED, JSON_ITEMS, COMMAND_ITEMS, [HOST_A, HOST_B], LINK_PAIRS, [PAIR_A, {**PAIR_A, "value": "OTHER-0123456789"}],
    [{"id": "x", **HOST_A}, {"id": "x", **HOST_B}], [{"key": "X-Api-Key", "value": "HOSTA-0123456789"}, NEW_HOST],
])
def test_a_list_written_back_as_read_keeps_every_entry(stored: list[Any]) -> None:
    ctx = _context(_workflow(reads=stored, nested={"items": stored, "n": 1}))
    read = _params(_read(ctx), "fetch")
    assert "0123456789" not in json.dumps(read["reads"])
    assert _write(ctx, "fetch", reads=read["reads"], nested={**read["nested"], "n": 2})["status"] == "ok"
    assert _params(ctx.workflow, "fetch")["reads"] == stored
    assert _params(ctx.workflow, "fetch")["nested"] == {"items": stored, "n": 2}


@pytest.mark.parametrize(("stored", "edit", "expected"), [
    pytest.param(SIGNED, lambda read: [*read, NEW_LINK], [*SIGNED, NEW_LINK], id="link added at the end"),
    pytest.param(SIGNED, lambda read: [NEW_LINK, read[1]], [NEW_LINK, SIGNED[1]], id="link replaced"),
    pytest.param(SAME_VIEW, lambda read: [NEW_LINK], [NEW_LINK], id="new list"),
    pytest.param([HOST_A, HOST_B], lambda read: [*read, NEW_HOST], [HOST_A, HOST_B, NEW_HOST], id="object added at the end"),
    pytest.param([HOST_A], lambda read: [{**read[0], "port": 1}], [{**HOST_A, "port": 1}], id="the only object changed"),
    pytest.param([PAIR_A, PAIR_B], _reverse, [PAIR_B, PAIR_A], id="pairs with their own names moved"),
    pytest.param([{"id": "a", **HOST_A}, {"id": "b", **HOST_B}], lambda read: [{**read[1], "port": 1}],
                 [{"id": "b", **HOST_B, "port": 1}], id="objects with an id removed and changed"),
])
def test_a_changed_list_keeps_the_credentials_that_are_certain(stored: Any, edit: Any, expected: Any) -> None:
    ctx = _context(_workflow(reads=stored))
    assert _write(ctx, "fetch", reads=edit(_params(_read(ctx), "fetch")["reads"]))["status"] == "ok"
    assert _params(ctx.workflow, "fetch")["reads"] == expected


ENTRY_SHAPES = (
    lambda n, secret: f"https://portal.example.org/download?file={n}&token={secret}",
    lambda n, secret: f"https://h{n}.example.org/?token={secret}",
    lambda n, secret: json.dumps({"host": f"h{n}", "password": secret}),
    lambda n, secret: {"host": f"h{n}", "password": secret},
    lambda n, secret: {"host": f"h{n}", "cmd": f"login --password {secret}"},
    lambda n, secret: {"id": f"i{n}", "host": f"h{n}", "password": secret},
    lambda n, secret: {"id": "same", "host": f"h{n}", "password": secret},
    lambda n, secret: {"name": f"token_{n}", "value": secret},
    lambda n, secret: {"name": "api_key", "value": secret},
    lambda n, secret: {"name": "link", "value": f"https://h{n}.example.org/?token={secret}"},
    lambda n, secret: [f"h{n}", {"password": secret}],
    lambda n, secret: {"host": f"h{n}", "cmd": f'curl -H "Authorization: Token {secret}" https://h{n}'},
    lambda n, secret: {"host": f"h{n}", "cmd": f"docker login -u ada -p {secret} h{n}"},
    lambda n, secret: f"mysql -h h{n} -p{secret} reads",
    lambda n, secret: f'curl -d "{{\\"password\\": \\"{secret}\\"}}" https://h{n}',
    lambda n, secret: f"Cookie: sid={secret}; host=h{n}host",
    lambda n, secret: f"psql postgresql://ada:p@{secret}@h{n}/reads",
    lambda n, secret: {"host": f"h{n}", "config": f"user: ada\npass: {secret}"},
    lambda n, secret: f"host: h{n}\npassword: |\n  {secret}",
    lambda n, secret: f"export USER=ada\nexport PASS={secret}\nexport HOST=h{n}",
    lambda n, secret: f"api_key:\n  {secret}\nhost: h{n}",
    lambda n, secret: {"host": f"h{n}", "body": f'{{"password": "{secret}", "password": ""}}'},
    lambda n, secret: f"INFO mysql -h h{n} -p{secret} reads",
)
# Nothing but the credential tells these entries apart.
ALIKE_SHAPES = (
    lambda n, secret: f"--key={secret}",
    lambda n, secret: {"arg": secret, "n": 1},
    lambda n, secret: {"name": "X-Auth", "value": secret},
    lambda n, secret: f"Authorization: Token {secret}",
    lambda n, secret: {"cmd": f"mysql -p{secret}"},
    lambda n, secret: f"password: |\n  {secret}",
)
QUOTED = "hunter2hunter2"


def _credential(rng: random.Random, n: int) -> str:
    """The entry's own credential, one that another parameter holds too, or asterisks the person typed."""
    return rng.choice((f"sk-SECRET{n}-0123456789abcdef",) * 2 + (QUOTED, REDACTED))


def _with_port(entry: Any) -> Any:
    if isinstance(entry, dict):
        return {**entry, "port": 1}
    if isinstance(entry, list):
        return [*entry, 1]
    return json.dumps(_with_port(json.loads(entry))) if entry.startswith("{") else f"{entry}&port=1"


def _without_typed_asterisks(value: Any) -> Any:
    """``value`` without the members that are asterisks: a mask that stands for nothing is left out, and no credential."""
    if isinstance(value, dict):
        return {name: _without_typed_asterisks(item) for name, item in value.items() if item != REDACTED}
    return [_without_typed_asterisks(item) for item in value] if isinstance(value, list) else value


@pytest.mark.parametrize("as_text", [False, True], ids=["list", "JSON text"])
@pytest.mark.parametrize("seed", range(4))
def test_no_random_edit_of_a_list_gives_an_entry_the_credential_of_another(seed: int, as_text: bool) -> None:
    rng = random.Random(seed)
    accepted = 0
    for _ in range(300):
        pool = rng.choice((ENTRY_SHAPES, ALIKE_SHAPES))
        shapes = [rng.choice(pool)] * 4 if rng.random() < 0.7 else rng.choices(pool, k=4)
        stored = [shape(n, _credential(rng, n)) for n, shape in enumerate(shapes[:rng.choice((1, 2, 2, 3, 4))])]
        params = {"reads": json.dumps(stored) if as_text else stored, "password": QUOTED}
        ctx = _context({"nodes": [{"id": "fetch", "type": "http_request", "params": params}], "edges": []})
        read = _params(_read(ctx), "fetch")["reads"]
        read = json.loads(read) if as_text else read
        assert "SECRET" not in json.dumps(read) and QUOTED not in json.dumps(read)
        # Each entry as the model writes it, with the value it had before.
        entries = list(zip(read, stored, strict=True))
        changes = ("remove", "remove", "remove", "reverse", "insert", "append", "duplicate", "swap", "edit")
        for change in rng.choices(changes, k=rng.choice((1, 1, 2, 3))):
            place = rng.randrange(len(entries) + 1)
            if change == "reverse":
                entries.reverse()
            elif change == "swap" and len(entries) > 1:
                first, second = rng.sample(range(len(entries)), 2)
                entries[first], entries[second] = entries[second], entries[first]
            elif change in ("insert", "append"):
                entries.insert(place if change == "insert" else len(entries), ("new", "new"))
            elif place < len(entries):
                entry = entries.pop(place) if change != "duplicate" else entries[place]
                if change != "remove":
                    entries.insert(place, entry if change == "duplicate" else (_with_port(entry[0]), _with_port(entry[1])))
        written = [entry[0] for entry in entries]
        # Entries that read the same and changed places: nobody can tell, and the list stays as it was.
        expected = stored if written == read else [entry[1] for entry in entries]
        before = json.loads(json.dumps(ctx.workflow))
        if _write(ctx, "fetch", reads=json.dumps(written) if as_text else written)["status"] == "ok":
            accepted += 1
            kept = _params(ctx.workflow, "fetch")["reads"]
            kept = json.loads(kept) if as_text else kept
            assert _without_typed_asterisks(kept) == _without_typed_asterisks(expected), (stored, written)
        else:
            assert ctx.workflow == before and written != read
    assert accepted > 50


@pytest.mark.parametrize(("node_id", "params", "named"), [
    ("fetch", {"url": "https://***@api.example.org/v2/x?***"}, "url"),
    ("fetch", {"url": f"https://user:{URL_PASSWORD}@api.example.org/v1/x?***"}, "url"),
    ("fetch", {"method": "PUT", "url": "***"}, "url"),
    ("shell", {"command": "curl -H 'Authorization: ***' https://y && export API_KEY=***"}, "command"),
    ("fetch", {"body": "{\"password\": \"***\", "}, "body"),
    ("fetch", {"bearer_token": "Bearer ***"}, "bearer_token"),
    ("fetch", {"headers": "***\nAccept: text/plain"}, "headers"),
    ("fetch", {"nested": {"steps": [{"url": "https://***@other.example.org/"}]}}, "nested"),
])
def test_a_changed_value_that_still_holds_a_mask_is_refused_and_changes_nothing(
    node_id: str, params: dict[str, Any], named: str,
) -> None:
    ctx = _context(_workflow(bearer_token="NAMED-0123456789", headers=f"Authorization: Bearer {HEADER_TOKEN}",
                             nested={"steps": [{"url": URL}]}))
    before = json.loads(json.dumps(ctx.workflow))
    answer = _write(ctx, node_id, **params)
    assert answer["status"] == "error"
    assert f"'{named}'" in answer["error"] and "exactly as you read it" in answer["error"]
    assert "'method'" not in answer["error"]
    assert ctx.workflow == before
    for value in PLANTED:
        assert value not in answer["error"]


@pytest.mark.parametrize("url", ["https://api.example.org/v3", "https://bob:NEW-0123456789@api.example.org/"])
def test_a_new_value_without_a_mask_is_stored_as_given(url: str) -> None:
    ctx = _context()
    assert _write(ctx, "fetch", url=url)["status"] == "ok"
    assert _params(ctx.workflow, "fetch")["url"] == url


def test_all_parameters_written_back_as_read_with_another_one_changed_keep_every_credential() -> None:
    stored = {"headers": HEADERS, "command": COMMAND, "extra_headers": json.dumps({"X-Custom": f"Bearer {HEADER_TOKEN}"})}
    ctx = _context(_workflow(**stored))
    read = _params(_read(ctx), "fetch")
    assert read["headers"] == "X-Custom: ***"
    assert _write(ctx, "fetch", **{**read, "method": "PATCH"})["status"] == "ok"
    assert _params(ctx.workflow, "fetch") == {"url": URL, "body": BODY, "method": "PATCH", **stored}


def test_a_text_masked_because_it_quotes_a_credential_kept_elsewhere_is_kept_or_refused_never_overwritten() -> None:
    note = f"ask Ada for {URL_PASSWORD} first"
    ctx = _context(_workflow(note=note, username="pw1", password="pw1"))
    read = _params(_read(ctx), "fetch")
    assert read["note"] == "ask Ada for *** first" and read["username"] == REDACTED
    assert _write(ctx, "fetch", note=read["note"], username=read["username"])["status"] == "ok"
    assert _params(ctx.workflow, "fetch")["note"] == note and _params(ctx.workflow, "fetch")["username"] == "pw1"
    assert _write(ctx, "fetch", note="ask Bob for *** first")["status"] == "error"
    assert _params(ctx.workflow, "fetch")["note"] == note


def test_a_list_masked_because_it_quotes_a_credential_kept_elsewhere_is_kept_or_refused() -> None:
    steps = [{"note": f"uses {URL_PASSWORD}"}, HOST_A]
    ctx = _context(_workflow(steps=steps))
    read = _params(_read(ctx), "fetch")["steps"]
    assert read == [{"note": "uses ***"}, READ_A]
    assert _write(ctx, "fetch", steps=read)["status"] == "ok"
    assert _params(ctx.workflow, "fetch")["steps"] == steps
    assert _write(ctx, "fetch", steps=[*read, NEW_HOST])["status"] == "error"
    assert _params(ctx.workflow, "fetch")["steps"] == steps


SHAPED_KEY = "sk-ABCDEFGHIJ0123456789abcd"
ALIKE = {
    "options": [f"--key={SHAPED_KEY}", f"--key={BODY_PASSWORD}"],
    "objects": [{"arg": SHAPED_KEY, "n": 1}, {"arg": BODY_PASSWORD, "n": 1}],
    "options, one typed": ["--key=***", f"--key={BODY_PASSWORD}"],
    "objects, one typed": [{"arg": "***", "n": 1}, {"arg": BODY_PASSWORD, "n": 1}],
    "objects, one with another credential": [{"arg": BODY_PASSWORD, "n": 1}, {"arg": "x", "password": "OTHER-0123456789"}],
}


@pytest.mark.parametrize("as_text", [False, True], ids=["list", "JSON text"])
@pytest.mark.parametrize("stored", ALIKE.values(), ids=ALIKE)
def test_entries_that_quote_a_credential_kept_elsewhere_are_kept_or_refused(stored: list[Any], as_text: bool) -> None:
    ctx = _context(_workflow(x=json.dumps(stored) if as_text else stored, password=BODY_PASSWORD))
    before = json.loads(json.dumps(ctx.workflow))
    read = _params(_read(ctx), "fetch")["x"]
    assert BODY_PASSWORD not in json.dumps(read) and SHAPED_KEY not in json.dumps(read)
    entries = json.loads(read) if as_text else read
    for changed in (entries[1:], entries[:1], [*entries, NEW_HOST]):
        answer = _write(ctx, "fetch", x=json.dumps(changed) if as_text else changed, method="PUT")
        assert answer["status"] == "error" and "'x'" in answer["error"]
        assert ctx.workflow == before
    assert _write(ctx, "fetch", x=read)["status"] == "ok"
    assert ctx.workflow == before


def test_a_list_read_before_the_quoted_credential_was_replaced_is_still_kept_or_refused() -> None:
    stored = ALIKE["options"]
    ctx = _context(_workflow(x=stored, password=""))
    assert _write(ctx, "fetch", password=BODY_PASSWORD)["status"] == "ok"
    read = _params(_read(ctx), "fetch")["x"]
    assert read == ["--key=***", "--key=***"]
    assert _write(ctx, "fetch", password="OTHER-0123456789")["status"] == "ok"
    assert _write(ctx, "fetch", x=read[1:])["status"] == "error"
    assert _write(ctx, "fetch", x=read)["status"] == "ok"
    assert _params(ctx.workflow, "fetch")["x"] == stored


def test_asterisks_the_person_wrote_do_not_stop_an_edit() -> None:
    script = "echo '*** start ***'\nexport API_KEY=abc-0123456789\nrun --threads 4"
    ctx = _context(_workflow(script=script, title="*** draft ***"))
    changed = "echo '*** start ***'\nrun --threads 8"
    assert _write(ctx, "fetch", script=changed, title="*** final ***")["status"] == "ok"
    assert _params(ctx.workflow, "fetch")["script"] == changed
    assert _params(ctx.workflow, "fetch")["title"] == "*** final ***"


def test_restoring_reads_a_copied_text_before_anything_else() -> None:
    for key, stored in (("url", URL), ("headers", HEADERS), ("body", BODY), ("password", "x"), ("q", COMMAND)):
        view = read_view(stored, key)
        assert REDACTED in view
        assert restore_masked({key: view}, {key: stored}) == {key: stored}, key
    assert read_view("", "password") == "" and read_view(None, "password") is None


def test_the_system_prompt_says_how_a_mask_inside_a_value_is_written() -> None:
    prompt = " ".join(BIONODULO_SYSTEM_PROMPT.split())
    assert "inside a URL, a request body or a command" in prompt
    assert "still holds `***` is refused" in prompt
