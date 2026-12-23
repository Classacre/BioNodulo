"""A password on a tool's command line stays out of everything the engine shows or stores.

The command line leaves the engine in the "[subprocess] Starting:" log event,
in the message of the error a failing command raises, in the node_error event,
in the node's result that the run queue keeps and GET /api/runs/{id} serves,
in run_metadata.json and in the durable run events. Each of them gets the
command with its passwords masked, while the tool itself still receives them.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shlex
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bionodulo.core.credentials import redact_argument_list, redact_error_text
from bionodulo.execution.executor import ExecutionContext, WorkflowExecutor
from bionodulo.execution.posix_shell import posix_shell_program
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore
from bionodulo.execution.subprocess_runner import (
    CommandCancelledError,
    CommandExecutionError,
    display_command,
    run_subprocess,
)
from bionodulo.nodes.command_node import CommandNode, _shown_shell_command
from tests.support.timing import assert_scales_linearly

PASSWORD = "hunter2"
USER = f"alice:{PASSWORD}"
# The tool proves it got both passwords by their digest: the digest is not the
# password, and the script itself never names it.
DIGEST = hashlib.sha256(f"{USER}/{PASSWORD}".encode()).hexdigest()
URL = "https://x.org/data.tsv"


def _script(code_when_received: int) -> str:
    return (
        "import hashlib,sys;"
        "got=hashlib.sha256((sys.argv[4]+chr(47)+sys.argv[7]).encode()).hexdigest();"
        f"sys.exit({code_when_received} if got==sys.argv[1] else 3)"
    )


def _argv(code_when_received: int) -> list[str]:
    return [sys.executable, "-c", _script(code_when_received), DIGEST, "curl", "-u", USER, URL, "--password", PASSWORD]


def _shell(code_when_received: int) -> str:
    return (
        f'"{sys.executable}" -c "{_script(code_when_received)}" {DIGEST}'
        f" curl -u {USER} {URL} --password {PASSWORD}"
    )


class _Download:
    """Runs its command through the context, like every tool node."""

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("done",)
    command: str | list[str] = ""

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        result = await context.run_command(self.command)
        return {"outputs": {"done": f"exit {result['returncode']}"}}


def _registry(command: str | list[str]) -> Any:
    node_class = type("Download", (_Download,), {"command": command})

    class Registry:
        def get(self, node_type: str) -> type | None:
            return node_class if node_type == "download" else None

    return Registry()


async def _run_through_the_queue(workspace: Path, command: str | list[str]) -> dict[str, Any]:
    store = RunStore(workspace / "runs.db")
    executor = WorkflowExecutor(workspace_dir=workspace, cache_dir=workspace / "cache", registry=_registry(command))
    events: list[tuple[str, dict[str, Any]]] = []
    queue = RunQueue(executor=executor, max_concurrent=1, store=store, emit=lambda name, data: events.append((name, data)))
    try:
        await queue.submit({"id": "wf", "nodes": [{"id": "dl", "type": "download"}], "edges": []}, run_id="run", force=True)
        await asyncio.wait_for(queue.drain(), timeout=60)
        record = queue.get_run("run")
        history = queue.list_history()
        durable = store.get_events("run")
    finally:
        await queue.shutdown()
    assert record is not None
    return {"record": record, "history": history, "events": events, "durable": durable}


def _stored_files_with_the_password(workspace: Path) -> list[str]:
    return [
        str(path.relative_to(workspace))
        for path in workspace.rglob("*")
        if path.is_file() and PASSWORD.encode() in path.read_bytes()
    ]


COMMANDS = pytest.mark.parametrize("make_command", [_argv, _shell], ids=["argument-list", "shell-string"])


@pytest.mark.asyncio
@COMMANDS
async def test_a_failing_command_shows_its_password_nowhere(
    tmp_path: Path, make_command: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    seen = await _run_through_the_queue(tmp_path, make_command(22))

    record = seen["record"]
    assert record["status"] == "failed"
    error = record["result"]["node_results"]["dl"]["error"]
    # Exit 22 is the tool's answer to receiving both passwords.
    assert "Command failed with exit code 22" in error
    assert f"curl -u alice:*** {URL} --password ***" in error
    assert DIGEST in error
    assert any(name == "node_error" for name, _ in seen["events"])
    starting = [data["message"] for name, data in seen["events"] if name == "log" and "Starting:" in data["message"]]
    assert starting and "curl -u alice:***" in starting[0]

    assert PASSWORD not in json.dumps(seen["events"], default=str)
    assert PASSWORD not in json.dumps(record, default=str)
    assert PASSWORD not in json.dumps(seen["history"], default=str)
    assert PASSWORD not in json.dumps(seen["durable"], default=str)
    assert _stored_files_with_the_password(tmp_path) == []
    assert PASSWORD not in caplog.text


@pytest.mark.asyncio
@COMMANDS
async def test_a_succeeding_command_shows_its_password_nowhere(
    tmp_path: Path, make_command: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    seen = await _run_through_the_queue(tmp_path, make_command(0))

    record = seen["record"]
    # Exit 0 only when the tool received both passwords.
    assert record["status"] == "completed"
    assert record["result"]["node_results"]["dl"]["outputs"] == {"done": "exit 0"}
    assert PASSWORD not in json.dumps(seen["events"], default=str)
    assert PASSWORD not in json.dumps(record, default=str)
    assert PASSWORD not in json.dumps(seen["history"], default=str)
    assert PASSWORD not in json.dumps(seen["durable"], default=str)
    assert _stored_files_with_the_password(tmp_path) == []
    assert PASSWORD not in caplog.text


class _Flaky:
    """Fails once with the password in its message, then hands the reason on."""

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("error",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        raise RuntimeError(f"mysql --user admin --password {PASSWORD} -h db refused the connection")


@pytest.mark.asyncio
async def test_the_error_outputs_of_a_continue_on_fail_node_are_masked_too(tmp_path: Path) -> None:
    class Registry:
        def get(self, node_type: str) -> type | None:
            return _Flaky if node_type == "flaky" else None

    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())
    events: list[tuple[str, dict[str, Any]]] = []
    workflow = {"nodes": [{"id": "db", "type": "flaky", "continueOnFail": True}], "edges": []}

    result = await executor.execute("run", workflow, force=True, emit=lambda name, data: events.append((name, data)))

    outputs = result["node_results"]["db"]["outputs"]
    assert outputs["error"] == "Execution failed for db: mysql --user admin --password *** -h db refused the connection"
    assert PASSWORD not in json.dumps(result, default=str)
    assert PASSWORD not in json.dumps(events, default=str)


@pytest.mark.asyncio
async def test_a_cancelled_command_shows_its_password_nowhere(tmp_path: Path) -> None:
    events: list[dict[str, Any]] = []
    cancel_event = asyncio.Event()
    command = [sys.executable, "-c", "import time; time.sleep(30)", "curl", "-u", USER, URL]

    async def cancel_soon() -> None:
        await asyncio.sleep(0.3)
        cancel_event.set()

    canceller = asyncio.create_task(cancel_soon())
    try:
        with pytest.raises(CommandCancelledError) as exc_info:
            await run_subprocess(
                command,
                stdout_path=tmp_path / "out.log",
                stderr_path=tmp_path / "err.log",
                emit=lambda _name, data: events.append(data),
                cancel_event=cancel_event,
            )
    finally:
        await canceller

    assert "curl -u alice:***" in str(exc_info.value)
    assert PASSWORD not in str(exc_info.value)
    assert PASSWORD not in json.dumps(events)


@pytest.mark.asyncio
async def test_a_command_node_logs_its_command_masked_and_runs_it_whole(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class Fetch(CommandNode):
        NODE_ID = "masked_fetch"
        RETURN_TYPES = ("FILE",)
        RETURN_NAMES = ("table",)

        @classmethod
        def render_command(cls, inputs: dict[str, Any]) -> list[str]:
            return ["curl", "-H", "Accept: text/csv; q=0.9", "-u", USER, URL]

    class Context:
        node_dir = tmp_path
        command: str | list[str] | None = None

        async def run_command(self, cmd: str | list[str], **kwargs: Any) -> dict[str, Any]:
            Context.command = cmd
            (tmp_path / "masked_fetch").mkdir(exist_ok=True)
            (tmp_path / "masked_fetch" / "table.out").write_text("id\n", encoding="utf-8")
            return {"returncode": 0, "stdout": "", "stderr": ""}

    caplog.set_level(logging.INFO, logger="bionodulo.nodes.command_node")

    await Fetch().run(context=Context(), output_dir=tmp_path)

    assert Context.command == ["curl", "-H", "Accept: text/csv; q=0.9", "-u", USER, URL]
    assert "-u alice:***" in caplog.text
    assert PASSWORD not in caplog.text


def test_a_shell_command_run_inside_an_environment_is_masked_as_shown() -> None:
    # A shell string inside an environment is one argument of bash -c; written
    # as a POSIX command line its own quotes read '"'"'; the mask still finds
    # the password.
    command = f"curl -sS -H 'Accept: text/csv; q=0.9' -u {USER} {URL}"
    wrapped = shlex.join(ExecutionContext._wrap_with_env_prefix(command, ["pixi", "run", "-e", "qc", "--"]))

    masked = redact_error_text(wrapped)

    assert PASSWORD not in masked
    assert "alice:***" in masked


@pytest.mark.asyncio
async def test_an_argument_list_is_shown_quoted_so_a_separator_inside_an_argument_is_not_a_command_end(
    tmp_path: Path,
) -> None:
    messages: list[str] = []
    command = [sys.executable, "-c", "pass", "curl", "-H", "Accept: text/csv; q=0.9", "-u", USER, URL]

    await run_subprocess(
        command,
        stdout_path=tmp_path / "out.log",
        stderr_path=tmp_path / "err.log",
        emit=lambda _name, data: messages.append(data["message"]),
    )

    starting = next(message for message in messages if message.startswith("[subprocess] Starting:"))
    assert "Accept: text/csv; q=0.9" in starting
    assert "-u alice:***" in starting
    assert PASSWORD not in starting


@pytest.mark.asyncio
async def test_an_argument_holding_an_ampersand_or_semicolon_does_not_end_the_command_shown(tmp_path: Path) -> None:
    # A URL with a query and a form field are ordinary curl arguments; shown
    # bare, their "&" and ";" would end the command before "-u" on Windows.
    messages: list[str] = []
    command = [
        sys.executable,
        "-c",
        "import sys; sys.exit(2)",
        "curl",
        "https://x.org/api?db=nuccore&id=1",
        "--data",
        "a=1;b=2",
        "-u",
        USER,
    ]

    with pytest.raises(CommandExecutionError) as raised:
        await run_subprocess(
            command,
            stdout_path=tmp_path / "out.log",
            stderr_path=tmp_path / "err.log",
            emit=lambda _name, data: messages.append(data["message"]),
        )

    starting = next(message for message in messages if message.startswith("[subprocess] Starting:"))
    assert "'https://x.org/api?db=nuccore&id=1'" in starting
    assert "-u alice:***" in starting
    assert PASSWORD not in starting
    assert "-u alice:***" in str(raised.value)
    assert PASSWORD not in str(raised.value)


async def _starting_event_and_error(tmp_path: Path, arguments: list[str]) -> tuple[str, str]:
    """Run a failing command that is given *arguments*; what its Starting event and its error say."""
    return await _shown_by_the_runner(tmp_path, [sys.executable, "-c", "import sys; sys.exit(2)", *arguments])


async def _shown_by_the_runner(tmp_path: Path, command: list[str]) -> tuple[str, str]:
    """Run *command* through run_subprocess, which fails; what its Starting event and its error say."""
    messages: list[str] = []
    with pytest.raises(CommandExecutionError) as raised:
        await run_subprocess(
            command,
            stdout_path=tmp_path / "out.log",
            stderr_path=tmp_path / "err.log",
            emit=lambda _name, data: messages.append(data["message"]),
        )
    return next(message for message in messages if message.startswith("[subprocess] Starting:")), str(raised.value)


def _stand_in_for_every_program(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let run_subprocess start a Python that fails whatever program the command names (mysql, docker, az)."""
    spawn = asyncio.create_subprocess_exec

    async def stand_in(*_command: str, **options: Any) -> asyncio.subprocess.Process:
        return await spawn(sys.executable, "-c", "import sys; sys.exit(2)", **options)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", stand_in)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arguments", "shown"),
    [
        (["curl", "-u", "alice:hunt'er2", URL], "curl -u alice:*** "),
        (["curl", "-u", "alice:'quoted1'", URL], "curl -u alice:*** "),
        # The value attached to its option, in one argument.
        (["curl", "--user=alice:hunt'er2", URL], "curl --user=alice:*** "),
        (["curl", "-ualice:hunt'er2", URL], "curl -ualice:*** "),
        (["mysql", "--password=p'w1secret", "db"], "mysql --password=*** db"),
        (["sshpass", "-pa'b1quoted1", "ssh", "h"], "sshpass -p*** ssh h"),
    ],
)
async def test_a_password_holding_an_apostrophe_in_an_argument_list_is_masked_whole(
    tmp_path: Path, arguments: list[str], shown: str
) -> None:
    # The arguments are masked before they are quoted: quoted first, the
    # apostrophe reads '"'"' and hides where the password ends.
    for text in await _starting_event_and_error(tmp_path, arguments):
        assert shown in text
        for part in ("hunt", "er2", "quoted1", "w1secret"):
            assert part not in text


