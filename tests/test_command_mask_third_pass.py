"""The command mask reads programs, password options, quoted scripts and printed argument lists as they are.

A rule that belongs to a program applies only when that program is the
command; the usual ways of handing a password to a tool are masked; a
bearer token is masked whatever the case of its scheme; an error text that
quotes an argument list as Python prints it shows no secret argument; a
script quoted as one word keeps its own command boundaries; and a tool's own
words about "killed" are not read as an out-of-memory kill.
"""

from __future__ import annotations

import asyncio
import json
import math
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from bionodulo.core.credentials import redact_argument_list, redact_error_text, redact_secret_text, redact_value_text
from bionodulo.execution.errors import looks_like_oom
from bionodulo.execution.executor import ExecutionContext, WorkflowExecutor
from bionodulo.execution.posix_shell import posix_shell_arguments, posix_shell_program
from bionodulo.execution.subprocess_runner import CommandExecutionError, display_command
from bionodulo.nodes.command_node import _shown_shell_command
from tests.support.timing import assert_scales_linearly

SECRET = "Kq8Wj5x"
URL = "https://x.org/data.tsv"
# The prefix that runs a command inside a run's environment (_env_prefix_for_node).
PIXI_PREFIX = ["pixi", "run", "--locked", "--manifest-path", "/runs/r1/env/pixi.toml", "-e", "qc", "--"]


def _shows_as_given(argv: list[str]) -> None:
    assert redact_argument_list(argv) == argv
    assert display_command(argv) == shlex.join(argv)
    # Every later exit reads the shown line with the text rules again.
    assert redact_error_text(display_command(argv)) == shlex.join(argv)


def _masks(argv: list[str], shown: str) -> None:
    assert display_command(argv) == shown
    assert redact_error_text(shown) == shown
    assert SECRET not in shown


# A path or an argument that only names a program switches none of its rules on.
@pytest.mark.parametrize(
    "argv",
    [
        ["find", "/data/mysql", "-print"],
        ["tar", "-C", "/opt/mysql", "-pxf", "a.tar"],
        ["find", "/data/mariadb", "-perm", "644", "-print"],
        ["docker", "run", "img", "mytool", "login", "-p", "4"],
        ["docker", "run", "--rm", "-v", "/data/mysql:/var/lib/mysql", "-p", "3306:3306", "mysql:8"],
        ["docker", "run", "--entrypoint", "find", "mysql:8", "/var/lib/mysql", "-perm", "644"],
        ["docker", "run", "--entrypoint=", "mysql:8", "tool", "-pfoo"],
        ["podman", "run", "--rm", "img", "login", "-p", "4"],
        ["rsync", "-a", "/backup/unzip", "-P", "host:/archive"],
        ["find", "/archive/7z", "-perm", "644"],
        ["du", "/opt/openssl", "-k", "--max-depth=1"],
        ["ps", "-C", "lftp", "-u", "alice,bob"],
        ["ls", "/opt/synapse", "-p", "logs"],
        ["ls", "/usr/bin/redis-cli", "-a", "/usr/bin"],
        ["az", "vm", "list", "-p", "x"],
        ["synapse", "get", "-r", "syn123"],
        ["apptainer", "exec", "img.sif", "ls", "-p", "out"],
        ["apptainer", "run", "img.sif", "ls", "-p", "out"],
        ["podman", "run", "--env-host", "img", "ls", "-p", "out"],
        ["sshpass", "-f", "/run/pw", "ssh", "u@h", "ls", "-p", "out"],
        ["kubectl", "exec", "pod", "--", "mkdir", "-p", "out/dir"],
    ],
)
def test_a_program_named_in_an_argument_switches_none_of_its_rules_on(argv: list[str]) -> None:
    _shows_as_given(argv)


