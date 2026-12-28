"""A ``***`` the assistant writes where it stands for no stored credential is refused or named, never lost in silence.

A model reads a credential as ``***``. An edit that would lose the stored one is refused and changes nothing; any other
edit is saved, and a ``***`` nothing is stored for is named in the answer's warning. A run whose password field holds
only ``***`` is refused with the field named.
"""

from __future__ import annotations

import copy
import json
import random
import re
import string
from pathlib import Path
from typing import Any

import pytest

from bionodulo.ai import tools as tools_module
from bionodulo.ai.assistant import BIONODULO_SYSTEM_PROMPT, _truncate_tool_payload
from bionodulo.ai.tools import ToolContext, execute_tool, tool_result_for_model
from bionodulo.core.credentials import REDACTED, has_unknown_mask, is_only_a_mask, masked_lines
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.validation import ValidationResult, validate_for_run, validate_workflow
from tests.support.timing import assert_scales_linearly

SECRET = "STORED-0123456789"
URL = f"https://user:{SECRET}@h.org/x"
URL_READ = "https://***@h.org/x"
ROOT = Path(__file__).resolve().parents[2]


class _Registry:
    """One node type to add, as the catalogue describes it."""

    def object_info(self, node_type: str | None = None) -> Any:
        info = {"http_request": {"display_name": "HTTP Request", "input": {
            "required": {"url": ["STRING", {"default": ""}]}, "optional": {"api_key": ["STRING", {"default": ""}]}}}}
        return info if node_type is None else info.get(node_type)


def _context(params: dict[str, Any] | None = None, **fields: Any) -> ToolContext:
    workflow = {
        "id": "wf", "name": "Reads", "description": "",
        "nodes": [{"id": "n", "type": "http_request", "params": {"url": URL, **(params or {})}}], "edges": [], **fields,
    }
    return ToolContext(workflow=workflow, workflow_id="wf", registry=_Registry())


def _call(ctx: ToolContext, tool: str, **arguments: Any) -> dict[str, Any]:
    """A tool's answer as the model reads it."""
    answer = tool_result_for_model(tool, execute_tool(tool, arguments, ctx), ctx)
    return json.loads(json.dumps(answer))


def _read(ctx: ToolContext) -> dict[str, Any]:
    return _call(ctx, "get_workflow_summary", full=True)["result"]["workflow"]


def _write(ctx: ToolContext, **params: Any) -> dict[str, Any]:
    return _call(ctx, "update_node", node_id="n", params=params)


def _params(ctx: ToolContext) -> dict[str, Any]:
    return ctx.workflow["nodes"][0]["params"]


def _warning(answer: dict[str, Any]) -> str | None:
    assert answer["status"] == "ok", answer
    return answer["result"].get("warning")


HEADERS = {"X-API-Key": SECRET, "Accept": "a"}
PAIRS = [{"name": "X-API-Key", "value": SECRET}]
LOGIN = {"password": SECRET, "u": 1}


# Refused: the stored credential would be lost


