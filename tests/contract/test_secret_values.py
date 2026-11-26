"""Contract rules 8 to 10 and the masked read written back.

Rule 6 learnt the credentials that shipped nodes and common tools hold under ordinary names (a webhook address, a
database URL, a cookie); rule 8 shows the names that only say which kind of secret is meant (``auth_mode``); rule 9
reads the members of headers and query parameters; rule 10 shows the name of a stored secret a node refers to.
``restore_masked`` reads a value written back over a masked read: a mask means "unchanged".
"""

from __future__ import annotations

import itertools
import json

import pytest

from bionodulo.contract.secret_keys import (
    MEMBER_LIST_NAMES,
    SECRET_KEY_PLURAL_WORDS,
    SECRET_KEY_WORDS,
    SECRET_KIND_FOLLOWERS,
    STORED_SECRET_NAME_PARAMETERS,
)
from bionodulo.core.credentials import REDACTED, holds_members, is_secret_key, redact_tree, restore_masked

from tests.contract.test_secret_keys import _corpus_words, _spellings

# Credentials held under ordinary names, as shipped nodes and common tools spell them. An address that carries its
# own login is read by its ending (rule 6), with any words in front; a new secret word anywhere in the name.
ADDRESS_NAMES = (
    ("webhook", "url"), ("slack", "webhook"), ("discord", "webhook", "url"), ("database", "url"), ("db", "url"),
    ("connection", "string"), ("postgres", "connection", "string"), ("conn", "str"), ("sas", "url"),
    ("signed", "url"), ("presigned", "url"), ("session", "cookie"),
)
WORD_NAMES = (("cookie",), ("dsn",), ("db", "dsn"), ("pwd",), ("db", "pwd"), ("irods", "pwd"), ("passkey",))


@pytest.mark.parametrize("words", ADDRESS_NAMES, ids="_".join)
def test_an_address_that_carries_its_login_is_masked_in_every_spelling(words: tuple[str, ...]) -> None:
    for name in _spellings(words, separators=(" ", "/")):
        assert is_secret_key(name), name
    for word in _corpus_words():
        for name in _spellings((word, *words)):
            assert is_secret_key(name), name
    assert is_secret_key("_".join(words) + "s")


@pytest.mark.parametrize("words", WORD_NAMES, ids="_".join)
def test_a_new_secret_word_is_masked_wherever_it_stands(words: tuple[str, ...]) -> None:
    run_together = "".join(words)
    for name in _spellings(words, separators=(" ", "/")) - ({run_together} if len(words) > 1 else set()):
        assert is_secret_key(name), name
    for word in _corpus_words():
        if word in SECRET_KIND_FOLLOWERS or word in ("count", "counts"):
            continue  # pwd_type names a kind (rule 8); pwd_count is a number (rule 2)
        for parts in ((word, *words), (*words, word)):
            for name in _spellings(parts) - {"".join(parts).replace("_", "")}:
                assert is_secret_key(name), name


def test_the_new_words_stay_words_of_their_own() -> None:
    for name in ("pwdnamatrix", "cookiecutter", "webhook_timeout", "webhook_method", "url", "base_url", "dsnamer",
                 "status_url", "poll_url", "so_url", "webhook_url_configured_count"):
        assert not is_secret_key(name), name
    # A true or false that says whether there is one still shows.
    assert redact_tree({"webhook_url_configured": True}) == {"webhook_url_configured": True}


KIND_WORDS = tuple(word for word in (*SECRET_KEY_WORDS, *SECRET_KEY_PLURAL_WORDS)
                   if "_" not in word and not word.endswith(("key", "keys")))


@pytest.mark.parametrize("follower", SECRET_KIND_FOLLOWERS)
def test_a_secret_word_before_a_kind_word_names_the_kind_not_the_secret(follower: str) -> None:
    for word in KIND_WORDS:
        for name in _spellings((word, follower)) - {word + follower}:
            assert not is_secret_key(name), name
        # Judged by its other words: a second secret, or a word that ends like one, keeps it masked.
        for name in (f"{word}_{follower}_password", f"x_accesstoken_{word}_{follower}", f"{word}_{follower}_db_pass",
                     f"auth_token_{word}_{follower}", f"{follower}_{word}", f"{word}_{follower}_secret"):
            assert is_secret_key(name), name
    # A key is read by rule 7 alone.
    for name in (f"key_{follower}_secret", f"apikey_{follower}", f"passkey_{follower}", f"api_key_{follower}",
                 f"aws_key_{follower}"):
        assert is_secret_key(name), name


def test_the_kind_words_cannot_read_as_a_secret() -> None:
    for follower in SECRET_KIND_FOLLOWERS:
        assert not is_secret_key(follower), follower
    assert "id" not in SECRET_KIND_FOLLOWERS  # a Vault secret_id is a credential
    assert is_secret_key("secret_id") and is_secret_key("client_secret")


