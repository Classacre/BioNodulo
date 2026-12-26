"""The shared table of texts with a credential (tests/fixtures/text_rule_cases.json) in the backend and in the MCP package's copy.

The editor and the website run the same table against their copies of the rule
(web/src/test/secretTextCases.test.ts, apps/web/__tests__/mcp-text-rule-cases.test.ts there).
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import sys
from collections.abc import Callable
from pathlib import Path
from pprint import pformat
from types import ModuleType
from typing import Any

import pytest

from bionodulo.core import credentials
from tests.contract.test_inline_secret_text import mcp_masking  # noqa: F401
from tests.support.timing import assert_scales_linearly

_TABLE = Path(__file__).resolve().parents[1] / "fixtures" / "text_rule_cases.json"
CASES: list[dict[str, Any]] = json.loads(_TABLE.read_text(encoding="utf-8"))["cases"]
# The website pins the same value for its copy (__tests__/mcp-text-rule-cases.test.ts there): a change of the table
# changes both files and both values.
TABLE_SHA256 = "ac4d384df0893b0ec538334282e1aed1e013eb96af41a48ddf5606c47741e969"
WORD = "aaaa1111"
PAIR = f'{{"name":"API_KEY","value":"{WORD}"}}'

Reader = Callable[[str], str]


def test_the_table_is_the_one_the_website_reads() -> None:
    assert hashlib.sha256(_TABLE.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == TABLE_SHA256


def _of_a_log(rule: ModuleType) -> Reader:
    return lambda text: "\n".join(rule.redact_log_lines(text.split("\n")))


@pytest.fixture(params=["backend", "mcp"])
def rule(request: pytest.FixtureRequest) -> ModuleType:
    if request.param == "backend":
        return credentials
    request.getfixturevalue("mcp_masking")
    return sys.modules["bionodulo_mcp._vendored.credentials"]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["why"])
def test_every_copy_hides_and_keeps_what_the_table_says(case: dict[str, Any], rule: ModuleType) -> None:
    readers = {"text": rule.redact_value_text, "log": _of_a_log(rule)}
    text = case["text"]
    for name in [case["reader"]] if "reader" in case else readers:
        shown = readers[name](text)
        assert not [secret for secret in case["hidden"] if secret not in text or secret in shown], name
        assert not [part for part in case["kept"] if part not in shown], name
        if not case["hidden"]:
            assert shown == text, name
        if "around" in case:
            before, behind = case["around"]
            assert text.startswith(before) and text.endswith(behind)
            assert shown.startswith(before) and shown.endswith(behind), name
        assert readers[name](shown) == shown, name


@pytest.mark.parametrize("lines", [
    ["start", "password:", "hunter2:extra", "done"],
    ["start", f"2026-01-01 INFO {PAIR} took 3 ms", "done"],
    ["start", "{", '  "name": "API_KEY",', f'  "value": "{WORD}"', "}", "done"],
    ["start", "{'name': 'API_KEY',", f" 'value': ['{WORD}',", f"           '{WORD}']}}", "done"],
])
def test_a_log_line_among_others_is_hidden_at_its_place(lines: list[str], rule: ModuleType) -> None:
    shown = rule.redact_log_lines(lines)

    assert len(shown) == len(lines) and (shown[0], shown[-1]) == (lines[0], lines[-1])
    assert "hunter2" not in "".join(shown) and WORD not in "".join(shown)


def test_a_json_text_over_several_lines_is_read_as_a_whole_first() -> None:
    # Line by line the first one would read {"credentials": "***"}, and what follows would be no JSON any more.
    lines = ['{"note": "a", "credentials": ["b",', f'  "{WORD}"], "n": 1}}']

    assert credentials.redact_log_lines(lines) == ['{"note": "a", "credentials": "***", "n": 1}', "***"]


def test_random_lines_lose_the_credentials_of_the_objects_in_them_and_nothing_else() -> None:
    """Objects between pieces of text that hold quotes and brackets: each object reads as it does alone, all else stays."""
    rnd = random.Random(180)
    # No "]" among them: with a "[" in front it makes a list of the objects between, which is JSON and written anew.
    pieces = [" ok ", " {x} ", " [y] ", "a: b", "\t", " 12 % ", " it's ", " {} ", " [ ", " { ", "}", ", ", "é "]
    objects = [
        PAIR, f'{{"value": "{WORD}", "n": [1, {{"a": null}}], "name": "DB_PASSWORD"}}', '{"step": 1, "name": "align"}',
        f'[{{"note": "}} {{ [ \\" ]"}}, {PAIR}]', f'{{"auth": "{WORD}", "x": -1.5e3}}', "[]", '{"a": "", "b": []}',
    ]
    for _ in range(3000):
        parts = [rnd.choice(objects if rnd.random() < 0.4 else pieces) for _ in range(rnd.randint(1, 8))]
        line = "".join(parts)
        expected = "".join(credentials.redact_value_text(part) if part in objects else part for part in parts)

        assert credentials.redact_log_lines(["start", line, "end"]) == ["start", expected, "end"], line


# How programs print the same data.
PRINTED: dict[str, Callable[[Any], str]] = {
    "a dictionary": repr,
    "a dictionary over several lines": lambda data: pformat(data, width=30, sort_dicts=False),
    "JSON over several lines": lambda data: json.dumps(data, indent=2),
    "JSON in escaped quotes": lambda data: json.dumps(json.dumps(data)),
    "JSON in escaped quotes twice": lambda data: json.dumps(json.dumps(json.dumps(data))),
    "JSON over several lines in a quoted text": lambda data: repr(json.dumps(data, indent=1)),
}


@pytest.mark.parametrize("reader", ["text", "log"])
@pytest.mark.parametrize("printed", PRINTED.values(), ids=PRINTED.keys())
def test_an_object_shows_the_same_however_it_is_printed(printed: Callable[[Any], str], reader: str) -> None:
    """The values readable in one of these forms are those readable in the same object as JSON on one line."""
    read = credentials.redact_value_text if reader == "text" else _of_a_log(credentials)
    rnd = random.Random(181)
    # Two things the text rule cuts short before the object is read. Outside a log a long password that Python prints in
    # pieces, for which it needs a blank; and one with a quote in it in JSON that is quoted with the other kind.
    beginnings = ["", "it's " if reader == "log" else "it's-", "C:\\"]
    if printed is not PRINTED["JSON over several lines in a quoted text"]:
        beginnings.append('a "b" ' if reader == "log" else 'a"b"-')
    names = ["name", "key", "value", "n", "auth", "api_key", "credentials", "headers", "rows", "Value", "note's"]
    count = 0

    def word() -> str:
        nonlocal count
        count += 1
        return f"w{count:04}x"

    def data(depth: int = 0) -> Any:
        kind = rnd.random()
        if depth and kind < 0.4:
            return rnd.choice([12, -2.5, True, None, "", "API_KEY", "two words"])
        if depth == 3 or (depth and kind < 0.7):
            return rnd.choice(beginnings) + word()
        if depth and kind < 0.8:
            return [data(depth + 1) for _ in range(rnd.randint(0, 3))]
        members = {rnd.choice(names): data(depth + 1) for _ in range(rnd.randint(1, 5))}
        return {**members, "name": "API_KEY", "value": word()} if rnd.random() < 0.3 else members

    hidden = 0
    for _ in range(400):
        given = data()
        words = set(re.findall(r"w[0-9]{4}x", json.dumps(given)))
        on_one_line = {found for found in words if found in read(f"INFO {json.dumps(given)} end")}
        text = f"INFO {printed(given)} end"
        shown = read(text)

        assert {found for found in words if found in shown} == on_one_line, text
        assert shown.startswith("INFO ") and shown.endswith(" end")
        assert shown.count("\n") == text.count("\n")
        hidden += len(words - on_one_line)
    assert hidden > 100


# Each is one line as long as asked for.
LONG_LINES = {
    "an object behind a time": lambda size: "INFO " + json.dumps(
        {"rows": [{"id": number, "name": f"sample_{number}"} for number in range(size // 30)]}),
    "pairs": lambda size: "INFO " + f"{PAIR} " * (size // len(PAIR)),
    "brackets that never close": lambda size: '{"a":' * (size // 5),
    "lists that never close": lambda size: "[" * size,
    "brackets in quotes": lambda size: '["{",' * (size // 5),
    "quotes that pair up in two ways": lambda size: "{" + '"{":"{",' * (size // 8),
    "a text that never ends": lambda size: '{"a":"' + "b" * size,
    # The reader of dictionaries and the like stops behind the last secret name, so each of these has one at its end.
    "a dictionary": lambda size: f"INFO {[{'id': n, 'name': f's{n}'} for n in range(size // 25)]}{LAST}",
    "dictionaries": lambda size: "{'name': 'API_KEY', 'value': 'aaaa1111'} " * (size // 41),
    "dictionaries that never close": lambda size: "{'a':" * (size // 5) + LAST,
    "brackets in quotes of two kinds": lambda size: "{" + "'{':'{\"'," * (size // 10) + LAST,
    "brackets in quotes of three kinds": lambda size: "{'{\"{\\\"" * (size // 7) + LAST,
    "quotes in angle brackets": lambda size: "{" + "\"{'a':'\":<',>," * (size // 14) + LAST,
    "objects that Python shortens": lambda size: (
        "jobs=[" + ", ".join(f"<Job {{'id': {n}, 'state': 'ok', ...>" for n in range(size // 34)) + LAST),
    "objects cut off in angle brackets": lambda size: "{'a':1" + ",<{'a':1,>" * (size // 10) + LAST,
    "objects cut off in angle brackets in front of a call": lambda size: "{'a':1" + ",<{'a':1,>()" * (size // 12) + LAST,
    "backslashes in a dictionary": lambda size: "{'a':'" + "\\" * size + LAST,
    "numbers under the name of a password": lambda size: '{"password":[' + "1," * (size // 2) + '"x"]',
    "objects of Node": lambda size: "{ name: 'API_KEY', value: 'aaaa1111' } " * (size // 39),
    "objects of Node that never close": lambda size: "{ a: " * (size // 5) + LAST_LOOSE,
    "objects of Java that never close": lambda size: "{a=b,(a=b,[a=" * (size // 13) + LAST_LOOSE,
    "a value of Java with many commas": lambda size: "{a=" + "b," * (size // 2) + LAST_LOOSE,
    "a value of Java with many blanks": lambda size: "{a=b" + " " * size + LAST_LOOSE,
    "a text of Node in many pieces": lambda size: "{ a: " + "'b' + " * (size // 6) + LAST_LOOSE,
    "tuples that never close": lambda size: "[('a'," * (size // 6) + LAST_LOOSE,
    "brackets in quotes of three kinds without a name in quotes": lambda size: (
        "{a:" + """'f(a=,{"<>(a={:`>>([('a',""" * (size // 26) + LAST_LOOSE),
}
LAST = "} {'n': 1, 'value': 1}"
LAST_LOOSE = "} { n: 1, value: 1 } [('auth', 1)]"


@pytest.mark.parametrize("reader", ["text", "log"])
@pytest.mark.parametrize("make", LONG_LINES.values(), ids=LONG_LINES.keys())
def test_a_long_line_costs_as_much_as_it_is_long(make: Callable[[int], str], reader: str) -> None:
    read = credentials.redact_value_text if reader == "text" else _of_a_log(credentials)

    shown = assert_scales_linearly(read, make, large=80_000)

    assert WORD not in shown
