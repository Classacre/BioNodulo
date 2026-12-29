"""A second attempt of a step starts in a folder its failed attempt did not fill."""

from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine import node_runner
from bionodulo.execution.engine.attempts import clear_attempt
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.command_node import CommandNode


class _RetryPolicyNode:
    """Registers a retry policy for every later node, as the Retry node does."""

    RETURN_NAMES = ("passthrough", "retry_log")
    EXECUTOR_CACHE_POLICY = "always_run"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"input": ("ANY", {})},
            "optional": {"max_retries": ("INT", {"default": 1})},
        }

    def run(self, context, **kwargs: Any) -> dict[str, Any]:
        context.run_metadata.setdefault("retry_policies", []).append(
            {
                "node_id": context.node_id,
                "max_retries": int(kwargs.get("max_retries", 1)),
                "delay_seconds": 0.0,
                "backoff_multiplier": 1.0,
                "max_delay": 0.0,
                "retry_on": "all",
                "target_nodes": [],
                "delays_seconds": [0.0],
            }
        )
        return {"outputs": {"passthrough": kwargs["input"], "retry_log": "registered"}}


def _workflow(node_type: str, *, max_retries: int = 1) -> dict[str, Any]:
    return {
        "nodes": [
            {
                "id": "retry",
                "type": "retry",
                "outputs": {"passthrough": {}, "retry_log": {}},
                "params": {"input": "reads", "max_retries": max_retries},
            },
            {"id": "tool", "type": node_type, "outputs": {"out": {}}},
        ],
        "edges": [
            {
                "source_node": "retry",
                "target_node": "tool",
                "source_output": "passthrough",
                "target_input": "input",
            },
        ],
    }


def _executor(tmp_path: Path, node_class: type) -> WorkflowExecutor:
    class Registry:
        def get(self, node_type: str) -> type:
            return {"retry": _RetryPolicyNode, "tool": node_class}[node_type]

    return WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())


@pytest.mark.asyncio
async def test_a_tool_that_refuses_an_existing_folder_succeeds_on_the_second_attempt(
    tmp_path: Path,
) -> None:
    class RefusesItsOwnFolderNode:
        RETURN_NAMES = ("out",)
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            type(self).attempts += 1
            tool_out = Path(context.node_dir) / "tool_out"
            if tool_out.exists():
                raise RuntimeError(f"output folder {tool_out.name} already exists")
            tool_out.mkdir(parents=True)
            if type(self).attempts == 1:
                raise RuntimeError("transient failure after the folder was made")
            return {"outputs": {"out": f"{kwargs['input']}:attempt-{type(self).attempts}"}}

    result = await _executor(tmp_path, RefusesItsOwnFolderNode).execute(
        "retry-clean-folder", _workflow("tool")
    )

    assert result["status"] == "completed", result.get("error")
    assert result["outputs"]["tool"]["out"] == "reads:attempt-2"
    assert RefusesItsOwnFolderNode.attempts == 2


@pytest.mark.asyncio
async def test_what_was_staged_before_the_step_and_the_logs_of_the_failed_attempt_stay(
    tmp_path: Path,
) -> None:
    seen: list[list[str]] = []

    class WritesLogsAndJunkNode:
        RETURN_NAMES = ("out",)
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            type(self).attempts += 1
            node_dir = Path(context.node_dir)
            seen.append(sorted(path.name for path in node_dir.iterdir()))
            (node_dir / "tool.log").write_text(f"attempt {type(self).attempts}\n", encoding="utf-8")
            (node_dir / "partial.bam").write_bytes(b"partial")
            (node_dir / "work").mkdir(exist_ok=True)
            if type(self).attempts == 1:
                raise RuntimeError("transient failure")
            return {"outputs": {"out": f"{kwargs['input']}:done"}}

    executor = _executor(tmp_path, WritesLogsAndJunkNode)
    node_dir = Path(executor.workspace_dir) / "runs" / "retry-keeps-staged" / "tool"
    node_dir.mkdir(parents=True, exist_ok=True)
    (node_dir / "staged_input.fastq").write_text("@read\n", encoding="utf-8")

    result = await executor.execute("retry-keeps-staged", _workflow("tool"))

    assert result["status"] == "completed", result.get("error")
    assert WritesLogsAndJunkNode.attempts == 2
    # The second attempt saw what was staged and the log of the first, not its work.
    assert seen[0] == ["staged_input.fastq"]
    assert seen[1] == ["attempt-1", "staged_input.fastq"]
    assert (node_dir / "attempt-1" / "tool.log").read_text(encoding="utf-8") == "attempt 1\n"
    assert (node_dir / "tool.log").read_text(encoding="utf-8") == "attempt 2\n"
    assert (node_dir / "staged_input.fastq").read_text(encoding="utf-8") == "@read\n"