@pytest.mark.parametrize(("name", "stored", "written"), [
    pytest.param("headers", HEADERS, {"X-Other-Key": "***", "Accept": "a"}, id="header renamed"),
    pytest.param("headers", json.dumps(HEADERS), json.dumps({"X-Other-Key": "***", "Accept": "a"}),
                 id="header renamed in JSON text"),
    pytest.param("headers", json.dumps(PAIRS), json.dumps([{"name": "X-Other-Key", "value": "***"}]),
                 id="pair renamed in JSON text"),
    pytest.param("headers", json.dumps([{"id": "a", **PAIRS[0]}]), json.dumps([{"id": "b", **PAIRS[0], "value": "***"}]),
                 id="pair with a new id in JSON text"),
    pytest.param("x", [{"host": "a", "password": SECRET}], {"0": {"host": "a", "password": "***"}}, id="list made an object"),
    pytest.param("headers", PAIRS, {"X-API-Key": "***"}, id="list of headers made an object"),
    pytest.param("headers", HEADERS, json.dumps({"X-API-Key": "***", "Accept": "b"}), id="headers made JSON text"),
    pytest.param("headers", json.dumps(HEADERS), {"X-API-Key": "***", "Accept": "b"}, id="JSON text made headers"),
    pytest.param("body", json.dumps(LOGIN), {"password": "***", "u": 2}, id="body made an object"),
    pytest.param("x", LOGIN, {"passwd": "***", "u": 1}, id="member renamed"),
    pytest.param("x", {"name": "api_key", "value": SECRET}, {"name": "db_password", "value": "***"}, id="pair renamed"),
    pytest.param("headers", PAIRS, [{"name": "X-Other-Key", "value": "***"}], id="pair renamed in a list"),
])
def test_an_edit_that_would_lose_a_credential_is_refused_and_changes_nothing(name: str, stored: Any, written: Any) -> None:
    ctx = _context({name: stored})
    read = _read(ctx)["nodes"][0]["params"][name]
    before = copy.deepcopy(ctx.workflow)
    answer = _write(ctx, **{name: written, "method": "PUT"})
    assert answer["status"] == "error" and f"'{name}' of node 'n'" in answer["error"]
    assert SECRET not in json.dumps(answer) and "exactly as you read it" in answer["error"]
    assert ctx.workflow == before
    # The way out the text names.
    assert _warning(_write(ctx, **{name: read, "method": "PUT"})) is None
    assert _params(ctx)[name] == stored


@pytest.mark.parametrize("field", ["name", "description"])
def test_a_name_or_description_that_quotes_a_credential_never_gets_asterisks_in_its_place(field: str) -> None:
    text = f"log in at {URL} first"
    ctx = _context(**{field: text})
    read = _read(ctx)[field]
    assert read == f"log in at {URL_READ} first"
    before = copy.deepcopy(ctx.workflow)
    for changed in (read + " please", "***"):
        answer = _call(ctx, f"set_workflow_{field}", **{field: changed})
        assert answer["status"] == "error" and f"The {field} was not changed" in answer["error"]
        assert SECRET not in json.dumps(answer)
        assert ctx.workflow == before
    assert _warning(_call(ctx, f"set_workflow_{field}", **{field: read})) is None
    assert ctx.workflow == before
    assert _warning(_call(ctx, f"set_workflow_{field}", **{field: "New text"})) is None
    assert ctx.workflow[field] == "New text"


def test_a_description_that_quotes_a_credential_kept_elsewhere_is_kept_or_refused() -> None:
    ctx = _context(description=f"the key is {SECRET}")
    read = _read(ctx)["description"]
    assert read == "the key is ***"
    assert _call(ctx, "set_workflow_description", description="the new key is ***")["status"] == "error"
    assert _warning(_call(ctx, "set_workflow_description", description=read)) is None
    assert ctx.workflow["description"] == f"the key is {SECRET}"


# Saved, with a warning that names the place


@pytest.mark.parametrize(("stored", "name", "written", "kept"), [
    pytest.param({}, "link", URL_READ, URL_READ, id="address copied to another parameter"),
    pytest.param({}, "password", "***", None, id="password on a node without one"),
    pytest.param({"password": ""}, "password", "***", "", id="password over an empty one"),
    pytest.param({"headers": ""}, "headers", '{"X-API-Key": "***"}', "{}", id="header over an empty text"),
    pytest.param({"headers": '{"Accept": "a"}'}, "headers", '{"X-API-Key": "***", "Accept": "a"}', '{"Accept": "a"}',
                 id="header added where nothing is hidden"),
    pytest.param({"headers": {}}, "headers", "***", {}, id="all headers over none"),
    pytest.param({"x": "a"}, "x", "*** b ***", "*** b ***", id="asterisks as text"),
    pytest.param({}, "x", {"name": "api_key", "value": "***"}, {"name": "api_key"}, id="new pair"),
])
def test_a_mask_nothing_is_stored_for_is_named_in_the_warning(
    stored: dict[str, Any], name: str, written: Any, kept: Any,
) -> None:
    ctx = _context(stored)
    _read(ctx)
    answer = _write(ctx, **{name: written, "method": "PUT"})
    warning = _warning(answer)
    assert warning is not None and f"'{name}' of node 'n' has no value" in warning and "'method'" not in warning
    assert _params(ctx).get(name) == kept
    assert _params(ctx)["url"] == URL and _params(ctx)["method"] == "PUT"


