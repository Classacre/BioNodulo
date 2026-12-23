from __future__ import annotations

import asyncio
import shutil
import sys
from pathlib import Path

import pytest

from bionodulo.execution.engine.node_policy import error_code, retry_matches_exception
from bionodulo.execution.errors import (
    EnvironmentMissingError,
    NodeCancelledError,
    NodeError,
    NodeExitCodeError,
    NodeMemoryError,
    NodeTimeoutError,
    looks_like_oom,
)
from bionodulo.execution.subprocess_runner import (
    CommandCancelledError,
    CommandExecutionError,
    CommandOOMError,
    run_subprocess,
)


@pytest.mark.asyncio
async def test_subprocess_timeout_raises_typed_node_timeout_error(tmp_path: Path) -> None:
    with pytest.raises(NodeTimeoutError) as exc_info:
        await run_subprocess(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            stdout_path=tmp_path / "out.log",
            stderr_path=tmp_path / "err.log",
            timeout=0.2,
        )

    assert exc_info.value.timeout_seconds == 0.2
    assert isinstance(exc_info.value, asyncio.TimeoutError)


@pytest.mark.asyncio
async def test_subprocess_nonzero_exit_raises_typed_exit_code_error_with_tail(tmp_path: Path) -> None:
    with pytest.raises(NodeExitCodeError) as exc_info:
        await run_subprocess(
            [
                sys.executable,
                "-c",
                "import sys; print('boom-detail', file=sys.stderr); sys.exit(3)",
            ],
            stdout_path=tmp_path / "out.log",
            stderr_path=tmp_path / "err.log",
        )

    assert exc_info.value.exit_code == 3
    assert "boom-detail" in exc_info.value.stderr_tail
    # Legacy import path and handlers keep working.
    assert isinstance(exc_info.value, CommandExecutionError)
    assert exc_info.value.returncode == 3
    assert exc_info.value.stderr_path.exists()


@pytest.mark.asyncio
async def test_subprocess_oom_exit_raises_typed_memory_error(tmp_path: Path) -> None:
    with pytest.raises(NodeMemoryError) as exc_info:
        await run_subprocess(
            [
                sys.executable,
                "-c",
                "import sys; print('std::bad_alloc', file=sys.stderr); sys.exit(137)",
            ],
            stdout_path=tmp_path / "out.log",
            stderr_path=tmp_path / "err.log",
        )

    assert isinstance(exc_info.value, CommandOOMError)
    assert exc_info.value.exit_code == 137
    assert "bad_alloc" in exc_info.value.evidence
    # Still a CommandExecutionError for existing handlers.
    assert isinstance(exc_info.value, CommandExecutionError)


@pytest.mark.asyncio
async def test_subprocess_oom_stderr_pattern_without_137_code(tmp_path: Path) -> None:
    with pytest.raises(NodeMemoryError):
        await run_subprocess(
            [
                sys.executable,
                "-c",
                "import sys; print('python: out of memory', file=sys.stderr); sys.exit(1)",
            ],
            stdout_path=tmp_path / "out.log",
            stderr_path=tmp_path / "err.log",
        )


def test_looks_like_oom_matches_exit_codes_and_patterns() -> None:
    assert looks_like_oom(137, "")
    assert looks_like_oom(-9, "")
    assert looks_like_oom(1, "Fatal Python error: Cannot allocate memory")
    assert looks_like_oom(2, "process OOM-killed (Killed)")
    assert looks_like_oom(1, "step 4 of 9\nKilled\n")
    assert looks_like_oom(1, "  killed\r\n")
    # bash's job report for a SIGKILLed step that is not the command's last one
    assert looks_like_oom(1, "/bin/bash: line 1:  5145 Killed                     bwa mem ref.fa reads.fq\n")
    assert looks_like_oom(
        1,
        "/bin/bash: line 1:  5145 Killed   bwa mem ref.fa reads.fq > out.sam\n"
        "[E::bam_hdr_read] invalid BAM binary header\n",
    )
    assert looks_like_oom(1, "/tmp/step.sh: line 12: 801 Killed                  samtools sort in.bam\n")
    assert not looks_like_oom(1, "Killed 3 duplicate reads\nfile not found")
    assert not looks_like_oom(1, "worker killed by the user")
    assert not looks_like_oom(3, "file not found")
    assert not looks_like_oom(0, "")


@pytest.mark.parametrize(
    "stderr",
    [
        # bash 5.3, "true | sh -c 'kill -9 $$'; samtools index out.bam": the
        # killed later member of the pipeline is on a continuation line.
        "/tmp/_rv_pipe.sh: line 1: 11576 Done                       true\n"
        "     11577 Killed                     | sh -c 'kill -9 $$'\n"
        "[E::hts_open_format] Failed to open file out.bam\n",
        "/bin/bash: line 1: 11576 Done   bwa mem ref.fa r.fq\n"
        "     11577 Killed   | samtools sort -o out.bam -\n",
        "zsh: killed     bwa mem ref.fa reads.fq\n",
        "run.zsh:3: 4242 killed     bwa mem ref.fa reads.fq\n",
        "Killed: 9\n",
        "step 2 of 3\nKilled: 9\n",
    ],
    ids=["bash-pipeline-captured", "bash-pipeline", "zsh", "zsh-script", "macos", "macos-after-output"],
)
def test_looks_like_oom_reads_the_kill_reports_of_pipelines_zsh_and_macos(stderr: str) -> None:
    assert looks_like_oom(1, stderr)


