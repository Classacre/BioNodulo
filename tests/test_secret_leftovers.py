"""The secrets leftovers: plural names, "pass", four more password options, and no price list from GitHub.

A rule that masks must come with the names and commands it leaves readable: a
scientific file full of "passage", "tokens" and "n_pass", or a command with
the "-p" of mkdir, is damaged as much by over-masking as a config is by a leak.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.ai.assistant import _provider_model
from bionodulo.ai.tools import ToolContext, _redact_structured_text, execute_tool
from bionodulo.core.config import Settings
from bionodulo.core.credentials import (
    REDACTED,
    is_pass_name,
    is_secret_key,
    redact_argument_list,
    redact_error_text,
    redact_tree,
)
from bionodulo.execution.subprocess_runner import display_command
from bionodulo.nodes.command_node import _shown_shell_command

APP = Path(__file__).resolve().parents[1]
SECRET = "Kq8Wj5x"

# --- the names ------------------------------------------------------------------------------

SECRET_NAMES = [
    "credentials", "secrets", "passwords", "passphrases", "passphrase", "pass", "PASS", "Pass", "passwd",
    "db_pass", "dbPass", "DB_PASS", "smtp-pass", "user.pass", "ftp_passphrase", "sshPassphrase",
    "user_credentials", "clientSecrets", "inherit_secrets", "db_passwords", "my-credentials",
    "api_keys", "apiKeys", "API_KEYS", "access_keys", "private_keys", "secret_keys", "encryption_keys",
    "refreshTokens", "access_tokens", "id_tokens", "session_tokens", "accesstokens", "apikeys",
]

# Names of ordinary data and settings that no rule may take for a secret: the
# words of the audit's table, the plurals that are everyday words, the shipped
# nodes' own parameter names, and the near misses of each new rule.
ORDINARY_NAMES = [
    "passage", "passed", "pass_filter", "n_pass", "bypass", "compass", "passport", "passes", "pass_only",
    "passthrough", "buildpasses", "pass_input_to_catch", "variants_pass_vcf", "all_pass", "two_pass", "tag_pass",
    "first_pass", "num_pass", "max_pass", "qc_pass", "filter_pass", "high_pass", "band_pass", "multi_pass",
    "dbpass", "pass_count",
    "keys", "tokens", "obs_keys", "var_keys", "join_keys", "sort_keys", "primary_keys", "column_keys",
    "continuation_tokens", "max_tokens", "num_tokens", "prompt_tokens", "tokens_per_second", "maxTokens",
    "token_counts", "token_count", "key_count", "secret_count",
    "secretion", "secreted_proteins", "secretary", "credentialed", "monkeys", "keyword", "keywords",
    "author", "authors", "passwordless_login", "name", "value",
]


@pytest.mark.parametrize("name", SECRET_NAMES)
def test_plural_and_pass_names_are_secret(name: str) -> None:
    assert is_secret_key(name)


@pytest.mark.parametrize("name", ORDINARY_NAMES)
def test_ordinary_names_are_not_secret(name: str) -> None:
    assert not is_secret_key(name)


def test_the_names_of_the_shipped_nodes_that_mention_a_secret_are_the_ones_that_are_one() -> None:
    meta = json.loads((APP / "bionodulo" / "nodes" / "node_metadata.json").read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in meta.values():
        for section in ("required", "optional", "hidden"):
            names.update(node.get("input", {}).get(section) or {})
        names.update(node.get("output_name") or [])
    mentioning = {name for name in names if any(word in name.lower() for word in ("pass", "secret", "credential"))}

    assert {name for name in mentioning if is_secret_key(name)} == {
        "db_password", "inherit_secrets", "pass", "password", "secret_key", "smtp_password",
    }
    # Keys and tokens that are lists of column names or a model's budget.
    plurals = {name for name in names if name.endswith(("_keys", "_tokens")) or name in {"keys", "tokens"}}
    assert plurals and not any(is_secret_key(name) for name in plurals)


def test_a_pass_after_a_word_that_counts_or_orders_stays_readable() -> None:
    assert not is_pass_name("two_pass") and not is_pass_name("tag_pass") and not is_pass_name("nPass")
    assert is_pass_name("db_pass") and is_pass_name("pass") and is_pass_name("smtpPass")
    # In free text "pass" alone is a count or a flag ("pass: 12", a VCF's PASS).
    assert not is_pass_name("pass", bare=False) and is_pass_name("db_pass", bare=False)


def test_redact_tree_masks_the_plural_names_and_leaves_a_true_or_false_alone() -> None:
    tree = {
        "credentials": [{"user": "svc", "pass": SECRET}],
        "passwords": [SECRET],
        "secrets": {"a": SECRET},
        "passphrase": SECRET,
        "api_keys": [SECRET],
        "inherit_secrets": True,
        "pass": False,
        "keys": ["col_a", "col_b"],
        "tokens": ["the", "cat"],
        "n_pass": 2,
        "token_counts": {"a": 1},
    }

    assert redact_tree(tree) == {
        "credentials": REDACTED,
        "passwords": REDACTED,
        "secrets": REDACTED,
        "passphrase": REDACTED,
        "api_keys": REDACTED,
        "inherit_secrets": True,
        "pass": False,
        "keys": ["col_a", "col_b"],
        "tokens": ["the", "cat"],
        "n_pass": 2,
        "token_counts": {"a": 1},
    }
    # A secret that is a number (YAML reads "pass: 1234" as one) is still masked.
    assert redact_tree({"pass": 1234}) == {"pass": REDACTED}


def test_the_settings_dump_still_names_the_secrets_it_holds() -> None:
    dump = Settings(api_secrets={"provider": SECRET}).effective_dump()

    assert dump["api_secrets"] == {"provider": REDACTED}
    assert SECRET not in json.dumps(dump)


# --- the masked read of a file, whole and cut short --------------------------------------------

LEAKS = [f"LEAK{index}" for index in range(1, 9)]


def _read(tmp_path: Path, name: str, text: str, **arguments: Any) -> dict[str, Any]:
    (tmp_path / name).write_text(text, encoding="utf-8", newline="\n")
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))
    return execute_tool("read_workspace_file", {"path": name, **arguments}, ctx)["result"]


def _json_document(padding: int = 0) -> str:
    document = {
        "user": "bob",
        "credentials": [{"user": "svc", "pass": LEAKS[0]}],
        "passwords": [LEAKS[1], LEAKS[2]],
        "secrets": {"current": LEAKS[3]},
        "passphrase": LEAKS[4],
        "db_pass": LEAKS[5],
        "api_keys": [LEAKS[6]],
        "refreshTokens": [LEAKS[7]],
        "threads": 4,
        "samples": [{"sample": f"S{index:05d}", "lane": index % 8} for index in range(padding)],
    }
    return json.dumps(document, indent=2)


YAML_DOCUMENT = f"""\
user: bob
credentials:
  - user: svc
    pass: {LEAKS[0]}