@pytest.mark.parametrize("field", ["name", "description"])
def test_asterisks_in_a_name_or_description_that_hides_nothing_are_saved_and_named(field: str) -> None:
    ctx = _context()
    answer = _call(ctx, f"set_workflow_{field}", **{field: f"see {URL_READ}"})
    assert f"'{field}' of the workflow has no value" in str(_warning(answer))
    assert ctx.workflow[field] == f"see {URL_READ}"


def test_a_copied_node_and_a_copied_note_name_what_they_lack() -> None:
    ctx = _context({"api_key": SECRET})
    read = _read(ctx)["nodes"][0]["params"]
    answer = _call(ctx, "add_node", node_type="http_request", params={**read, "method": "GET"})
    added = ctx.workflow["nodes"][1]
    assert f"'url' and 'api_key' of node '{added['id']}' has no value" in str(_warning(answer))
    assert added["params"] == {"url": URL_READ, "api_key": "", "method": "GET"}

    answer = _call(ctx, "add_note", text=f"log in at {URL_READ}")
    assert f"'text' of node '{ctx.workflow['nodes'][2]['id']}'" in str(_warning(answer))
    assert _warning(_call(ctx, "add_note", text="plain")) is None
    assert _warning(_call(ctx, "add_node", node_type="http_request", params={"url": "https://h.org"})) is None


def test_the_warning_survives_a_workflow_long_enough_to_be_cut() -> None:
    ctx = _context({"script": "echo reads\n" * 20_000})
    for tool, arguments in (
        ("update_node", {"node_id": "n", "params": {"link": URL_READ}}),
        ("add_node", {"node_type": "http_request", "params": {"api_key": "***"}}),
        ("add_note", {"text": "***"}), ("set_workflow_name", {"name": "***"}),
        ("set_workflow_description", {"description": "***"}),
    ):
        payload = json.dumps(_call(ctx, tool, **arguments))
        cut = _truncate_tool_payload(payload)
        assert len(cut) < len(payload) and "has no value where you wrote ***" in cut, tool


# Saved without a warning


@pytest.mark.parametrize(("stored", "written", "expected"), [
    pytest.param(HEADERS, {"X-API-Key": "***", "Accept": "b"}, {**HEADERS, "Accept": "b"}, id="object"),
    pytest.param(json.dumps(HEADERS), json.dumps({"X-API-Key": "***", "Accept": "b"}), json.dumps({**HEADERS, "Accept": "b"}),
                 id="JSON text"),
    pytest.param(json.dumps(PAIRS), json.dumps([{**PAIRS[0], "value": "***"}, {"name": "b", "value": "1"}]),
                 json.dumps([*PAIRS, {"name": "b", "value": "1"}]), id="pair added"),
    pytest.param(HEADERS, "***", HEADERS, id="all headers"),
    pytest.param('{"Accept": "a"}', "***", '{"Accept": "a"}', id="all headers that hide nothing"),
    pytest.param(HEADERS, {"Accept": "b"}, {"Accept": "b"}, id="header removed"),
])
def test_a_mask_with_a_certain_value_is_restored_without_a_word(stored: Any, written: Any, expected: Any) -> None:
    ctx = _context({"headers": stored})
    assert _warning(_write(ctx, headers=written)) is None
    assert _params(ctx)["headers"] == expected