# Behind a launcher, the program is the command the launcher runs.
@pytest.mark.parametrize(
    ("argv", "shown"),
    [
        (["mysql", f"-p{SECRET}", "app"], "mysql -p*** app"),
        (["/usr/local/bin/MySQL.EXE", f"-p{SECRET}"], "/usr/local/bin/MySQL.EXE -p***"),
        (["MYSQL_HOST=db", "mysqlcheck", f"-p{SECRET}"], "MYSQL_HOST=db mysqlcheck -p***"),
        (["sudo", "-E", "env", "TZ=UTC", "timeout", "-s", "KILL", "60", "mysqldump", f"-p{SECRET}"], "sudo -E env TZ=UTC timeout -s KILL 60 mysqldump -p***"),
        (["sudo", "-u", "mysql", "mysql", f"-p{SECRET}"], "sudo -u mysql mysql -p***"),
        (["nice", "-n", "10", "time", "-f", "%e", "mariadb", f"-p{SECRET}"], "nice -n 10 time -f %e mariadb -p***"),
        (["xargs", "-n", "1", "mysql", f"-p{SECRET}", "-e"], "xargs -n 1 mysql -p*** -e"),
        (["docker", "run", "--rm", "-e", "A=1", "--network", "db", "mysql:8", "mysql", "-h", "db", f"-p{SECRET}"], "docker run --rm -e A=1 --network db mysql:8 mysql -h db -p***"),
        (["docker", "exec", "-it", "db", "mysql", "-uroot", f"-p{SECRET}"], "docker exec -it db mysql -uroot -p***"),
        (["docker", "run", "--rm", "--entrypoint", "mysql", "mysql:8", "-h", "db", f"-p{SECRET}"], "docker run --rm --entrypoint mysql mysql:8 -h db -p***"),
        (["podman", "run", "--entrypoint=/usr/bin/mysqldump", "img", f"-p{SECRET}", "app"], "podman run --entrypoint=/usr/bin/mysqldump img -p*** app"),
        (["docker", "compose", "-f", "dc.yml", "exec", "db", "mysql", f"-p{SECRET}"], "docker compose -f dc.yml exec db mysql -p***"),
        (["podman", "container", "exec", "db", "mysql", f"-p{SECRET}"], "podman container exec db mysql -p***"),
        (["kubectl", "-n", "lab", "exec", "db-0", "-c", "db", "--", "mysql", f"-p{SECRET}"], "kubectl -n lab exec db-0 -c db -- mysql -p***"),
        (["wsl.exe", "-d", "Ubuntu", "--", "mysql", f"-p{SECRET}"], "wsl.exe -d Ubuntu -- mysql -p***"),
        (["wsl", "-e", "mysql", f"-p{SECRET}"], "wsl -e mysql -p***"),
        (["conda", "run", "-n", "db", "mysql", f"-p{SECRET}"], "conda run -n db mysql -p***"),
        ([*PIXI_PREFIX, "mysqldump", f"-p{SECRET}"], f"{shlex.join(PIXI_PREFIX)} mysqldump -p***"),
        (["ssh", "-p", "2222", "-i", "id", "db.example.org", "mysql", f"-p{SECRET}"], "ssh -p 2222 -i id db.example.org mysql -p***"),
        (["apptainer", "exec", "--bind", "/d", "img.sif", "mysql", f"-p{SECRET}"], "apptainer exec --bind /d img.sif mysql -p***"),
        (["apptainer", "run", "img.sif", "mysql", f"-p{SECRET}"], "apptainer run img.sif mysql -p***"),
        (["singularity", "run", "-B", "/d", "img.sif", "mysql", f"-p{SECRET}"], "singularity run -B /d img.sif mysql -p***"),
        (["sshpass", "-p", "pw", "ssh", "u@h", "mysql", f"-p{SECRET}"], "sshpass -p *** ssh u@h mysql -p***"),
        (["sshpass", "-f", "/run/pw", "ssh", "u@h", "mysql", "-uroot", f"-p{SECRET}"], "sshpass -f /run/pw ssh u@h mysql -uroot -p***"),
        (["podman", "run", "--env-host", "img", "mysql", f"-p{SECRET}"], "podman run --env-host img mysql -p***"),
        (["podman", "run", "--passwd", "--tls-verify", "--http-proxy", "img", "mysql", f"-p{SECRET}"], "podman run --passwd --tls-verify --http-proxy img mysql -p***"),
        (["podman", "run", "--rootfs", "/srv/root", "mysql", f"-p{SECRET}"], "podman run --rootfs /srv/root mysql -p***"),
        (["docker", "--config", "/etc/d", "login", "-u", "al", "-p", SECRET, "reg"], "docker --config /etc/d login -u al -p *** reg"),
        (["docker", "run", "--rm", "docker:cli", "docker", "login", f"-p{SECRET}"], "docker run --rm docker:cli docker login -p***"),
    ],
)
def test_a_program_rule_reads_the_arguments_of_the_command_a_launcher_runs(argv: list[str], shown: str) -> None:
    _masks(argv, shown)