@pytest.mark.asyncio
async def test_a_step_folder_that_does_not_exist_yet_is_no_error(tmp_path: Path) -> None:
    class MakesEverythingItselfNode:
        RETURN_NAMES = ("out",)
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            type(self).attempts += 1
            node_dir = Path(context.node_dir)
            tool_out = node_dir / "tool_out"
            if tool_out.exists():
                raise RuntimeError("output folder tool_out already exists")
            tool_out.mkdir(parents=True)
            if type(self).attempts == 1:
                raise RuntimeError("transient failure")
            return {"outputs": {"out": f"{kwargs['input']}:done"}}

    result = await _executor(tmp_path, MakesEverythingItselfNode).execute(
        "retry-no-folder-yet", _workflow("tool")
    )

    assert result["status"] == "completed", result.get("error")
    assert MakesEverythingItselfNode.attempts == 2


@pytest.mark.asyncio
async def test_a_step_without_a_retry_policy_keeps_everything_its_attempt_made(
    tmp_path: Path,
) -> None:
    class FailsOnceNode:
        RETURN_NAMES = ("out",)
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("ANY", {})}}

        def run(self, context, **kwargs: Any) -> dict[str, Any]:
            type(self).attempts += 1
            (Path(context.node_dir) / "partial.bam").write_bytes(b"partial")
            raise RuntimeError("the only attempt fails")

    executor = _executor(tmp_path, FailsOnceNode)

    result = await executor.execute("retry-none", _workflow("tool", max_retries=0))

    assert result["status"] == "failed"
    assert FailsOnceNode.attempts == 1
    node_dir = Path(executor.workspace_dir) / "runs" / "retry-none" / "tool"
    assert (node_dir / "partial.bam").read_bytes() == b"partial"


@pytest.mark.asyncio
async def test_the_logs_of_every_failed_attempt_of_a_command_can_be_read_afterwards(tmp_path: Path) -> None:
    script = (
        "import pathlib, sys; folder, attempt = pathlib.Path(sys.argv[1]), sys.argv[2];"
        "(folder / 'tool.log').write_text('the log of attempt ' + attempt);"
        "(folder / 'half.bam').write_text('half');"
        "print('reason ' + attempt, file=sys.stderr);"
        "(folder / 'out.txt').write_text('ok');"
        "sys.exit(0 if attempt == '3' else 1)"
    )

    class LoggingToolNode(CommandNode):
        NODE_ID = "tool"
        RETURN_TYPES = ("FILE",)
        RETURN_NAMES = ("out",)
        REQUIRED_EXECUTABLES: list[str] = []
        attempts = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"input": ("STRING", {})}, "hidden": {"output": ("STRING", {})}}

        @classmethod
        def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: Any) -> list[Path]:
            folder = Path(output_dir) / cls.NODE_ID
            folder.mkdir(parents=True, exist_ok=True)
            return [folder / "out.txt"]

        @classmethod
        def render_command(cls, inputs: dict[str, Any]) -> list[str]:
            cls.attempts += 1
            return [sys.executable, "-c", script, str(inputs["output"]), str(cls.attempts)]

    executor = _executor(tmp_path, LoggingToolNode)
    result = await executor.execute("retry-logs", _workflow("tool", max_retries=2))

    assert result["status"] == "completed", result.get("error")
    folder = Path(executor.workspace_dir) / "runs" / "retry-logs" / "tool"
    for attempt, place in ((1, folder / "attempt-1"), (2, folder / "attempt-2"), (3, folder)):
        assert (place / "stderr.log").read_text(encoding="utf-8").strip() == f"reason {attempt}"
        assert (place / "tool" / "tool.log").read_text(encoding="utf-8") == f"the log of attempt {attempt}"
    # The logs are all that stays of a failed attempt.
    assert not list(folder.glob("attempt-*/**/half.bam"))


class _LeavesWorkBehindNode:
    """Fails once, with files in its folder, and says what the second attempt finds."""

    RETURN_NAMES = ("out",)
    attempts = 0
    found: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"input": ("ANY", {})}}

    def run(self, context, **kwargs: Any) -> dict[str, Any]:
        cls = _LeavesWorkBehindNode
        cls.attempts += 1
        folder = Path(context.node_dir)
        if cls.attempts == 1:
            for number in range(5):
                (folder / f"part{number}").write_bytes(b"x")
            raise RuntimeError("transient failure")
        cls.found = sorted(path.name for path in folder.iterdir())
        return {"outputs": {"out": "done"}}


@pytest.mark.asyncio
async def test_the_clearing_leaves_the_loop_and_is_done_before_the_next_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ticks: list[float] = []
    cleared: list[tuple[float, float]] = []

    def slow_clear(*args: Any, **kwargs: Any) -> Any:
        started = time.monotonic()
        time.sleep(0.3)
        result = clear_attempt(*args, **kwargs)
        cleared.append((started, time.monotonic()))
        return result

    async def tick() -> None:
        while True:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.02)

    monkeypatch.setattr(node_runner, "clear_attempt", slow_clear)
    _LeavesWorkBehindNode.attempts, _LeavesWorkBehindNode.found = 0, ["not looked at"]
    watchdog = asyncio.ensure_future(tick())
    try:
        result = await _executor(tmp_path, _LeavesWorkBehindNode).execute("retry-off-loop", _workflow("tool"))
    finally:
        watchdog.cancel()

    assert result["status"] == "completed", result.get("error")
    (started, ended), = cleared
    assert sum(started < at < ended for at in ticks) >= 2
    assert _LeavesWorkBehindNode.found == []


