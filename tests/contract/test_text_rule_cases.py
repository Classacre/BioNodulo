"""The shared table of texts with a credential (tests/fixtures/text_rule_cases.json) in the backend and in the MCP package's copy.

The editor and the website run the same table against their copies of the rule
(web/src/test/secretTextCases.test.ts, apps/web/__tests__/mcp-text-rule-cases.test.ts there).
"""

from __future__ import annotations

import json
import random
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from bionodulo.core import credentials
from tests.contract.test_inline_secret_text import mcp_masking  # noqa: F401
from tests.support.timing import assert_scales_linearly

_TABLE = Path(__file__).resolve().parents[1] / "fixtures" / "text_rule_cases.json"
CASES: list[dict[str, Any]] = json.loads(_TABLE.read_text(encoding="utf-8"))["cases"]
WORD = "aaaa1111"
PAIR = f'{{"name":"API_KEY","value":"{WORD}"}}'

Reader = Callable[[str], str]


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
}


@pytest.mark.parametrize("reader", ["text", "log"])
@pytest.mark.parametrize("make", LONG_LINES.values(), ids=LONG_LINES.keys())
def test_a_long_line_costs_as_much_as_it_is_long(make: Callable[[int], str], reader: str) -> None:
    read = credentials.redact_value_text if reader == "text" else _of_a_log(credentials)

    shown = assert_scales_linearly(read, make, large=80_000)

    assert WORD not in shown