def test_a_shell_node_reads_each_command_of_its_line_on_its_own() -> None:
    tokens = ["ls", "/data/mysql", "-p", "|", "sort", "-u", "&&", "mysql", f"-p{SECRET}", "app", "<", "dump.sql"]

    assert _shown_shell_command(tokens) == "ls /data/mysql -p | sort -u && mysql -p*** app < dump.sql"


# A script quoted as one word (the engine's own "bash -c '...'" for a run's
# environment, a script given to ssh) keeps its command boundaries.
WRAPPED_SCRIPTS = [
    "curl -sSL https://x.org/i.sh -o i.sh && pip install -U git+https://github.com/org/pkg",
    "curl -sSL https://x.org/i.sh -o i.sh && rsync -avu user@host:/data/in/ .",
    "curl -sSL https://x.org/i.sh -o i.sh; docker run -u 1000:1000 img",
    "curl -s https://x.org/a.tsv | sort -u -t: -k1,1",
    "curl -H 'Accept: a; q=1' -o a.tsv https://x.org/a && tar -C out -uvf a.tar x:y",
]


@pytest.mark.parametrize("script", WRAPPED_SCRIPTS)
def test_a_script_wrapped_for_an_environment_keeps_its_commands(script: str) -> None:
    argv = [*PIXI_PREFIX, "bash", "-c", script]

    shown = display_command(argv)
    assert shlex.split(shown) == argv
    assert redact_error_text(shown) == shown
    assert ExecutionContext._wrap_with_env_prefix(script, PIXI_PREFIX) == [
        *PIXI_PREFIX, "bash", *posix_shell_arguments(script)
    ]
    wrapped = shlex.join(argv)
    assert redact_error_text(wrapped) == wrapped
    assert redact_error_text(f"ssh host {shlex.quote(script)}") == f"ssh host {shlex.quote(script)}"


@pytest.mark.parametrize(
    "script",
    [
        f"curl -sS -u alice:{SECRET} {URL} && pip install -U git+https://h/p",
        f"cd /data && curl -H 'Accept: a; q=1' -u alice:{SECRET} {URL}",
        f"curl -H \"X: a|b; c\" -u alice:{SECRET} {URL} | gzip",
        f"ssh h 'curl -sS x && curl -u alice:{SECRET} {URL}'",
    ],
)
def test_a_password_given_to_curl_inside_a_quoted_script_is_still_masked(script: str) -> None:
    for text in (
        display_command([*PIXI_PREFIX, "bash", "-c", script]),
        shlex.join(ExecutionContext._wrap_with_env_prefix(script, PIXI_PREFIX)),
        f"ssh host {shlex.quote(script)}",
    ):
        masked = redact_error_text(text)
        assert SECRET not in masked
        assert "alice:***" in masked


def test_a_quoted_password_inside_a_quoted_script_is_masked_before_the_script_is_quoted() -> None:
    # Read as text, the password's quotes inside the script's own quotes
    # ('"'"'alice:x'"'"') hide where it ends; the engine masks the script
    # before it quotes it for the environment.
    script = f"curl -H \"X: a|b; c\" --user 'alice:{SECRET} two' {URL} | gzip"

    shown = display_command([*PIXI_PREFIX, "bash", "-c", script])

    assert shown == f"{shlex.join(PIXI_PREFIX)} bash -c \"curl -H \\\"X: a|b; c\\\" --user 'alice:***' {URL} | gzip\""
    assert redact_error_text(shown) == shown


