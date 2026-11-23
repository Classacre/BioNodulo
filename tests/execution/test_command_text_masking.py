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
import sys
from pathlib import Path
from typing import Any

import pytest

from bionodulo.core.credentials import redact_error_text
from bionodulo.execution.executor import ExecutionContext, WorkflowExecutor
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore
from bionodulo.execution.subprocess_runner import (
    CommandCancelledError,
    CommandExecutionError,
    display_command,
    run_subprocess,
)
from bionodulo.nodes.command_node import CommandNode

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
        await asyncio.wait_for(queue._pending.join(), timeout=60)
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
    # pixi wraps a shell string into one quoted argument of bash -c, whose own
    # quotes then read '"'"'; the mask still finds the password.
    command = f"curl -sS -H 'Accept: text/csv; q=0.9' -u {USER} {URL}"
    wrapped = ExecutionContext._wrap_with_env_prefix(command, ["pixi", "run", "-e", "qc", "--"])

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


@pytest.mark.asyncio
@pytest.mark.parametrize("user", ["alice:hunt'er2", "alice:'quoted1'"])
async def test_a_password_holding_an_apostrophe_in_an_argument_list_is_masked_whole(
    tmp_path: Path, user: str
) -> None:
    # Shell quoting writes an apostrophe as '"'"', which would end a
    # single-quoted password early; such an argument is shown in double quotes.
    messages: list[str] = []
    command = [sys.executable, "-c", "import sys; sys.exit(2)", "curl", "-u", user, URL]

    with pytest.raises(CommandExecutionError) as raised:
        await run_subprocess(
            command,
            stdout_path=tmp_path / "out.log",
            stderr_path=tmp_path / "err.log",
            emit=lambda _name, data: messages.append(data["message"]),
        )

    starting = next(message for message in messages if message.startswith("[subprocess] Starting:"))
    for shown in (starting, str(raised.value)):
        assert '-u "alice:***"' in shown
        for part in ("hunt", "er2", "quoted1"):
            assert part not in shown


@pytest.mark.parametrize(
    ("argv", "shown"),
    [
        (["curl", "-u", "alice:hunt'er2", URL], f'curl -u "alice:hunt\'er2" {URL}'),
        (["curl", "https://x.org/api?db=n&id=1"], "curl 'https://x.org/api?db=n&id=1'"),
        (["echo", "can't", "&&", "true"], "echo \"can't\" '&&' true"),
        (["printf", r"""it's "$HOME" `id` \n"""], r"""printf "it's \"\$HOME\" \`id\` \\n""" + '"'),
        (["sshpass", "-p", "a'b1", "ssh", "h"], 'sshpass -p "a\'b1" ssh h'),
        (["x", ""], "x ''"),
    ],
)
def test_an_argument_list_is_shown_as_one_shell_command_line(argv: list[str], shown: str) -> None:
    assert display_command(argv) == shown


def test_the_command_shown_for_an_argument_list_has_no_password_holding_a_quote() -> None:
    for argv in (
        ["curl", "-u", "alice:hunt'er2", URL],
        ["curl", "--user", "bob:it's\"q9", URL],
        ["curl", "-u", "al\"ice:p'w$x`y9", URL],
        ["sshpass", "-p", "a'b1", "ssh", "h"],
    ):
        masked = redact_error_text(display_command(argv))
        assert argv[2].split(":")[-1] not in masked
        assert "***" in masked
