"""The server starts whatever its workspace is called, and ends with the program that started it.

The desktop app starts ``main.py`` through pipes, with the workspace in the
person's own folder: the path holds the user name, in any script. It passes
``--stop-when-stdin-closes`` where the system does not end the server when the
app crashes. These tests start the real command in real folders, as a separate
process, because both depend on how an interpreter starts and on real pipes.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import socket
import subprocess
import sys
import textwrap
import time
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil
import pytest

from bionodulo.environments import pixi
from bionodulo.execution.subprocess_runner import working_folder

REPO_ROOT = Path(__file__).resolve().parents[1]

PERSONS = {
    "Polish": "Łukasz",
    "Greek": "Ωμέγα",
    "Chinese": "山田",
    "emoji": "🧬",
    "blank": "Ada Lovelace",
    "umlaut": "Müller",
}
# All of them in one path, which is longer than the 260 characters old Windows
# programs can name.
EVERYTHING_AT_ONCE = Path(*PERSONS.values(), *["a folder with a long name " + "x" * 34] * 4)


def _takes_long_paths() -> bool:
    if sys.platform != "win32":
        return True
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
        try:
            return bool(winreg.QueryValueEx(key, "LongPathsEnabled")[0])
        except FileNotFoundError:
            return False


def _environment(**extra: str) -> dict[str, str]:
    """The environment of a person's computer: nothing in it tells Python how to write."""
    kept = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("PYTHON")
        and (not key.startswith("BIONODULO_") or key == "BIONODULO_STATE_DIR")
    }
    return {**kept, "PYTHONPATH": str(REPO_ROOT), **extra}


def _start_up_text(root: Path, **environment: str) -> subprocess.CompletedProcess[bytes]:
    """Run the command up to where the server would begin, with its output going into a pipe."""
    script = "import uvicorn; uvicorn.run = lambda *a, **k: print('SERVER BEGINS'); from bionodulo.cli import main; main()"
    return subprocess.run(
        [sys.executable, "-c", script, "--project-root", str(root)],
        env=_environment(**environment), stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
    )


@pytest.mark.parametrize("person", PERSONS)
def test_a_name_the_code_page_does_not_hold_does_not_stop_the_start(tmp_path: Path, person: str) -> None:
    root = tmp_path / PERSONS[person] / "workspace"
    root.mkdir(parents=True)

    # What a pipe takes on a western Windows, on every system this test runs on.
    started = _start_up_text(root, PYTHONIOENCODING="cp1252")

    assert started.returncode == 0, started.stderr.decode("ascii", "replace")
    assert b"SERVER BEGINS" in started.stdout


def test_the_desktop_app_gets_the_workspace_path_as_it_is(tmp_path: Path) -> None:
    root = tmp_path / EVERYTHING_AT_ONCE / "workspace"
    assert len(str(root)) > 260
    _long(root).mkdir(parents=True)

    started = _start_up_text(root, PYTHONUTF8="1")

    assert started.returncode == 0, started.stderr.decode("utf-8", "replace")
    assert str(root) in started.stdout.decode("utf-8")


def _long(path: Path) -> Path:
    """*path* spelled so that Windows takes it at any length."""
    return Path(f"\\\\?\\{path}") if os.name == "nt" else path


def _until(happened: Callable[[], Any], seconds: float, what: str) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = happened()
        if result:
            return result
        time.sleep(0.1)
    pytest.fail(f"{what} did not happen within {seconds:.0f} s")