@pytest.mark.parametrize(
    ("argv", "shown"),
    [
        (["curl", "-u", "alice:hunt'er2", URL], f"curl -u alice:*** {URL}"),
        (["curl", "--user=alice:hunt'er2", URL], f"curl --user=alice:*** {URL}"),
        (["curl", "-ualice:hunt'er2"], "curl -ualice:***"),
        (["curl", "-sSualice:x'y"], "curl -sSualice:***"),
        (["curl", "-U", "bob:it's", "--proxy-user=bob:it's", URL], f"curl -U bob:*** --proxy-user=bob:*** {URL}"),
        (["curl", "https://x.org/api?db=n&id=1"], "curl 'https://x.org/api?db=n&id=1'"),
        (["curl", "https://alice:p'w \"1@x.org/api?db=n"], "curl 'https://***@x.org/api?db=n'"),
        (["curl", "-H", "X-Api-Key: ab'c d", URL], f"curl -H 'X-Api-Key: ***' {URL}"),
        (["echo", "can't", "&&", "true"], "echo \"can't\" '&&' true"),
        (["printf", r"""it's "$HOME" `id` \n"""], r"""printf "it's \"\$HOME\" \`id\` \\n""" + '"'),
        (["sshpass", "-p", "a'b1", "ssh", "h"], "sshpass -p *** ssh h"),
        (["sshpass", "-pa'b1", "ssh", "-p", "2222", "h"], "sshpass -p*** ssh -p 2222 h"),
        (["mysql", "--password=p'w1secret"], "mysql --password=***"),
        (["mysql", "--password", "two words"], "mysql --password ***"),
        (["tool", "--token=t'ok3n9", "--db-password", "p'w"], "tool --token=*** --db-password ***"),
        (["env", "PGPASSWORD=p'w 1", "psql", "-h", "db"], "env PGPASSWORD=*** psql -h db"),
        (["bash", "-c", "PGPASSWORD='p w' psql -h db | gzip"], "bash -c \"PGPASSWORD='***' psql -h db | gzip\""),
        # The argument after -c is a script only for a shell or Python, also
        # behind its other options; to any other program -c is a flag.
        (["/bin/sh", "-lc", "PGPASSWORD='p w' psql -h db | gzip"], "/bin/sh -lc \"PGPASSWORD='***' psql -h db | gzip\""),
        (["bash", "-o", "pipefail", "-c", "PGPASSWORD='p w' psql | gzip"], "bash -o pipefail -c \"PGPASSWORD='***' psql | gzip\""),
        (["python3", "-u", "-c", "TOKEN='abc1'; print(TOKEN)"], "python3 -u -c \"TOKEN='***'; print(TOKEN)\""),
        (["bash", "-c", "https://alice:p'w@h/x"], "bash -c https://***@h/x"),
        (["wget", "-c", "https://alice:Kq8'Wj5@h/x"], "wget -c https://***@h/x"),
        (["pg_dump", "-c", "--dbname=postgresql://alice:Kq8'Wj5@db/app"], "pg_dump -c --dbname=postgresql://***@db/app"),
        (["pg_dump", "-c", "postgresql://alice:Kq8'Wj5@db/app"], "pg_dump -c postgresql://***@db/app"),
        (["tool", "-vc", "PGPASSWORD=Kq8'Wj5"], "tool -vc PGPASSWORD=***"),
        (["git", "-c", "credential.password=Kq8'Wj5", "fetch"], "git -c credential.password=*** fetch"),
        (["bash", "script.sh", "-c", "PGPASSWORD=Kq8'Wj5"], "bash script.sh -c PGPASSWORD=***"),
        # A value that begins with a yes or no word is still a value.
        (["mysql", "--password=no Kq8Wj5", "-h", "db"], "mysql --password=*** -h db"),
        (["env", "PGPASSWORD=true story Kq8Wj5", "psql"], "env PGPASSWORD=*** psql"),
        (["mysql", "--password", "no Kq8Wj5"], "mysql --password ***"),
        # Named tools that take a password on -p.
        (["mysql", "-h", "db", "-uroot", "-pKq8'Wj5", "app"], "mysql -h db -uroot -p*** app"),
        (["env", "A=1", "C:\\Tools\\mariadb-dump.exe", "-pKq8 Wj5"], "env A=1 'C:\\Tools\\mariadb-dump.exe' -p***"),
        (["docker", "login", "-u", "al", "-p", "Kq8'Wj5", "reg.example.org"], "docker login -u al -p *** reg.example.org"),
        (["/usr/bin/podman", "login", "-pKq8'Wj5", "quay.io"], "/usr/bin/podman login -p*** quay.io"),
        (["az", "login", "-u", "a@example.org", "-p", "Kq8 Wj5"], "az login -u a@example.org -p ***"),
        # An argument that begins with a secret's name is its value to the end.
        (["ssh", "host", "PGPASSWORD=p w psql -h db"], "ssh host PGPASSWORD=***"),
        (["docker", "run", "-ePGPASSWORD=p'w", "--env=API_TOKEN=t k", "img"], "docker run -ePGPASSWORD=*** --env=API_TOKEN=*** img"),
        (["env", "DATABASE_URL=postgres://u:p'w@db/app", "run"], "env DATABASE_URL=postgres://***@db/app run"),
        # A list of NAME=value pairs in one argument: a value ends at the list's separator.
        (["curl", "--data", "user=al&password=p'w 1&x=2"], "curl --data 'user=al&password=***&x=2'"),
        (["sqlcmd", "-S", "Server=db;Uid=sa;Pwd=p'w 1;Encrypt=yes;"], "sqlcmd -S 'Server=db;Uid=sa;Pwd=***;Encrypt=yes;'"),
        (["psql", "host=db password=p'w dbname=g"], "psql 'host=db password=*** dbname=g'"),
        (["sshpass", "-vp", "a b", "ssh", "h"], "sshpass -vp *** ssh h"),
        # An argument that names the program is read like any other.
        (["curl", "https://alice:p'w@curl.se/x", "-u", "bob:q r"], "curl https://***@curl.se/x -u bob:***"),
        (["env", "PGPASSWORD=curl 'x", "/usr/bin/sshpass", "-p", "a b", "ssh", "h"], "env PGPASSWORD=*** /usr/bin/sshpass -p *** ssh h"),
        (["tool", "--password", "-x9 Kq", "--token", "--verbose"], "tool --password *** --token --verbose"),
        (["tool", "--json", '{"password": "ab\\"c d", "n": 1}'], """tool --json '{"password": "***", "n": 1}'"""),
        (["x", ""], "x ''"),
    ],
)
def test_an_argument_list_is_shown_as_one_shell_command_line(argv: list[str], shown: str) -> None:
    assert display_command(argv) == shown
    assert len(shlex.split(shown)) == len(argv)


