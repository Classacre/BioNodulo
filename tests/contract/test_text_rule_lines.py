"""Credentials that the text rule finds by lines: a YAML block, a value below its name, "pass" beside a user, and a JSON
text that names a member twice.

Each form is checked in the backend and in the MCP package's copy, with the texts beside it that must stay as they are.
The editor and the website run the same texts against their copies (web/src/test/secretTextLines.test.ts,
__tests__/mcp-text-rule-lines.test.ts there).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from types import ModuleType
from typing import Any

import pytest

from bionodulo.ai.tools import tool_result_for_model
from bionodulo.core.credentials import (
    REDACTED,
    UnknownMaskError,
    masked_pieces,
    read_every_member,
    read_view,
    redact_error_text,
    redact_log_lines,
    redact_tree,
    redact_value_text,
    restore_masked,
)
from tests.contract.test_inline_secret_text import mcp_masking  # noqa: F401
from tests.ai.test_assistant_inline_secret_masking import _context, _params, _read, _workflow, _write

WORD = "aaaa1111"
WORDS = f"two {WORD}"

# SECRET stands for the credential, and for the mask where the text is read.
LINES = (
    # A YAML block.
    "password: |\n  SECRET\nuser: ada",
    "password: >-\n  SECRET\nuser: ada",
    "- password: |\n    SECRET\n  user: ada",
    "- - token: |\n      SECRET\n    user: ada",
    "pass: |\n  SECRET",
    "pwd: >\n  SECRET",
    '"password": |2-  # c\n  SECRET\nuser: ada',
    "DB_PASSWORD: |+\n\n    SECRET\n\nuser: ada",
    "password: |\r\n  SECRET\r\nuser: ada\r\n",
    # The value on the line below its name.
    "api_key:\n  SECRET\nuser: ada",
    'password:\n  "SECRET"\nuser: ada',
    "- password:  # of the reader\n\n    'SECRET'  # old\n\n  user: ada",
    "password:\r\n  SECRET;\r\nuser: ada",
    '"password":\n  "SECRET",',
    '{\n  "user": "ada",\n  "password":\n    "SECRET",\n  "n": 1',
    "pass:\n  SECRET",
    "token:\n  SECRET",
    # "pass" and "pwd" beside a user.
    "user: bob\npass: SECRET",
    "login: bob\npwd: SECRET",
    "USER=bob\nPASS=SECRET",
    "user: bob\nhost: h\npass: SECRET",
    "pass = SECRET;\nuser_name = bob;",
    "pass: \"SECRET\",\nusername: 'bob',",
    "export USER=bob\nexport PASS=SECRET",
    "set USER=bob\r\nset PASS=SECRET\r\n",
    "user: ada\nroles:\n  - a\npass: SECRET  # old",
    "user: ada\n# note\n  # another\npass: SECRET",
    "n: 1\ndb:\n  user: ada\n  pass: SECRET\nm: 2",
    "db:\n  user: ada\n  pool:\n    pass: 12\n  pass: SECRET",
    "- user: ada\n  pass: SECRET\n- user: bob\n  pass: SECRET",
    # As a quoted member.
    "{'user': 'ada', 'pass': 'SECRET'}",
    "{'pwd': 'SECRET'}",
    "{'user': 'ada', 'pass': 'SECRET",
    "curl -d '{\"user\": \"ada\", \"pass\": \"SECRET\"}' https://x",
    r'curl -d "{\"pass\": \"SECRET\", \"user\": \"ada\"}" https://x',
    "$login['pass'] = \"SECRET\";",
    "array('user' => 'ada', 'pass' => 'SECRET')",
    # In a form body.
    "curl -d 'user=a&pass=SECRET' https://x",
    "curl -d 'pass=SECRET&user=a' https://x",
    "pwd=SECRET&user=a",
    "user=a&pass=SECRET",
    # The value in the name's own column, which no indentation sets apart.
    "password:\nSECRET\nuser: ada",
    "api_key:\nSECRET",
    "- password:\n  SECRET\n  user: ada",
)
# The credential of these stands in quotes, and may be two words.
QUOTED = tuple(form for form in LINES if '"SECRET' in form or "'SECRET" in form)
FORMS = [*((form, WORD) for form in LINES), *((form, WORDS) for form in QUOTED)]
# A text whose mask hides more than one word, as it is written and as it reads.
WHOLE = {
    f"password: |\n  {WORD}\n  bbbb2222\nuser: ada": "password: |\n  ***\nuser: ada",
    f"password: >\n\n  {WORD}\n\n    bbbb2222\n\n\nuser: ada": "password: >\n\n  ***\n\n\nuser: ada",
    f"password: |\n  $DB_PASS\n  {WORD}": "password: |\n  ***",
    f"private_key: |\n  -----BEGIN PRIVATE KEY-----\n  {WORD}\n  -----END PRIVATE KEY-----\nuser: ada":
        "private_key: |\n  ***\nuser: ada",
    f"user: ada\npass: {WORD}\n\nuser: bob\npass: 12\npwd: {WORD}": "user: ada\npass: ***\n\nuser: bob\npass: 12\npwd: ***",
    # Without a blank behind the colon nothing tells the next setting from a
    # password with a colon in it (hunter2:extra), so the line is hidden.
    "password:\nother:x": "password:\n***",
}
STAY = (
    # A name that is none, a word that a parser or a schema writes there.
    "secret:\n  secretName: team",
    'def f(token):\n    """Read.\n\n    token:\n        The token to use.\n    """',
    "token:\n    str",
    "Unexpected token:\n    process x {",
    "tokens:\n  x",
    "password:\n  user: ada\n  x: 1",
    "password:\n\nuser: ada",
    "password:\n- a",
    "password:\n  required:",
    "password:\n  false\nuser: ada",
    # A variable or a placeholder where the credential would be.
    "password: |\n  $DB_PASS",
    "password:\n  {{ pw }}",
    "password:\n  ${DB_PASS}\nuser: ada",
    "password:\n  <password>",
    "user: ada\npass: $DB_PASS",
    "export USER=ada\nexport PASS=${DB_PASS}",
    "user=a&pass=$PW",
    "{'user': 'ada', 'pass': '%s'}",
    # "pass" and "pwd" that say something else.
    "pass: 12",
    "tests pass: 12",
    "pass: x",
    "PASS=x",
    "user: ada\npass: 12\nfail: 3",
    "user: ada\npass: yes",
    "user: ada\npass: OK",
    "user: ada\npass: all tests passed",
    "user: ada\npwd: /home/ada",
    "user: ada\npwd: C:\\Users\\ada",
    "pass: |\n  98.5%",
    "pwd:\n  ../data",
    "reads: 1200\npass: 1188\nfail: 12",
    "{'pass': 1200, 'fail': 3}",
    "{'pass': '1200', 'fail': '3'}",
    "{'pwd': '/data'}",
    "pass=12&fail=3",
    "bypass=1&x=2",
    "low/pass=5a&x=2",
    "pass=x y&z",
    "export USER=ada\nexport PASS=12",
    "user: ada\nroles:\n  - a\npass: 12",
    # What ends a block of names.
    "user: ada\n\npass: x",
    "user: ada\nIt works.\npass: x",
    "- user: ada\n- pass: x",
    "db:\n  user: ada\npass: x",
    "user:\npass: x",
    # Data.
    "#CHROM\tPOS\tFILTER\nchr1\t12\tPASS\nchr1\t15\tPASS",
    "gene\ttoken\tcount\nTP53\tATG\t12",
    '{"filter": "a", "filter": "b"}',
    # In the name's own column: an ordinary name above a number, and the next
    # setting of its own, which is no value of the name above it.
    "port:\n8080",
    "password:\nother: x",
    "password:\nOTHER=x",
)
# A JSON text that names a member twice reads *** as a whole when any of its members holds a credential.
TWICE = (
    f'{{"password": "{WORD}", "password": ""}}',
    f'{{"password": "", "user": "ada", "password": "{WORD}"}}',
    f'{{"dsn": "{WORD}", "dsn": ""}}',
    f'[1, {{"a": {{"dsn": {{"x": "{WORD}"}}, "dsn": 1}}}}]',
    f'{{"note": "tool --token {WORD}", "note": "x"}}',
    f'{{"command": ["mysql",\n  "-p{WORD}"], "command": []}}',
    f'{{"body": "{{\\"dsn\\": \\"{WORD}\\"}}", "body": ""}}',
    f'{{"name": "API_KEY", "value": "{WORD}", "value": ""}}',
    f'{{"value": "{WORD}", "value": "", "key": "API_KEY"}}',
    f'{{"name": "API_KEY", "value": "{WORD}", "name": "x"}}',
    f'{{"headers": "X-Api-Key: {WORD}", "headers": ""}}',
    f'{{"p\\u0061ssword": "{WORD}", "password": ""}}',
    f'{{"a\\"b": 1, "a\\"b": {{"dsn": "{WORD}"}}}}',
)
TWICE_STAY = (
    '{"filter": "a", "filter": "b"}',
    '{"password": "", "password": ""}',
    '{"filter": "a:b", "filter": {"filter": "c", "n": ["filter:", {"filter": 1}]}}',
    '[{"filter": "a"}, {"filter": "b"}]',
    '{"a": 1, "a": "\\"b\\": 2", "b": null}',
)


@pytest.fixture(params=["value", "error", "mcp"])
def read(request: pytest.FixtureRequest) -> Callable[[str], str]:
    """The rule as the assistant, a run's error and a host of the MCP package read a text."""
    if request.param == "mcp":
        masking: ModuleType = request.getfixturevalue("mcp_masking")
        return masking.mask_definition
    return redact_value_text if request.param == "value" else redact_error_text