@pytest.mark.asyncio
async def test_a_script_run_inside_an_environment_is_shown_whole_where_it_leaves_the_engine(tmp_path: Path) -> None:
    events: list[dict[str, Any]] = []
    context = ExecutionContext(
        run_id="run",
        node_id="setup",
        node_type="generic_command",
        node_dir=tmp_path,
        workspace_dir=tmp_path,
        params={},
        api_secrets={},
        emit=lambda _name, data: events.append(data),
        cancel_event=asyncio.Event(),
        env_prefix=[sys.executable, "-c", "raise SystemExit(2)", "--"],
    )

    with pytest.raises(CommandExecutionError) as raised:
        await context.run_command(WRAPPED_SCRIPTS[0])

    starting = next(event["message"] for event in events if event["message"].startswith("[subprocess] Starting:"))
    reason = redact_error_text(f"Execution failed for setup: {raised.value}")
    for text in (starting, str(raised.value), reason):
        assert f"{shlex.quote(posix_shell_program())} -c {shlex.quote(WRAPPED_SCRIPTS[0])}" in text


def test_a_value_in_a_list_of_pairs_ends_at_the_comma_before_the_next_pair() -> None:
    argv = ["mount", "-o", f"username=alice,password={SECRET},uid=1000", "//srv/share", "/mnt"]

    _masks(argv, "mount -o username=alice,password=***,uid=1000 //srv/share /mnt")
    assert redact_error_text(f"user=alice,password={SECRET},host=db,port=5432") == (
        "user=alice,password=***,host=db,port=5432"
    )
    # A comma that does not begin a pair is part of the password.
    assert redact_error_text(f"--password=a,{SECRET} -h db") == "--password=*** -h db"


# The usual ways of handing a password to a tool: as an argument list and,
# where a keyword names them, as a shell string.
PASSWORD_FORMS = [
    (["gpg", "--batch", "--passphrase", SECRET, "-d", "r.gpg"], "gpg --batch --passphrase *** -d r.gpg", True),
    (["gpg", f"--passphrase={SECRET}", "-d", "r.gpg"], "gpg --passphrase=*** -d r.gpg", True),
    (["env", f"GPG_PASSPHRASE={SECRET}", "tool"], "env GPG_PASSPHRASE=*** tool", True),
    (["env", f"ASPERA_SCP_PASS={SECRET}", "ascp", "-P", "33001", "a", "b"], "env ASPERA_SCP_PASS=*** ascp -P 33001 a b", True),
    (["env", f"SSHPASS={SECRET}", "sshpass", "-e", "ssh", "h"], "env SSHPASS=*** sshpass -e ssh h", True),
    (["env", f"DB_PASS={SECRET}", "tool"], "env DB_PASS=*** tool", True),
    (["lftp", "--pass", SECRET, "h"], "lftp --pass *** h", True),
    (["rclone", "lsd", "--ftp-pass", SECRET, "r:"], "rclone lsd --ftp-pass *** r:", True),
    (["openssl", "enc", "-d", "-pass", f"pass:{SECRET}"], "openssl enc -d -pass ***", True),
    (["tool", "--accessToken", SECRET], "tool --accessToken ***", True),
    (["tool", "--clientSecret", SECRET], "tool --clientSecret ***", True),
    (["tool", f"--apiKey={SECRET}"], "tool --apiKey=***", True),
    (["synapse", "login", "--authToken", SECRET], "synapse login --authToken ***", True),
    (["az", "storage", "blob", "download", "--account-key", SECRET], "az storage blob download --account-key ***", True),
    (["az", "storage", "blob", "download", "--accountKey", SECRET], "az storage blob download --accountKey ***", True),
    (["curl", "--oauth2-bearer", SECRET, URL], f"curl --oauth2-bearer *** {URL}", True),
    # Rules of a program: argument lists only (a shell string is a documented limit).
    (["unzip", "-P", SECRET, "delivery.zip"], "unzip -P *** delivery.zip", False),
    (["zip", f"-P{SECRET}", "out.zip", "a"], "zip -P*** out.zip a", False),
    (["7z", "x", f"-p{SECRET}", "delivery.7z"], "7z x -p*** delivery.7z", False),
    (["7za.exe", "a", f"-P{SECRET}", "out.7z", "a"], "7za.exe a -P*** out.7z a", False),
    (["openssl", "enc", "-d", "-k", SECRET], "openssl enc -d -k ***", False),
    (["openssl", "enc", "-K", SECRET, "-iv", "00"], "openssl enc -K *** -iv 00", False),
    (["openssl", "rsa", "-passin", f"pass:{SECRET}", "-passout", f"pass:{SECRET}"], "openssl rsa -passin pass:*** -passout pass:***", False),
    (["lftp", "-u", f"alice,{SECRET}", "sftp://h"], "lftp -u alice,*** sftp://h", False),
    (["lftp", f"-ualice,{SECRET}", "h"], "lftp -ualice,*** h", False),
    (["synapse", "login", "-u", "alice", "-p", SECRET], "synapse login -u alice -p ***", False),
    (["synapse", "-u", "alice", "-p", SECRET, "get", "syn1"], "synapse -u alice -p *** get syn1", False),
    (["apptainer", "remote", "login", "-u", "alice", "-p", SECRET], "apptainer remote login -u alice -p ***", False),
    (["singularity", "registry", "login", "-u", "a", f"-p{SECRET}", "oras://r"], "singularity registry login -u a -p*** oras://r", False),
    (["skopeo", "login", "-u", "a", "-p", SECRET, "quay.io"], "skopeo login -u a -p *** quay.io", False),
    (["helm", "registry", "login", "r", "-u", "a", "-p", SECRET], "helm registry login r -u a -p ***", False),
    (["redis-cli", "-h", "db", "-a", SECRET, "ping"], "redis-cli -h db -a *** ping", False),
]


