"""What the run lifecycle, the address guard and the Windows process starts still got wrong, one section each.

- Parallel Nodes (maxWorkers) is carried into runs at once (maxConcurrentRuns) once, at the first start of a version
  that has both settings; a change of Parallel Nodes made after that start never becomes run concurrency.
- With run retention on, a run that was cancelled but still executes keeps its row and its whole event log, and a
  backup of runs.db that was cut short is not taken for the backup.
- The address guard refuses every address that is not public unless it is a private kind and private addresses are
  allowed; the cloud metadata addresses are always refused; the message names the kind it refused.
- On Windows a shell command inside a pixi environment reaches bash as written (it used to be quoted for a POSIX shell
  and handed to cmd.exe), and taskkill is started by its full name.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.core import netguard
from bionodulo.core.config import (
    MAX_CONCURRENT_RUNS_KEY,
    MAX_WORKERS_KEY,
    RUN_CONCURRENCY_CARRIED_KEY,
)
from bionodulo.environments.pixi import get_pixi_path
from bionodulo.execution import run_store as run_store_module
from bionodulo.execution import subprocess_runner
from bionodulo.execution.executor import ExecutionContext
from bionodulo.execution.posix_shell import posix_shell_program, posix_shell_script
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore

windows_only = pytest.mark.skipif(os.name != "nt", reason="cmd.exe and taskkill are Windows programs")


# --- Parallel Nodes is carried into runs at once once --------------------------------------------------------------


@pytest.fixture
def workspace(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_ALLOWED_HOSTS", "BIONODULO_CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    return tmp_path


def _settings_file(workspace: Path) -> Path:
    return workspace / "bionodulo.settings.json"


def _saved(workspace: Path) -> dict[str, Any]:
    path = _settings_file(workspace)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _runs_at_once_after_a_start() -> int:
    import server

    with TestClient(server.create_app()) as client:
        return int(client.app.state.run_queue.max_concurrent)


@pytest.mark.parametrize("parallel_nodes", [2, 8])
def test_a_parallel_nodes_change_after_the_update_never_becomes_runs_at_once(
    workspace: Path, parallel_nodes: int,
) -> None:
    import server

    # The first start after the update, everything at its default.
    with TestClient(server.create_app()) as client:
        queue = client.app.state.run_queue
        assert queue.max_concurrent == 1
        # Weeks later the person lowers Parallel Nodes to save memory, or raises it for faster tools.
        saved = client.post("/api/settings", json={"settings": {MAX_WORKERS_KEY: parallel_nodes}})
        assert saved.status_code == 200
        assert client.app.state.settings.execution.max_workers == parallel_nodes
        assert queue.max_concurrent == 1

    # The next start, and the one after it.
    assert _runs_at_once_after_a_start() == 1
    assert _runs_at_once_after_a_start() == 1
    assert MAX_CONCURRENT_RUNS_KEY not in _saved(workspace)
    assert _saved(workspace)[MAX_WORKERS_KEY] == parallel_nodes


def test_a_parallel_nodes_change_made_before_the_update_is_carried_once_and_stays(workspace: Path) -> None:
    _settings_file(workspace).write_text(json.dumps({MAX_WORKERS_KEY: 8}), encoding="utf-8")

    assert _runs_at_once_after_a_start() == 8
    assert _saved(workspace)[MAX_CONCURRENT_RUNS_KEY] == 8
    assert _saved(workspace)[RUN_CONCURRENCY_CARRIED_KEY] is True

    # Removing the carried value later gives the default, not maxWorkers once more.
    _settings_file(workspace).write_text(
        json.dumps({MAX_WORKERS_KEY: 8, RUN_CONCURRENCY_CARRIED_KEY: True}), encoding="utf-8"
    )
    assert _runs_at_once_after_a_start() == 1


def test_a_settings_file_that_cannot_be_read_is_left_as_it_is_at_start_up(workspace: Path) -> None:
    damaged = '{"bionodulo.llm.apiKey": "sk-left-for-the-person-to-repair", '
    _settings_file(workspace).write_text(damaged, encoding="utf-8")

    assert _runs_at_once_after_a_start() == 1

    assert _settings_file(workspace).read_text(encoding="utf-8") == damaged


# --- retention spares a run that still executes ---------------------------------------------------------------------


class _SlowToStop:
    """One run that goes on for a while after its cancel (a tool that is slow to die); every other run ends at once."""

    def __init__(self, workspace: Path, store: RunStore, slow_run: str) -> None:
        self.workspace_dir = workspace
        self.store = store
        self.slow_run = slow_run
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def execute(self, *, run_id: str, **_: Any) -> dict[str, Any]:
        if run_id != self.slow_run:
            return {"status": "completed"}
        self.store.append_event(run_id, "node_start", {"node_id": "n1"})
        self.started.set()
        await self.release.wait()
        self.store.append_event(run_id, "node_finished", {"node_id": "n1"})
        return {"status": "cancelled"}


WORKFLOW = {"id": "wf", "nodes": [{"id": "n1", "type": "x"}], "edges": []}


@pytest.mark.asyncio
async def test_a_cancelled_run_that_still_executes_keeps_its_row_and_whole_event_log(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")
    executor = _SlowToStop(tmp_path, store, "slow")
    queue = RunQueue(executor=executor, store=store, retention=2, max_concurrent=1)  # type: ignore[arg-type]
    try:
        await queue.submit(WORKFLOW, run_id="slow")
        await executor.started.wait()
        await queue.cancel("slow")
        # Three waiting runs are cancelled while it stops; each of these cancels prunes the store.
        for run_id in ("b", "c", "d"):
            await queue.submit(WORKFLOW, run_id=run_id)
        for run_id in ("b", "c", "d"):
            await queue.cancel(run_id)

        during = store.get("slow")
        assert queue.classify("slow") == "running"
        assert during is not None and during["status"] == "cancelled"

        executor.release.set()
        await queue.drain()

        assert [event["type"] for event in store.get_events("slow")] == [
            "queue_submit", "queue_start", "node_start", "node_finished", "queue_finish",
        ]
        # Retention still holds: the two that ended last are kept, the run that stopped last among them.
        kept = [summary["run_id"] for summary in store.list_summaries(None, 50, 0)[0]]
        assert sorted(kept) == ["d", "slow"]
    finally:
        await queue.shutdown()


@pytest.mark.asyncio
async def test_clearing_the_history_keeps_a_cancelled_run_that_still_executes(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs.db")
    executor = _SlowToStop(tmp_path, store, "slow")
    queue = RunQueue(executor=executor, store=store, max_concurrent=1)  # type: ignore[arg-type]
    try:
        await queue.submit(WORKFLOW, run_id="slow")
        await executor.started.wait()
        await queue.cancel("slow")
        await queue.submit(WORKFLOW, run_id="b")
        await queue.cancel("b")

        queue.clear_history()

        assert store.get("b") is None
        assert store.get("slow") is not None
        executor.release.set()
        await queue.drain()
        assert [event["type"] for event in store.get_events("slow")][:3] == ["queue_submit", "queue_start", "node_start"]
    finally:
        await queue.shutdown()


def _fill(store: RunStore, count: int) -> None:
    for number in range(count):
        store.upsert({
            "run_id": f"run-{number:03d}", "status": "completed", "workflow": {"id": "wf", "nodes": []},
            "created_at": 1_000.0 + number, "finished_at": 1_001.0 + number,
        })


def _backups(db: Path) -> list[Path]:
    return sorted(db.parent.glob(f"{db.name}.pre-prune-*.bak"))


def _run_count(db: Path) -> int:
    connection = sqlite3.connect(db)
    try:
        return int(connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0])
    finally:
        connection.close()


class _HardQuit(Exception):
    pass


class _CutShort:
    """The store's connection, except that its backup stops after the first page, as a hard quit would stop it."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def backup(self, target: sqlite3.Connection, **_: Any) -> None:
        def quit_now(*_: Any) -> None:
            raise _HardQuit

        self._connection.backup(target, pages=1, progress=quit_now)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)