def test_the_command_shown_for_an_argument_list_has_no_password_holding_a_quote() -> None:
    for argv, password in (
        (["curl", "-u", "alice:hunt'er2", URL], "hunt'er2"),
        (["curl", "--user", "bob:it's\"q9", URL], "it's\"q9"),
        (["curl", "-u", "al\"ice:p'w$x`y9", URL], "p'w$x`y9"),
        (["sshpass", "-p", "a'b1", "ssh", "h"], "a'b1"),
        (["sshpass", "-pa'b1", "ssh", "h"], "a'b1"),
    ):
        masked = redact_error_text(display_command(argv))
        assert password not in masked
        assert "***" in masked


@pytest.mark.parametrize(
    "argv",
    [
        ["samtools", "view", "-u", "-b", "in.bam", "chr1:100-200"],
        ["bwa", "mem", "-p", "ref.fa", "reads.fq"],
        ["ssh", "-p", "22", "host"],
        ["sshpass", "-f", "/run/secrets/pw", "ssh", "-p", "22", "host"],
        ["sshpass", "-e", "rsync", "-a", "-p", "src", "host:dst"],
        ["sudo", "-u", "postgres:postgres", "ls"],
        ["docker", "run", "--user", "1000:1000", "img"],
        ["curl", "-u", "admin", "-A", "Mozilla/5.0", "--user-agent=probe:1", "https://h:8443/x"],
        ["curl", "https://eutils.ncbi.nlm.nih.gov/efetch.fcgi?db=nuccore&id=NM_000546.6", "-o", "file://C:/out/@a"],
        ["tool", "--no-password", "--verbose", "--token-file", "/data/token.txt", "--use-token", "true"],
        ["tool", "--password=none", "--use-token=true", "--secret", "no"],
        ["mysql", "-h", "db", "-P", "3306", "-P3307", "-p", "app"],
        ["docker", "run", "-p", "8080:80", "-pfoo", "img"],
        ["podman", "run", "-p", "8080:80", "img"],
        ["docker", "login", "-u", "alice", "--password-stdin", "registry.example.org"],
        ["az", "vm", "list", "-p", "x"],
        ["mkdir", "-p", "-pv", "out/dir"],
        ["wget", "-c", "https://example.org/data.tsv"],
        ["env", "PWD=/home/user/work", "OLDPWD=/home", "USE_TOKEN=no", "ls", "/etc/passwd"],
        ["echo", "token: ATG at line 3", "pwd: /home/user"],
    ],
)
def test_ordinary_arguments_are_shown_as_they_are(argv: list[str]) -> None:
    assert redact_argument_list(argv) == argv
    assert redact_error_text(display_command(argv)) == shlex.join(argv)