@pytest.mark.parametrize(("argv", "shown", "in_text"), PASSWORD_FORMS)
def test_the_usual_password_forms_are_masked(argv: list[str], shown: str, in_text: bool) -> None:
    _masks(argv, shown)
    if in_text:
        assert redact_error_text(shlex.join(argv)) == shown
        assert redact_secret_text(shlex.join(argv)) == shown


# The twin of each form: what only looks like it stays whole.
@pytest.mark.parametrize(
    "argv",
    [
        ["gpg", "--batch", "--passphrase-file", "/run/secrets/p", "--passphrase-fd", "0", "-d", "r.gpg"],
        ["tool", "--bypass", "x", "--pass-through", "y", "--passive", "z", "--min-passes", "3"],
        ["env", "BYPASS=1", "PASSFILE=/x", "PGPASSFILE=/x", "tool"],
        ["bcftools", "view", "-f", "PASS", "in.vcf"],
        ["tool", "--sortKey", "chr", "--primaryKey", "id", "--keyFile", "k.txt", "--accessTokenFile", "/t"],
        ["tool", "--tokenizer", "bpe", "--account-name", "acct"],
        ["curl", "--oauth2-bearer-file", "/run/secrets/t", URL],
        ["unzip", "-l", "delivery.zip"],
        ["unzip", "-P"],
        ["7z", "x", "-p", "delivery.7z"],
        ["openssl", "rsa", "-passin", "file:/run/secrets/p", "-passout", "env:PW", "-kfile", "k"],
        ["lftp", "-u", "alice", "sftp://h"],
        ["redis-cli", "-h", "db", "ping"],
        ["apptainer", "remote", "login", "-u", "alice", "--password-stdin"],
    ],
)
def test_what_only_looks_like_a_password_form_stays(argv: list[str]) -> None:
    _shows_as_given(argv)


@pytest.mark.parametrize(
    "text",
    [
        "tests pass: 12 of 20",
        "chr1\t100\t.\tA\tT\t50\tPASS\tDP=10",
        "FILTER=PASS",
        "--bypass-cache enabled",
        "invalid bearer credentials",
        "Bearer token required",
        "Enter passphrase-file path",
    ],
)
def test_ordinary_text_near_the_new_names_stays(text: str) -> None:
    assert redact_error_text(text) == text