@pytest.mark.asyncio
async def test_a_run_cancelled_while_its_step_is_cleared_makes_no_further_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cancel = asyncio.Event()
    loop = asyncio.get_running_loop()

    def cancelled_meanwhile(*args: Any, **kwargs: Any) -> Any:
        loop.call_soon_threadsafe(cancel.set)
        give_up = time.monotonic() + 10
        while not kwargs["stop"]() and time.monotonic() < give_up:
            time.sleep(0.005)
        return clear_attempt(*args, **kwargs)

    monkeypatch.setattr(node_runner, "clear_attempt", cancelled_meanwhile)
    _LeavesWorkBehindNode.attempts = 0
    executor = _executor(tmp_path, _LeavesWorkBehindNode)
    result = await executor.execute("retry-cancelled", _workflow("tool"), cancel_event=cancel)

    assert result["status"] == "cancelled"
    assert result["node_results"]["tool"]["status"] == "cancelled"
    assert _LeavesWorkBehindNode.attempts == 1
    # The deleting stopped with the run.
    assert len(list((tmp_path / "runs" / "retry-cancelled" / "tool").glob("part*"))) == 5


def _link(target: Path, link: Path) -> None:
    """A symbolic link; on Windows, where making one needs a right of its own, a junction for a folder."""
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        if os.name != "nt" or not target.is_dir():
            pytest.skip("this account may not make links")
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


@pytest.mark.parametrize("depth", ["top", "inner"])
def test_a_linked_input_loses_its_link_and_nothing_else(tmp_path: Path, depth: str) -> None:
    index = tmp_path / "index"
    index.mkdir()
    (index / "genome.idx").write_text("INDEX", encoding="utf-8")
    (index / "build.log").write_text("built", encoding="utf-8")
    folder = tmp_path / "step"
    place = folder if depth == "top" else folder / "work"
    place.mkdir(parents=True)
    _link(index, place / "index")
    os.link(index / "genome.idx", place / "second-name.idx")

    cleared = clear_attempt(folder, 1)

    assert list(folder.iterdir()) == []
    assert cleared.log_folder is None  # The log behind the link is not the attempt's.
    assert (index / "genome.idx").read_text(encoding="utf-8") == "INDEX"
    assert (index / "build.log").read_text(encoding="utf-8") == "built"


def test_a_kept_folder_stays_with_all_that_is_in_it_also_when_it_is_a_link(tmp_path: Path) -> None:
    elsewhere, folder = tmp_path / "elsewhere", tmp_path / "group"
    elsewhere.mkdir()
    (elsewhere / "genome.idx").write_text("INDEX", encoding="utf-8")
    (folder / "loop" / "0001" / "index").mkdir(parents=True)
    (folder / "loop" / "0001" / "index" / "build.log").write_text("built", encoding="utf-8")
    (folder / "loop" / "0001" / "align").mkdir()
    (folder / "loop" / "0001" / "align" / "half.bam").write_bytes(b"half")
    _link(elsewhere, folder / "linked")

    kept = {folder / "loop" / "0001" / "index", folder / "linked"}
    cleared = clear_attempt(folder, 1, kept=kept)

    assert (folder / "linked" / "genome.idx").read_text(encoding="utf-8") == "INDEX"
    assert (folder / "loop" / "0001" / "index" / "build.log").read_text(encoding="utf-8") == "built"
    assert not (folder / "loop" / "0001" / "align").exists()
    assert cleared.removed == 2 and cleared.log_folder is None


def test_the_folder_of_the_logs_gets_a_name_nothing_else_has(tmp_path: Path) -> None:
    (tmp_path / "attempt-1").mkdir()
    (tmp_path / "attempt-1" / "old.log").write_text("old", encoding="utf-8")
    (tmp_path / "tool.log").write_text("new", encoding="utf-8")

    cleared = clear_attempt(tmp_path, 1, staged={"attempt-1"}, taken=["Attempt-2"])

    assert cleared.log_folder == "attempt-3"
    assert (tmp_path / "attempt-1" / "old.log").read_text(encoding="utf-8") == "old"
    assert (tmp_path / "attempt-3" / "tool.log").read_text(encoding="utf-8") == "new"


def test_a_log_that_cannot_be_moved_goes_with_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "tool").mkdir()
    (tmp_path / "tool" / "tool.log").write_text("log", encoding="utf-8")

    def refuse(*_args: Any) -> None:
        raise OSError("the path is too long")

    monkeypatch.setattr("bionodulo.execution.engine.attempts.os.replace", refuse)
    cleared = clear_attempt(tmp_path, 1)

    # The next attempt needs a clean folder more than it needs the old log.
    assert not (tmp_path / "tool").exists()
    assert cleared.log_folder is None
