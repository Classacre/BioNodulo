"""Contract rule 11: a credential inside a text is masked, in the backend and in the MCP package's copy of its rule.

The editor and the website run the same example list against their own copies
(web/src/test/mcpContextInlineSecrets.test.ts, apps/web/__tests__/mcp-inline-secret-masking.test.ts there).
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from bionodulo.contract.secret_keys import (
    INLINE_SECRET_EXAMPLES,
    OMITTED_URL_MARKS,
    SECRET_SHAPE_PATTERN,
    SECRET_TEXT_KEYWORD,
    URL_SIGNATURE_PARTS,
)
from bionodulo.core import credentials
from tests.support.timing import assert_scales_linearly

_MCP = Path(__file__).resolve().parents[2] / "mcp"


def _load(name: str, path: Path, **options: Any) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path, **options)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def mcp_masking() -> ModuleType:
    """The masking module of the MCP package, which is not installed here and needs nothing that is not."""
    package = _MCP / "src" / "bionodulo_mcp"
    _load("bionodulo_mcp", package / "__init__.py", submodule_search_locations=[str(package)])
    return importlib.import_module("bionodulo_mcp.masking")


def _text(example: dict[str, object]) -> str:
    return str(example["text"])


@pytest.mark.parametrize("example", INLINE_SECRET_EXAMPLES, ids=_text)
def test_every_example_reads_the_same_in_the_backend_and_the_mcp_package(
    example: dict[str, Any], mcp_masking: ModuleType,
) -> None:
    for shown in (credentials.redact_value_text(example["text"]), mcp_masking.mask_definition(example["text"])):
        for secret in example["hidden"]:
            assert secret in example["text"] and secret not in shown
        for part in example["kept"]:
            assert part in shown
        assert credentials.redact_value_text(shown) == shown


def test_the_backend_takes_the_shared_parts_from_the_contract() -> None:
    assert credentials._SECRET_KEYWORD == SECRET_TEXT_KEYWORD
    assert credentials._SIGNATURE_PARTS == frozenset(URL_SIGNATURE_PARTS)


_KEY = "Ab1" * 12
SHAPES = (
    f"-----BEGIN RSA PRIVATE KEY-----\n{_KEY}\n-----END RSA PRIVATE KEY-----\nafter",
    f"-----BEGIN PRIVATE KEY-----\n{_KEY}\nnever ends\n",
    f"-----BEGIN EC PRIVATE KEY-----{_KEY}-----END EC PRIVATE KEY-----, -----BEGIN PRIVATE KEY-----x",
    "Bearer abcdefgh", "Bearer\n abcdefgh", "bearer abcdefgh", "Bearer abcdefg", "xBearer abcdefgh",
    f"eyJ{_KEY}.{_KEY}.{_KEY}", f"eyJ{_KEY}.{_KEY}", f"sk-{_KEY}", f"rk_{_KEY}", "sk-short", f"task-{_KEY}",
    *(f"gh{kind}_{_KEY}" for kind in "pousrx"), f"github_pat_{_KEY}", f"glpat-{_KEY}",
    *(f"xox{kind}-{_KEY}" for kind in "abeprsz"), "AKIA" + "A1" * 8, "ASIA" + "A1" * 8, "AKIA" + "A1" * 9,
    f"AIza{_KEY}", f"hf_{_KEY}", f"half_{_KEY}", "a plain sentence",
)


@pytest.mark.parametrize("shape", SHAPES)
def test_the_published_shapes_are_those_of_the_backend(shape: str) -> None:
    text = f"before {shape}"
    masked = credentials._SECRET_SHAPE_RE.sub("***", text)
    # The syntax JavaScript reads the same way: no flags, no \Z, no named groups.
    assert re.sub(SECRET_SHAPE_PATTERN, "***", text) == masked
    assert not re.search(r"\\Z|\(\?P|\(\?[aiLmsux]|\*\+|\+\+", SECRET_SHAPE_PATTERN + SECRET_TEXT_KEYWORD)


def test_the_mcp_package_carries_the_current_rule() -> None:
    script = _load("vendor_masking", _MCP / "scripts" / "vendor_masking.py")
    for name, text in script.vendored_files().items():
        copy = (script.TARGET / name).read_text(encoding="utf-8")
        assert copy == text, f"{name} is stale: run python mcp/scripts/vendor_masking.py"


# What the MCP package saves of a definition a host writes back


URL = "https://user:URLPASS-0123456789@api.example.org/v1/x?api_key=URLQUERY-0123456789&q=1"
BODY = json.dumps({"password": "BODYJSON-0123456789", "user": "ada"})


def _definition(**params: Any) -> dict[str, Any]:
    return {
        "nodes": [{"id": "fetch", "type": "http_request", "params": {"url": URL, "body": BODY, **params}},
                  {"id": "tell", "type": "notification", "params": {"secret_key": "TEAM_HOOK", "webhook_url": "https://h/x"}}],
        "edges": [],
        "parameters": [{"name": "db_password", "value": "PARAM-0123456789"}, {"name": "threads", "value": 4}],
    }


def test_the_mcp_package_restores_a_definition_written_back_as_read(mcp_masking: ModuleType) -> None:
    stored = _definition(headers={"X-API-Key": "HEADER-0123456789"})
    read = mcp_masking.mask_definition(stored)
    assert "0123456789" not in json.dumps(read)
    assert read["nodes"][1]["params"] == {"secret_key": "TEAM_HOOK", "webhook_url": "***"}
    read["nodes"][0]["params"]["method"] = "PUT"
    read["nodes"].reverse()
    read["parameters"].reverse()
    definition, refused, _ = mcp_masking.restore_definition(read, stored)
    assert refused == []
    fetch, tell = stored["nodes"]
    assert definition == {
        **stored, "nodes": [tell, {**fetch, "params": {**fetch["params"], "method": "PUT"}}],
        "parameters": stored["parameters"][::-1],
    }


@pytest.mark.parametrize(("name", "stored", "written"), [
    ("url", URL, "https://***@api.example.org/v2/x?***"),
    ("url", URL, f"https://api.example.org/v1/x {OMITTED_URL_MARKS[0]}"),
    ("url", "https://api.example.org/x?db=nuccore", f"https://api.example.org/x {OMITTED_URL_MARKS[0]}"),
    ("url", URL, OMITTED_URL_MARKS[1]),
    ("body", BODY, json.dumps({"passwd": "***", "user": "ada"})),
    ("login", {"password": "x1", "user": "ada"}, {"passwd": "***", "user": "ada"}),
    ("headers", '{"X-API-Key": "x1"}', '{"X-Other-Key": "***"}'),
    ("hosts", [{"h": "a", "password": "x1"}, {"h": "b", "password": "x2"}], [{"h": "b", "password": "***"}]),
    ("args", ["curl", "-u", "a:x1", "x"], ["curl", "-v", "-u", "a:***", "x", "-u", "a:***"]),
])
def test_the_mcp_package_refuses_a_mask_without_a_certain_value(
    name: str, stored: Any, written: Any, mcp_masking: ModuleType,
) -> None:
    before = _definition(**{name: stored})
    after = mcp_masking.mask_definition(before)
    after["nodes"][0]["params"][name] = written
    assert mcp_masking.restore_definition(after, before)[1] == [f"'{name}' of node 'fetch'"]


def test_the_mcp_package_saves_asterisks_that_stand_for_nothing(mcp_masking: ModuleType) -> None:
    before = _definition(note="*** start ***")
    after = mcp_masking.mask_definition(before)
    after["nodes"][0]["params"]["note"] = "*** begin ***"
    after["nodes"].append({"id": "new", "type": "note", "params": {"text": "***", "api_key": "***"}})
    definition, refused, _ = mcp_masking.restore_definition(after, before)
    assert refused == []
    assert definition["nodes"][0]["params"] == {"url": URL, "body": BODY, "note": "*** begin ***"}
    assert definition["nodes"][2]["params"] == {"text": "***"}


@pytest.mark.parametrize(("stored", "written"), [(1, True), (0, False), (True, 1), (False, 0)])
def test_the_mcp_package_saves_a_number_changed_to_a_boolean_beside_a_mask(
    stored: Any, written: Any, mcp_masking: ModuleType,
) -> None:
    before = _definition(api_key="x1", n=stored)
    after = mcp_masking.mask_definition(before)
    after["nodes"][0]["params"]["n"] = written
    definition, refused, _ = mcp_masking.restore_definition(after, before)
    assert refused == []
    params = definition["nodes"][0]["params"]
    assert params["n"] is written
    assert params == {"url": URL, "body": BODY, "api_key": "x1", "n": written}


@pytest.mark.parametrize(("stored", "written"), [(1, True), (0, False), (True, 1), (False, 0)])
@pytest.mark.parametrize("name", ["login", "body", "headers"])
def test_the_mcp_package_saves_such_a_change_inside_a_masked_value(
    name: str, stored: Any, written: Any, mcp_masking: ModuleType,
) -> None:
    def value(password: str, n: Any) -> Any:
        login = {"password": password, "n": n}
        return login if name == "login" else json.dumps(login)

    before = _definition(**{name: value("x1", stored)})
    after = mcp_masking.mask_definition(before)
    assert after["nodes"][0]["params"][name] == value("***", stored)
    after["nodes"][0]["params"][name] = value("***", written)
    definition, refused, _ = mcp_masking.restore_definition(after, before)
    assert refused == []
    assert repr(definition["nodes"][0]["params"][name]) == repr(value("x1", written))


def test_the_mcp_package_takes_1_for_a_stored_1_0_as_written_as_read(mcp_masking: ModuleType) -> None:
    # A host written in JavaScript sends 1.0 back as 1. A list whose entries were changed would be refused.
    before = _definition(hosts=[{"password": "x1", "n": 1.0}, {"password": "x2", "n": 1.0}])
    after = mcp_masking.mask_definition(before)
    after["nodes"][0]["params"]["hosts"] = [{"password": "***", "n": 1}, {"password": "***", "n": 1}]
    assert mcp_masking.restore_definition(after, before) == (before, [], [])


def test_the_mcp_package_restores_no_mask_in_a_node_made_anew(mcp_masking: ModuleType) -> None:
    before = _definition(api_key="x1")
    after = mcp_masking.mask_definition(before)
    after["nodes"][0]["type"] = "download"
    assert mcp_masking.restore_definition(after, before)[1] == ["'url' of node 'fetch'", "'body' of node 'fetch'"]
    after["nodes"][0]["params"] = {"api_key": "***", "method": "GET"}
    definition, refused, _ = mcp_masking.restore_definition(after, before)
    assert refused == [] and definition["nodes"][0]["params"] == {"method": "GET"}


# A mask that stands for no stored value: refused where the stored one would be lost, saved and named elsewhere


def _nodes(*nodes: tuple[str, dict[str, Any]], node_type: str = "http_request") -> dict[str, Any]:
    return {"nodes": [{"id": node_id, "type": node_type, "params": params} for node_id, params in nodes], "edges": []}


LOGIN = {"url": "https://user:URLPASS-0123456789@h.org/x", "api_key": "NAMED-0123456789",
         "servers": [{"host": "a", "password": "LISTED-0123456789"}]}
LOGIN_READ = {"url": "https://***@h.org/x", "api_key": "***", "servers": [{"host": "a", "password": "***"}]}
KEY = {"api_key": "OTHER-0123456789"}
KEY_READ = {"api_key": "***"}
JSON_READ = '{"password": "***", "user": "bob"}'


@pytest.mark.parametrize(("nodes", "refused", "unset"), [
    pytest.param([("a", LOGIN_READ), ("b", KEY_READ), ("c", LOGIN_READ)], [], ["'url' of node 'c'", "'api_key' of node 'c'",
                 "'servers' of node 'c'"], id="a node copied under another id"),
    pytest.param([("c", LOGIN_READ), ("b", KEY_READ)], ["'url' of node 'c'", "'api_key' of node 'c'", "'servers' of node 'c'"],
                 [], id="a node's id changed"),
    pytest.param([("a", {"link": LOGIN_READ["url"], "password": "***", "servers": LOGIN_READ["servers"]}), ("b", KEY_READ)],
                 ["'link' of node 'a'", "'password' of node 'a'"], [], id="values moved to other parameters"),
    pytest.param([("a", {**LOGIN_READ, "link": LOGIN_READ["url"]}), ("b", KEY_READ)], [], ["'link' of node 'a'"],
                 id="an address copied to another parameter"),
    pytest.param([("a", {**LOGIN_READ, "text": "*** hello ***"})], [], ["'text' of node 'a'"],
                 id="a node deleted while another gets asterisks as text"),
    pytest.param([("a", LOGIN_READ)], [], [], id="a node deleted on its own"),
    pytest.param([("a", {**LOGIN_READ, "password": "***"})], [], ["'password' of node 'a'"],
                 id="a bare mask under another name in another node"),
    pytest.param([("a", {**LOGIN_READ, "url": "https://h.org", "link": "https://***@other.org"}), ("b", KEY_READ)], [],
                 ["'link' of node 'a'"], id="an address moved and changed at once"),
    pytest.param([("a", {**LOGIN_READ, "servers": [*LOGIN_READ["servers"], {"host": "b", "password": "***"}]}), ("b", KEY_READ)],
                 ["'servers' of node 'a'"], [], id="an entry with a mask added to a list that hides one"),
    pytest.param([("a", LOGIN_READ), ("b", {"api_key": "typed-by-the-host"}), ("c", KEY_READ)], ["'api_key' of node 'c'"], [],
                 id="a new key typed while a copy gets the mask (a known limit)"),
    pytest.param([("a", {**LOGIN_READ, "headers": '{"X-API-Key": "***"}'}), ("b", KEY_READ)], [], ["'headers' of node 'a'"],
                 id="a mask where nothing was stored"),
])
def test_the_mcp_package_refuses_a_credential_that_goes_and_names_a_mask_without_a_value(
    nodes: list[tuple[str, dict[str, Any]]], refused: list[str], unset: list[str], mcp_masking: ModuleType,
) -> None:
    before = _nodes(("a", LOGIN), ("b", KEY))
    definition, *places = mcp_masking.restore_definition(_nodes(*nodes), before)
    assert places == [refused, unset]
    if not refused and nodes[0][0] == "a" and nodes[0][1].get("url") == LOGIN_READ["url"]:
        kept = definition["nodes"][0]["params"]
        assert {name: kept[name] for name in LOGIN} == LOGIN


def test_a_body_edited_in_a_node_whose_id_changed_is_refused(mcp_masking: ModuleType) -> None:
    before = _nodes(("a", {"body": '{"password": "BODY-0123456789", "user": "ada"}'}))
    assert mcp_masking.restore_definition(_nodes(("b", {"body": JSON_READ})), before)[1:] == (["'body' of node 'b'"], [])


def test_a_copy_of_a_body_whose_original_is_changed_beside_the_credential_is_saved_and_named(mcp_masking: ModuleType) -> None:
    before = _nodes(("a", {"body": '{"password": "BODY-0123456789", "user": "ada"}'}))
    read = mcp_masking.mask_definition(before)["nodes"][0]["params"]
    definition, refused, unset = mcp_masking.restore_definition(_nodes(("a", {"body": JSON_READ}), ("b", read)), before)
    assert (refused, unset) == ([], ["'body' of node 'b'"])
    assert json.loads(definition["nodes"][0]["params"]["body"]) == {"password": "BODY-0123456789", "user": "bob"}


def test_over_an_empty_workflow_everything_is_saved_and_named(mcp_masking: ModuleType) -> None:
    omitted = f"https://h.org/x {OMITTED_URL_MARKS[0]}"
    written = _nodes(("a", LOGIN_READ), ("b", {"url": omitted, "method": "GET"}), ("c", {"name": "dbPassword", "value": "***"}))
    definition, refused, unset = mcp_masking.restore_definition(written, {})
    assert refused == []
    assert unset == [*(f"'{name}' of node 'a'" for name in LOGIN), "'url' of node 'b'", "'value' of node 'c'"]
    assert [node["params"] for node in definition["nodes"]] == [
        {"url": LOGIN_READ["url"], "servers": [{"host": "a"}]}, {"url": omitted, "method": "GET"}, {"name": "dbPassword"}]


def test_a_node_made_anew_names_the_secret_it_lacks(mcp_masking: ModuleType) -> None:
    after = _nodes(("b", KEY_READ), node_type="download")
    assert mcp_masking.restore_definition(after, _nodes(("b", KEY)))[1:] == ([], ["'api_key' of node 'b'"])


@pytest.mark.parametrize("headers", [
    [[{"name": "X-API-Key", "value": "***"}, {"name": "b", "value": "1"}],
     [{"name": "X-API-Key", "value": "***"}, {"name": "b", "value": "2"}]],
    [["***", "a: b"], ["***", "a: c"]],
])
def test_the_mcp_package_keeps_typed_asterisks_when_another_entry_changes(headers: list[Any], mcp_masking: ModuleType) -> None:
    before, after = (_nodes(("a", {"headers": value})) for value in headers)
    assert mcp_masking.restore_definition(after, before) == (after, [], [])


def _renamed_values(count: int, read: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """A node whose id and parameter names a host changed, and the stored one."""
    stored = {f"p{i}": f"https://user:PASS{i}-0123456789@h{i}.org/x" for i in range(count)}
    return _nodes(("b", {f"q{i}": read.format(i) for i in range(count)})), _nodes(("a", stored))


def _nodes_of_one_id(count: int, read: str) -> tuple[dict[str, Any], dict[str, Any]]:
    stored = [("a", {"url": f"https://user:PASS{i}-0123456789@h{i}.org/x"}) for i in range(count)]
    written = [("a", {"url": read.format(i)}) for i in range(count)]
    return _nodes(*written, ("b", {"url": "https://***@other.org"})), _nodes(*stored)


@pytest.mark.parametrize(("workflows", "large", "read", "refused", "unset"), [
    pytest.param(_renamed_values, 8_000, "https://***@h{}.org/x", 8_000, 0, id="values moved"),
    pytest.param(_renamed_values, 8_000, "https://***@other{}.org/x", 0, 8_000, id="values moved and changed"),
    pytest.param(_nodes_of_one_id, 4_800, "https://***@other{}.org/x", 4_800, 1, id="nodes of one id"),
])
def test_finding_the_credentials_that_go_takes_no_longer_than_the_workflow_asks(
    workflows: Any, large: int, read: str, refused: int, unset: int, mcp_masking: ModuleType,
) -> None:
    _, *places = assert_scales_linearly(
        lambda pair: mcp_masking.restore_definition(*pair), lambda count: workflows(count, read), large=large)
    assert [len(names) for names in places] == [refused, unset]


def test_a_workflow_to_check_holds_words_for_its_masks(mcp_masking: ModuleType) -> None:
    assert mcp_masking.with_words_for_masks({"a": ["***", 1, None], "url": "https://***@h.org/x?***"}) == {
        "a": ["masked", 1, None], "url": "https://masked@h.org/x?masked"}
