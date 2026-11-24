"""The backend masks exactly the names the contract's shared example list marks as secret."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from bionodulo.contract.secret_keys import (
    COUNT_NAME_ENDINGS,
    ORDINARY_PLURALS,
    PASS_COUNT_WORDS,
    SECRET_KEY_ENDINGS,
    SECRET_KEY_EXAMPLES,
    SECRET_KEY_WORDS,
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


def _credential_words() -> list[str]:
    singular = [word for word in SECRET_KEY_WORDS if word != "token" and "_" not in word]
    return [*singular, *(word + "s" for word in singular), *TOKEN_CREDENTIAL_WORDS]


def test_a_credential_word_keeps_a_token_a_credential() -> None:
    for credential in _credential_words():
        for count in (*TOKEN_COUNT_WORDS, *TOKENS_COUNT_WORDS):
            keys = [f"{credential}_{count}_tokens", f"{count}_{credential}_token"]
            if count not in COUNT_NAME_ENDINGS:
                keys.append(f"{credential}_token_{count}")
            for key in keys:
                assert is_secret_key(key), key


@pytest.mark.parametrize("ending", COUNT_NAME_ENDINGS)
def test_a_name_that_ends_in_count_is_a_number_whatever_it_counts(ending: str) -> None:
    for credential in (*_credential_words(), "token", "tokens"):
        assert not is_secret_key(f"{credential}_{ending}"), credential
        assert not is_secret_key(f"{credential}_token_{ending}"), credential
    # Only as the last word: a count word in front does not hide a secret.
    assert is_secret_key(f"{ending}_api_key")
    assert is_secret_key(ending + "_password")
    assert not is_secret_key(ending)


@pytest.mark.parametrize("word", ORDINARY_PLURALS)
def test_an_everyday_plural_alone_is_data_but_with_an_owner_in_front_a_secret(word: str) -> None:
    assert not is_secret_key(word) and not is_secret_key(word.upper())
    assert redact_tree({word: ["sample", "lane"]}) == {word: ["sample", "lane"]}
    assert is_secret_key(f"api_{word}") and is_secret_key(f"access_{word}") and is_secret_key(f"session{word}")


@pytest.mark.parametrize("word", PASS_COUNT_WORDS)
def test_a_pass_after_a_word_that_counts_or_orders_passes_stays_visible(word: str) -> None:
    assert not is_secret_key(f"{word}_pass")
    assert is_secret_key(f"{word}_password")


def test_a_pass_after_any_other_word_or_alone_is_a_password() -> None:
    for key in ("pass", "PASS", "db_pass", "dbPass", "smtp-pass", "user.pass", "ftp_pass"):
        assert is_secret_key(key), key
    for key in ("dbpass", "passage", "bypass", "pass_filter", "variants_pass_vcf", "passes"):
        assert not is_secret_key(key), key


def test_a_switch_about_secrets_shows_its_true_or_false_but_not_a_list() -> None:
    """A switch has a secret's name: its yes or no stays visible, anything else under that name is masked."""
    assert redact_tree({"inherit_secrets": True, "include_credentials": False, "pass": True}) == {
        "inherit_secrets": True,
        "include_credentials": False,
        "pass": True,
    }
    assert redact_tree({"include_secrets": ["hidden"], "allow_tokens": "hidden", "pass": 1234}) == {
        "include_secrets": REDACTED,
        "allow_tokens": REDACTED,
        "pass": REDACTED,
    }


_BASE_SECRET_KEY_PARTS = frozenset(
    {"apikey", "api_key", "authorization", "auth", "bearer", "client_secret", "credential", "key", "password",
     "secret", "token"}
)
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


def test_the_old_rule_helper_is_that_rule() -> None:
    assert _base_rule("apiKey") and _base_rule("accessToken") and _base_rule("max_tokens") is False
    assert not _base_rule("api_keys") and not _base_rule("inherit_secrets") and not _base_rule("pass")


_SAMPLE_VALUES = {"INT": 3, "FLOAT": 0.5, "BOOLEAN": True}


def test_no_number_or_switch_parameter_of_the_catalogue_becomes_masked() -> None:
    """A count or a yes/no parameter the backend showed before stays visible in dry-run plans and tool output."""
    catalogue = json.loads(_NODE_METADATA.read_text(encoding="utf-8"))
    newly_masked = sorted(
        f"{node_id}.{name}"
        for node_id, meta in catalogue.items()
        for section in (meta.get("input") or {}).values()
        if isinstance(section, dict)
        for name, spec in section.items()
        if isinstance(spec, list) and spec and spec[0] in _SAMPLE_VALUES
        if redact_tree({name: _SAMPLE_VALUES[spec[0]]}) != {name: _SAMPLE_VALUES[spec[0]]} and not _base_rule(name)
    )
    assert newly_masked == []
    assert "continuation_tokens" in json.dumps(catalogue["nim_evo2_score"]["input"])
    assert "inherit_secrets" in json.dumps(catalogue["sub_workflow"]["input"])
