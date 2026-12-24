"""What the assistant's file and log tools may read, and what they mask before
the content reaches the model."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from bionodulo.ai.tools import ToolContext, _redact_structured_text, execute_tool
from bionodulo.core.credentials import REDACTED, is_secret_key, redact_tree
from tests.support.timing import assert_scales_linearly

# ---------------------------------------------------------------------------
# read_run_logs
# ---------------------------------------------------------------------------


@pytest.fixture()
def log_context(tmp_path: Path) -> ToolContext:
    node_dir = tmp_path / "runs" / "r1" / "nodeA"
    node_dir.mkdir(parents=True)
    (node_dir / "stdout.log").write_text("aligned 42 reads\n", encoding="utf-8")
    outside = tmp_path / "outside" / "x"
    outside.mkdir(parents=True)
    (outside / "stdout.log").write_text("OUTSIDE-SECRET\n", encoding="utf-8")
    (tmp_path / "runs" / "x").mkdir()
    (tmp_path / "runs" / "x" / "stdout.log").write_text("OUTSIDE-SECRET\n", encoding="utf-8")
    return ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))


@pytest.mark.parametrize(
    "arguments",
    [
        {"run_id": "../outside", "node_id": "x"},
        {"run_id": "..", "node_id": "x"},
        {"run_id": "r1", "node_id": "../x"},
        {"run_id": "r1", "node_id": "../../outside/x"},
        {"run_id": "r1", "node_id": "."},
    ],
)
def test_read_run_logs_refuses_ids_that_leave_the_run(log_context: ToolContext, arguments: dict[str, str]) -> None:
    result = execute_tool("read_run_logs", arguments, log_context)

    assert result["status"] == "error"
    assert result["result"] == {"error": "Invalid run or node id."}
    assert "OUTSIDE-SECRET" not in json.dumps(result)


def test_read_run_logs_refuses_an_absolute_run_id(log_context: ToolContext, tmp_path: Path) -> None:
    result = execute_tool("read_run_logs", {"run_id": str(tmp_path / "outside"), "node_id": "x"}, log_context)

    assert result["result"] == {"error": "Invalid run or node id."}
    assert "OUTSIDE-SECRET" not in json.dumps(result)


@pytest.mark.parametrize("node_id", ["nodeA", None])
def test_read_run_logs_still_reads_a_valid_run(log_context: ToolContext, node_id: str | None) -> None:
    result = execute_tool("read_run_logs", {"run_id": "r1", "node_id": node_id}, log_context)

    assert result["result"]["log_tail"] == ["[nodeA/stdout] aligned 42 reads"]


def test_read_run_logs_reports_a_missing_run(log_context: ToolContext) -> None:
    result = execute_tool("read_run_logs", {"run_id": "r2"}, log_context)

    assert result["result"] == {"error": "Run directory not found for 'r2'."}


# ---------------------------------------------------------------------------
# Secret-like keys
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "key",
    [
        "accessToken", "clientSecret", "privateKey", "apiKey", "APIKey", "OAuthToken", "IDToken",
        "accesstoken", "apikey", "privatekey", "openaiapikey", "dbpassword", "awscredential",
        "API_KEY", "password", "nested.password", "x-api-key",
    ],
)
def test_secret_key_shapes_are_recognised(key: str) -> None:
    assert is_secret_key(key)


@pytest.mark.parametrize(
    "key",
    [
        "monkey", "keyboard", "turnkey", "author", "authorName", "tokens_per_second", "tokensPerSecond",
        "max_tokens", "maxTokens", "bionodulo.llm.maxTokens", "sort_keys", "oauth", "secretary",
        "max_token", "token_count",
        "bionodulo.execution.maxWorkers", "name", "value",
    ],
)
def test_ordinary_keys_are_not_secret(key: str) -> None:
    assert not is_secret_key(key)


def test_name_value_pairs_mask_the_value_of_a_secret_name() -> None:
    pairs = [
        {"name": "OPENAI_API_KEY", "value": "sk-pair"},
        {"Name": "githubToken", "Value": "ghp-pair"},
        {"name": "THREADS", "value": "8"},
    ]

    assert redact_tree(pairs) == [
        {"name": "OPENAI_API_KEY", "value": REDACTED},
        {"Name": "githubToken", "Value": REDACTED},
        {"name": "THREADS", "value": "8"},
    ]


# ---------------------------------------------------------------------------
# Structured-text redaction for read_workspace_file
# ---------------------------------------------------------------------------

LEAKY_FILES = {
    "camel-case json": ('{"accessToken": "S-1", "clientSecret": "S-2", "privateKey": "S-3"}', ".json"),
    "byte-order mark json": ('\ufeff{"password": "S-1"}', ".json"),
    "json with comments": ('{\n  // local only\n  "apiKey": "S-1",\n  "threads": 4\n}\n', ".json"),
    "json with trailing comma": ('{"user": "bob", "token": "S-1",}', ".json"),
    "multi-document yaml": ("a: 1\n---\npassword: S-1\n---\nclientSecret: S-2\n", ".yaml"),
    "tagged yaml": ("db:\n  password: !vault |\n    $ANSIBLE_VAULT;1.1;AES256\n    S-1\n  host: h\n", ".yaml"),
    "custom scalar tag": ("privateKey: !Sub S-1\nregion: eu\n", ".yml"),
    "alias under a neutral key": ("password: &pw S-1\nconnection_part: *pw\n", ".yaml"),
    "name/value list": ('[{"name": "OPENAI_API_KEY", "value": "S-1"}]', ".json"),
    "kubernetes env": ("env:\n  - name: API_TOKEN\n    value: S-1\n", ".yaml"),
    "yaml that does not parse": ("a: [unclosed\npassword: S-1\nsecret: |\n  S-2\n  S-3\nhost: h\n", ".yaml"),
    "yaml with an impossible date": ("built: 2024-02-30\napiKey: S-1\n", ".yaml"),
}


@pytest.mark.parametrize("case", sorted(LEAKY_FILES))
def test_structured_text_masks_secret_shapes(case: str) -> None:
    text, suffix = LEAKY_FILES[case]

    redacted = _redact_structured_text(text, suffix)

    for secret in ("S-1", "S-2", "S-3"):
        assert secret not in redacted, (case, redacted)
    assert REDACTED in redacted


def test_unparsable_text_keeps_its_ordinary_lines() -> None:
    text = "a: [unclosed\npassword: S-1\nsecret: |\n  S-2\nhost: h\nthreads: 4\n"

    assert _redact_structured_text(text, ".yaml") == (
        "a: [unclosed\npassword: ***\nsecret: |\n  ***\nhost: h\nthreads: 4\n"
    )


def test_unparsable_text_masks_only_the_quoted_secret_value() -> None:
    # Trailing comma: not JSON, so the line-based fallback runs. The value holds
    # an 'r' and the next key must survive.
    text = '"password": "supersecret", "user": "bob",'

    assert _redact_structured_text(text, ".json") == '"password": "***", "user": "bob",'


def test_unparsable_text_masks_a_quoted_value_with_escaped_quotes() -> None:
    text = '"token": "S-1\\"S-2\\\\", "threads": 4,'

    assert _redact_structured_text(text, ".json") == '"token": "***", "threads": 4,'


def test_unparsable_text_masks_a_dashed_option() -> None:
    text = "a: [unclosed\nargs: --password=S-1\n"

    assert _redact_structured_text(text, ".yaml") == "a: [unclosed\nargs: --password=***\n"


def test_unparsable_text_with_a_long_unbroken_run_is_linear() -> None:
    def text_of(length: int) -> str:
        return '{"seq": "' + "A" * length

    redacted = assert_scales_linearly(lambda text: _redact_structured_text(text, ".json"), text_of, large=1_000_000)

    assert redacted == text_of(1_000_000)


def test_unparsable_text_with_many_short_secret_pairs_is_linear() -> None:
    # A 2.4 MB line of empty quoted secrets: each value is matched in place, so
    # the line is not copied once per key.
    redacted = assert_scales_linearly(
        lambda text: _redact_structured_text(text, ".json"), lambda pairs: 'password:"" ' * pairs, large=200_000
    )

    assert redacted == 'password:"***" ' * 200_000


ORDINARY_FILES = {
    "plain json": ('{\n  "threads": 4,\n  "max_tokens": 512,\n  "author": "A. Person"\n}\n', ".json"),
    "over-broad looking keys": ('{"monkey": 1, "keyboard": "us", "tokens_per_second": 9, "maxTokens": 2}', ".json"),
    "multi-document yaml": ("a: 1\n---\nb: [1, 2]\n", ".yaml"),
    "tagged yaml": ("ref: !Ref Bucket\nregion: eu\n", ".yaml"),
    "byte-order mark json": ('\ufeff{"threads": 4}', ".json"),
    "json with comments": ('{\n  // note\n  "threads": 4\n}\n', ".json"),
    "name/value list": ('[{"name": "THREADS", "value": "8"}]', ".json"),
    "not structured": ("password: S-1\n", ".txt"),
}


@pytest.mark.parametrize("case", sorted(ORDINARY_FILES))
def test_files_without_secrets_stay_byte_identical(case: str) -> None:
    text, suffix = ORDINARY_FILES[case]

    assert _redact_structured_text(text, suffix) == text


def test_read_workspace_file_masks_a_camel_case_config(tmp_path: Path) -> None:
    (tmp_path / "config.json").write_text('{"accessToken": "S-1", "threads": 4}', encoding="utf-8")
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    result = execute_tool("read_workspace_file", {"path": "config.json"}, ctx)

    content = result["result"]["content"]
    assert "S-1" not in content
    assert json.loads(content) == {"accessToken": REDACTED, "threads": 4}