def _is_gone(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True


# Starts the server as the desktop app does, copies what it prints to a file
# and keeps its standard input open until it is ended itself.
_APP = textwrap.dedent(
    """
    import json, os, shutil, subprocess, sys, threading, time
    command, log, pid_file = json.loads(sys.argv[1])
    server = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    threading.Thread(target=shutil.copyfileobj, args=(server.stdout, open(log, "wb", buffering=0), 1), daemon=True).start()
    with open(pid_file + ".new", "w") as file:
        file.write(str(server.pid))
    os.replace(pid_file + ".new", pid_file)
    time.sleep(600)
    """
)


@dataclass
class _Running:
    app: subprocess.Popen[bytes]
    server_pid: int
    url: str
    root: Path
    log: Path

    def ask(self, path: str, body: dict[str, Any] | None = None) -> Any:
        request = urllib.request.Request(
            f"{self.url}{path}",
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    def run_command(self, command: str) -> str:
        workflow = {
            "name": "one step",
            "nodes": [{"id": "step", "type": "generic_command", "params": {"command": command}}],
            "edges": [],
        }
        return self.ask("/api/runs", {"workflow": workflow})["run_id"]

    def output(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")


@contextlib.contextmanager
def _started(root: Path, scratch: Path) -> Iterator[_Running]:
    _long(root).mkdir(parents=True, exist_ok=True)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    log, pid_file = scratch / "server.log", scratch / "server.pid"
    pid_file.unlink(missing_ok=True)
    command = [
        sys.executable, str(REPO_ROOT / "main.py"), "--host", "127.0.0.1", "--port", str(port),
        "--project-root", str(root), "--stop-when-stdin-closes",
    ]
    app = subprocess.Popen(
        [sys.executable, "-c", _APP, json.dumps([command, str(log), str(pid_file)])],
        env=_environment(PYTHONUTF8="1", PYTHONUNBUFFERED="1"), stdin=subprocess.DEVNULL,
    )
    server_pid = 0
    try:
        _until(pid_file.is_file, 60, "the start of the server process")
        server_pid = int(pid_file.read_text())
        running = _Running(app, server_pid, f"http://127.0.0.1:{port}", root, log)

        def answers() -> bool:
            assert not _is_gone(server_pid), running.output()
            with contextlib.suppress(OSError):
                return bool(running.ask("/api/health"))
            return False

        _until(answers, 120, "the first answer of the server")
        yield running
    finally:
        app.kill()
        app.wait(30)
        if server_pid and not _is_gone(server_pid):
            with contextlib.suppress(psutil.Error):
                for process in [*psutil.Process(server_pid).children(recursive=True), psutil.Process(server_pid)]:
                    process.kill()


def _python_step(root: Path, source: str) -> str:
    """A command that runs *source* with this interpreter, from a file in the workspace."""
    script = root / "tool.py"
    _long(script).write_text(textwrap.dedent(source), encoding="utf-8")
    python, tool = (str(part).replace("\\", "/") for part in (sys.executable, script))
    return f'"{python}" "{tool}"'


@pytest.mark.skipif(not _takes_long_paths(), reason="this Windows is not set to take paths over 260 characters")
def test_a_step_runs_a_tool_in_a_workspace_with_every_kind_of_name(tmp_path: Path) -> None:
    root = tmp_path / EVERYTHING_AT_ONCE / "workspace"
    with _started(root, tmp_path) as server:
        command = _python_step(
            root,
            """
            import os, pathlib, sys
            pathlib.Path("Ω 山 🧬.txt").write_text("written")
            print(os.path.dirname(os.path.realpath(sys.argv[0])))
            """,
        )
        run_id = server.run_command(command)

        def finished() -> dict[str, Any] | None:
            run = server.ask(f"/api/runs/{run_id}")
            return run if run["status"] not in ("pending", "running", "queued") else None

        run = _until(finished, 60, "the end of the run")
        assert run["status"] == "completed", json.dumps(run["result"], indent=1)
        written = list(_long(root).rglob("Ω 山 🧬.txt"))
        assert [path.read_text() for path in written] == ["written"]
        printed = [path.read_text(encoding="utf-8").strip() for path in _long(root).rglob("output.txt")]
        assert [text.removeprefix("\\\\?\\") for text in printed] == [str(root)]


def test_the_server_and_its_tools_end_with_the_program_that_started_them(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    with _started(root, tmp_path) as server:
        command = _python_step(
            root,
            f"""
            import os, pathlib, sys, time
            assert sys.stdin.read() == "", "a tool must find its standard input empty"
            pathlib.Path({str(tmp_path / "tool.new")!r}).write_text(str(os.getpid()))
            os.replace({str(tmp_path / "tool.new")!r}, {str(tmp_path / "tool.pid")!r})
            time.sleep(600)
            """,
        )
        run_id = server.run_command(command)
        _until((tmp_path / "tool.pid").is_file, 60, "the start of the tool")
        tool_pid = int((tmp_path / "tool.pid").read_text())
        assert not _is_gone(tool_pid)

        server.app.kill()

        _until(lambda: _is_gone(server.server_pid), 30, "the end of the server")
        _until(lambda: _is_gone(tool_pid), 10, "the end of the tool")

    # What the desktop app says about it before it closes: "Stopped by restart".
    with _started(root, tmp_path) as server:
        assert server.ask(f"/api/runs/{run_id}")["status"] == "interrupted"


def test_an_environment_is_built_in_a_folder_with_every_kind_of_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The interpreter plays pixi: it runs the file called "lock" from the folder of the environment."""
    environment = tmp_path / EVERYTHING_AT_ONCE
    _long(environment).mkdir(parents=True)
    (_long(environment) / "pixi.toml").write_text("[workspace]\n", encoding="utf-8")
    (_long(environment) / "lock").write_text("open('pixi.lock', 'w').close()", encoding="utf-8")
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: Path(sys.executable))

    assert asyncio.run(pixi.run_pixi_lock(environment)) == (True, "Lockfile updated")

    assert (_long(environment) / "pixi.lock").is_file()


@pytest.mark.parametrize("ended_by", ["a failing emit", "a cancelled job"])
@pytest.mark.parametrize("prints_a_lot", [False, True], ids=["quiet", "prints a lot"])
def test_pixi_does_not_outlive_the_installation_that_started_it(
    ended_by: str, prints_a_lot: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The interpreter plays pixi. What it prints after nobody reads any more must not hold up its end."""
    (tmp_path / "pixi.toml").write_text("[workspace]\n", encoding="utf-8")
    (tmp_path / "lock").write_text(
        f"import time\nprint('solving', flush=True)\nprint('x' * {3_000_000 if prints_a_lot else 1}, flush=True)\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: Path(sys.executable))
    started: list[asyncio.subprocess.Process] = []
    start = asyncio.create_subprocess_exec

    async def start_and_note(*args: Any, **options: Any) -> asyncio.subprocess.Process:
        started.append(await start(*args, **options))
        return started[-1]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start_and_note)
    stop = pixi._stop_process

    async def stop_once_the_pipe_is_full(process: asyncio.subprocess.Process | None) -> None:
        await asyncio.sleep(0.5)
        await stop(process)

    monkeypatch.setattr(pixi, "_stop_process", stop_once_the_pipe_is_full)

    async def install() -> None:
        solving = asyncio.Event()

        def emit(_event: str, data: dict[str, Any]) -> None:
            if data["message"] == "solving":
                solving.set()
                if ended_by == "a failing emit":
                    raise ValueError("nobody listens")

        job = asyncio.create_task(pixi.run_pixi_lock(tmp_path, emit=emit))
        await asyncio.wait_for(solving.wait(), 30)
        if ended_by == "a cancelled job":
            job.cancel()
        done, _ = await asyncio.wait({job}, timeout=20)
        assert done, "the installation still waits for pixi"
        with pytest.raises(asyncio.CancelledError if ended_by == "a cancelled job" else ValueError):
            job.result()
        [process] = started
        assert process.returncode is not None
        assert asyncio.all_tasks() == {asyncio.current_task()}, "a pipe is still being read"

    asyncio.run(install())


@pytest.mark.skipif(os.name != "nt", reason="only Windows limits the length of a working folder")
def test_a_folder_too_long_to_work_in_is_named_by_its_short_name(tmp_path: Path) -> None:
    short = tmp_path / "short"
    long = tmp_path / EVERYTHING_AT_ONCE
    _long(long).mkdir(parents=True)

    assert working_folder(short) == str(short)
    named = working_folder(long)
    assert len(named) <= 258 < len(str(long))
    assert os.path.samefile(named, _long(long))


@pytest.mark.skipif(os.name != "nt", reason="only Windows limits the length of a working folder")
def test_a_folder_too_long_to_work_in_without_a_short_name_is_said_so(tmp_path: Path) -> None:
    missing = tmp_path / EVERYTHING_AT_ONCE

    with pytest.raises(OSError, match="Move the workspace to a folder with a shorter path"):
        working_folder(missing)