@pytest.mark.parametrize(("form", "secret"), FORMS)
def test_a_form_loses_its_credential_and_nothing_else(form: str, secret: str, read: Callable[[str], str]) -> None:
    shown = read(form.replace("SECRET", secret))
    assert shown == form.replace("SECRET", REDACTED)
    assert read(shown) == shown


@pytest.mark.parametrize(("text", "masked"), WHOLE.items())
def test_a_form_of_several_lines_is_masked_as_a_whole(text: str, masked: str, read: Callable[[str], str]) -> None:
    assert read(text) == masked
    assert read(masked) == masked


@pytest.mark.parametrize("text", STAY)
def test_what_only_looks_like_a_form_stays(text: str, read: Callable[[str], str]) -> None:
    assert read(text) == text


# A JSON text that names a member twice: the parser keeps the last one only


@pytest.mark.parametrize("text", TWICE)
def test_a_json_text_that_names_a_member_twice_is_hidden_as_a_whole(text: str, mcp_masking: ModuleType) -> None:  # noqa: F811
    assert redact_value_text(text) == mcp_masking.mask_definition(text) == REDACTED


@pytest.mark.parametrize("text", TWICE_STAY)
def test_a_json_text_that_names_a_member_twice_and_holds_no_credential_stays(
    text: str, mcp_masking: ModuleType,  # noqa: F811
) -> None:
    assert redact_value_text(text) == mcp_masking.mask_definition(text) == text