def test_a_backup_cut_short_is_not_taken_for_the_backup(tmp_path: Path) -> None:
    db = tmp_path / "runs.db"
    store = RunStore(db)
    # Enough rows for more than one database page.
    _fill(store, 400)
    real = store._conn
    store._conn = _CutShort(real)  # type: ignore[assignment]

    with pytest.raises(_HardQuit):
        store.prune(300)

    assert _backups(db) == []
    assert _run_count(db) == 400

    store._conn = real
    assert store.prune(300) == 100

    [backup] = _backups(db)
    assert _run_count(backup) == 400
    assert list(tmp_path.glob("*.partial*")) == []
    store.close()


def test_a_partial_copy_and_its_journal_left_by_a_hard_quit_do_not_reach_the_backup(tmp_path: Path) -> None:
    db = tmp_path / "runs.db"
    store = RunStore(db)
    _fill(store, 10)
    partial = tmp_path / "runs.db.pre-prune.partial"
    partial.write_bytes(b"SQLite format 3\x00" + b"\x00" * 100)
    Path(f"{partial}-journal").write_bytes(b"\xd9\xd5\x05\xf9\x20\xa1\x63\xd7" + b"\x00" * 504)

    assert store.prune(5) == 5

    [backup] = _backups(db)
    assert _run_count(backup) == 10
    assert list(tmp_path.glob("*.partial*")) == []
    store.close()