@pytest.mark.parametrize("name", [*MEMBER_LIST_NAMES, "requestHeaders", "http_headers", "extra_query_params"])
def test_headers_and_query_parameters_show_their_members_but_the_secret_ones(name: str) -> None:
    assert holds_members(name) and not is_secret_key(name)
    members = {"X-API-Key": "k1", "Authorization": "Bearer t1", "Cookie": "c1", "api_key": "k2", "Accept": "text/csv",
               "q": "BRCA1", "page": 2}
    masked = {"X-API-Key": REDACTED, "Authorization": REDACTED, "Cookie": REDACTED, "api_key": REDACTED,
              "Accept": "text/csv", "q": "BRCA1", "page": 2}
    assert json.loads(redact_tree({name: json.dumps(members)})[name]) == masked
    assert redact_tree({name: members}) == {name: masked}
    plain = json.dumps({"Accept": "text/csv"})
    assert redact_tree({name: plain}) == {name: plain}
    # Text that is not JSON: masked whole when it names a secret member, shown when it names none.
    for text in ("Authorization: Bearer t1", "Accept: text/csv\nX-Api-Key: k1", "q=1&api_key=k2", "?token=t2",
                 '{"Authorization": "Bearer t1"', "cookie=c1; theme=dark"):
        assert redact_tree({name: text}) == {name: REDACTED}, text
    for text in ("Accept: text/csv", "q=BRCA1&page=2", "sample_a,sample_b", "", "{}"):
        assert redact_tree({name: text}) == {name: text}, text


def test_the_column_headers_of_a_table_node_stay_shown() -> None:
    # column_remove_by_header names columns in its "headers": no member is a secret.
    assert redact_tree({"headers": "sample_1,sample_2,gene"}) == {"headers": "sample_1,sample_2,gene"}


def _node(node_type: str, **params: object) -> dict[str, object]:
    return {"id": "n1", "type": node_type, "params": params}


def test_a_node_shows_the_name_of_the_stored_secret_it_refers_to() -> None:
    assert STORED_SECRET_NAME_PARAMETERS == {"notification": ("secret_key",)}
    workflow = {"nodes": [_node("notification", secret_key="SLACK_TEAM_HOOK", webhook_url="https://hooks/x/y",
                                smtp_password="pw-1")], "edges": []}
    assert redact_tree(workflow)["nodes"][0]["params"] == {
        "secret_key": "SLACK_TEAM_HOOK", "webhook_url": REDACTED, "smtp_password": REDACTED}
    for value in ("https://hooks.slack.com/services/T/B/X", "two words", "user@host", "C:/secrets", "x" * 129, 7):
        assert redact_tree(_node("notification", secret_key=value))["params"]["secret_key"] == REDACTED, value
    assert redact_tree(_node("notification", secret_key=""))["params"]["secret_key"] == ""
    # Only that node's parameter, and only in a whole node: alone the name reads as the rule reads it.
    assert redact_tree(_node("other", secret_key="SLACK_TEAM_HOOK"))["params"]["secret_key"] == REDACTED
    assert redact_tree({"secret_key": "SLACK_TEAM_HOOK"}) == {"secret_key": REDACTED}


def test_an_empty_secret_can_be_told_from_a_set_one() -> None:
    value = {"password": "", "token": None, "api_key": "k", "api_keys": [], "headers": json.dumps({"Cookie": ""})}
    assert redact_tree(value, keep_empty=True) == {
        "password": "", "token": None, "api_key": REDACTED, "api_keys": REDACTED, "headers": json.dumps({"Cookie": ""})}
    assert redact_tree(value)["password"] == REDACTED


def test_a_schema_is_left_as_it_is_when_asked() -> None:
    node = {"params": {"api_key": "k"}, "node_info": {"input": {"optional": {"api_key": ["STRING", {}]}}}}
    assert redact_tree(node, schema_keys=frozenset({"node_info"})) == {
        "params": {"api_key": REDACTED}, "node_info": node["node_info"]}


STORED = {
    "nodes": [
        {"id": "a", "type": "http_request", "params": {
            "bearer_token": "t1", "url": "https://x", "headers": json.dumps({"X-API-Key": "k1", "Accept": "a"})}},
        {"id": "b", "type": "notification", "params": {"webhook_url": "https://hooks/1", "secret_key": "https://h/2"}},
        {"id": "c", "type": "container", "params": {"env": [{"name": "OPENAI_API_KEY", "value": "sk-1"}]}},
    ],
    "edges": [],
}


def test_a_masked_read_written_back_unchanged_is_the_stored_workflow() -> None:
    written = json.loads(json.dumps(redact_tree(STORED)))
    written["nodes"].reverse()  # matched by id, not by position
    restored = restore_masked(written, STORED)
    assert {node["id"]: node for node in restored["nodes"]} == {node["id"]: node for node in STORED["nodes"]}


