"""The backend masks exactly the names the contract's shared example list marks as secret."""

from __future__ import annotations

import pytest

from bionodulo.contract.secret_keys import SECRET_KEY_ENDINGS, SECRET_KEY_EXAMPLES, SECRET_KEY_WORDS, TOKEN_COUNT_WORDS
from bionodulo.core.credentials import REDACTED, is_secret_key, redact_tree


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
def test_every_count_word_makes_token_a_count(count: str) -> None:
    for key in (f"{count}_tokens", f"token_{count}", f"{count}Tokens", f"{count}tokens"):
        assert not is_secret_key(key), key
    assert is_secret_key(f"{count}_access_secret")