@pytest.mark.parametrize("as_text", [False, True], ids=["list", "JSON text"])
@pytest.mark.parametrize(("stored", "place", "changed"), [
    ([{"name": "X-API-Key", "value": "***"}, {"name": "b", "value": "1"}], 1, {"name": "b", "value": "2"}),
    (["***", "a: b"], 1, "a: c"),
    ([{"id": "a", "password": "***"}, {"id": "b", "n": 1}], 1, {"id": "b", "n": 2}),
])
def test_asterisks_the_person_typed_stay_when_another_entry_changes(
    stored: list[Any], place: int, changed: Any, as_text: bool,
) -> None:
    ctx = _context({"headers": json.dumps(stored) if as_text else stored})
    written = [*stored]
    written[place] = changed
    answer = _write(ctx, headers=json.dumps(written) if as_text else written)
    assert answer["status"] == "ok"
    kept = _params(ctx)["headers"]
    assert (json.loads(kept) if as_text else kept) == written


# Random edits

ENTRY = "SECRET{0}-0123456789"


def _shapes(rng: random.Random, n: int) -> Any:
    secret = [ENTRY.format(f"{n}{letter}") for letter in "ab"]
    return rng.choice((
        {"X-API-Key": secret[0], "Accept": "a"},
        [{"name": "X-API-Key", "value": secret[0]}, {"name": "Accept", "value": "a"}],
        [{"id": "1", "name": "token", "value": secret[0]}, {"id": "2", "name": "b", "value": "c"}],
        [{"host": "a", "password": secret[0]}, {"host": "b", "password": secret[1]}],
        f"https://u:{secret[0]}@h{n}.org/x", "plain", "",
        {"X-API-Key": "***", "Accept": "a"},
        [{"name": "X-API-Key", "value": "***"}, {"name": "b", "value": "1"}],
    ))


def _edited(rng: random.Random, value: Any) -> Any:
    """One edit a model could make of a value it read."""
    value = copy.deepcopy(value)
    text = isinstance(value, str) and value[:1] in ("{", "[")
    parsed = json.loads(value) if text else value
    edit = rng.choice(("as read", "rename", "add", "wrap", "other form", "to object", "new id", "new name", "add mask", "mask"))
    entry = rng.choice(parsed) if isinstance(parsed, list) and parsed else None
    if edit == "mask":
        return REDACTED
    if edit == "wrap":
        parsed = [parsed]
    elif edit == "other form":
        return parsed if text else json.dumps(parsed)
    elif edit == "to object" and isinstance(parsed, list):
        parsed = {str(index): item for index, item in enumerate(parsed)}
    elif edit == "rename" and isinstance(parsed, dict):
        name = rng.choice(list(parsed))
        parsed = {f"{key}-token" if key == name else key: item for key, item in parsed.items()}
    elif edit == "new id" and isinstance(entry, dict):
        entry["id"] = "9"
    elif edit == "new name" and isinstance(entry, dict):
        entry["name"] = "other_key"
    elif edit in ("add", "add mask"):
        added = REDACTED if edit == "add mask" else "1"
        if isinstance(parsed, dict):
            parsed["added_token" if edit == "add mask" else "added"] = added
        elif isinstance(parsed, list):
            parsed.append({"name": "added_token" if edit == "add mask" else "added", "value": added})
        else:
            parsed = f"{parsed} {added}"
    return json.dumps(parsed) if text else parsed


def _credentials_and_masks(value: Any) -> int:
    return len(re.findall(r"SECRET\d+[ab]-|\*\*\*", json.dumps(value)))