def test_a_mask_means_unchanged_and_any_other_value_is_written() -> None:
    written = json.loads(json.dumps(redact_tree(STORED)))
    first = written["nodes"][0]["params"]
    first["url"] = "https://y"
    first["headers"] = json.dumps({"X-API-Key": REDACTED, "Accept": "b", "X-Trace": "1"})
    written["nodes"][1]["params"]["webhook_url"] = "https://hooks/new"
    written["nodes"][2]["params"]["env"].append({"name": "HF_TOKEN", "value": REDACTED})
    restored = restore_masked(written, STORED)
    a, b, c = restored["nodes"]
    assert a["params"]["bearer_token"] == "t1" and a["params"]["url"] == "https://y"
    assert json.loads(a["params"]["headers"]) == {"X-API-Key": "k1", "Accept": "b", "X-Trace": "1"}
    assert b["params"] == {"webhook_url": "https://hooks/new", "secret_key": "https://h/2"}
    # A mask with nothing behind it is left out, not written as the text "***".
    assert c["params"]["env"] == [{"name": "OPENAI_API_KEY", "value": "sk-1"}, {"name": "HF_TOKEN"}]


def test_a_mask_with_nothing_stored_is_left_out_and_an_empty_value_is_written() -> None:
    assert restore_masked({"api_key": REDACTED, "password": "", "model": "small"}, {}) == {
        "password": "", "model": "small"}
    assert restore_masked({"headers": REDACTED, "query_params": REDACTED}, {"headers": "Authorization: x"}) == {
        "headers": "Authorization: x"}
    # "***" under a name that is no secret is a value like any other.
    assert restore_masked({"message": REDACTED, "pattern": REDACTED}, {"message": "hi"}) == {
        "message": REDACTED, "pattern": REDACTED}


def test_a_masked_pair_value_comes_from_the_stored_pair_of_the_same_name() -> None:
    stored = {"env": [{"name": "API_KEY", "value": "S1"}, {"name": "DB_PASSWORD", "value": "S2"}]}
    # A pair put in front, the stored ones moved and one written in another case.
    written = {"env": [
        {"name": "NEW_TOKEN", "value": REDACTED},
        {"name": "db_password", "value": REDACTED},
        {"name": "API_KEY", "value": REDACTED},
    ]}
    assert restore_masked(written, stored) == {"env": [
        {"name": "NEW_TOKEN"}, {"name": "db_password", "value": "S2"}, {"name": "API_KEY", "value": "S1"}]}
    # A pair renamed in place is a new pair: the value stored under the old name is not moved to it.
    renamed = {"env": [{"name": "OTHER_KEY", "value": REDACTED}, {"name": "DB_PASSWORD", "value": REDACTED}]}
    assert restore_masked(renamed, stored) == {"env": [{"name": "OTHER_KEY"}, {"name": "DB_PASSWORD", "value": "S2"}]}
    assert restore_masked({"credential": {"key": "OTHER_KEY", "value": REDACTED}},
                          {"credential": {"key": "API_KEY", "value": "S1"}}) == {"credential": {"key": "OTHER_KEY"}}
    # Pairs of one name stand for the stored pairs of that name in their order.
    twice = {"env": [{"name": "API_KEY", "value": "S1"}, {"name": "API_KEY", "value": "S3"}]}
    assert restore_masked(json.loads(json.dumps(redact_tree(twice))), twice) == twice
    # A header list in JSON text is read the same way.
    headers = json.dumps([{"key": "Authorization", "value": "Bearer abc"}, {"key": "X-API-Key", "value": "k1"}])
    written_headers = json.dumps([{"key": "X-API-Key", "value": REDACTED}, {"key": "Authorization", "value": REDACTED}])
    assert json.loads(restore_masked({"headers": written_headers}, {"headers": headers})["headers"]) == [
        {"key": "X-API-Key", "value": "k1"}, {"key": "Authorization", "value": "Bearer abc"}]


def test_a_node_written_with_another_type_restores_no_mask() -> None:
    stored = {"nodes": [{"id": "s3", "type": "custom_s3_upload", "params": {
        "secret_key": "ghp_" + "a" * 36, "bucket": "b"}}]}
    read = json.loads(json.dumps(redact_tree(stored)))
    assert read["nodes"][0]["params"]["secret_key"] == REDACTED
    # The same id under another type, whose rule 10 would show a name-shaped secret_key.
    written = {"nodes": [{"id": "s3", "type": "notification", "params": {"secret_key": REDACTED, "bucket": "b"}}]}
    restored = restore_masked(written, stored)
    assert restored == {"nodes": [{"id": "s3", "type": "notification", "params": {"bucket": "b"}}]}
    assert "ghp_" not in json.dumps(redact_tree(restored))
    # The same type keeps its stored value.
    assert restore_masked(read, stored) == stored


def test_every_kind_word_and_follower_pair_is_in_the_corpus() -> None:
    corpus_words = set(_corpus_words())
    for word, follower in itertools.product(KIND_WORDS, SECRET_KIND_FOLLOWERS):
        assert word in corpus_words and follower in corpus_words, (word, follower)