def test_a_member_that_is_such_a_text_is_hidden_on_its_own() -> None:
    inner = json.dumps({"dsn": WORD})[:-1] + ', "dsn": ""}'
    assert redact_value_text(json.dumps({"body": inner, "n": 1})) == '{"body": "***", "n": 1}'


def test_headers_that_name_a_member_twice_are_hidden_by_the_name_rule_alone() -> None:
    # The run crate and the picture of a workflow use the name rule only.
    for last in ("", "Bearer x"):
        headers = f'{{"Authorization": "Token {WORD}", "Authorization": "{last}"}}'
        assert redact_tree({"headers": headers}, keep_empty=True) == {"headers": REDACTED}
    plain = '{"Accept": "text/csv", "Accept": "text/plain"}'
    assert redact_tree({"headers": plain}) == {"headers": plain}


def test_every_member_is_read_with_the_name_that_makes_it_a_pair() -> None:
    assert read_every_member('{"a": 1, "b": [{"a": 2}]}') is None
    assert read_every_member('{"a": 1, "a": {"b": 2}}') == [{"a": 1}, {"a": {"b": 2}}]
    pair = '{"value": "x", "name": "dbPassword", "value": "y"}'
    assert read_every_member(pair) == [
        {"name": "dbPassword", "value": "x"}, {"name": "dbPassword"}, {"name": "dbPassword", "value": "y"}]


# A log line that is itself JSON: the joined text of a log is no JSON, so such
# a line only says what it holds when it is read on its own.