# Each form in which a secret is handed to a program, as the argument list
# that holds it.
ARGUMENT_FORMS: dict[str, Any] = {
    "curl -u": lambda secret: ["curl", "-u", f"alice:{secret}", URL],
    "curl --user": lambda secret: ["curl", "-sS", "--user", f"alice:{secret}", URL],
    "curl --user=": lambda secret: ["curl", f"--user=alice:{secret}", URL],
    "curl -u attached": lambda secret: ["/usr/bin/curl", f"-ualice:{secret}", URL],
    "curl -sSu attached": lambda secret: ["curl", f"-sSualice:{secret}", URL],
    "curl -U": lambda secret: ["curl", "-x", "http://proxy:3128", "-U", f"alice:{secret}", URL],
    "curl --proxy-user=": lambda secret: ["curl", f"--proxy-user=alice:{secret}", URL],
    "sshpass -p": lambda secret: ["sshpass", "-v", "-p", secret, "ssh", "-p", "2222", "host"],
    "sshpass -p attached": lambda secret: ["sshpass", f"-p{secret}", "ssh", "host"],
    "--password": lambda secret: ["mysql", "--user", "admin", "--password", secret, "db"],
    "--password=": lambda secret: ["mysql", f"--password={secret}", "db"],
    "--db-password": lambda secret: ["tool", "--db-password", secret, "--threads", "4"],
    "--token=": lambda secret: ["tool", f"--token={secret}"],
    "--api-key": lambda secret: ["tool", "--api-key", secret],
    "-pwd": lambda secret: ["tool", "-pwd", secret],
    "PGPASSWORD=": lambda secret: ["env", f"PGPASSWORD={secret}", "psql", "-h", "db"],
    "DB_PASSWORD=": lambda secret: ["env", f"DB_PASSWORD={secret}", "tool"],
    "header": lambda secret: ["curl", "-H", f"X-Api-Key: {secret}", URL],
    "URL": lambda secret: ["curl", f"https://alice:{secret}@x.org/data.tsv"],
    "URL after =": lambda secret: ["pip", "install", f"--index-url=https://alice:{secret}@pypi.example.org/simple"],
    "bash -c curl": lambda secret: ["bash", "-c", f"curl -sS -u {shlex.quote('alice:' + secret)} {URL} | gzip"],
    "bash -c --password=": lambda secret: ["bash", "-c", f"mysql --password={shlex.quote(secret)} db < dump.sql"],
    "bash -c PGPASSWORD=": lambda secret: ["bash", "-c", f"PGPASSWORD={shlex.quote(secret)} psql -h db"],
    "bash -c sshpass": lambda secret: ["bash", "-c", f"sshpass -p {shlex.quote(secret)} ssh host ls"],
    # After another program's -c the next argument is read like any other.
    "wget -c URL": lambda secret: ["wget", "-c", f"https://alice:{secret}@h/x"],
    "pg_dump -c --dbname=URL": lambda secret: ["pg_dump", "-c", f"--dbname=postgresql://alice:{secret}@db/app"],
    "pg_dump -c URL": lambda secret: ["pg_dump", "-c", f"postgresql://alice:{secret}@db/app"],
    "-vc PGPASSWORD=": lambda secret: ["tool", "-vc", f"PGPASSWORD={secret}"],
    "git -c credential.password=": lambda secret: ["git", "-c", f"credential.password={secret}", "fetch"],
    "mysql -p attached": lambda secret: ["mysql", "-h", "db", "-P", "3306", "-uadmin", f"-p{secret}", "app"],
    "mysqldump -p behind env and a path": lambda secret: ["env", "TZ=UTC", "/usr/bin/mysqldump", f"-p{secret}", "app"],
    "mariadb.exe -p": lambda secret: ["C:\\Tools\\mariadb.exe", f"-p{secret}"],
    "docker login -p": lambda secret: ["docker", "login", "-u", "alice", "-p", secret, "registry.example.org"],
    "podman login -p": lambda secret: ["podman", "login", "-p", secret, "quay.io"],
    "az login -p": lambda secret: ["az", "login", "-u", "alice@example.org", "-p", secret],
    # Behind a launcher, the program is the command the launcher runs.
    "docker exec mysql -p": lambda secret: ["docker", "exec", "-it", "db", "mysql", "-uroot", f"-p{secret}", "app"],
    "sudo -u mysql mysqldump -p": lambda secret: ["sudo", "-u", "mysql", "mysqldump", f"-p{secret}", "app"],
    "ssh host mysql -p": lambda secret: ["ssh", "-p", "2222", "db.example.org", "mysql", f"-p{secret}"],
    "--passphrase": lambda secret: ["gpg", "--batch", "--passphrase", secret, "-d", "reads.fq.gz.gpg"],
    "--passphrase=": lambda secret: ["gpg", f"--passphrase={secret}", "-d", "reads.fq.gz.gpg"],
    "unzip -P": lambda secret: ["unzip", "-P", secret, "delivery.zip"],
    "7z -p": lambda secret: ["7z", "x", f"-p{secret}", "delivery.7z"],
    "openssl -pass pass:": lambda secret: ["openssl", "enc", "-d", "-pass", f"pass:{secret}", "-in", "a.enc"],
    "openssl -passin pass:": lambda secret: ["openssl", "rsa", "-passin", f"pass:{secret}", "-in", "key.pem"],
    "openssl -k": lambda secret: ["openssl", "enc", "-d", "-k", secret, "-in", "a.enc"],
    "NAME_PASS=": lambda secret: ["env", f"ASPERA_SCP_PASS={secret}", "ascp", "-P", "33001", "a", "b"],
    "SSHPASS=": lambda secret: ["env", f"SSHPASS={secret}", "sshpass", "-e", "rsync", "-a", "src", "host:dst"],
    "--pass": lambda secret: ["redis-cli", "--pass", secret],
    "lftp -u": lambda secret: ["lftp", "-u", f"alice,{secret}", "sftp://ftp.example.org"],
    "synapse -p": lambda secret: ["synapse", "login", "-u", "alice", "-p", secret],
    "apptainer login -p": lambda secret: ["apptainer", "remote", "login", "-u", "alice", "-p", secret],
    "redis-cli -a": lambda secret: ["redis-cli", "-h", "db", "-a", secret, "ping"],
    "htpasswd -b": lambda secret: ["htpasswd", "-b", "users.htpasswd", "alice", secret],
    "htpasswd -nbB": lambda secret: ["htpasswd", "-nbB", "alice", secret],
    "smbclient -U": lambda secret: ["smbclient", "//srv/share", "-U", f"alice%{secret}", "-c", "ls"],
    "smbclient -U attached": lambda secret: ["smbclient", "//srv/share", f"-Ualice%{secret}"],
    "smbclient --user=": lambda secret: ["smbclient", "//srv/share", f"--user=alice%{secret}"],
    "sqlcmd -P": lambda secret: ["sqlcmd", "-S", "db", "-U", "sa", "-P", secret, "-Q", "select 1"],
    "sqlcmd -P attached": lambda secret: ["sqlcmd", "-S", "db", f"-P{secret}"],
    "bcp -P": lambda secret: ["bcp", "lab.dbo.runs", "out", "runs.dat", "-U", "sa", "-P", secret],
    "mongodump -p": lambda secret: ["mongodump", "-u", "alice", "-p", secret, "--db", "lab"],
    # Not mongorestore: its name holds "sto", a piece of the secret "true story ..." that the checks look for.
    "mongoexport -p attached": lambda secret: ["mongoexport", "-u", "alice", f"-p{secret}", "-d", "lab"],
    "camelCase option": lambda secret: ["tool", "--accessToken", secret],
    "camelCase option=": lambda secret: ["tool", f"--clientSecret={secret}"],
    "--oauth2-bearer": lambda secret: ["curl", "--oauth2-bearer", secret, URL],
    "--account-key": lambda secret: ["tool", "--account-key", secret, "a.txt"],
    "Authorization: bearer": lambda secret: ["curl", "-H", f"authorization: bearer {secret}", URL],
}
# A secret for each character that quoting or a rule could stumble over.
SECRET_CHARACTERS = {
    "apostrophe": "'",
    "double quote": '"',
    "blank": " ",
    "tab": "\t",
    "line break": "\n",
    "backslash": "\\",
    "dollar": "$",
    "backtick": "`",
    "semicolon": ";",
    "ampersand": "&",
    "bar": "|",
    "equals": "=",
    "colon": ":",
    "at": "@",
    "hash": "#",
    "comma": ",",
    "letter": "ñ",
    "plain": "",
}
# Known limit: the text rules read a script (the argument of bash -c) line by
# line, so a secret that holds a line break is shown from that break on.
NOT_MASKED = {(form, "line break") for form in ARGUMENT_FORMS if form.startswith("bash -c")}
SECRET_MATRIX = [
    pytest.param(form, f"Zq7x{character}Kv9w", id=f"{form} / {name}")
    for form in ARGUMENT_FORMS
    for name, character in SECRET_CHARACTERS.items()
    if (form, name) not in NOT_MASKED
]


