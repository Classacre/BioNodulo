"""The word next to "key" or "keys" decides: a provider's keys are a secret, a key that selects a column is not.

Contract rules 6 and 7 (bionodulo/contract/secret_keys.py). test_secret_keys.py holds the property against the
earlier rules; this file checks the two directions of this change by themselves, the shipped catalogue parameter by
parameter, and the dry-run preview, which masks a secret parameter's value inside the command it shows.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.contract.secret_keys import (
    COUNT_NAME_ENDINGS,
    KEY_DATA_FOLLOWERS,
    KEY_DATA_WORDS,
    KEY_OWNER_WORDS,
    SECRET_KEY_ENDINGS,
)
from bionodulo.core.credentials import REDACTED, _name_words, is_secret_key, redact_tree
from bionodulo.execution.engine.dry_run import redact_command
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.command_node import CommandNode

from tests.contract.test_secret_keys import (
    _OTHER_SEPARATORS,
    _catalogue_parameters,
    _corpus_words,
    _spellings,
    _tip_rule,
)

_SAMPLE_VALUES = {"INT": 3, "FLOAT": 0.5, "BOOLEAN": True}

# The shipped parameters that select a column, a field or a name with a word "key" and were masked until contract
# rule 7: (node, parameter, type). Reviewed one by one against what the node does with the value.
BECOME_SHOWN = {
    ("anndata_manipulate", "batch_key", "STRING"),  # an obs column of batches (scanpy batch_key)
    ("anndata_manipulate", "key_name", "STRING"),  # the name of the new obs or var column
    ("anndata_manipulate", "target_key", "STRING"),  # the obs or var key a column is copied to
    ("biobox_add_taxid", "key_col", "INT"),  # the column of contig or bin identifiers
    ("biom_convert", "header_key", "STRING"),  # an observation metadata key written as a TSV column
    ("cache_control", "cache_key", "STRING"),  # a label for the cache entry; a hash when empty
    ("campaign_config_builder", "annotate_key", "STRING"),  # a JSONL column name
    ("cell2location", "cell_type_key", "STRING"),  # the obs column of cell types
    ("column_order_header_sort", "key_column", "INT"),  # the identifier column kept leftmost
    ("counter_accumulator", "accumulator_key", "STRING"),  # the name of the counter
    ("csv_to_json", "key_column", "STRING"),  # the column the JSON object is keyed by
    ("csvtk_rename2", "key_capt_idx", "INT"),  # the capture group that holds the key
    ("csvtk_rename2", "key_miss_repl", "STRING"),  # the text written for a key with no value
    ("csvtk_replace", "key_capt_idx", "INT"),
    ("csvtk_replace", "key_miss_repl", "STRING"),
    ("merge_tables", "join_key", "STRING"),  # the shared column
    ("merge_tables", "key_column_a", "STRING"),  # the key column of table A
    ("merge_tables", "key_column_b", "STRING"),  # the key column of table B
    ("parallel_for", "sort_key", "STRING"),  # the field items are sorted by
    ("seqkit_replace", "key_capt_idx", "INT"),
    ("seqkit_replace", "key_miss_repl", "STRING"),
}

# Shipped parameters without a word "key" whose classification changed with contract rules 6 and 8, reviewed against
# what the node does with the value: HTTP Request's auth mode is none, bearer or basic; a webhook address is itself
# the credential.
SHOWN_AS_A_KIND = {("http_request", "auth_mode", "STRING")}
MASKED_AS_AN_ADDRESS = {("notification", "webhook_url", "STRING"), ("workflow_trigger", "webhook_url", "STRING")}

# Shipped parameters with a word "key" that stay masked, and why. A key next to a word on neither list stays a
# secret (contract rule 7), whatever the node does with it.
STAY_MASKED = {
    ("anndata_manipulate", "key", "STRING"): "a bare key",
    ("anndata_manipulate", "new_key", "STRING"): "new is on neither list: the new key of a rotation is a secret",
    ("best_so_far", "key", "STRING"): "a bare key",
    ("biscot", "key", "TSV"): "a bare key",
    ("csvtk_gather", "key", "STRING"): "a bare key",
    ("csvtk_spread", "key", "STRING"): "a bare key",
    ("dictionary", "key", "STRING"): "a bare key",
    ("extract_metaphlan_database", "database_key", "STRING"): "database is on neither list: an encryption key",
    ("fragpipe", "ionquant_key", "STRING"): "a licence key",
    ("fragpipe", "msfragger_key", "STRING"): "a licence key",
    ("json_operations", "key", "STRING"): "a bare key",
    ("msfragger", "license_key", "STRING"): "a licence key",
    ("ncbi_efetch", "api_key", "STRING"): "an API key",
    ("notification", "secret_key", "STRING"): "a secret key",
    ("s3_download", "key", "STRING"): "a bare key",
    ("s3_upload", "key", "STRING"): "a bare key",
    ("vcflib_vcfannotate", "key", "STRING"): "a bare key",
    ("yaml_operations", "key", "STRING"): "a bare key",
}


def _shown(name: str, kind: str) -> bool:
    value = _SAMPLE_VALUES.get(kind, "value")
    return redact_tree({name: value}) == {name: value}


def _shown_by_tip(name: str, kind: str) -> bool:
    return kind == "BOOLEAN" or not _tip_rule(name)


def test_the_parameters_that_select_a_column_by_key_are_shown_and_nothing_else_changes() -> None:
    parameters = _catalogue_parameters()
    became_shown = {(node, name, kind) for node, name, kind in parameters if _shown(name, kind)
                    and not _shown_by_tip(name, kind)}
    became_masked = {(node, name, kind) for node, name, kind in parameters if not _shown(name, kind)
                     and _shown_by_tip(name, kind)}
    assert became_shown == BECOME_SHOWN | SHOWN_AS_A_KIND
    assert became_masked == MASKED_AS_AN_ADDRESS
    for parameter, reason in STAY_MASKED.items():
        assert parameter in parameters and not _shown(parameter[1], parameter[2]), (parameter, reason)
    # Every other shipped parameter with a word key or keys is a credential, a true or false, or a plain list.
    with_key = {(node, name, kind) for node, name, kind in parameters
                if {"key", "keys"} & set(_name_words(name))}
    rest = with_key - BECOME_SHOWN - set(STAY_MASKED)
    assert {name for _node, name, _kind in rest if not _shown(name, _kind)} == {"api_key", "ncbi_api_key"}
    assert {name for _node, name, _kind in rest if _shown(name, _kind)} == {
        "join_keys", "keep_key", "keys", "obs_keys", "sort_by_key", "var_keys",
    }


def _owner_names() -> list[str]:
    """A provider or credential word before key or keys, alone and with each corpus word in front or behind."""
    words = _corpus_words()
    names: list[str] = []
    for owner, key in itertools.product(KEY_OWNER_WORDS, ("key", "keys")):
        names.extend(_spellings((owner, key), separators=_OTHER_SEPARATORS))
        for word in words:
            names.extend(_spellings((word, owner, key)))
            if word in COUNT_NAME_ENDINGS:
                continue
            # Written as one word, a name is read by its ending, as every ending of the rule is: "awskeysfile" is
            # shown, as "accesskeysfile" always was; "myawskeys" is masked.
            run_together = "".join(atom for part in (owner, key, word) for atom in part.split("_"))
            names.extend(name for name in _spellings((owner, key, word)) if name != run_together)
    return names


def test_a_provider_or_credential_before_key_or_keys_is_a_secret_in_every_spelling() -> None:
    names = _owner_names()
    assert len(names) > 100_000
    shown = [name for name in names if not is_secret_key(name)]
    assert shown == [], shown[:60]
    for name in ("aws_keys", "openai_keys", "github_keys", "AWS_KEYS", "awsKeys", "awskeys", "my_aws_keys",
                 "aws_keys_file", "aws.keys", "hf-keys", "aws keys"):
        assert is_secret_key(name), name
    # A count of them is a number, as every name that ends in count is.
    assert not is_secret_key("aws_keys_count")


def test_an_owner_anywhere_keeps_a_key_a_secret_next_to_a_data_word() -> None:
    for owner in KEY_OWNER_WORDS:
        for data in KEY_DATA_WORDS:
            for name in (f"{owner}_{data}_key", f"{data}_key_{owner}", f"{data}_{owner}_key"):
                assert is_secret_key(name), name
        for follower in KEY_DATA_FOLLOWERS:
            for name in (f"{owner}_key_{follower}", f"key_{follower}_{owner}"):
                assert is_secret_key(name), name


def test_a_key_next_to_a_data_word_is_data_and_every_other_word_still_counts() -> None:
    for data in KEY_DATA_WORDS:
        for name in _spellings((data, "key")) - {f"{data}key"}:
            assert not is_secret_key(name), name
        for name in (f"{data}_key_password", f"{data}_key_token", f"{data}_key_db_pass",
                     f"x_accesskey_{data}_key", f"{data}_key_githubkey", f"{data}_key_api_key", f"key_{data}"):
            assert is_secret_key(name), name
    for follower in KEY_DATA_FOLLOWERS:
        for name in _spellings(("key", follower)) - {f"key{follower}"}:
            assert not is_secret_key(name), name
        assert is_secret_key(f"key_{follower}_secret") and is_secret_key(f"{follower}_key")
    # A bare key and a key next to a word on neither list stay as they were.
    for name in ("key", "KEY", "license_key", "new_key", "database_key", "primary_key", "map_key", "key_id",
                 "key_value", "public_key"):
        assert is_secret_key(name), name


def test_the_word_lists_cannot_read_as_a_secret_or_hide_one() -> None:
    endings = (*SECRET_KEY_ENDINGS, *(f"{owner}key" for owner in KEY_OWNER_WORDS))
    for data in KEY_DATA_WORDS:
        assert not f"{data}key".endswith(endings), data
        assert not is_secret_key(data), data
    for follower in KEY_DATA_FOLLOWERS:
        assert not is_secret_key(follower), follower
    assert not set(KEY_DATA_WORDS) & set(KEY_OWNER_WORDS)
    assert not set(KEY_DATA_FOLLOWERS) & set(KEY_OWNER_WORDS)
    # Plain lists of keys stay plain lists: the shipped ones and CP-49's readable table.
    for name in ("keys", "sort_keys", "join_keys", "obs_keys", "var_keys", "primary_keys", "column_keys"):
        assert not is_secret_key(name), name


class _KeyColumnPreview(CommandNode):
    NODE_ID = "key_names_preview"
    COMMAND = ["join_tool", "--key-col", "{params.key_col}", "--password", "{params.password}",
               "--lanes", "{params.lanes}", "{params.sample}", "--pw={params.password}"]
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("result",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {
                "key_col": ("INT", {"default": 1}),
                "password": ("STRING", {"default": ""}),
                "lanes": ("INT", {"default": 1}),
                "sample": ("STRING", {"default": ""}),
            }
        }


class _Registry:
    def get(self, node_type: str) -> type | None:
        return {"key_names_preview": _KeyColumnPreview}.get(node_type)


async def _preview(tmp_path: Path, params: dict[str, Any]) -> dict[str, Any]:
    workflow = {
        "nodes": [{"id": "join", "type": "key_names_preview", "params": params, "outputs": {"result": {}}}],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry())
    preview = await executor.dry_run("key-names", workflow)
    return preview["nodes"][0]


@pytest.mark.asyncio
async def test_the_dry_run_shows_a_key_column_and_masks_a_short_password_only_where_it_stands(tmp_path: Path) -> None:
    plan = await _preview(tmp_path, {"key_col": 1, "password": "1", "lanes": 12, "sample": "sample_1.tsv"})

    assert plan["params"] == {"key_col": 1, "password": REDACTED, "lanes": 12, "sample": "sample_1.tsv"}
    # The password "1" is masked where it is an argument or a flag's value, not inside "12" or "sample_1.tsv"; the
    # key column, the same "1", is an argument of its own and shares its mask: a shown command cannot tell them apart.
    assert plan["command"] == [
        "join_tool", "--key-col", REDACTED, "--password", REDACTED, "--lanes", "12", "sample_1.tsv",
        f"--pw={REDACTED}",
    ]

    plan = await _preview(tmp_path, {"key_col": 1, "password": "hunter", "lanes": 1, "sample": "sample_1.tsv"})
    assert plan["command"] == [
        "join_tool", "--key-col", "1", "--password", REDACTED, "--lanes", "1", "sample_1.tsv", f"--pw={REDACTED}",
    ]
    assert json.dumps(plan).count("hunter") == 0


def test_a_short_secret_attached_to_a_one_letter_option_is_masked() -> None:
    assert redact_command(["mysql", "-uroot", "-ppw1", "db"], {"password": "pw1"}) == [
        "mysql", "-uroot", f"-p{REDACTED}", "db",
    ]
    assert redact_command(
        ["sshpass", "-pab12", "ssh", "host"], {"ssh_password": "ab12"}
    ) == ["sshpass", f"-p{REDACTED}", "ssh", "host"]
    assert redact_command("mysql -uroot -ppw1 db && echo '-ppw1'", {"password": "pw1"}) == (
        f"mysql -uroot -p{REDACTED} db && echo '-p{REDACTED}'"
    )
    # The option's letter must start the argument or word, and the secret must end there.
    params = {"password": "1"}
    command = ["tool", "-t12", "x-p1", "a.-p1", "--p1", "sample_1.tsv", "-p1"]
    assert redact_command(command, params) == [
        "tool", "-t12", "x-p1", "a.-p1", "--p1", "sample_1.tsv", f"-p{REDACTED}",
    ]


def test_a_long_secret_is_masked_inside_any_argument() -> None:
    token = "tok-abcdef123456"
    params = {"api_key": token, "db_password": "example", "sort_key": "1"}
    command = [
        "curl", f"https://host/x?token={token}&page=1", f"-p{token}", f"--header=Bearer {token}", "examples/1.txt",
    ]
    assert redact_command(command, params) == [
        "curl", f"https://host/x?token={REDACTED}&page=1", f"-p{REDACTED}", f"--header=Bearer {REDACTED}",
        "examples/1.txt",
    ]
    shell = (
        "cat > auth.json <<'JSON'\n{\"db_password\": \"example\"}\nJSON\n"
        f"tool --db 'mongodb://root:example@host' --examples examples/ --url 'https://h/?t={token}'"
    )
    assert redact_command(shell, params) == (
        "cat > auth.json <<'JSON'\n{\"db_password\": \"***\"}\nJSON\n"
        "tool --db 'mongodb://root:***@host' --examples examples/ --url 'https://h/?t=***'"
    )


def test_the_preview_of_an_argument_list_masks_secrets_no_parameter_name_gives_away() -> None:
    # The parameters are called "source" and "login": nothing in their names says secret.
    params = {"source": "https://alice:hunter2@data.example/reads.fq", "login": "alice:s3cret"}
    command = ["curl", "-u", "alice:s3cret", "-o", "reads.fq", "https://alice:hunter2@data.example/reads.fq"]

    shown = redact_command(command, params)

    assert shown is not None and "hunter2" not in " ".join(shown) and "s3cret" not in " ".join(shown)
    assert shown[:2] == ["curl", "-u"] and shown[3:5] == ["-o", "reads.fq"]


class _ShellPreview(CommandNode):
    NODE_ID = "shell_preview"
    SHELL = True
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("result",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"command": ("STRING", {"default": ""})}}

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        return str(inputs["command"])


@pytest.mark.asyncio
async def test_the_plan_of_a_shell_command_shows_no_secret_written_into_it(tmp_path: Path) -> None:
    command = (
        "curl -u alice:s3cret -H 'Authorization: Bearer tok-0123456789' 'https://bob:hunter2@data.example/x?db=n&id=1'"
        " > out.txt"
    )
    registry = SimpleNamespace(get=lambda node_type: _ShellPreview)
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry)
    workflow = {"nodes": [{"id": "s", "type": "shell_preview", "params": {"command": command}}], "edges": []}

    plan = (await executor.dry_run("shell", workflow))["nodes"][0]

    assert plan["command"] == (
        "curl -u alice:*** -H 'Authorization: ***' 'https://bob:***@data.example/x?db=n&id=1' > out.txt"
    )
    assert plan["params"]["command"].startswith("curl -u alice:***")
    for secret in ("s3cret", "tok-0123456789", "hunter2"):
        assert secret not in json.dumps(plan)