passwords: [{LEAKS[1]}, {LEAKS[2]}]
secrets:
  current: {LEAKS[3]}
passphrase: {LEAKS[4]}
db_pass: {LEAKS[5]}
api_keys:
  - {LEAKS[6]}
refreshTokens: [{LEAKS[7]}]
threads: 4
"""

ENV_DOCUMENT = f"""\
user=bob
pass={LEAKS[0]}
credentials=svc:{LEAKS[1]}
passwords={LEAKS[2]}
secrets={LEAKS[3]}
passphrase={LEAKS[4]}
db_pass={LEAKS[5]}
SMTP_PASSWORDS={LEAKS[6]}
threads=4
"""


def _assert_no_leak(content: str) -> None:
    for leak in LEAKS:
        assert leak not in content, (leak, content)


@pytest.mark.parametrize("suffix", [".json", ".yaml"])
def test_the_values_under_the_new_names_are_masked_in_a_json_and_a_yaml_file(tmp_path: Path, suffix: str) -> None:
    text = _json_document() if suffix == ".json" else YAML_DOCUMENT

    content = _read(tmp_path, f"service{suffix}", text)["content"]

    _assert_no_leak(content)
    assert "bob" in content and "threads" in content


ALIASED_COPIES = [
    # (file name, text, the secrets that must go, a line that must stay)
    ("a.yaml", "secrets: &s {current: LEAK1, previous: LEAK1b}\nold: *s\nthreads: 4\n", ["LEAK1", "LEAK1b"]),
    ("b.yaml", "credentials: &c [LEAK2, LEAK2b]\nbackup: *c\nthreads: 4\n", ["LEAK2", "LEAK2b"]),
    ("c.yml", "secrets: &s\n  db:\n    password: LEAK3\n  tokens: [LEAK3b]\ncopy: *s\nthreads: 4\n", ["LEAK3", "LEAK3b"]),
    ("d.json", '{"secrets": {"a": "LEAK4", "b": ["LEAK4b"]}, "copy": "LEAK4", "other": ["LEAK4b"], "threads": 4}', ["LEAK4", "LEAK4b"]),
    ("e.json", '{"credentials": ["LEAK5", "LEAK5b"], "copy": ["LEAK5", "x"], "threads": 4}', ["LEAK5", "LEAK5b"]),
    # Under these names a member says whose password it is, also where its own name reads like a setting's.
    ("f.yaml", "passwords: {database: LEAK7, project: LEAK7b}\nrun: [LEAK7, LEAK7b]\nthreads: 4\n", ["LEAK7", "LEAK7b"]),
    ("g.yaml", "secrets: {user: LEAK8}\nalias: LEAK8\nthreads: 4\n", ["LEAK8"]),
]


@pytest.mark.parametrize(("name", "text", "leaks"), ALIASED_COPIES, ids=[case[0] for case in ALIASED_COPIES])
def test_a_copy_of_what_a_plural_name_holds_is_masked_under_a_neutral_key(
    tmp_path: Path, name: str, text: str, leaks: list[str]
) -> None:
    content = _read(tmp_path, name, text)["content"]

    for leak in leaks:
        assert leak not in content, (leak, content)
    assert "threads" in content


def test_the_keys_under_a_plural_name_are_not_taken_for_secrets(tmp_path: Path) -> None:
    text = '{"secrets": {"alpha": "LEAK6"}, "note": "alpha"}'

    content = json.loads(_read(tmp_path, "keys.json", text)["content"])

    assert content == {"secrets": REDACTED, "note": "alpha"}


@pytest.mark.parametrize("suffix", [".env", ".ini", ".cfg", ".conf", ".properties", ".toml"])
def test_the_values_under_the_new_names_are_masked_in_a_config_file(tmp_path: Path, suffix: str) -> None:
    content = _read(tmp_path, f"service{suffix}", ENV_DOCUMENT)["content"]

    _assert_no_leak(content)
    assert "user=bob" in content and "threads=4" in content


def test_a_json_file_cut_short_masks_what_it_still_shows(tmp_path: Path) -> None:
    text = _json_document(padding=400)
    assert len(text) > 16_000

    result = _read(tmp_path, "service.json", text)

    assert result["truncated"] is True
    _assert_no_leak(result["content"])
    assert '"user": "bob"' in result["content"] and '"sample": "S00000"' in result["content"]


def _cut_inside(tmp_path: Path, name: str, text: str, leak: str) -> str:
    """The masked read of *text* cut three characters into *leak*."""
    padded = text if name.endswith(".json") else "description: " + "x" * 260 + chr(10) + text
    limit = padded.index(leak) + 3
    assert limit >= 256, "the file read stops no earlier than 256 bytes"
    result = _read(tmp_path, name, padded, max_bytes=limit)
    assert result["truncated"] is True
    return result["content"]


@pytest.mark.parametrize("leak", LEAKS)
def test_a_json_file_cut_inside_a_secret_masks_what_it_still_shows(tmp_path: Path, leak: str) -> None:
    document = json.loads(_json_document())
    text = json.dumps({"description": "x" * 260, **document}, indent=2)

    content = _cut_inside(tmp_path, "service.json", text, leak)

    assert "LEAK" not in content


@pytest.mark.parametrize("leak", LEAKS)
def test_a_yaml_file_cut_inside_a_secret_masks_what_it_still_shows(tmp_path: Path, leak: str) -> None:
    assert "LEAK" not in _cut_inside(tmp_path, "service.yaml", YAML_DOCUMENT, leak)


@pytest.mark.parametrize("leak", LEAKS[:7])
def test_a_config_file_cut_inside_a_secret_masks_what_it_still_shows(tmp_path: Path, leak: str) -> None:
    assert "LEAK" not in _cut_inside(tmp_path, "service.env", ENV_DOCUMENT, leak)


def test_a_secret_that_goes_on_below_its_key_is_masked_in_a_cut_yaml_file(tmp_path: Path) -> None:
    text = f"credentials:\n  - user: svc\n    pass: {LEAKS[0]}\n  - user: ops\n    pass: {LEAKS[1]}\nuser: bob\n"
    text += "notes: " + "x " * 9000 + "\n"

    result = _read(tmp_path, "service.yaml", text)

    assert result["truncated"] is True
    _assert_no_leak(result["content"])
    assert "user: bob" in result["content"]


ORDINARY_JSON = {
    "passage": 12, "passed": True, "pass_filter": "PASS", "n_pass": 2, "bypass": "yes", "compass": "N",
    "keys": ["col_a", "col_b"], "tokens": ["the", "cat"], "token_counts": {"the": 1}, "secretion": "high",
    "secreted_proteins": ["P12345"], "two_pass": True, "tag_pass": "PASS", "max_tokens": 512,
    "inherit_secrets": True, "pass": False,
}


def test_ordinary_names_in_a_json_file_stay_byte_identical() -> None:
    text = json.dumps(ORDINARY_JSON, indent=2)

    assert _redact_structured_text(text, ".json") == text


def test_ordinary_names_in_a_yaml_file_stay_byte_identical() -> None:
    text = "".join(f"{key}: {json.dumps(value)}\n" for key, value in ORDINARY_JSON.items())

    assert _redact_structured_text(text, ".yaml") == text


def test_ordinary_names_in_a_json_file_cut_short_stay_readable(tmp_path: Path) -> None:
    text = json.dumps(ORDINARY_JSON, indent=2) + "\n" + "  " * 9000

    result = _read(tmp_path, "report.json", text.replace("}\n", ",\n", 1) + "}")

    for line in ('"passage": 12', '"n_pass": 2', '"keys": [', '"token_counts": {', '"secretion": "high"',
                 '"inherit_secrets": true', '"pass": false'):
        assert line in result["content"], line


def test_ordinary_names_in_a_config_and_a_report_stay_readable(tmp_path: Path) -> None:
    config = "passage=12\nbypass=2\nkeys=a,b\ntokens=the cat\nsecretion=high\nsecreted_proteins=P1,P2\ncompass=N\n"
    config += "pass_filter=PASS\ntoken_counts=7\nallow_credentials=true\ninherit_secrets=false\n"
    report = "reads processed\npass: 12\nfail: 3\nPASS=ok\nsecrets: set[str] = set()\ncredentials = load()\n"

    assert _read(tmp_path, "run.env", config)["content"] == config
    assert _read(tmp_path, "qc.txt", report)["content"] == report
    # The same lines in a script are code, not configuration: nothing but the old rules reads them.
    assert _read(tmp_path, "load.py", "pass\nsecrets: set[str] = set()\ncredentials: Creds\n")["content"] == (
        "pass\nsecrets: set[str] = set()\ncredentials: Creds\n"
    )


# --- the four password options --------------------------------------------------------------

# (command, what is shown). Every entry holds the password SECRET, shown as ***.
MASKED_COMMANDS = [
    # htpasswd: -b puts the password last, whatever the other flags and their values
    (["htpasswd", "-b", "users.htpasswd", "alice", SECRET], "htpasswd -b users.htpasswd alice ***"),
    (["htpasswd", "-bc", "users.htpasswd", "alice", SECRET], "htpasswd -bc users.htpasswd alice ***"),
    (["htpasswd", "-b", "-c", "users", "alice", SECRET], "htpasswd -b -c users alice ***"),
    (["htpasswd", "-nbB", "alice", SECRET], "htpasswd -nbB alice ***"),
    (["htpasswd", "-B", "-C", "10", "-b", "users", "alice", SECRET], "htpasswd -B -C 10 -b users alice ***"),
    (["htpasswd", "-bC10", "users", "alice", SECRET], "htpasswd -bC10 users alice ***"),
    (["htpasswd", "-b", "users", "alice", f"-{SECRET}"], "htpasswd -b users alice ***"),
    (["htpasswd", "-nb", "alice", SECRET, ">", "out"], "htpasswd -nb alice *** '>' out"),
    # what is an argument of the list stays an argument: a redirection-shaped password, and what follows the password
    (["htpasswd", "-b", "users", "alice", f">{SECRET}"], "htpasswd -b users alice ***"),
    (["htpasswd", "-b", "users", "alice", f"<{SECRET}"], "htpasswd -b users alice ***"),
    (["htpasswd", "-b", "users", "alice", f"2>{SECRET}"], "htpasswd -b users alice ***"),
    (["htpasswd", "-nbB", "alice", f">{SECRET}"], "htpasswd -nbB alice ***"),
    (["htpasswd", "-b", "users", "alice", SECRET, "extra"], "htpasswd -b users alice *** extra"),
    (["htpasswd", "-nb", "alice", SECRET, "extra", "more"], "htpasswd -nb alice *** extra more"),
    (["/usr/bin/HTPASSWD.exe", "-b", "users", "alice", SECRET], "/usr/bin/HTPASSWD.exe -b users alice ***"),
    (["sudo", "-u", "www", "htpasswd", "-b", "users", "alice", SECRET], "sudo -u www htpasswd -b users alice ***"),
    (["docker", "run", "--rm", "httpd:2.4", "htpasswd", "-Bbn", "alice", SECRET], "docker run --rm httpd:2.4 htpasswd -Bbn alice ***"),
    # the Samba tools: what follows the percent sign of -U user%password
    (["smbclient", "//srv/share", "-U", f"alice%{SECRET}"], "smbclient //srv/share -U alice%***"),
    (["smbclient", "//srv/share", f"-Ualice%{SECRET}", "-c", "ls"], "smbclient //srv/share -Ualice%*** -c ls"),
    (["smbclient", "//srv/share", f"--user=alice%{SECRET}"], "smbclient //srv/share --user=alice%***"),
    (["smbclient", "//srv/share", "--user", f"DOM\\alice%{SECRET}"], "smbclient //srv/share --user 'DOM\\alice%***'"),
    (["smbget", "--username", f"alice%{SECRET}", "smb://srv/share/f"], "smbget --username alice%*** smb://srv/share/f"),
    (["net", "rpc", "info", "-U", f"alice%{SECRET}", "-S", "srv"], "net rpc info -U alice%*** -S srv"),
    (["rpcclient", "-U", f"alice%{SECRET}", "srv"], "rpcclient -U alice%*** srv"),
    (["smbclient", "//srv/share", "-U", f"alice%pass%{SECRET}"], "smbclient //srv/share -U alice%***"),
    (["smbclient", "--password", SECRET, "//srv/share"], "smbclient --password *** //srv/share"),
    (["smbclient", f"--password={SECRET}", "//srv/share"], "smbclient --password=*** //srv/share"),
    # sqlcmd and bcp: -P, separate or attached
    (["sqlcmd", "-S", "db", "-U", "sa", "-P", SECRET, "-Q", "select 1"], "sqlcmd -S db -U sa -P *** -Q 'select 1'"),
    (["sqlcmd", "-S", "db", "-U", "sa", f"-P{SECRET}"], "sqlcmd -S db -U sa -P***"),
    (["bcp", "db.dbo.t", "out", "t.dat", "-S", "db", "-U", "sa", "-P", SECRET, "-c"], "bcp db.dbo.t out t.dat -S db -U sa -P *** -c"),
    (["wsl", "-d", "Ubuntu", "--", "sqlcmd", "-P", SECRET], "wsl -d Ubuntu -- sqlcmd -P ***"),
    # the MongoDB tools: -p, separate or attached; mongosh and mongo prompt for a bare -p
    (["mongodump", "-u", "alice", "-p", SECRET, "--db", "lab"], "mongodump -u alice -p *** --db lab"),
    (["mongorestore", "-u", "alice", f"-p{SECRET}", "dump/"], "mongorestore -u alice -p*** dump/"),
    (["mongoexport", "-u", "alice", "-p", SECRET, "-d", "lab", "-c", "runs"], "mongoexport -u alice -p *** -d lab -c runs"),
    (["mongoimport", "-p", SECRET, "--file", "runs.json"], "mongoimport -p *** --file runs.json"),
    (["mongosh", "-u", "alice", "-p", SECRET, "--authenticationDatabase", "admin"], "mongosh -u alice -p *** --authenticationDatabase admin"),
    (["mongo", "--host", "db", "-u", "alice", f"-p{SECRET}"], "mongo --host db -u alice -p***"),
    (["mongodump", "--password", SECRET], "mongodump --password ***"),
    (["mongodump", f"--password={SECRET}"], "mongodump --password=***"),
    (["mongodump", "--uri", f"mongodb://alice:{SECRET}@db:27017/lab"], "mongodump --uri mongodb://***@db:27017/lab"),
    (["mongodump", f"--uri=mongodb+srv://alice:{SECRET}@cluster.example.org/lab"], "mongodump --uri=mongodb+srv://***@cluster.example.org/lab"),
    (["mongosh", f"mongodb://alice:{SECRET}@db/lab"], "mongosh mongodb://***@db/lab"),
    (["env", "TZ=UTC", "mongodump", "-p", SECRET], "env TZ=UTC mongodump -p ***"),
    (["ssh", "db.example.org", "mongodump", "-p", SECRET], "ssh db.example.org mongodump -p ***"),
]


@pytest.mark.parametrize(("argv", "shown"), MASKED_COMMANDS)
def test_the_password_of_a_command_is_masked_in_the_shown_command(argv: list[str], shown: str) -> None:
    assert display_command(argv) == shown
    assert SECRET not in shown
    # Every later exit reads the shown line with the text rules again.
    assert redact_error_text(shown) == shown


@pytest.mark.parametrize(("argv", "shown"), MASKED_COMMANDS)
def test_the_password_of_a_command_is_masked_in_an_error_text(argv: list[str], shown: str) -> None:
    printed = str(subprocess.CalledProcessError(1, argv))
    shell_node = _shown_shell_command(argv)

    assert SECRET not in redact_error_text(printed)
    assert SECRET not in redact_error_text(f"Execution failed for step: {printed}")
    assert SECRET not in redact_error_text(repr(argv))
    assert SECRET not in redact_error_text(json.dumps(argv))
    assert SECRET not in redact_error_text(shell_node)
    assert SECRET not in shell_node


def test_a_command_of_a_shell_node_is_read_command_by_command() -> None:
    tokens = ["ls", "-p", "|", "htpasswd", "-nb", "alice", SECRET, "&&", "mongodump", "-p", SECRET, ";", "sqlcmd", "-P", SECRET]

    assert _shown_shell_command(tokens) == "ls -p | htpasswd -nb alice *** && mongodump -p *** ; sqlcmd -P ***"


# Commands that look like the four, and must show as they were given.
READABLE_COMMANDS = [
    # htpasswd without -b asks for the password; -D takes none; the other options stand for themselves
    ["htpasswd", "-c", "users.htpasswd", "alice"],
    ["htpasswd", "-B", "users.htpasswd", "alice"],
    ["htpasswd", "-n", "alice"],
    ["htpasswd", "-bD", "users.htpasswd", "alice"],
    ["htpasswd", "-b", "users.htpasswd", "alice"],
    ["htpasswd", "-i", "users.htpasswd", "alice"],
    ["htpasswd", "-vb", "users.htpasswd"],
    # the -b of other programs, and a path that only holds the name
    ["samtools", "view", "-b", "-o", "out.bam", "in.bam"],
    ["tar", "-b", "20", "-cf", "a.tar", "dir"],
    ["bcftools", "view", "-b", "in.vcf"],
    ["cat", "/etc/apache2/htpasswd"],
    ["ls", "-b", "/srv/htpasswd", "x", "y"],
    # -U of programs that are not the Samba tools, and the Samba tools' own readable forms
    ["psql", "-U", "postgres", "-h", "db"],
    ["pg_dump", "-U", "postgres", "lab"],
    ["unzip", "-U", "a.zip"],
    ["ls", "/usr/bin/smbclient", "-U", "alice%x"],
    ["smbclient", "-L", "//srv", "-N"],
    ["smbclient", "//srv/share", "-U", "alice"],
    ["smbclient", "//srv/share", "-U", "alice%"],
    ["smbclient", "//srv/share", "-p", "445", "-U", "alice"],
    ["smbclient", "//srv/share", "--user=alice"],
    ["smbclient", "//srv/share", "--no-pass"],
    # -P and -p of other programs, a port or a prefix, and the readable forms of sqlcmd and bcp
    ["ssh", "-p", "22", "db"],
    ["scp", "-P", "2222", "a", "db:b"],
    ["sftp", "-P", "2222", "db"],
    ["rsync", "-P", "a", "b"],
    ["ascp", "-P", "33001", "a", "b"],
    ["mysql", "-P", "3306", "-h", "db"],
    ["sqlcmd", "-S", "db", "-U", "sa", "-Q", "select 1"],
    ["sqlcmd", "-S", "db", "-E", "-p"],
    ["sqlcmd", "-S", "db", "-d", "lab", "-l", "30", "-b"],
    ["bcp", "db.dbo.t", "out", "t.dat", "-S", "db", "-T", "-c"],
    ["ls", "/opt/sqlcmd", "-P", "x"],
    # -p of programs that are not the MongoDB tools, and their own readable forms
    ["mkdir", "-p", "out/dir"],
    ["cp", "-p", "a", "b"],
    ["bwa", "mem", "-p", "ref.fa", "reads.fq"],
    ["docker", "run", "-p", "8080:80", "img"],
    ["tar", "-C", "/opt/mongodump", "-pxf", "a.tar"],
    ["find", "/data/mongodump", "-perm", "644"],
    ["mongodump", "--port", "27017", "--db", "lab", "--out", "dump"],
    ["mongodump", "-h", "db", "-d", "lab", "-c", "runs"],
    ["mongoexport", "--pretty", "--db", "lab"],
    ["mongosh", "-u", "alice", "-p", "--authenticationDatabase", "admin"],
    ["mongosh", "-u", "alice", "-p"],
    ["mongosh", "--quiet", "--eval", "db.runs.count()"],
    ["mongo", "--eval", "db.stats()", "-u", "alice", "-p", "-v"],
]


@pytest.mark.parametrize("argv", READABLE_COMMANDS)
def test_a_look_alike_command_shows_as_given(argv: list[str]) -> None:
    assert redact_argument_list(argv) == argv
    assert display_command(argv) == shlex.join(argv)
    assert redact_error_text(display_command(argv)) == shlex.join(argv)
    assert _shown_shell_command(argv) == shlex.join(argv)
    printed = str(subprocess.CalledProcessError(1, argv))
    assert redact_error_text(printed) == printed


def test_the_option_of_a_program_is_read_only_when_that_program_is_the_command() -> None:
    argv = ["docker", "run", "img", "mongodump", "-p", "3306"]

    assert display_command(argv) == "docker run img mongodump -p ***"
    assert display_command(["docker", "run", "-p", "3306:3306", "img", "echo", "mongodump"]) == (
        "docker run -p 3306:3306 img echo mongodump"
    )


# --- the price list -----------------------------------------------------------------------

_PROBE = (
    "import os, sys\n"
    "names = ('LITELLM_LOCAL_MODEL_COST_MAP', 'LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS')\n"
    "before = 'litellm' in sys.modules\n"
    "import {module}\n"
    "print(json.dumps({{'values': [os.environ.get(name) for name in names], 'before': before,"
    " 'after': 'litellm' in sys.modules}}))\n"
)


def _probe(module: str, **environment: str) -> dict[str, Any]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("LITELLM_LOCAL")}
    env.update(environment)
    env["PYTHONPATH"] = str(APP)
    script = "import json\n" + _PROBE.format(module=module)
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, cwd=APP, timeout=120)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize(
    "module",
    [
        "bionodulo.ai.llm_backend",
        "bionodulo.ai.assistant",
        "bionodulo.nodes.builtin.llm_family.ai_embedding",
    ],
)
def test_litellm_is_told_to_use_its_own_price_list_before_anything_imports_it(module: str) -> None:
    result = _probe(module)

    assert result["values"] == ["True", "True"]
    assert result["before"] is False


def test_a_value_the_person_set_is_kept() -> None:
    result = _probe("bionodulo.ai.llm_backend", LITELLM_LOCAL_MODEL_COST_MAP="False")

    assert result["values"] == ["False", "True"]


def test_a_model_name_without_a_provider_gets_the_openai_prefix_the_installed_list_may_not_know() -> None:
    assert _provider_model("openai", "gpt-9-future") == "openai/gpt-9-future"
    assert _provider_model("openai", None) == "openai/gpt-4.1-mini"
    assert _provider_model("openai", "openai/gpt-4.1") == "openai/gpt-4.1"
    assert _provider_model("openai", "azure/my-deployment") == "azure/my-deployment"
    assert _provider_model("OpenAI", "gpt-4.1") == "openai/gpt-4.1"
    # Other providers keep their own rules.
    assert _provider_model("anthropic", "claude-x") == "anthropic/claude-x"
    assert _provider_model("custom", "llama3") == "llama3"
    assert _provider_model("litellm", "gpt-4.1") == "gpt-4.1"