def _pieces(secret: str) -> list[str]:
    """Every three characters of *secret* that stand side by side."""
    return [secret[start : start + 3] for start in range(len(secret) - 2)]


@pytest.mark.parametrize(("form", "secret"), SECRET_MATRIX)
def test_no_form_of_argument_shows_a_piece_of_its_secret(form: str, secret: str) -> None:
    argv = ARGUMENT_FORMS[form](secret)

    shown = display_command(argv)

    assert [piece for piece in _pieces(secret) if piece in shown] == []
    assert "***" in shown
    assert len(shlex.split(shown)) == len(argv)
    assert redact_error_text(shown) == shown


@pytest.mark.parametrize("form", ARGUMENT_FORMS)
@pytest.mark.parametrize(
    "secret",
    ["'Zq7xKv9w", "Zq7xKv9w'", '"Zq7xKv9w', "Zq7xKv9w\\", " Zq7xKv9w", "-Zq7x Kv9w", "no Zq7xKv9w", "true story Zq7xKv9w"],
)
def test_a_secret_that_begins_or_ends_with_a_quote_is_masked_whole(form: str, secret: str) -> None:
    shown = display_command(ARGUMENT_FORMS[form](secret))

    assert [piece for piece in _pieces(secret) if piece in shown] == []


def test_what_the_text_rules_find_inside_one_argument_is_masked_in_it() -> None:
    token = "ghp_" + "Zx9Qw7Er5Ty3Ui1Op0As2Df4Gh6Jk8"
    unfinished_key = "-----BEGIN RSA PRIVATE KEY-----\nMIIEow"
    argv = ["tool", token, "-H", "Authorization: Bearer abcdef0123456789", unfinished_key, "c d"]

    assert redact_argument_list(argv) == ["tool", "***", "-H", "Authorization: ***", "***", "c d"]
    # The key ends with its own argument: read in the joined line, it would
    # run on to the end of the command.
    assert display_command(argv) == "tool *** -H 'Authorization: ***' *** 'c d'"
    # A caller that reads the arguments with the text rules itself gets them
    # with only the rules that need to know where an argument ends.
    assert redact_argument_list(["curl", "-u", "al:p w", token], text_rules=False) == ["curl", "-u", "al:***", token]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("form", "character"),
    [
        ("curl --user=", "'"),
        ("curl -sSu attached", "'"),
        ("curl -U", '"'),
        ("sshpass -p attached", "'"),
        ("--password", "`"),
        ("--password=", "'"),
        ("PGPASSWORD=", " "),
        ("header", "\n"),
        ("URL", '"'),
        ("URL after =", "#"),
        ("bash -c curl", "'"),
        ("bash -c PGPASSWORD=", "&"),
        ("wget -c URL", "'"),
        ("git -c credential.password=", "'"),
        ("mysql -p attached", "'"),
        ("docker login -p", " "),
        ("az login -p", '"'),
    ],
)
async def test_the_real_runner_shows_no_piece_of_a_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str, character: str
) -> None:
    # Each form is the command itself: a rule of mysql, docker or az applies
    # only when that program is the command, not when it is an argument of
    # another program.
    _stand_in_for_every_program(monkeypatch)
    secret = f"Zq7x{character}Kv9w"

    for text in await _shown_by_the_runner(tmp_path, ARGUMENT_FORMS[form](secret)):
        assert [piece for piece in _pieces(secret) if piece in text] == []
        assert "***" in text


