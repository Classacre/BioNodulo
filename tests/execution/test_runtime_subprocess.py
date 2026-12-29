"""run_subprocess: captured output, cancellation and the child's environment."""

from __future__ import annotations

import asyncio
import hashlib
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.subprocess_runner import CommandOutputLimitError, run_subprocess


@pytest.mark.asyncio
async def test_run_subprocess_streams_to_log_files(tmp_path: Path) -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    stdout_path = tmp_path / "stdout.log"
    stderr_path = tmp_path / "stderr.log"

    result = await run_subprocess(
        [
            sys.executable,
            "-c",
            "import sys; print('streamed-out'); print('streamed-err', file=sys.stderr)",
        ],
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        emit=lambda event, data: events.append((event, data)),
    )

    assert result["returncode"] == 0
    assert "streamed-out" in result["stdout"]
    assert "streamed-err" in result["stderr"]
    assert stdout_path.read_text(encoding="utf-8").strip() == "streamed-out"
    assert stderr_path.read_text(encoding="utf-8").strip() == "streamed-err"
    assert ("log", {"node_id": "subprocess", "level": "stdout", "message": "streamed-out"}) in events


@pytest.mark.asyncio
async def test_run_subprocess_cancel_kills_process_tree(tmp_path: Path) -> None:
    from bionodulo.execution.subprocess_runner import (
        CommandCancelledError,
        run_subprocess,
    )

    # Child writes its PID, then spawns a grandchild that sleeps for a long
    # time. Cancelling must kill the whole group, not just the immediate shell.
    marker = tmp_path / "grandchild.pid"
    script = (
        f"import os,sys,time,subprocess;"
        f"p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']);"
        f"open(r'{marker}','w').write(str(p.pid));"
        f"sys.stdout.flush();"
        f"time.sleep(30)"
    )

    cancel_event = asyncio.Event()

    async def _cancel_soon() -> None:
        for _ in range(50):
            if marker.exists():
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.05)
        cancel_event.set()

    canceller = asyncio.create_task(_cancel_soon())
    with pytest.raises(CommandCancelledError):
        await run_subprocess(
            [sys.executable, "-c", script],
            stdout_path=tmp_path / "out.log",
            stderr_path=tmp_path / "err.log",
            cancel_event=cancel_event,
        )
    await canceller

    # Grandchild must be dead after cancellation.
    grandchild_pid = int(marker.read_text().strip())
    await asyncio.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(grandchild_pid, 0)


def test_binary_stdout_is_byte_exact_and_not_logged(tmp_path):
    output = tmp_path / "binary.dat"
    events = []
    result = asyncio.run(run_subprocess(
        [sys.executable, "-c", "import sys; sys.stdout.buffer.write(bytes(range(256))*4096)"],
        stdout_path=output, stdout_binary=True, timeout=15,
        emit=lambda kind, data: events.append((kind, data)),
    ))
    expected = bytes(range(256)) * 4096
    assert output.stat().st_size == len(expected)
    assert hashlib.sha256(output.read_bytes()).digest() == hashlib.sha256(expected).digest()
    assert result["returncode"] == 0 and result["stdout"] == ""
    assert not any(data["level"] == "stdout" for _, data in events)


def test_binary_stdout_cannot_silently_discard_artifact():
    with pytest.raises(ValueError, match="requires stdout_path"):
        asyncio.run(run_subprocess([sys.executable, "-c", "raise SystemExit(99)"], stdout_binary=True))


def test_binary_capture_refuses_preexisting_file_before_running(tmp_path):
    target = tmp_path / "keep.dat"
    target.write_bytes(b"must survive")
    marker = tmp_path / "executed"
    with pytest.raises(FileExistsError):
        asyncio.run(run_subprocess(
            [sys.executable, "-c", "from pathlib import Path; Path('executed').touch()"],
            cwd=tmp_path, stdout_path=target, stdout_binary=True,
        ))
    assert target.read_bytes() == b"must survive"
    assert not marker.exists()


def test_binary_capture_refuses_symlink_before_running(tmp_path):
    target = tmp_path / "keep.dat"
    target.write_bytes(b"must survive")
    link = tmp_path / "capture.dat"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("host cannot create symlinks")
    with pytest.raises(FileExistsError):
        asyncio.run(run_subprocess([sys.executable, "-c", "print('clobber')"],
                                  stdout_path=link, stdout_binary=True))
    assert target.read_bytes() == b"must survive"


def test_binary_capture_stops_a_noisy_process_at_the_declared_limit(tmp_path):
    target = tmp_path / "bounded.dat"
    with pytest.raises(CommandOutputLimitError, match="1024-byte"):
        asyncio.run(asyncio.wait_for(run_subprocess(
            [sys.executable, "-c", "import os; chunk=b'x'*65536\nwhile True: os.write(1,chunk)"],
            stdout_path=target, stdout_binary=True, stdout_max_bytes=1024, timeout=10,
        ), timeout=15))
    assert target.read_bytes() == b"x" * 1024


def test_replace_env_excludes_host_secret_sentinel(monkeypatch) -> None:
    monkeypatch.setenv("UNUSUAL_WORKSPACE_SECRET_SENTINEL", "must-not-reach-child")
    result = asyncio.run(run_subprocess(
        [sys.executable, "-c", "import os; print(os.getenv('UNUSUAL_WORKSPACE_SECRET_SENTINEL', 'absent'))"],
        env={"PYTHONIOENCODING": "utf-8"}, replace_env=True,
    ))
    assert result["stdout"].strip() == "absent"
