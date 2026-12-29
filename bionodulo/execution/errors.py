"""Typed error taxonomy for node execution failures.

Retry policies and the run-event log dispatch on these types (``code``) so the
engine no longer string-matches exception text. Generic errors raised by
third-party nodes keep working: they simply carry no taxonomy code and the
executor falls back to legacy text matching.
"""

from __future__ import annotations

import re

OOM_STDERR_PATTERNS = (
    "cannot allocate memory",
    "out of memory",
    "std::bad_alloc",
    "memoryerror",
    "cuda out of memory",
    "oom-kill",
)
# How a shell reports a SIGKILLed child (the kernel OOM killer's signal):
# - a line that is just "Killed" (an interactive shell or a wrapper script
#   printing the signal name);
# - bash's job report "<shell>: line <n>: <pid> Killed <command>", e.g.
#   "/bin/bash: line 1:  5145 Killed   bwa mem ref.fa reads.fq > out.sam".
#   run_subprocess runs string commands with /bin/bash, so a multi-step command
#   whose killed step is not the last one exits non-137 with only this line;
# - the same report for a later member of a pipeline, which bash writes on an
#   indented continuation line without "line <n>:", the member's command
#   behind a "|": "     11577 Killed                     | samtools sort -";
# - zsh's "zsh: killed     bwa mem ..." (from a script file
#   "run.zsh:3: 4242 killed     bwa mem ...") and the "Killed: 9" of macOS
#   shells.
# A shell pads the word to a column before the command, so the pipeline and
# zsh reports need two blanks or more after it, and a command after them:
# "2 killed sites removed", "12:01:33: 5 killed workers were restarted",
# "  12 Killed | 3 Survived" and "zsh: killed by user request" are a tool's
# own words. A line read as a kill makes a memory retry policy run the step
# again (on HPC with a larger memory request); a kill that is missed fails
# the step with its exit code, as any other failure. "Killed" inside other
# text ("Killed 3 duplicate reads", "worker killed by the user") does not
# match either. Applied to the lowered stderr.
_SHELL_KILLED_LINE = re.compile(
    r"^\s*killed(?::\s*9)?\s*$"
    r"|^.*\bline \d+:\s+\d+\s+killed\b"
    r"|^\s+\d+\s+killed[ \t]{2,}\|[ \t]+\S"
    r"|^(?:\S*/)?zsh:[ \t]+killed[ \t]{2,}\S"
    r"|^\S+:\d+:[ \t]+\d+[ \t]+killed[ \t]{2,}\S",
    re.MULTILINE,
)
OOM_EXIT_CODES = frozenset({137, -9})


def looks_like_oom(returncode: int, stderr: str) -> bool:
    """Heuristic OOM detection: SIGKILL-style exit codes or known stderr text."""
    if returncode in OOM_EXIT_CODES:
        return True
    lowered = (stderr or "").lower()
    if any(pattern in lowered for pattern in OOM_STDERR_PATTERNS):
        return True
    return _SHELL_KILLED_LINE.search(lowered) is not None


class NodeError(Exception):
    """Base class for typed node execution failures."""

    code = "node_error"

    def __init__(self, message: str = "") -> None:
        super().__init__(message)


class NodeCancelledError(NodeError):
    """A node was aborted because its run was cancelled."""

    code = "node_cancelled"


class EnvironmentMissingError(NodeError):
    """The step's tool was not started because the run's environment is not installed; trying again cannot help."""

    code = "environment_missing"


class LinuxOnlyError(EnvironmentMissingError):
    """The step was not started because it runs on Linux only and this computer is a Mac."""

    code = "linux_only"


class NodeTimeoutError(NodeError, TimeoutError):
    """A node exceeded its execution time budget.

    Also subclasses :class:`TimeoutError` (== ``asyncio.TimeoutError`` on
    Python 3.11+) so existing ``except asyncio.TimeoutError`` handlers keep
    working.
    """

    code = "node_timeout"

    def __init__(self, timeout_seconds: float | None = None, message: str | None = None) -> None:
        self.timeout_seconds = timeout_seconds
        label = f"{timeout_seconds}s" if timeout_seconds is not None else "the time budget"
        super().__init__(message or f"Node timed out after {label}")


class NodeMemoryError(NodeError):
    """A node failed from out-of-memory conditions (OOM kill or allocator)."""

    code = "node_memory"

    def __init__(self, evidence: str = "", message: str | None = None) -> None:
        self.evidence = evidence
        # Explicit base call: subclasses mix this with CommandExecutionError,
        # where a cooperative super() would re-enter the sibling __init__.
        NodeError.__init__(self, message or "Node failed with an out-of-memory condition")


class NodeExitCodeError(NodeError):
    """A node's process exited with a non-zero exit code."""

    code = "node_exit_code"

    def __init__(
        self,
        exit_code: int = 0,
        stderr_tail: str = "",
        message: str | None = None,
    ) -> None:
        self.exit_code = exit_code
        self.stderr_tail = stderr_tail
        NodeError.__init__(self, message or f"Node process exited with code {exit_code}")
