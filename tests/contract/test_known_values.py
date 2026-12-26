"""Credentials that are known are hidden by their value, however a program writes them (bionodulo/core/known_values.py).

The website reads the same table with its copy (apps/web/__tests__/mcp-known-values.test.ts there).
"""

from __future__ import annotations

import base64
import hashlib
import json
import random
import shlex
from collections.abc import Callable
from pathlib import Path
from pprint import pformat
from typing import Any
from urllib.parse import quote, quote_plus

import pytest

from bionodulo.core.credentials import read_view, redact_log_lines
from bionodulo.core.known_values import KnownValues, is_ordinary_value, secret_values
from bionodulo.workflow.workflow_file import ORDINARY_VALUES_UNDER_SECRET_NAMES
from tests.support.timing import assert_scales_linearly

_TABLE = Path(__file__).resolve().parents[1] / "fixtures" / "known_value_cases.json"
CASES: dict[str, Any] = json.loads(_TABLE.read_text(encoding="utf-8"))
# The website pins the same value for its copy: a change of the table changes both files and both values.
TABLE_SHA256 = "1042d467e9d93e95e563b348a0d8209995e534626a0fdac463118e9801e61545"


def _why(case: dict[str, Any]) -> str:
    return str(case["why"])


def test_the_table_is_the_one_the_website_reads() -> None:
    assert hashlib.sha256(_TABLE.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == TABLE_SHA256


@pytest.mark.parametrize("case", CASES["hidden"] + CASES["cut"], ids=_why)
def test_a_known_value_is_hidden_in_every_way_of_the_table(case: dict[str, Any]) -> None:
    known, is_part = KnownValues(case["values"]), case.get("is_part", False)

    assert known.hide(case["text"], is_part=is_part) == case["shown"]
    assert known.hide(case["shown"], is_part=is_part) == case["shown"]
    assert case["shown"].count("\n") == case["text"].count("\n")


@pytest.mark.parametrize("case", CASES["logs"], ids=_why)
def test_the_lines_of_a_log_are_read_without_the_known_values(case: dict[str, Any]) -> None:
    assert KnownValues(case["values"]).read_log_lines(case["lines"]) == case["shown"]


@pytest.mark.parametrize("case", CASES["collected"], ids=_why)
def test_the_credentials_of_a_tree_are_collected(case: dict[str, Any]) -> None:
    assert sorted(secret_values(case["tree"])) == case["values"]


def test_ordinary_values_are_told_from_credentials() -> None:
    assert [value for value in CASES["ordinary"] if not is_ordinary_value(value)] == []
    assert [value for value in CASES["secret"] if is_ordinary_value(value)] == []
    assert {name: frozenset(inputs) for name, inputs in CASES["ordinary_inputs"].items()} == ORDINARY_VALUES_UNDER_SECRET_NAMES


def _in_base64(value: str) -> str:
    return base64.b64encode(f"user:{value}".encode()).decode()


WRITTEN: dict[str, Callable[[str], str]] = {
    "as it is": str,
    "JSON": json.dumps,
    "JSON three times": lambda value: json.dumps(json.dumps(json.dumps(value))),
    "JSON with its own letters": lambda value: json.dumps(value, ensure_ascii=False),
    "repr": repr,
    "repr of a list of repr": lambda value: repr([repr(value)]),
    "ascii": ascii,
    "bytes": lambda value: repr(value.encode()),
    "pprint, in pieces": lambda value: pformat({"note": "a long text " * 6 + value + " and more of it" * 4}, width=40),
    "shlex": shlex.quote,
    "shlex twice": lambda value: shlex.quote(shlex.quote(value)),
    "double quotes": lambda value: '"' + "".join(f"\\{c}" if c in '$`"\\' else c for c in value) + '"',
    "backslashes": lambda value: "".join(c if c.isalnum() or c in "_-" else f"\\{c}" for c in value),
    "URL": lambda value: quote(value, safe=""),
    "URL with slashes": quote,
    "a form": quote_plus,
    "URL twice": lambda value: quote(quote(value, safe=""), safe=""),
    "base64": _in_base64,
    "base64 for an address": lambda value: _in_base64(value).replace("+", "-").replace("/", "_").rstrip("="),
    "base64 in lines": lambda value: base64.encodebytes(f"{'x' * 31}{value}{'y' * 60}".encode()).decode(),
    "base64 of JSON": lambda value: base64.b64encode(json.dumps({"password": value}).encode()).decode(),
}


@pytest.mark.parametrize("written", WRITTEN.values(), ids=WRITTEN.keys())
def test_a_random_password_never_shows(written: Callable[[str], str]) -> None:
    rnd = random.Random(199)
    letters = "abcxyzABCXYZ0189" * 2 + "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~ éß漢"
    for _ in range(400):
        value = "".join(rnd.choice(letters) for _ in range(rnd.randint(12, 40))).strip()
        if is_ordinary_value(value) or sum(map(str.isalnum, value)) < 6:
            continue
        text = f"12:00 INFO got {written(value)} in 3 ms"

        shown = KnownValues([value]).hide(text)

        assert "***" in shown and shown.startswith("12:00 INFO") and shown.endswith(" 3 ms"), (value, text)
        assert value[2:-2] not in shown and value not in shown, (value, shown)
        assert shown.count("\n") == text.count("\n")


def test_what_the_rules_hide_today_stays_hidden() -> None:
    """Known values among lines that the rules read: each word that is shown is shown without the known values too."""
    rnd = random.Random(200)
    values = ["DATABASE_PASSWORD", "two words 1111", 'aaaa"1111', "API_KEY\",\"value"]
    pieces = [
        "DATABASE_PASSWORD=hunter2", "password: two words 1111 more", '{"name":"API_KEY","value":"bbbb2222"}',
        "curl -u ada:cccc3333 https://h", 'x aaaa"1111 y', "token:", "dddd4444", "{'name': 'API_KEY', 'value': 'eeee5555'}",
        "mysql -pffff6666 db", "ok", "reads 12", "Authorization: Bearer gggg7777hhhh",
    ]
    secrets = ["hunter2", "bbbb2222", "cccc3333", "dddd4444", "eeee5555", "ffff6666", "gggg7777hhhh"]
    known = KnownValues(values)
    hidden = 0
    for _ in range(1500):
        lines = [" ".join(rnd.choice(pieces) for _ in range(rnd.randint(1, 3))) for _ in range(rnd.randint(1, 5))]
        today, shown = "\n".join(redact_log_lines(lines)), "\n".join(known.read_log_lines(lines))

        assert shown.count("\n") == len(lines) - 1
        assert not [secret for secret in secrets if shown.count(secret) > today.count(secret)], lines
        assert not [value for value in values if value in shown], lines
        hidden += shown != today
    assert hidden > 500


def test_a_tree_is_read_without_the_known_values() -> None:
    tree = {
        "error": 'exit 1: {"p": "aaaa1111-bbbb"}', "n": 12345678, "count": 1234, "on": True, "none": None,
        "steps": [{"id": "s", "aaaa1111-bbbb": 1}, "aaaa1111%2Dbbbb"], "password": "hidden by its name",
    }

    read = KnownValues(["aaaa1111-bbbb", "12345678"]).read(tree, read_view(tree, ""))

    assert read == {
        "error": 'exit 1: {"p": "***"}', "n": "***", "count": 1234, "on": True, "none": None,
        "steps": [{"id": "s", "***": 1}, "***"], "password": "***",
    }


def test_the_values_do_not_show_in_a_traceback_or_a_log() -> None:
    known = KnownValues(["aaaa1111-bbbb"])

    assert "aaaa" not in f"{known} {known!r}" and bool(known) and not KnownValues(["true"])


TEXTS = {
    "a log": lambda size: "gene_1\tcount 12 chr1\n" * (size // 21),
    "JSON": lambda size: '{"id": 1, "path": "/data/a b.fq", "note": "it\'s \\"fine\\""}\n' * (size // 60),
    "blanks": lambda size: " " * size,
    "backslashes": lambda size: "\\" * size,
    "quotes": lambda size: "'\"" * (size // 2),
    "blanks in front of line ends": lambda size: "' +  \n" * (size // 6),
    "percent signs": lambda size: "%25" * (size // 3),
    "a value again and again": lambda size: "aaaa1111-bbbb" * (size // 13),
    "the beginning of a value": lambda size: "aaaa1111-" * (size // 9),
    "one letter": lambda size: "a" * size,
    "cut lines": lambda size: "aaaa1111 [... 5 more characters]\n" * (size // 33),
}


@pytest.mark.parametrize("make", TEXTS.values(), ids=TEXTS.keys())
def test_the_time_follows_the_length_of_the_text(make: Callable[[int], str]) -> None:
    known = KnownValues(["aaaa1111-bbbb", "aaaaaaaaaaaab", "two  words here\nand more"])

    shown = assert_scales_linearly(lambda text: known.hide(text, is_part=True), make, large=160_000)

    assert "1111-bbbb" not in shown


def test_the_time_does_not_grow_with_the_square_of_the_number_of_values() -> None:
    text = "x aaaa1111-000007 y " + "reads 12 of sample_1\n" * 2000

    def hide(count: int) -> str:
        return KnownValues(f"aaaa1111-{number:06}" for number in range(count)).hide(text)

    assert assert_scales_linearly(hide, int, large=4000).startswith("x *** y")
