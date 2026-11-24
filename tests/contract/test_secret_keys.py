"""The backend masks exactly the names the contract's shared example list marks as secret."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from bionodulo.contract.secret_keys import (
    SECRET_KEY_ENDINGS,
    SECRET_KEY_EXAMPLES,
    SECRET_KEY_WORDS,
    SECRET_SWITCH_WORDS,
    TOKEN_COUNT_WORDS,
    TOKEN_CREDENTIAL_WORDS,
    TOKENS_COUNT_WORDS,
)
from bionodulo.core.credentials import REDACTED, is_secret_key, redact_tree

_NODE_METADATA = Path(__file__).resolve().parents[2] / "bionodulo" / "nodes" / "node_metadata.json"


@pytest.mark.parametrize("key", SECRET_KEY_EXAMPLES["secret"])
def test_shared_secret_examples_are_masked(key: str) -> None:
    assert is_secret_key(key)
    assert redact_tree({key: "hidden"}) == {key: REDACTED}


@pytest.mark.parametrize("key", SECRET_KEY_EXAMPLES["not_secret"])
def test_shared_ordinary_examples_stay_visible(key: str) -> None:
    assert not is_secret_key(key)
    assert redact_tree({key: 512}) == {key: 512}


def test_every_word_is_a_secret_and_every_ending_also_in_the_plural() -> None:
    for word in SECRET_KEY_WORDS:
        assert is_secret_key(word), word
    for ending in SECRET_KEY_ENDINGS:
        assert is_secret_key("my" + ending) and is_secret_key("my" + ending + "s"), ending


def test_a_mapping_under_a_secret_name_is_masked_whole() -> None:
    assert redact_tree({"api_secrets": {"provider": "hidden"}, "keys": ["sample"]}) == {
        "api_secrets": REDACTED,
        "keys": ["sample"],
    }


@pytest.mark.parametrize("count", TOKEN_COUNT_WORDS)
def test_a_count_word_makes_token_and_tokens_a_count(count: str) -> None:
    for key in (f"{count}_tokens", f"token_{count}", f"{count}Tokens", f"{count}tokens", f"{count}token"):
        assert not is_secret_key(key), key
    assert is_secret_key(f"{count}_access_secret")


@pytest.mark.parametrize("count", TOKENS_COUNT_WORDS)
def test_a_plural_count_word_makes_only_tokens_a_count(count: str) -> None:
    for key in (f"{count}_tokens", f"tokens_{count}", f"{count}Tokens", f"{count}tokens"):
        assert not is_secret_key(key), key
    for key in (f"{count}_token", f"token_{count}", f"{count}Token", f"{count}token"):
        assert is_secret_key(key), key


def test_a_credential_word_keeps_a_token_a_credential() -> None:
    credentials = [word for word in SECRET_KEY_WORDS if word != "token" and "_" not in word]
    for credential in (*credentials, *TOKEN_CREDENTIAL_WORDS):
        for count in (*TOKEN_COUNT_WORDS, *TOKENS_COUNT_WORDS):
            for key in (f"{credential}_{count}_tokens", f"{count}_{credential}_token", f"{credential}_token_{count}"):
                assert is_secret_key(key), key


@pytest.mark.parametrize("switch", SECRET_SWITCH_WORDS)
def test_a_switch_about_secrets_is_not_a_secret_but_a_singular_name_still_is(switch: str) -> None:
    assert not is_secret_key(f"{switch}_secrets")
    assert not is_secret_key(f"{switch}_credentials")
    assert is_secret_key(f"{switch}_secret")
    assert is_secret_key(f"{switch}_api_key")
    assert is_secret_key(f"{switch}_tokens_token")


_BASE_SECRET_KEY_PARTS = frozenset(SECRET_KEY_WORDS)
_BASE_SECRET_KEY_SUFFIXES = ("apikey", "credential", "password", "privatekey", "secret", "token")


def _base_rule(key: str) -> bool:
    """The backend rule before the contract (commit fd934616): whole parts and singular endings only."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", key.strip()))
    normalized = text.lower().replace("-", "_").replace(".", "_")
    compact = normalized.replace("_", "")
    if normalized in _BASE_SECRET_KEY_PARTS or compact in _BASE_SECRET_KEY_PARTS:
        return True
    if compact.endswith(_BASE_SECRET_KEY_SUFFIXES):
        return True
    return any(part in normalized.split("_") for part in _BASE_SECRET_KEY_PARTS)


def test_no_number_or_switch_parameter_of_the_catalogue_becomes_secret() -> None:
    """A count or a yes/no parameter the backend showed before stays visible in dry-run plans and tool output."""
    catalogue = json.loads(_NODE_METADATA.read_text(encoding="utf-8"))
    newly_masked = sorted(
        f"{node_id}.{name}"
        for node_id, meta in catalogue.items()
        for section in (meta.get("input") or {}).values()
        if isinstance(section, dict)
        for name, spec in section.items()
        if isinstance(spec, list) and spec and spec[0] in {"INT", "FLOAT", "BOOLEAN"}
        if is_secret_key(name) and not _base_rule(name)
    )
    assert newly_masked == []
    assert "continuation_tokens" in json.dumps(catalogue["nim_evo2_score"]["input"])
    assert "inherit_secrets" in json.dumps(catalogue["sub_workflow"]["input"])