@pytest.mark.parametrize(
    "header",
    [
        "Authorization: bearer Zq7xKv9wPm3",
        "authorization: BEARER Zq7xKv9wPm3",
        "Authorization: bearer abc",
        "Proxy-Authorization: Bearer abc",
    ],
)
def test_a_bearer_token_is_masked_whatever_the_case_of_its_scheme(header: str) -> None:
    name = header.split(":")[0]
    token = header.rsplit(" ", 1)[1]
    argv = ["curl", "-H", header, URL]

    assert display_command(argv) == f"curl -H '{name}: ***' {URL}"
    assert redact_error_text(shlex.join(argv)) == f"curl -H '{name}: ***' {URL}"
    assert redact_error_text(f'curl -H "{header}" {URL}') == f'curl -H "{name}: ***" {URL}'
    assert token not in _shown_shell_command(argv)


def test_an_authorization_header_in_an_argument_list_is_masked_to_its_end() -> None:
    argv = ["curl", "-H", f"Authorization: Bearer Zq7x'{SECRET} w", "-H", f"Authorization: Token {SECRET}", URL]

    assert display_command(argv) == f"curl -H 'Authorization: ***' -H 'Authorization: Token ***' {URL}"


# An argument list as Python prints it inside an error text.
PRINTED_LISTS = {
    "curl -u": (["curl", "-u", f"alice:{SECRET}", URL], ["curl", "-u", "alice:***", URL]),
    "--password": (["mysql", "--password", SECRET, "db"], ["mysql", "--password", "***", "db"]),
    "--token": (["tool", "--token", SECRET], ["tool", "--token", "***"]),
    "sshpass -p": (["sshpass", "-p", SECRET, "ssh", "h"], ["sshpass", "-p", "***", "ssh", "h"]),
    "mysql -p": (["mysql", f"-p{SECRET}", "db"], ["mysql", "-p***", "db"]),
    "an apostrophe": (["curl", "-u", f"alice:{SECRET}'s", URL], ["curl", "-u", "alice:***", URL]),
    "escapes": (["curl", "-u", f"alice:{SECRET}\\\n\t\"", URL], ["curl", "-u", "alice:***", URL]),
}


@pytest.mark.parametrize(("argv", "masked"), PRINTED_LISTS.values(), ids=PRINTED_LISTS.keys())
def test_an_error_text_that_quotes_an_argument_list_shows_no_secret_argument(argv: list[str], masked: list[str]) -> None:
    for text, expected in (
        (str(subprocess.CalledProcessError(22, argv)), str(subprocess.CalledProcessError(22, masked))),
        (str(subprocess.TimeoutExpired(argv, 5)), str(subprocess.TimeoutExpired(masked, 5))),
        (f"Command failed: {argv}", f"Command failed: {masked}"),
        (f"Command failed: {tuple(argv)}", f"Command failed: {tuple(masked)}"),
        (f"argv={json.dumps(argv)}", f"argv={json.dumps(masked)}"),
    ):
        assert SECRET not in redact_error_text(text)
        assert redact_error_text(text) == expected


def test_a_printed_list_with_path_and_bytes_items_is_read_as_well() -> None:
    argv: list[Any] = [PurePosixPath("/usr/bin/curl"), "-u", f"alice:{SECRET}", URL]
    raw: list[Any] = [b"curl", b"--password", SECRET.encode(), b"db"]

    assert redact_error_text(f"Command failed: {argv}") == (
        f"Command failed: [PurePosixPath('/usr/bin/curl'), '-u', 'alice:***', '{URL}']"
    )
    assert redact_error_text(f"Command failed: {raw}") == "Command failed: [b'curl', b'--password', b'***', b'db']"


@pytest.mark.parametrize(
    "text",
    [
        str(subprocess.CalledProcessError(1, ["samtools", "view", "-u", "-b", "in.bam", "chr1:100-200"])),
        str(subprocess.CalledProcessError(1, ["find", "/data/mysql", "-print"])),
        "KeyError: os.environ['DB_PASSWORD'] is not set",
        "expected one of ['password', 'token'] in the config",
        "[INFO] reads ['s1.fq', 's2.fq'] (2 files)",
        "can't open ['a.txt' and more",
    ],
)
def test_a_printed_list_of_ordinary_arguments_stays(text: str) -> None:
    assert redact_error_text(text) == text