# Each long list as (builder, count): the builder makes the same list with any number of repeats,
# so that its cost at the full count can be compared with its cost at an eighth of it.
LONG_ARGUMENT_LISTS: dict[str, tuple[Callable[[int], list[str]], int]] = {
    "20,000 file names": (lambda n: ["cat", *(f"s{number:05d}.fq" for number in range(n))], 20_000),
    "20,000 arguments with secrets": (lambda n: ["curl", *["-u", "al:hunter2", "--password=x1", "PGPASSWORD=p1"] * n], 5_000),
    "20,000 secret options": (lambda n: ["tool", *["--password"] * n], 20_000),
    "20,000 quoted arguments": (lambda n: ["echo", *['it\'s "b"'] * n], 20_000),
    "one 200 KB argument": (lambda n: ["echo", "a" * n], 200_000),
    "one 200 KB password": (lambda n: ["curl", "-u", "alice:" + "x'y " * n], 50_000),
    "one 200 KB attached password": (lambda n: ["tool", "--password=" + "p'w " * n], 50_000),
    "one 200 KB URL": (lambda n: ["curl", "https://alice:" + "p/w#" * n + "@host/x"], 50_000),
    "one 200 KB dotted name": (lambda n: ["tool", "a.b-c_d." * n], 25_000),
    "one 200 KB option": (lambda n: ["tool", "--" + "a-" * n], 100_000),
    "one 200 KB list of pairs": (lambda n: ["tool", "a=b&" * n], 50_000),
    "one 200 KB script": (lambda n: ["bash", "-c", "curl -u 'a:b'\"'\"'c' https://x; " * n], 6_000),
    "one 200 KB argument of quotes": (lambda n: ["echo", "'\"" * n], 100_000),
}