@pytest.mark.parametrize(
    "stderr",
    [
        "Killed 3 duplicate reads\nfile not found",
        "worker killed by the user",
        "   12 killed reads removed\n",
        "Killed: 15\n",
        "zsh: command not found: bwa\n",
        # A tool's own words in the shapes of the shells' kill reports: a
        # file:line or a time stamp before a count, a table row, a message.
        "sample1.vcf:1203: 2 killed sites removed\n",
        "12:01:33: 5 killed workers were restarted\n",
        "  12 Killed | 3 Survived\n",
        "zsh: killed by user request\n",
    ],
)
def test_looks_like_oom_leaves_other_mentions_of_killed_alone(stderr: str) -> None:
    assert not looks_like_oom(1, stderr)


def _bash() -> str | None:
    found = shutil.which("bash")
    # Windows' System32\bash.exe starts WSL, not a bash of this machine.
    return None if found is None or "system32" in found.lower() else found


@pytest.mark.asyncio
@pytest.mark.skipif(_bash() is None, reason="needs bash")
async def test_a_killed_member_of_a_pipeline_raises_a_memory_error(tmp_path: Path) -> None:
    # The pipeline's last member is killed and the following step fails with
    # its own exit code, so only bash's report tells the two apart.
    with pytest.raises(CommandOOMError) as exc_info:
        await run_subprocess(
            [str(_bash()), "-c", "true | sh -c 'kill -9 $$'; exit 1"],
            stdout_path=tmp_path / "out.log",
            stderr_path=tmp_path / "err.log",
        )

    assert exc_info.value.exit_code == 1


@pytest.mark.asyncio
async def test_subprocess_cancel_raises_node_cancelled_taxonomy(tmp_path: Path) -> None:
    cancel_event = asyncio.Event()

    async def _cancel_soon() -> None:
        await asyncio.sleep(0.2)
        cancel_event.set()

    canceller = asyncio.create_task(_cancel_soon())
    try:
        with pytest.raises(CommandCancelledError) as exc_info:
            await run_subprocess(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                stdout_path=tmp_path / "out.log",
                stderr_path=tmp_path / "err.log",
                cancel_event=cancel_event,
            )
    finally:
        await canceller

    assert isinstance(exc_info.value, NodeCancelledError)
    assert isinstance(exc_info.value, NodeError)


def test_taxonomy_codes_are_stable() -> None:
    assert NodeError("x").code == "node_error"
    assert NodeTimeoutError(5).code == "node_timeout"
    assert NodeMemoryError("evidence").code == "node_memory"
    assert NodeExitCodeError(exit_code=2).code == "node_exit_code"
    assert NodeCancelledError().code == "node_cancelled"
    assert EnvironmentMissingError("not installed").code == "environment_missing"


def test_retry_policy_dispatches_on_exception_type_first() -> None:
    oom = CommandOOMError("cmd", 137, "/o", "/e", "std::bad_alloc")
    timeout = NodeTimeoutError(30)
    exit_code = CommandExecutionError("cmd", 3, "/o", "/e", "tail")
    cancelled = CommandCancelledError("cmd")

    assert retry_matches_exception({"retry_on": "memory"}, oom)
    assert not retry_matches_exception({"retry_on": "timeout"}, oom)
    assert not retry_matches_exception({"retry_on": "exit_code"}, oom)

    assert retry_matches_exception({"retry_on": "timeout"}, timeout)
    assert not retry_matches_exception({"retry_on": "memory"}, timeout)

    assert retry_matches_exception({"retry_on": "exit_code"}, exit_code)
    assert not retry_matches_exception({"retry_on": "memory"}, exit_code)

    assert retry_matches_exception({"retry_on": "all"}, oom)
    assert retry_matches_exception({"retry_on": "all"}, cancelled)
    assert not retry_matches_exception({"retry_on": "timeout"}, cancelled)
    assert not retry_matches_exception(None, oom)


@pytest.mark.parametrize("retry_on", ["all", "timeout", "memory", "exit_code"])
def test_no_retry_policy_repeats_a_refusal_for_a_missing_environment(retry_on: str) -> None:
    # The words of the message do not count either.
    refused = EnvironmentMissingError("timed out, out of memory, exit code 1")

    assert isinstance(refused, NodeError)
    assert not retry_matches_exception({"retry_on": retry_on}, refused)


def test_retry_policy_text_matching_still_covers_generic_exceptions() -> None:
    policy = {"retry_on": "timeout"}
    assert retry_matches_exception(policy, RuntimeError("Operation timed out"))
    assert retry_matches_exception(policy, TimeoutError("deadline exceeded"))

    memory_policy = {"retry_on": "memory"}
    assert retry_matches_exception(memory_policy, RuntimeError("OOM during sort"))

    exit_policy = {"retry_on": "exit_code"}
    assert retry_matches_exception(exit_policy, RuntimeError("exit code 2"))
    assert not retry_matches_exception(exit_policy, RuntimeError("unrelated"))


def test_legacy_command_error_constructor_still_works_positionally(tmp_path: Path) -> None:
    exc = CommandExecutionError("bwrap", 1, tmp_path / "stdout.log", tmp_path / "stderr.log")

    assert isinstance(exc, NodeExitCodeError)
    assert exc.exit_code == 1
    assert exc.stderr_tail == ""
    assert str(exc).startswith("Command failed with exit code 1: bwrap")


def test_error_code_helper_covers_typed_and_plain_exceptions() -> None:
    for exc in (
        NodeTimeoutError(9),
        NodeMemoryError("evidence"),
        NodeExitCodeError(exit_code=7, stderr_tail="tail"),
        RuntimeError("plain"),
    ):
        assert error_code(exc) == getattr(exc, "code", "")