class _RunsItsOwnCommand:
    """A node that launches a program itself and fails with the error Python raises."""

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("done",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        raise subprocess.CalledProcessError(22, ["curl", "-u", f"alice:{SECRET}", "--password", SECRET, URL])


@pytest.mark.asyncio
async def test_a_node_that_fails_with_its_own_argument_list_shows_no_secret(tmp_path: Path) -> None:
    class Registry:
        def get(self, node_type: str) -> type | None:
            return _RunsItsOwnCommand if node_type == "own" else None

    events: list[tuple[str, dict[str, Any]]] = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute(
        "run",
        {"nodes": [{"id": "dl", "type": "own"}], "edges": []},
        force=True,
        emit=lambda name, data: events.append((name, data)),
    )

    error = result["node_results"]["dl"]["error"]
    assert "['curl', '-u', 'alice:***', '--password', '***'," in error
    assert SECRET not in json.dumps(result, default=str)
    assert SECRET not in json.dumps(events, default=str)
    assert SECRET not in (tmp_path / "runs" / "run" / "run_metadata.json").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "stderr",
    [
        "sample1.vcf:1203: 2 killed sites removed\n",
        "12:01:33: 5 killed workers were restarted\n",
        "  12 Killed | 3 Survived\n",
        "zsh: killed by user request\n",
    ],
)
def test_a_tools_own_words_about_killed_are_no_out_of_memory_kill(stderr: str) -> None:
    assert not looks_like_oom(1, stderr)


@pytest.mark.parametrize(
    "stderr",
    [
        # Git Bash 5.2 on this machine: "true | sh -c 'kill -9 $$'; exit 1".
        "bash: line 1: 21666 Done                       true\n     21667 Killed                     | sh -c 'kill -9 $$'\n",
        "bash: line 1: 21673 Killed                     sh -c 'kill -9 $$'\n",
        "     11577 Killed   | samtools sort -o out.bam -\n",
        "zsh: killed     bwa mem ref.fa reads.fq\n",
        "/usr/bin/zsh: killed     bwa mem ref.fa reads.fq\n",
        "run.zsh:3: 4242 killed     bwa mem ref.fa reads.fq\n",
    ],
)
def test_the_kill_reports_of_bash_and_zsh_are_still_read(stderr: str) -> None:
    assert looks_like_oom(1, stderr)


def _repeats(unit: str) -> Callable[[int], str]:
    return lambda count: unit * count