@pytest.mark.parametrize(("argv_of", "count"), LONG_ARGUMENT_LISTS.values(), ids=LONG_ARGUMENT_LISTS.keys())
def test_showing_a_long_argument_list_stays_fast(argv_of: Callable[[int], list[str]], count: int) -> None:
    # The same requirement as for long texts: showing it costs about as much per argument,
    # or per character, however long the list is.
    assert_scales_linearly(display_command, argv_of, large=count)


def _context(tmp_path: Path, events: list[dict[str, Any]], env_prefix: list[str]) -> ExecutionContext:
    return ExecutionContext(
        run_id="run",
        node_id="fetch",
        node_type="download",
        node_dir=tmp_path,
        workspace_dir=tmp_path,
        params={},
        api_secrets={},
        emit=lambda _name, data: events.append(data),
        cancel_event=asyncio.Event(),
        env_prefix=env_prefix,
    )


# Stands in for "pixi run -e qc --": whatever follows it, it fails.
FAILING_PREFIX = [sys.executable, "-c", "raise SystemExit(2)", "--"]


@pytest.mark.asyncio
async def test_a_shell_command_wrapped_for_an_environment_is_masked_before_it_is_quoted(tmp_path: Path) -> None:
    # Quoted as the argument of bash -c, -u 'alice:a b' reads
    # -u '"'"'alice:a b'"'"', where no rule finds the password.
    events: list[dict[str, Any]] = []
    secrets = ("Zq7x Kv9w", "Jm4p!Wr8t", "Hb2n'Xc6v")
    command = f"curl -sS -u 'alice:{secrets[0]}' --password '{secrets[1]}' --token 'Hb2n'\"'\"'Xc6v' https://x.org/a"

    with pytest.raises(CommandExecutionError) as raised:
        await _context(tmp_path, events, FAILING_PREFIX).run_command(command)

    starting = next(event["message"] for event in events if event["message"].startswith("[subprocess] Starting:"))
    shell = shlex.quote(posix_shell_program())
    for text in (starting, str(raised.value)):
        assert f"-- {shell} -c \"curl -sS -u 'alice:***' --password '***' --token '***' https://x.org/a\"" in text
        assert [piece for secret in secrets for piece in _pieces(secret) if piece in text] == []