@pytest.mark.parametrize("seed", range(4))
def test_no_random_edit_loses_a_mask_in_silence(seed: int) -> None:
    rng = random.Random(seed)
    outcomes = {"refused": 0, "warned": 0, "saved": 0}
    for _ in range(250):
        params = {name: _shapes(rng, n) for n, name in enumerate(("headers", "x", "query_params"))}
        params = {name: json.dumps(value) if not isinstance(value, str) and rng.random() < 0.5 else value
                  for name, value in params.items()}
        ctx = _context(params)
        read = _read(ctx)["nodes"][0]["params"]
        assert "SECRET" not in json.dumps(read)
        source, target = rng.choice(list(params)), rng.choice((*params, "other"))
        if rng.random() < 0.7:
            target = source
        written = _edited(rng, read[source])
        before = copy.deepcopy(ctx.workflow)
        answer = _write(ctx, **{target: written})
        assert "SECRET" not in json.dumps(answer)
        if answer["status"] == "error":
            outcomes["refused"] += 1
            assert ctx.workflow == before and f"'{target}'" in answer["error"]
        elif _warning(answer) is not None:
            outcomes["warned"] += 1
            assert f"'{target}' of node 'n'" in str(_warning(answer))
        else:
            outcomes["saved"] += 1
            stored = _params(ctx)[target]
            if written == REDACTED and stored == params.get(target):
                continue
            assert _credentials_and_masks(stored) >= _credentials_and_masks(written), (params, target, written, stored)
        others = [name for name in params if name != target]
        assert [_params(ctx)[name] for name in others] == [params[name] for name in others]
    assert min(outcomes.values()) > 20, outcomes


# The rule itself


@pytest.mark.parametrize(("written", "restored", "stored", "unknown"), [
    ("plain", None, None, False),
    ({"a": "b"}, None, None, False),
    ("***", None, None, True),
    ("***", "", "", True),
    ("***", "x", "x", False),
    ("***", HEADERS, HEADERS, False),
    ("a ***", "a ***", "a ***", False),
    ("a ***", "a ***", "a", True),
    ("***\n***", "***\n***", "***", True),
    ({"a": {"password": "***"}, "b": 1}, {"a": {}, "b": 1}, {"a": {}}, True),
    ({"password": "***", "gone": "plain"}, {"password": "x"}, {"password": "x"}, False),
    (["***", "a"], ["a"], [], True),
    (["***"], {"0": "x"}, {"0": "x"}, True),
    ('{"password": "***"}', "{}", "", True),
    ('{"password": "***", "n": 2}', '{"password": "x", "n": 2}', '{"password": "x", "n": 1}', False),
    ('{"password": "***"}', '["x"]', '["x"]', True),
])
def test_when_a_mask_got_no_stored_value(written: Any, restored: Any, stored: Any, unknown: bool) -> None:
    assert has_unknown_mask(written, restored, stored) is unknown


def test_the_lines_with_a_mask_are_counted_wherever_they_stand() -> None:
    value = {"a": "x\n***\ny ***", "b": ["***", {"c": "***"}], "d": 1}
    assert masked_lines(value) == {"***": 3, "y ***": 1}
    assert masked_lines(value, ("x",)) == {"x": 1}


def test_the_system_prompt_says_that_a_mask_has_its_value_only_where_it_was_read() -> None:
    prompt = " ".join(BIONODULO_SYSTEM_PROMPT.split())
    assert "has its value only where you read it" in prompt and "carries a warning" in prompt


# Hiding many secrets


def _passwords(count: int) -> list[str]:
    rng = random.Random(5)
    return ["".join(rng.choices(string.ascii_letters + string.digits, k=16)) for _ in range(count)]


def test_hiding_thousands_of_different_secrets_takes_no_longer_than_the_text_asks() -> None:
    def script_of(count: int) -> ToolContext:
        return _context({"script": "\n".join(f"password = {word}" for word in _passwords(count))})

    read = assert_scales_linearly(
        lambda ctx: tool_result_for_model("get_workflow_summary", execute_tool("get_workflow_summary", {"full": True}, ctx), ctx),
        script_of, large=8_000,
    )
    assert read["result"]["workflow"]["nodes"][0]["params"]["script"] == "\n".join(["password = ***"] * 8_000)