@pytest.mark.parametrize("before", [[], ["start"], ["start", "and on"]])
def test_a_log_line_that_is_a_json_object_is_read_member_by_member(before: list[str]) -> None:
    line = f'{{"name":"API_KEY","value":"{WORD}"}}'

    shown = redact_log_lines([*before, line])

    assert shown[: len(before)] == before
    assert WORD not in shown[-1]
    assert json.loads(shown[-1]) == {"name": "API_KEY", "value": REDACTED}


@pytest.mark.parametrize("line", ['{"step":1,"name":"align"}', '[1, 2, 3]', '{"filter": "a", "filter": "b"}'])
def test_a_json_log_line_with_nothing_to_hide_keeps_its_exact_text(line: str) -> None:
    assert redact_log_lines(["start", line]) == ["start", line]


# What a mask stands for


def test_each_line_of_a_masked_block_is_a_piece() -> None:
    text = f"password: |\n  {WORD}\n\n  bbbb2222 b\n  --\nuser: ada"
    assert masked_pieces(text, redact_value_text(text)) == {f"{WORD}\n\n  bbbb2222 b\n  --", WORD, "bbbb2222 b"}


@pytest.mark.parametrize(("text", "quoted"), [
    (f"password: |\n  {WORD}\n  bbbb2222\n", "bbbb2222"),
    (f"user: ada\npass: {WORD}", WORD),
    *((text, WORD) for text in TWICE),
])
def test_a_credential_quoted_on_its_own_in_the_same_answer_is_hidden(text: str, quoted: str) -> None:
    ctx = _context(_workflow(text=text))
    answer = {"log": f"got {quoted} there", "text": text}
    read = tool_result_for_model("read_run_logs", answer, ctx)
    assert read["log"] == "got *** there" and quoted not in json.dumps(read)


# Writing back


BACK = [
    *((form.replace("SECRET", WORD), form.replace("SECRET", REDACTED)) for form in LINES[::3]),
    *WHOLE.items(), *((text, REDACTED) for text in TWICE[::4]),
]


@pytest.mark.parametrize(("text", "shown"), BACK)
def test_the_assistant_keeps_a_text_written_as_read_and_is_refused_a_changed_one(text: str, shown: str) -> None:
    ctx = _context(_workflow(script=text))
    assert _params(_read(ctx), "fetch")["script"] == shown
    assert _write(ctx, "fetch", script=shown, method="PUT")["status"] == "ok"
    assert _params(ctx.workflow, "fetch")["script"] == text
    before = json.loads(json.dumps(ctx.workflow))
    answer = _write(ctx, "fetch", script=f"{shown}\nn: 2", method="GET")
    assert answer["status"] == "error" and "'script'" in answer["error"]
    assert ctx.workflow == before


@pytest.mark.parametrize(("text", "shown"), BACK)
def test_the_mcp_package_keeps_a_text_written_as_read_and_refuses_a_changed_one(
    text: str, shown: str, mcp_masking: ModuleType,  # noqa: F811
) -> None:
    stored = {"nodes": [{"id": "a", "type": "t", "params": {"script": text, "n": 1}}]}
    read = mcp_masking.mask_definition(stored)
    assert read["nodes"][0]["params"]["script"] == shown
    read["nodes"][0]["params"]["n"] = 2
    definition, refused, _ = mcp_masking.restore_definition(read, stored)
    assert refused == [] and definition["nodes"][0]["params"] == {"script": text, "n": 2}
    read["nodes"][0]["params"]["script"] += "\nn: 2"
    assert mcp_masking.restore_definition(read, stored)[1] == ["'script' of node 'a'"]


def test_a_line_changed_beside_a_masked_one_is_refused(mcp_masking: ModuleType) -> None:  # noqa: F811
    text = f"host: h1\nuser: ada\npass: {WORD}"
    changed = "host: h2\nuser: ada\npass: ***"
    ctx = _context(_workflow(script=text))
    assert _write(ctx, "fetch", script=changed)["status"] == "error"
    assert _params(ctx.workflow, "fetch")["script"] == text
    stored = {"nodes": [{"id": "a", "type": "t", "params": {"script": text}}]}
    written = {"nodes": [{"id": "a", "type": "t", "params": {"script": changed}}]}
    assert mcp_masking.restore_definition(written, stored)[1] == ["'script' of node 'a'"]