def test_the_backup_is_renamed_into_place_only_when_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = tmp_path / "runs.db"
    store = RunStore(db)
    _fill(store, 10)
    seen: list[tuple[str, bool]] = []
    real_replace = os.replace

    def watching_replace(source: Any, target: Any) -> None:
        # By the time it is renamed the copy is a whole database.
        seen.append((Path(target).name, _run_count(Path(source)) == 10))
        real_replace(source, target)

    monkeypatch.setattr(run_store_module.os, "replace", watching_replace)

    assert store.prune(5) == 5

    assert len(seen) == 1 and seen[0][1] is True and seen[0][0].startswith("runs.db.pre-prune-")
    store.close()


# --- the address guard ---------------------------------------------------------------------------------------------


def _infos(address: str) -> list[Any]:
    return [(None, None, None, "", (address, 0))]


def _refusal(address: str, allow_private: bool) -> str | None:
    try:
        netguard._check_addresses("host.test", _infos(address), allow_private)
    except ValueError as refused:
        return str(refused)
    return None


ALLOWED_WITH_THE_SETTING = [
    ("100.64.0.1", "shared address space"),
    ("100.127.255.254", "shared address space"),
    ("::ffff:100.64.0.1", "shared address space"),
    ("fec0::1", "site-local"),
    ("feff:ffff::1", "site-local"),
]
NEVER_ALLOWED = [
    ("169.254.169.254", "cloud metadata"),
    ("fd00:ec2::254", "cloud metadata"),
    ("100.100.100.200", "cloud metadata"),
    ("::ffff:169.254.169.254", "cloud metadata"),
    ("0.0.0.0", "unspecified"),
    ("::", "unspecified"),
    ("127.0.0.1", "loopback"),
    ("ff02::1", "multicast"),
    ("not-an-address", "not a valid IP address"),
]


@pytest.mark.parametrize(("address", "kind"), ALLOWED_WITH_THE_SETTING)
def test_the_shared_address_space_and_site_local_ipv6_are_refused_unless_private_addresses_are_allowed(
    address: str, kind: str,
) -> None:
    message = _refusal(address, False)

    assert message is not None
    assert message.startswith(f"Refusing to connect to non-public address {address} for host 'host.test'.")
    assert kind in message
    assert "Set BIONODULO_ALLOW_PRIVATE_EGRESS=1 to allow private/internal hosts." in message
    assert _refusal(address, True) is None