def test_the_table_and_the_expression_hide_the_same(monkeypatch: pytest.MonkeyPatch) -> None:
    rng = random.Random(3)
    monkeypatch.setattr(tools_module, "_FEW_SECRETS", 0)
    for _ in range(300):
        # Few letters and shared starts: secrets that overlap, contain each other or begin with the same 8 characters.
        secrets = {"".join(rng.choices("ab", k=rng.choice((3, 8, 9, 12, 20)))) for _ in range(rng.randrange(1, 9))}
        secrets |= {"commonst" + "".join(rng.choices("ab", k=rng.randrange(6))) for _ in range(rng.randrange(4))}
        text = "".join(rng.choice((*secrets, "a", "b", "common", " ", "st")) for _ in range(rng.randrange(40)))
        long = sorted((secret for secret in secrets if len(secret) >= 8), key=len, reverse=True)
        expected = re.sub("|".join(map(re.escape, long)), REDACTED, text) if long else text
        if text in secrets:
            expected = REDACTED
        assert tools_module._hide_values({"t": [text]}, secrets) == {"t": [expected]}, (secrets, text)


def test_the_applied_workflow_is_read_for_its_secrets_once_a_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _context({"api_key": SECRET})
    collected: list[Any] = []
    collect = tools_module._secret_values
    monkeypatch.setattr(tools_module, "_secret_values", lambda workflow: collected.append(workflow) or collect(workflow))
    for _ in range(3):
        assert tool_result_for_model("read_run_logs", {"log": f"refused {SECRET}"}, ctx) == {"log": "refused ***"}
    assert [workflow is ctx.applied_workflow for workflow in collected] == [True]
    # A draft that differs is read again for each answer, since the next tool may change it.
    execute_tool("update_node", {"node_id": "n", "params": {"api_key": "DRAFTED-0123456789"}}, ctx)
    answer = tool_result_for_model("read_run_logs", {"log": f"{SECRET} DRAFTED-0123456789"}, ctx)
    assert answer == {"log": "*** ***"}


# A run whose credential field holds only asterisks


@pytest.mark.parametrize(("name", "value"), [
    ("password", "***"), ("api_key", "***"), ("headers", "***"), ("query_params", "***"),
    ("headers", {"X-API-Key": "***", "Accept": "a"}), ("headers", '{"Authorization": "***"}'),
    ("query_params", '{"api_key": "***", "q": "1"}'),
    ("headers", [{"name": "X-API-Key", "value": "***"}]), ("env", [{"name": "API_KEY", "value": "***"}]),
    ("x", {"key": "api_key", "value": "***"}),
    ("url", "https://***@h.org/x"), ("url", "https://h.org/x?***"), ("url", "https://***@h.org/x?***#top"),
    ("link", "postgresql://***@h1/a,postgresql://***@h2/b"), ("url", " https://***@h.org/x "),
])
def test_a_credential_field_that_holds_only_a_mask(name: str, value: Any) -> None:
    assert is_only_a_mask(value, name)


@pytest.mark.parametrize(("name", "value"), [
    ("message", "***"), ("script", "echo '*** start ***'"), ("command", "curl https://***@h.org/x"),
    ("password", ""), ("password", None), ("password", "a***"), ("password", True), ("token_count", "***"),
    ("headers", {"Accept": "***"}), ("headers", "X-Note: ***"), ("headers", ""), ("headers", []),
    ("x", {"name": "title", "value": "***"}), ("url", "https://h.org/x?q=***"), ("url", "https://h.org/***"),
    ("url", "https://h.org/x"), ("note", "see https://***@h.org/x"), ("x", ["***"]), ("n", 3),
])
def test_asterisks_that_are_no_credential(name: str, value: Any) -> None:
    assert not is_only_a_mask(value, name)


