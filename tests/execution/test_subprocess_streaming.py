"""Tool output of any shape is drained, logged as it arrives and kept whole on disk."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

import pytest

from bionodulo.environments import pixi
from bionodulo.execution import subprocess_runner
from bionodulo.execution.subprocess_runner import run_subprocess


def _python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


class _Events:
    def __init__(self) -> None:
        self.records: list[tuple[float, str, str]] = []

    def __call__(self, event: str, payload: dict[str, Any]) -> None:
        assert event == "log"
        self.records.append((time.monotonic(), payload["level"], payload["message"]))

    def of(self, level: str) -> list[tuple[float, str]]:
        return [(at, message) for at, lvl, message in self.records if lvl == level]


@pytest.mark.asyncio
async def test_a_200_kb_line_finishes_and_is_written_whole(tmp_path: Path) -> None:
    events = _Events()
    code = (
        "import sys; out = sys.stdout.buffer; "
        "out.write(b'L' * 200_000 + b'\\n'); out.write(b'x' * 2_000_000 + b'\\nend\\n')"
    )

    result = await run_subprocess(
        _python(code), stdout_path=tmp_path / "out.log", stderr_path=tmp_path / "err.log",
        emit=events, timeout=60,
    )

    assert result["returncode"] == 0
    assert (tmp_path / "out.log").read_bytes() == b"L" * 200_000 + b"\n" + b"x" * 2_000_000 + b"\nend\n"
    logged = "\n".join(message for _, message in events.of("stdout")).split("\n")
    limit = subprocess_runner.LOG_EVENT_MAX_LINE_CHARS
    assert logged[0] == "L" * limit + f" [... {200_000 - limit} more characters]"
    assert logged[-1] == "end"
    assert result["stdout_truncated"] is True
    assert result["stdout"].endswith("x\nend\n")


@pytest.mark.asyncio
async def test_carriage_return_progress_on_stderr_finishes(tmp_path: Path) -> None:
    events = _Events()
    # About 330 KB of tqdm-style redraws without a single newline.
    code = (
        "import sys\n"
        "for step in range(30_000):\n"
        "    sys.stderr.write(f'\\r{step:>10}')\n"
        "sys.stderr.write('\\rdone\\n')\n"
    )

    result = await run_subprocess(
        _python(code), stdout_path=tmp_path / "out.log", stderr_path=tmp_path / "err.log",
        emit=events, timeout=60,
    )

    assert result["returncode"] == 0
    frames = "\n".join(message for _, message in events.of("stderr")).split("\n")
    assert frames[-1] == "done"
    assert len(frames) == 30_002  # the empty line before the first \r, every frame, done
    # Byte for byte; the child's text-mode stderr ends lines with CRLF on Windows.
    assert (tmp_path / "err.log").read_bytes().rstrip(b"\r\n").endswith(b"     29998\r     29999\rdone")


@pytest.mark.asyncio
async def test_lines_printed_seconds_apart_are_logged_before_the_process_exits(tmp_path: Path) -> None:
    events = _Events()
    code = (
        "import sys, time\n"
        "for index, delay in enumerate((0.0, 1.5, 1.5)):\n"
        "    time.sleep(delay)\n"
        "    print(f'line {index}', flush=True)\n"
    )

    result = await run_subprocess(
        _python(code), stdout_path=tmp_path / "out.log", emit=events, timeout=60,
    )
    finished = next(at for at, level, message in events.records if message.startswith("[subprocess] Finished"))

    assert result["returncode"] == 0
    stdout_events = events.of("stdout")
    assert len(stdout_events) >= 2
    first_at, first_message = stdout_events[0]
    assert first_message == "line 0"
    # Logged about a second after it was printed, while the tool still had
    # three seconds of work ahead, not when it ended.
    assert first_at < finished - 1.0
    assert "\n".join(message for _, message in stdout_events).split("\n") == ["line 0", "line 1", "line 2"]


@pytest.mark.asyncio
async def test_fifty_lines_are_sent_at_once_without_waiting_for_the_timer(tmp_path: Path) -> None:
    events = _Events()
    code = "import time\nfor i in range(120): print(i)\nimport sys; sys.stdout.flush(); time.sleep(2)\n"

    await run_subprocess(_python(code), emit=events, timeout=60)

    sizes = [len(message.split("\n")) for _, message in events.of("stdout")]
    assert sizes == [50, 50, 20]


def _fake_pixi(env_dir: Path, monkeypatch: pytest.MonkeyPatch, *, command: str, script: str) -> None:
    """Make ``pixi <command>`` run *script*: Python runs the file named like the subcommand."""
    env_dir.mkdir(parents=True, exist_ok=True)
    (env_dir / "pixi.toml").write_text("[workspace]\nname = 'probe'\n", encoding="utf-8")
    (env_dir / command).write_text(script, encoding="utf-8")
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: Path(sys.executable))


@pytest.mark.asyncio
async def test_pixi_lock_reports_the_real_exit_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_dir = tmp_path / "env"
    _fake_pixi(env_dir, monkeypatch, command="lock", script="print('locked')\n")

    # Reading the exit code as soon as both pipes closed gave None on Windows in
    # every run, which reported a successful lock as a failure.
    for _ in range(10):
        assert await pixi.run_pixi_lock(env_dir, timeout=60) == (True, "Lockfile updated")

    (env_dir / "lock").write_text("import sys\nprint('no solution', file=sys.stderr)\nsys.exit(3)\n", encoding="utf-8")
    assert await pixi.run_pixi_lock(env_dir, timeout=60) == (False, "pixi lock failed: no solution")


@pytest.mark.asyncio
async def test_pixi_install_passes_its_flags_and_streams_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_dir = tmp_path / "env"
    _fake_pixi(
        env_dir, monkeypatch, command="install",
        script=(
            "import sys\n"
            "sys.stderr.write('\\x1b[32mresolving\\x1b[0m' + 'x' * 100_000 + '\\rinstalled\\n')\n"
            "print(' '.join(sys.argv[1:]))\n"
        ),
    )
    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: "linux-64")
    messages: list[tuple[str, str]] = []

    ok, message = await pixi.run_pixi_install(
        env_dir, timeout=60, locked=True, all_environments=True,
        emit=lambda _event, payload: messages.append((payload["stream"], payload["message"])),
    )

    assert (ok, message) == (True, "Environment installed")
    assert ("stdout", "--locked --all") in messages
    assert ("stderr", "installed") in messages
    resolving = next(text for stream, text in messages if stream == "stderr" and text.startswith("resolving"))
    assert resolving.endswith("more characters]")


@pytest.mark.asyncio
async def test_pixi_that_outlives_its_timeout_is_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_dir = tmp_path / "env"
    _fake_pixi(env_dir, monkeypatch, command="lock", script="import time\ntime.sleep(60)\n")

    started = time.monotonic()
    assert await pixi.run_pixi_lock(env_dir, timeout=1) == (False, "pixi lock timed out after 1s")
    assert time.monotonic() - started < 30


# When two of a workflow's tools exclude each other, the message names them
# before pixi's own tree, whose first level says which tools they are and
# whose deeper levels are their dependencies.

TWO_TOOLS = [
    "Error:   × failed to solve requirements of environment 'default' for platform 'linux-",
    "│ 64'",
    "├─▶   × failed to solve the environment",
    "│",
    "╰─▶ Cannot solve the request because of: The following packages are",
    "incompatible",
    "├─ bcftools ==1.24 cannot be installed because there are no viable",
    "options:",
    "│  └─ bcftools 1.24 would require",
    "│     └─ libzlib >=1.3.2,<2.0a0, which cannot be installed because there",
    "are no viable options:",
    "│        └─ libzlib 1.3.2 would constrain",
    "│           └─ zlib ==1.3.2 *_2, which conflicts with any installable",
    "versions previously reported",
    "└─ mlst ==2.22.0 cannot be installed because there are no viable",
    "options:",
    "└─ mlst 2.22.0 would require",
    "├─ zlib *, which can be installed with any of the following",
    "options:",
    "│  └─ zlib 1.2.8 | 1.3 | 1.3.1 | 1.3.2",
    "└─ perl-bioperl >=1.7.2, which cannot be installed because there",
    "are no viable options:",
]

WITH_AN_OPTIONS_ENTRY = [
    "Error:   × failed to solve requirements of environment 'default' for platform 'linux-",
    "│ 64'",
    "├─▶   × failed to solve the environment",
    "│",
    "╰─▶ Cannot solve the request because of: snippy ==4.6.0 cannot be installed",
    "because there are no viable options:",
    "└─ snippy 4.6.0 would require",
    "└─ samtools >=1.10,<=1.20, for which no candidates were found.",
    "The following packages are incompatible",
    "├─ snippy ==4.6.0 can be installed with any of the following options:",
    "│  └─ snippy 4.6.0 would require",
    "│     └─ vcflib >=1.0.0_rc3,<=1.0.2, which can be installed with any of",
    "the following options:",
    "│        └─ vcflib 1.0.0_rc3 | 1.0.1 | 1.0.2 would require",
    "└─ samtools ==1.23.1 cannot be installed because there are no viable",
    "options:",
    "└─ samtools 1.23.1 would require",
    "└─ libzlib >=1.3.1,<2.0a0, which cannot be installed because there",
    "are no viable options:",
]

ONE_TOOL = [
    "Error:   × failed to solve requirements of environment 'default' for platform 'linux-",
    "│ 64'",
    "├─▶   × failed to solve the environment",
    "│",
    "╰─▶ Cannot solve the request because of: No candidates were found for",
    "metabat2 ==2.18.23.",
]


@pytest.mark.parametrize("lines, named", [
    (TWO_TOOLS, ["bcftools ==1.24", "mlst ==2.22.0"]),
    (WITH_AN_OPTIONS_ENTRY, ["snippy ==4.6.0", "samtools ==1.23.1"]),
    (ONE_TOOL, ["metabat2 ==2.18.23"]),
])
def test_only_the_tools_of_the_workflow_are_named(lines: list[str], named: list[str]) -> None:
    """perl-bioperl, libzlib and zlib are dependencies of those tools, not steps of a workflow."""
    assert pixi.refused_tools(lines) == named


def _pixi_that_fails_with(lines: list[str], env_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stand-in for ``pixi lock`` that writes *lines* to stderr as UTF-8 bytes and fails.

    Byte for byte: a text-mode write would lose the box-drawing characters to
    the console encoding on Windows, and the reader decodes UTF-8.
    """
    _fake_pixi(
        env_dir, monkeypatch, command="lock",
        script=(
            "import pathlib, sys\n"
            "sys.stderr.buffer.write(pathlib.Path(__file__).with_name('message.txt').read_bytes())\n"
            "sys.exit(1)\n"
        ),
    )
    (env_dir / "message.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


@pytest.mark.asyncio
async def test_pixi_lock_names_the_tools_that_exclude_each_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_dir = tmp_path / "env"
    _pixi_that_fails_with(TWO_TOOLS, env_dir, monkeypatch)

    ok, message = await pixi.run_pixi_lock(env_dir, timeout=60)

    assert ok is False
    assert message.startswith(
        "pixi lock failed: These tools cannot be installed together: bcftools ==1.24, mlst ==2.22.0. "
        "Put the steps that need them into separate workflows.\n"
    )
    assert "perl-bioperl" in message


@pytest.mark.asyncio
async def test_pixi_lock_leaves_the_text_of_a_single_tool_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It says "cannot be installed" about itself alone; the sentence would be wrong."""
    env_dir = tmp_path / "env"
    _pixi_that_fails_with(ONE_TOOL, env_dir, monkeypatch)

    ok, message = await pixi.run_pixi_lock(env_dir, timeout=60)

    assert (ok, message) == (False, "pixi lock failed: " + "\n".join(ONE_TOOL))