@pytest.mark.parametrize(("address", "kind"), NEVER_ALLOWED)
@pytest.mark.parametrize("allow_private", [False, True])
def test_the_metadata_addresses_are_refused_always_and_the_message_names_the_kind(
    address: str, kind: str, allow_private: bool,
) -> None:
    message = _refusal(address, allow_private)

    assert message is not None
    assert kind in message
    assert "never allowed" in message
    assert "BIONODULO_ALLOW_PRIVATE_EGRESS" not in message


@pytest.mark.parametrize("address", ["8.8.8.8", "1.1.1.1", "2606:4700:4700::1111", "::ffff:8.8.8.8"])
@pytest.mark.parametrize("allow_private", [False, True])
def test_a_public_address_is_allowed(address: str, allow_private: bool) -> None:
    assert _refusal(address, allow_private) is None


@pytest.mark.parametrize("allowed", ["", "1"])
def test_the_rule_holds_for_a_url_and_the_setting_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, allowed: str,
) -> None:
    monkeypatch.setenv("BIONODULO_ALLOW_PRIVATE_EGRESS", allowed)

    for never in ("http://100.100.100.200/latest/meta-data/", "http://[fd00:ec2::254]/latest/meta-data/"):
        with pytest.raises(ValueError, match="cloud metadata"):
            netguard.assert_safe_url(never)
    for private in ("http://100.64.0.1/hook", "http://[fec0::1]/hook", "http://10.0.0.5/hook"):
        if allowed:
            netguard.assert_safe_url(private)
        else:
            with pytest.raises(ValueError, match="BIONODULO_ALLOW_PRIVATE_EGRESS"):
                netguard.assert_safe_url(private)


# --- Windows: a shell command inside a pixi environment, and taskkill ----------------------------------------------


STAND_IN_PIXI = """\
import json, sys
print(json.dumps(sys.argv[1:]))
"""
# Characters cmd.exe reads itself: a single quote is no quote to it, "&" ends a command, "%" names a variable,
# "^" escapes and ">" redirects.
AWKWARD_COMMAND = "printf '%s\\n' \"a b\" 'c&d' %PATH% '^x' > out.txt && echo done"


@pytest.fixture
def _shell_found_afresh() -> Iterator[None]:
    posix_shell_program.cache_clear()
    yield
    posix_shell_program.cache_clear()


@pytest.fixture
def _a_persons_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    # The agent shell of this machine sets the switch; a person's computer usually does not.
    for key in [key for key in os.environ if key.upper() == "NODEFAULTCURRENTDIRECTORYINEXEPATH"]:
        monkeypatch.delenv(key)


def _context(tmp_path: Path, env_prefix: list[str]) -> ExecutionContext:
    step = tmp_path / "step"
    step.mkdir(exist_ok=True)
    return ExecutionContext(
        run_id="run", node_id="tool", node_type="tool", node_dir=step, workspace_dir=tmp_path, params={},
        api_secrets={}, emit=lambda event, data: None, cancel_event=asyncio.Event(), env_prefix=env_prefix,
    )


@pytest.mark.asyncio
@pytest.mark.usefixtures("_a_persons_computer", "_shell_found_afresh")
async def test_a_shell_command_reaches_the_environments_bash_as_written(tmp_path: Path) -> None:
    # A stand-in for pixi that prints the arguments it was given; its folder has a blank, as a user folder can.
    folder = tmp_path / "pixi home"
    folder.mkdir()
    stand_in = folder / "pixi.py"
    stand_in.write_text(STAND_IN_PIXI, encoding="utf-8")
    manifest = folder / "env" / "pixi.toml"
    prefix = [sys.executable, str(stand_in), "run", "--locked", "--manifest-path", str(manifest), "--"]
    context = _context(tmp_path, prefix)

    result = await context.run_command(AWKWARD_COMMAND)

    argv = json.loads(result["stdout"])
    assert argv == [*prefix[2:], posix_shell_program(), "-c", posix_shell_script(AWKWARD_COMMAND)]
    assert not (context.node_dir / "out.txt").exists()
    if os.name == "nt":
        shell = Path(argv[-3])
        system_root = os.path.normcase(os.environ.get("SYSTEMROOT", r"C:\Windows"))
        assert shell.is_absolute() and shell.is_file() and shell.name.lower() == "bash.exe"
        assert not os.path.normcase(str(shell)).startswith(system_root + os.sep)
        assert "windowsapps" not in str(shell).lower()
        assert argv[-1].endswith("\n" + AWKWARD_COMMAND)
    else:
        assert argv[-3:] == ["bash", "-c", AWKWARD_COMMAND]