@pytest.fixture
def registry(builtin_registry: NodeRegistry) -> NodeRegistry:
    return builtin_registry


def _http(params: dict[str, Any] | None = None, **fields: Any) -> dict[str, Any]:
    return {"id": "n", "type": "http_request", "params": {"url": "https://h.org", **(params or {})}, **fields}


def _validated(registry: NodeRegistry, *nodes: dict[str, Any], edges: list[Any] | None = None) -> ValidationResult:
    return validate_workflow({"nodes": list(nodes), "edges": edges or []}, registry)


@pytest.mark.parametrize(("params", "name"), [
    ({"url": "https://***@h.org"}, "url"), ({"bearer_token": "***"}, "bearer_token"),
    ({"headers": '{"X-API-Key": "***"}'}, "headers"),
])
def test_validation_names_the_field_that_holds_only_a_mask(
    params: dict[str, Any], name: str, registry: NodeRegistry,
) -> None:
    result = _validated(registry, _http(params))
    assert not result.valid
    assert result.node_errors == {"n": [{
        "code": "missing_required_value", "input": name,
        "message": f"Node 'n' (http_request): '{name}' holds *** where a credential belongs. Enter the real value: "
                   "a run would send the asterisks.",
    }]}


def test_validation_judges_the_value_a_run_uses(registry: NodeRegistry) -> None:
    masked = {"url": "https://***@h.org"}
    assert not _validated(registry, _http(masked)).valid
    for flag in ("muted", "bypassed"):
        assert _validated(registry, _http(masked, ui={flag: True})).valid
    # The values importers write under inputs come before the params.
    assert not _validated(registry, _http(inputs={"url": {"value": "https://***@h.org"}})).valid
    assert not _validated(registry, _http(inputs={"url": "https://***@h.org"})).valid
    assert _validated(registry, _http(masked, inputs={"url": {"value": "https://h.org"}})).valid
    # A value the node does not read is not sent.
    assert _validated(registry, _http({"no_such_input": "https://***@h.org"})).valid
    note = {"id": "m", "type": "note", "params": {"text": "https://***@h.org"}}
    assert _validated(registry, _http(), note).valid
    source = {"id": "s", "type": "text_input", "params": {"text": "https://h.org"}}
    link = [{"id": "e", "from": {"node": "s", "output": "text"}, "to": {"node": "n", "input": "url"}}]
    linked = _validated(registry, source, _http(masked), edges=link)
    assert not [error for errors in linked.node_errors.values() for error in errors if "***" in error["message"]]


def test_a_node_without_required_inputs_is_judged_too() -> None:
    class Upload:
        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"optional": {"api_key": ("STRING", {"default": ""})}}

    own = NodeRegistry.create_isolated()
    node = {"id": "n", "type": "upload", "_node_class": Upload, "params": {"api_key": "***"}}
    messages = _validated(own, node).node_errors["n"]
    assert [error["input"] for error in messages if error["code"] == "missing_required_value"] == ["api_key"]


def _subgraph(inner: dict[str, Any], **params: Any) -> dict[str, Any]:
    port = {"name": "address", "innerNodeId": "n", "innerSlot": "url", "type": "STRING"}
    return {"id": "sub", "type": "subgraph", "params": {
        "workflow": {"nodes": [inner], "edges": []}, "input_ports": [port], "output_ports": [], **params}}