@pytest.mark.parametrize(
    ("tokens", "shown"),
    [
        (
            ["curl", "--user=alice:two words", URL, "|", "gzip", ">", "out file.gz"],
            f"curl --user=alice:*** {URL} | gzip > 'out file.gz'",
        ),
        (["curl", "-ualice:it's", URL, "2>", "err.log", "&&", "sshpass", "-pa b", "ssh", "h"], f"curl -ualice:*** {URL} 2> err.log && sshpass -p*** ssh h"),
        (["mysql", "--password=a b", "db", "<", "dump.sql"], "mysql --password=*** db < dump.sql"),
        (["env", "PGPASSWORD=a'b", "psql", ";", "curl", "https://al:p w@x.org/a"], "env PGPASSWORD=*** psql ; curl https://***@x.org/a"),
        # Each command of the line is read on its own: -u is curl's only in curl's command.
        (
            ["curl", "-s", URL, "|", "samtools", "view", "-u", "-", "chr1:100-200"],
            f"curl -s {URL} | samtools view -u - chr1:100-200",
        ),
        (["cat", "<(zcat 'a b.gz')", "|", "sort", "-u", "-t:"], "cat <(zcat 'a b.gz') | sort -u -t:"),
    ],
)
def test_the_command_line_shown_for_a_shell_node_is_masked_before_it_is_joined(tokens: list[str], shown: str) -> None:
    assert _shown_shell_command(tokens) == shown
    assert redact_error_text(shown) == shown


@pytest.mark.asyncio
@pytest.mark.parametrize("env_prefix", [[], FAILING_PREFIX], ids=["no environment", "inside an environment"])
async def test_a_shell_node_shows_no_piece_of_a_secret_that_its_joined_command_line_quotes(
    tmp_path: Path, env_prefix: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    # The node gives a list; the engine joins it to a shell command line, in
    # which "--user=alice:Zq7x Kv9w" reads '--user=alice:Zq7x Kv9w'.
    secrets = ("Zq7x Kv9w", "Jm4p'Wr8t", "Hb2n\"Xc6v", "Gd5s Lf1y")

    class Fetch(CommandNode):
        NODE_ID = "masked_shell_fetch"
        SHELL = True
        RETURN_TYPES = ("FILE",)
        RETURN_NAMES = ("table",)

        @classmethod
        def render_command(cls, inputs: dict[str, Any]) -> list[str]:
            return [
                sys.executable,
                "-c",
                "raise SystemExit(2)",
                "curl",
                f"--user=alice:{secrets[0]}",
                f"-Ubob:{secrets[1]}",
                f"--password={secrets[2]}",
                f"https://carol:{secrets[3]}@x.org/a",
                "2>",
                "err.log",
            ]

    events: list[dict[str, Any]] = []
    caplog.set_level(logging.INFO, logger="bionodulo.nodes.command_node")

    with pytest.raises(CommandExecutionError) as raised:
        await Fetch().run(context=_context(tmp_path, events, env_prefix), output_dir=tmp_path)

    starting = next(event["message"] for event in events if event["message"].startswith("[subprocess] Starting:"))
    for text in (starting, str(raised.value), caplog.text):
        assert "curl --user=alice:*** -Ubob:*** --password=*** https://***@x.org/a 2> err.log" in text
        assert [piece for secret in secrets for piece in _pieces(secret) if piece in text] == []