def _git_cmd_folder() -> Path | None:
    git = shutil.which("git")
    if git is None:
        return None
    return next((folder / "cmd" for folder in Path(git).parents if (folder / "cmd" / "git.exe").is_file()), None)


@windows_only
@pytest.mark.asyncio
@pytest.mark.usefixtures("_a_persons_computer", "_shell_found_afresh")
async def test_a_shell_command_runs_inside_a_real_pixi_environment_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    pixi = get_pixi_path()
    git_cmd = _git_cmd_folder()
    if pixi is None or git_cmd is None:
        pytest.skip("needs pixi and Git for Windows")
    # What a default Git for Windows install gives a backend started from the desktop: the System32 bash, which
    # starts WSL, comes first, and neither Git\bin nor Git\usr\bin is on PATH.
    system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    monkeypatch.setenv("PATH", os.pathsep.join([os.path.join(system_root, "System32"), system_root, str(git_cmd)]))
    for key in [key for key in os.environ if key.upper() == "MSYSTEM"]:
        monkeypatch.delenv(key)
    posix_shell_program.cache_clear()
    manifest = tmp_path / "env" / "pixi.toml"
    manifest.parent.mkdir()
    manifest.write_text('[workspace]\nname = "quoting"\nchannels = []\nplatforms = ["win-64"]\n', encoding="utf-8")
    environment = manifest.parent / ".pixi" / "envs" / "default"
    context = _context(tmp_path, [str(pixi), "run", "--manifest-path", str(manifest), "--"])
    which_shell = 'printf "%s\\n" "$MSYSTEM|$(uname -s)|${CONDA_PREFIX:-}|${PATH%%:*}|$(command -v uname)" > shell.txt'

    result = await context.run_command(f"{AWKWARD_COMMAND}\n{which_shell}")

    assert result["stdout"].strip() == "done"
    assert (context.node_dir / "out.txt").read_text(encoding="utf-8").splitlines() == ["a b", "c&d", "%PATH%", "^x"]
    shown = (context.node_dir / "shell.txt").read_text(encoding="utf-8").strip()
    print(f"shell: {posix_shell_program()}\nMSYSTEM|uname -s|CONDA_PREFIX|first PATH entry|uname: {shown}")
    msystem, system, conda_prefix, first_on_path, uname = shown.split("|")
    inside = subprocess.run(
        [posix_shell_program(), "-c", 'cygpath -u "$1"', "_", str(environment)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert msystem
    assert system.startswith(("MINGW", "MSYS"))
    assert conda_prefix and Path(conda_prefix) == environment
    assert f"{first_on_path.lower()}/".startswith(f"{inside.lower()}/")
    assert uname == "/usr/bin/uname"


@windows_only
@pytest.mark.asyncio
async def test_taskkill_is_started_by_its_full_name(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[str] = []
    real_exec = asyncio.create_subprocess_exec

    async def recording_exec(program: str, *args: Any, **kwargs: Any) -> Any:
        started.append(program)
        return await real_exec(program, *args, **kwargs)

    child = await asyncio.create_subprocess_exec(
        sys.executable, "-c", "import time; time.sleep(60)",
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,  # type: ignore[attr-defined]
    )
    monkeypatch.setattr(subprocess_runner.asyncio, "create_subprocess_exec", recording_exec)

    await subprocess_runner._terminate_process(child)

    system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    assert started == [os.path.join(system_root, "System32", "taskkill.exe")]
    assert Path(started[0]).is_file()
    assert child.returncode is not None