def test_a_node_in_a_subgraph_is_judged_unless_its_port_is_fed(registry: NodeRegistry) -> None:
    masked = _http({"url": "https://***@h.org"})
    unfed = _validated(registry, _subgraph(masked))
    assert ["'url' holds ***" in error["message"] and error["message"].startswith("Subgraph 'sub': Node 'n'")
            for error in unfed.node_errors["sub"]] == [True]
    # The port's own value, from a link or from the subgraph node, takes the place of the inner one.
    assert _validated(registry, _subgraph(masked, address="https://h.org")).valid
    source = {"id": "s", "type": "text_input", "params": {"text": "https://h.org"}}
    link = [{"id": "e", "from": {"node": "s", "output": "text"}, "to": {"node": "sub", "input": "address"}}]
    linked = _validated(registry, source, _subgraph(masked), edges=link)
    assert not [error for error in linked.node_errors.get("sub", []) if "***" in error["message"]]
    # Nothing inside a subgraph that does not run is sent, at any depth.
    for flag in ("muted", "bypassed"):
        assert _validated(registry, {**_subgraph(masked), "ui": {flag: True}}).valid
        around = _subgraph(masked)
        around["params"]["workflow"] = {"nodes": [{**_subgraph(masked), "id": "n"}], "edges": []}
        assert not _validated(registry, around).valid
        assert _validated(registry, {**around, "ui": {flag: True}}).valid
    # Another input of the same inner node is not fed by it.
    other = _validated(registry, _subgraph(_http({"bearer_token": "***"}), address="https://h.org"))
    assert "'bearer_token' holds ***" in other.node_errors["sub"][0]["message"]
    given = _validated(registry, _subgraph(_http(), address="https://***@h.org"))
    assert given.node_errors["sub"][0]["input"] == "address"


def test_a_port_that_feeds_the_port_of_a_subgraph_inside_feeds_the_step_there(registry: NodeRegistry) -> None:
    def two_levels(inner: dict[str, Any], **params: Any) -> dict[str, Any]:
        port = {"name": "outer", "innerNodeId": "sub", "innerSlot": "address", "type": "STRING"}
        return {**_subgraph(inner, input_ports=[port], **params), "id": "top"}

    masked = _subgraph(_http({"url": "https://***@h.org"}))
    assert _validated(registry, two_levels(masked, outer="https://h.org")).valid
    source = {"id": "s", "type": "text_input", "params": {"text": "https://h.org"}}
    link = [{"id": "e", "from": {"node": "s", "output": "text"}, "to": {"node": "top", "input": "outer"}}]
    linked = _validated(registry, source, two_levels(masked), edges=link)
    assert not [error for error in linked.node_errors.get("top", []) if "***" in error["message"]]
    # A port without a value hands nothing on, and another port of the inner subgraph is not fed by this one.
    unfed = _validated(registry, two_levels(masked)).node_errors["top"]
    assert [error["message"].startswith("Subgraph 'top': Subgraph 'sub': Node 'n'") and "'url' holds ***" in error["message"]
            for error in unfed] == [True]
    other = _subgraph(_http({"bearer_token": "***"}))
    assert "'bearer_token' holds ***" in _validated(
        registry, two_levels(other, outer="https://h.org")).node_errors["top"][0]["message"]


def test_a_run_with_a_mask_for_a_password_is_refused(registry: NodeRegistry) -> None:
    refusal = validate_for_run(
        {"nodes": [_http({"bearer_token": "***"})], "edges": []}, registry, check_semantics=None)
    assert refusal is not None and "'bearer_token' holds ***" in "; ".join(refusal.reasons())
    assert validate_for_run({"nodes": [_http()], "edges": []}, registry, check_semantics=None) is None


def test_no_shipped_template_holds_only_a_mask() -> None:
    templates = sorted((ROOT / "templates").rglob("*.json"))
    assert len(templates) >= 23

    def nodes_of(value: Any) -> Any:
        if isinstance(value, dict):
            if isinstance(value.get("params"), dict):
                yield value["params"]
            value = list(value.values())
        for item in value if isinstance(value, list) else ():
            yield from nodes_of(item)

    judged = [(path.name, name) for path in templates for params in nodes_of(json.loads(path.read_text(encoding="utf-8")))
              for name, value in params.items() if is_only_a_mask(value, name)]
    assert judged == []
