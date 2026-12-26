"""A tool whose output cannot be stored is stopped, and its step ends with the reason instead of waiting for ever."""

from __future__ import annotations

import asyncio
import errno
import os
import sys
import time
from pathlib import Path
from typing import Any

import psutil
import pytest

from bionodulo.execution.errors import NodeExitCodeError
from bionodulo.execution.subprocess_runner import CommandOutputError, run_subprocess
from tests.execution.test_stored_results_keep_their_files import Step, executor_for, node

ROOM = 200_000
# Far more than a pipe and the reader's buffer hold, and then a wait nobody would sit out.
FLOOD = "import sys, time\nfor _ in range(4000): sys.{stream}.write('x' * 999 + '\\n')\nsys.{stream}.flush()\ntime.sleep(600)\n"


class FullDisk:
    """A file on a disk that has room for so many bytes."""

    def __init__(self, handle: Any, room: int) -> None:
        self._handle, self._room = handle, room

    def write(self, data: bytes) -> int:
        self._room -= len(data)
        if self._room < 0:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return self._handle.write(data)

    def flush(self) -> None:
        if self._room < 0:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        self._handle.flush()

    def close(self) -> None:
        self._handle.close()


@pytest.fixture
def full_disk(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """The room there is for a file, by its name."""
    room: dict[str, int] = {}
    real = Path.open

    def limited(self: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        handle = real(self, mode, *args, **kwargs)
        return FullDisk(handle, room[self.name]) if self.name in room and "b" in mode and "r" not in mode else handle

    monkeypatch.setattr(Path, "open", limited)
    return room


async def _started(tmp_path: Path, program: str, **options: Any) -> tuple[BaseException | None, float]:
    script = tmp_path / "tool.py"
    script.write_text(f"import os\nopen('pid', 'w').write(str(os.getpid()))\n{program}", encoding="utf-8")
    began = time.monotonic()
    task = asyncio.create_task(
        run_subprocess(
            [sys.executable, str(script)],
            cwd=tmp_path,
            **{"stdout_path": tmp_path / "out.bam", "stderr_path": tmp_path / "err.log", **options},
        )
    )
    done, _ = await asyncio.wait({task}, timeout=60)
    assert done, "the step still waits"
    return task.exception(), time.monotonic() - began


def _is_running(tmp_path: Path) -> bool:
    """Whether the tool still runs. It may have been stopped before it had written down who it is."""
    noted = tmp_path / "pid"
    return noted.exists() and noted.read_text() != "" and psutil.pid_exists(int(noted.read_text()))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stream", "name", "options"),
    [
        ("stdout", "out.bam", {}),
        ("stdout", "out.bam", {"stdout_binary": True}),
        ("stderr", "err.log", {}),
        ("stderr", "err.log", {"stdout_binary": True}),
    ],
    ids=["the result as text", "the result as it is", "the log", "the log beside a result"],
)
async def test_a_full_disk_ends_the_step_and_the_tool(
    tmp_path: Path, full_disk: dict[str, int], stream: str, name: str, options: dict[str, Any]
) -> None:
    full_disk[name] = ROOM
    error, seconds = await _started(tmp_path, FLOOD.format(stream=stream), **options)

    assert isinstance(error, CommandOutputError)
    assert str(tmp_path / name) in str(error) and os.strerror(errno.ENOSPC) in str(error)
    assert seconds < 30
    assert not _is_running(tmp_path)


@pytest.mark.asyncio
async def test_a_tool_that_says_little_is_stopped_as_soon_as_its_log_cannot_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One line fits into every buffer, so nobody notices before the log is brought up to date."""

    class NeverFlushed(FullDisk):
        def write(self, data: bytes) -> int:
            return len(data)

        def flush(self) -> None:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    real = Path.open
    monkeypatch.setattr(
        Path, "open", lambda self, *a, **k: NeverFlushed(real(self, *a, **k), 0) if self.name == "err.log" else real(self, *a, **k)
    )
    program = "import sys, time\nprint('one line', file=sys.stderr, flush=True)\ntime.sleep(600)\n"
    error, seconds = await _started(tmp_path, program)
    assert isinstance(error, CommandOutputError) and seconds < 30
    assert not _is_running(tmp_path)


@pytest.mark.asyncio
async def test_a_log_that_cannot_be_opened_stops_the_tool(tmp_path: Path) -> None:
    (tmp_path / "err.log").mkdir()
    error, seconds = await _started(tmp_path, FLOOD.format(stream="stderr"))
    assert isinstance(error, CommandOutputError) and seconds < 30
    assert not _is_running(tmp_path)


@pytest.mark.asyncio
async def test_a_failure_of_whoever_listens_to_the_log_stops_the_tool_too(tmp_path: Path) -> None:
    def deaf(event: str, data: dict[str, Any]) -> None:
        if data["level"] == "stderr":
            raise RuntimeError("the listener is gone")

    error, _seconds = await _started(tmp_path, FLOOD.format(stream="stderr"), emit=deaf)
    assert isinstance(error, RuntimeError) and "the listener is gone" in str(error)
    assert not _is_running(tmp_path)


@pytest.mark.asyncio
@pytest.mark.parametrize("binary", [False, True])
async def test_the_disk_fills_up_with_the_last_bytes_of_a_tool_that_has_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, binary: bool
) -> None:
    """Some network disks say only when a file is closed that they are full."""

    class Late(FullDisk):
        def close(self) -> None:
            self._handle.close()
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    real = Path.open
    monkeypatch.setattr(
        Path, "open", lambda self, mode="r", *a, **k: Late(real(self, mode, *a, **k), 10**9) if self.name == "out.bam" else real(self, mode, *a, **k)
    )
    error, _seconds = await _started(tmp_path, "print('short')\n", stdout_binary=binary)
    assert isinstance(error, CommandOutputError)


@pytest.mark.asyncio
async def test_a_tool_that_fails_by_itself_still_says_so(tmp_path: Path, full_disk: dict[str, int]) -> None:
    error, _seconds = await _started(tmp_path, "import sys\nprint('why', file=sys.stderr)\nsys.exit(3)\n")
    assert isinstance(error, NodeExitCodeError) and error.exit_code == 3


@pytest.mark.asyncio
async def test_the_step_shows_the_reason(tmp_path: Path, full_disk: dict[str, int]) -> None:
    full_disk["stdout.log"] = ROOM
    script = tmp_path / "tool.py"
    script.write_text(FLOOD.format(stream="stdout"), encoding="utf-8")

    class Tool(Step):
        async def run(self, context: Any, **_: Any) -> dict[str, Any]:
            await context.run_command([sys.executable, str(script)])
            return {"outputs": {"out": "never"}}

    result = await asyncio.wait_for(
        executor_for(tmp_path, {"tool": Tool}).execute("run", {"nodes": [node("tool")], "edges": []}), 60
    )
    failed = result["node_results"]["tool"]
    assert (failed["status"], failed["error_code"]) == ("failed", CommandOutputError.code)
    assert "could not be written" in failed["error"] and "The tool was stopped" in failed["error"]