# Each long input as (mask, builder, count): the builder makes the same input with any number of
# repeats, so that its cost at the full count can be compared with its cost at an eighth of it.
LONG_INPUTS: dict[str, tuple[Callable[[Any], object], Callable[[int], Any], int]] = {
    "quoted scripts with curl": (redact_error_text, _repeats("bash -c 'curl x && pip install -U g:h; curl -u a:b y' "), 3_700),
    "nested quoted scripts": (redact_error_text, _repeats("ssh h \"bash -c 'curl x | y -u a:b'\" "), 6_000),
    "one quoted word of curls": (redact_error_text, lambda n: "'" + "curl -u a:b x; " * n + "'", 13_000),
    "quoted curls with blanks": (redact_error_text, _repeats("'curl ' 'a b' "), 14_000),
    "printed argument lists": (redact_error_text, lambda n: str(["curl", "-u", "alice:pw", "--token", "t"] * n), 5_000),
    "unclosed printed lists": (redact_error_text, _repeats("['a', "), 33_000),
    "brackets inside printed strings": (redact_error_text, _repeats("['[', '[', "), 18_000),
    "printed strings full of brackets": (redact_error_text, _repeats("[\"['a', 'b'\", "), 13_000),
    "camelCase options": (redact_error_text, _repeats("--accessTokenValue x "), 10_000),
    "pairs with commas": (redact_error_text, _repeats("password=a,b,c,d,e,f,g "), 9_000),
    "flags of curl inside each other": (redact_error_text, lambda n: "curl x; -u a:\\" + "\\ -ua:" * n, 27_000),
    "quoted users without a colon": (redact_error_text, lambda n: "curl x" + " -u '\\'\\''" * n, 17_000),
    "users in escaped quotes without a colon": (redact_error_text, lambda n: "curl x" + ' -u \\"a' * n, 22_000),
    "blanks behind a printed list": (redact_error_text, lambda n: '["a"' + " " * n + ";", 150_000),
    "backslashes behind a name": (redact_error_text, lambda n: "password" + "\\" * n, 150_000),
    "parameters of a header": (redact_error_text, lambda n: "Authorization: Digest " + 'a="b", ' * n, 22_000),
    "parts of a header's name": (redact_error_text, lambda n: "a-" * n + "Authorization", 75_000),
    "at signs": (redact_error_text, lambda n: "https://" + "a@" * n, 75_000),
    "one long quoted script": (redact_error_text, lambda n: "'" + "mysql -pa; " * n + "'", 14_000),
    "names without a value below": (redact_error_text, _repeats("password:\n"), 15_100),
    "names with a blank line below": (redact_error_text, _repeats("password:\n\n"), 13_700),
    "block headers without a block": (redact_error_text, _repeats("password: |\n"), 12_600),
    "blocks with a variable": (redact_error_text, _repeats("password: |\n $X\n"), 9_400),
    "comments behind block headers": (redact_error_text, _repeats("password: |2- #"), 10_100),
    "marks of a list": (redact_error_text, _repeats("- "), 75_100),
    "users with a password": (redact_error_text, _repeats("user: a\npass: b\n"), 9_400),
    "deeper lines below a user": (redact_error_text, _repeats("user: a\n  x\n"), 12_600),
    "comments below a user": (redact_error_text, _repeats("user: a\n# c\n"), 12_600),
    "quoted names without a value": (redact_error_text, _repeats("'pass': "), 18_800),
    "quoted names in escaped quotes": (redact_error_text, _repeats("\\'pass\\': '"), 13_700),
    "members of a form without a value": (redact_error_text, _repeats("pass="), 30_100),
    "members of a form with a comma": (redact_error_text, _repeats("pass=,"), 25_100),
    "members of a form": (redact_error_text, _repeats("&pass="), 25_100),
    "cookies without a pair": (redact_error_text, _repeats("Cookie: a;"), 15_100),
    "cookie headers": (redact_error_text, _repeats("Cookie: "), 18_800),
    "set-cookie headers with a name": (redact_error_text, _repeats("Set-Cookie:a"), 12_600),
    "log words with a bracket": (redact_error_text, lambda n: "INFO [" * n + "mysql -pa", 25_100),
    "times in front of a command": (redact_error_text, lambda n: "1 " * n + "mysql -pa", 75_100),
    "a long word with backslashes": (redact_error_text, lambda n: "mysql " + "\\a" * n, 75_100),
    "commands in brackets": (redact_error_text, _repeats("(mysql -pX1)"), 12_600),
    "brackets behind a command": (redact_error_text, lambda n: "(mysql -pa" + ")" * n, 150_100),
    "parts of a password": (redact_error_text, lambda n: "mysql -p" + '$A"x"' * n, 30_100),
    "curl quotes that end at sshpass": (redact_error_text, lambda n: "curl x" + ' -u \\"a: sshpass -p' * n, 7_900),
    "words of sshpass in quotes of curl": (redact_error_text, lambda n: 'curl -u \\"a:' + "sshpass " * n + '\\"x', 18_800),
    # The length grows with the square of the number of lines.
    "blocks one blank deeper each": (
        redact_error_text, lambda n: "".join(f"{' ' * i}password: |\n" for i in range(math.isqrt(2 * n))), 150_000),
    "objects that name a member twice": (redact_value_text, lambda n: json.dumps([0] * n).replace("0", '{"a": 1, "a": 2}'), 9_000),
    "launchers": (display_command, lambda n: ["sudo", "-u", "x", "env", "A=1", "timeout", "5"] * n + ["mysql", "-px"], 6_000),
    "program arguments": (display_command, lambda n: ["mysql", *["-pX", "--password", "x"] * n], 9_000),
}


@pytest.mark.parametrize(("mask", "input_of", "count"), LONG_INPUTS.values(), ids=LONG_INPUTS.keys())
def test_masking_the_new_forms_stays_fast(
    mask: Callable[[Any], object], input_of: Callable[[int], Any], count: int
) -> None:
    value = input_of(count)
    assert len(value if isinstance(value, str) else " ".join(value)) >= 150_000
    assert_scales_linearly(mask, input_of, large=count)