def test_a_masked_block_that_moves_with_its_node_is_refused_and_copied_alone_is_named(mcp_masking: ModuleType) -> None:  # noqa: F811
    def nodes(**params: str) -> dict[str, Any]:
        return {"nodes": [{"id": name, "type": "t", "params": {"config": text}} for name, text in params.items()]}

    stored, shown = f"password: |\n  {WORD}\nuser: ada", "password: |\n  ***\nuser: ada"
    before = nodes(a=stored)
    assert mcp_masking.restore_definition(nodes(b=shown), before)[1:] == (["'config' of node 'b'"], [])
    definition, *places = mcp_masking.restore_definition(nodes(a=shown, b=shown), before)
    assert places == [[], ["'config' of node 'b'"]] and definition == nodes(a=stored, b=shown)


_WRITTEN_TWICE = '{"Authorization": "***", "Authorization": ""}'


@pytest.mark.parametrize("name", ["headers", "body"])
def test_a_mask_in_a_member_written_twice_is_saved_and_named_where_nothing_is_stored(name: str, mcp_masking: ModuleType) -> None:  # noqa: F811
    assert restore_masked({name: _WRITTEN_TWICE}, {}) == {name: _WRITTEN_TWICE}
    ctx = _context({"nodes": [{"id": "a", "type": "http_request", "params": {"n": 1}}], "edges": []})
    answer = _write(ctx, "a", **{name: _WRITTEN_TWICE})
    assert answer["status"] == "ok" and f"'{name}'" in answer["result"]["warning"]
    assert _params(ctx.workflow, "a")[name] == _WRITTEN_TWICE
    written = {"nodes": [{"id": "a", "type": "t", "params": {name: _WRITTEN_TWICE}}]}
    definition, refused, unset = mcp_masking.restore_definition(written, {})
    assert (definition, refused, unset) == (written, [], [f"'{name}' of node 'a'"])


@pytest.mark.parametrize("name", ["headers", "body"])
@pytest.mark.parametrize(("stored", "written"), [
    pytest.param(f'{{"Authorization": "Token {WORD}"}}', _WRITTEN_TWICE, id="over a text"),
    pytest.param(f'{{"Authorization": "Token {WORD}", "Authorization": ""}}', '{"Authorization": "***"}', id="over a text with two"),
    pytest.param({"Authorization": f"Token {WORD}"}, _WRITTEN_TWICE, id="over an object"),
])
def test_a_mask_in_a_member_written_twice_is_refused_over_a_stored_credential(
    name: str, stored: Any, written: str, mcp_masking: ModuleType,  # noqa: F811
) -> None:
    ctx = _context({"nodes": [{"id": "a", "type": "http_request", "params": {name: stored}}], "edges": []})
    assert _write(ctx, "a", **{name: written})["status"] == "error"
    assert _params(ctx.workflow, "a")[name] == stored
    before, after = ({"nodes": [{"id": "a", "type": "t", "params": {name: value}}]} for value in (stored, written))
    assert mcp_masking.restore_definition(after, before)[1] == [f"'{name}' of node 'a'"]


def test_a_mask_written_as_an_escape_in_a_member_written_twice_takes_no_stored_credential_away() -> None:
    with pytest.raises(UnknownMaskError):
        restore_masked({"headers": '{"Authorization": "\\u002a**", "Authorization": ""}'},
                       {"headers": f'{{"Authorization": "Token {WORD}"}}'})


def test_a_new_node_with_a_mask_in_a_member_written_twice_is_drafted_and_named(monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.ai import tools

    monkeypatch.setattr(tools, "_object_info", lambda ctx, node_type: {"display_name": node_type, "input": {}})
    ctx = _context()
    answer = tools.execute_tool("add_node", {"node_type": "http_request", "params": {"headers": _WRITTEN_TWICE}}, ctx)
    assert answer["status"] == "ok" and "'headers'" in answer["result"]["warning"]
    assert answer["result"]["added_node"]["params"]["headers"] == _WRITTEN_TWICE


def test_a_text_that_names_a_member_twice_is_never_written_anew() -> None:
    plain = '{"filter": "***", "filter": "b"}'
    assert read_view(plain, "body") == plain
    ctx = _context(_workflow(body=plain))
    changed = '{"filter": "***", "filter": "c"}'
    assert _write(ctx, "fetch", body=changed)["status"] == "ok"
    assert _params(ctx.workflow, "fetch")["body"] == changed
