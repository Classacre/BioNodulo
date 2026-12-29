"""The assistant reads an ordinary setting that merely stands beside a credential.

Everything under a secret-named group is hidden in its own place, and the same
text was hidden everywhere else in the file with it, so the assistant saw
``***`` for a region or a bucket it had every reason to read. Only a leaf whose
own name says it is a setting, and whose text the value rule leaves alone, is
no longer gathered as a copy of a secret, and only in a group that describes a
connection: under ``passwords`` the name of a member says whose password it is.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.ai.tools import ORDINARY_GROUP_MEMBER_NAMES
from bionodulo.core.credentials import REDACTED
from tests.test_secret_leftovers import ALIASED_COPIES, _read

KEY = "Kq8Wj5xAbCdEf"
REGION = "eu-west-1"


@pytest.mark.parametrize(("name", "text", "leaks"), ALIASED_COPIES, ids=[case[0] for case in ALIASED_COPIES])
def test_every_secret_a_neutral_key_repeats_is_still_hidden(
    tmp_path: Path, name: str, text: str, leaks: list[str]
) -> None:
    content = _read(tmp_path, name, text)["content"]

    for leak in leaks:
        assert leak not in content, (leak, content)


def test_a_region_beside_a_key_is_readable_where_it_stands_again(tmp_path: Path) -> None:
    document = {
        "aws_credentials": {"region": REGION, "secret_access_key": KEY},
        "storage": {"region": REGION, "bucket": "runs"},
    }

    content = json.loads(_read(tmp_path, "config.json", json.dumps(document))["content"])

    assert KEY not in json.dumps(content)
    # In its own place the name rule hides the whole group, whatever this says.
    assert content["aws_credentials"] == REDACTED
    assert content["storage"] == {"region": REGION, "bucket": "runs"}


def test_a_credential_under_an_ordinary_name_is_hidden_wherever_it_stands(tmp_path: Path) -> None:
    # "user" is one of the ordinary names, but the value rule reads an access
    # key id as a credential, so it is still gathered and hidden everywhere.
    key_id = "AKIAIOSFODNN7EXAMPLE"
    document = {"credentials": {"user": key_id}, "note": {"user": key_id}}

    content = json.loads(_read(tmp_path, "config.json", json.dumps(document))["content"])

    assert key_id not in json.dumps(content)
    assert content["note"] == {"user": REDACTED}


@pytest.mark.parametrize("group", ["passwords", "secrets", "db_passwords", "clientSecrets", "api_tokens", "apiKeys"])
@pytest.mark.parametrize("member", ["database", "user", "project", "host"])
def test_in_a_group_of_secrets_a_member_s_name_says_whose_it_is(tmp_path: Path, group: str, member: str) -> None:
    document = {group: {member: KEY, "nested": {"region": "Zq7-xKv9"}}, "steps": [KEY, "Zq7-xKv9", REGION]}

    content = json.loads(_read(tmp_path, "config.json", json.dumps(document))["content"])

    assert content == {group: REDACTED, "steps": [REDACTED, REDACTED, REGION]}


@pytest.mark.parametrize("group", ["credentials", "aws_credentials", "dbCredentials", "auth", "basic-auth", "dsn"])
def test_a_group_that_describes_a_connection_keeps_its_settings_readable(tmp_path: Path, group: str) -> None:
    document = {group: {"region": REGION, "password": KEY, "main": {"user": "ada"}}, "steps": [KEY, REGION, "ada"]}

    content = json.loads(_read(tmp_path, "config.json", json.dumps(document))["content"])

    assert content == {group: REDACTED, "steps": [REDACTED, REGION, "ada"]}


@pytest.mark.parametrize("inner", ["passwords", "tokens", "keys", "secrets"])
def test_a_group_of_secrets_inside_a_connection_is_one_of_secrets(tmp_path: Path, inner: str) -> None:
    document = {"credentials": {"region": REGION, inner: {"project": KEY}}, "steps": [KEY, REGION]}

    content = json.loads(_read(tmp_path, "config.json", json.dumps(document))["content"])

    assert content == {"credentials": REDACTED, "steps": [REDACTED, REGION]}


def test_the_list_of_ordinary_names_holds_no_name_a_secret_goes_by() -> None:
    from bionodulo.core.credentials import is_secret_key

    assert [name for name in ORDINARY_GROUP_MEMBER_NAMES if is_secret_key(name)] == []


def test_a_short_secret_under_another_name_is_not_spared(tmp_path: Path) -> None:
    # The rule is the list of names only: no length rule, because ALIASED_COPIES
    # holds five-letter secrets.
    document: dict[str, Any] = {"secrets": {"current": "LEAK1"}, "old": "LEAK1"}

    content = json.loads(_read(tmp_path, "config.json", json.dumps(document))["content"])

    assert content == {"secrets": REDACTED, "old": REDACTED}
