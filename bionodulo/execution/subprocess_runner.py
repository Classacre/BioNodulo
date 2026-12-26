"""
Real subprocess execution runner.

Executes external bioinformatics tools via async subprocess, writing each
stream byte for byte to its log file and forwarding its lines as log events
while the tool runs.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shlex
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Iterable

from bionodulo.core.credentials import REDACTED, redact_argument_list, redact_error_text
from bionodulo.execution.errors import (
    NodeCancelledError,
    NodeError,
    NodeExitCodeError,
    NodeMemoryError,
    NodeTimeoutError,
    looks_like_oom,
)
from bionodulo.execution.line_reader import CHUNK_SIZE, LineSplitter
from bionodulo.execution.posix_shell import PosixShellText, posix_shell_command


STREAM_CAPTURE_LIMIT = 1024 * 1024
LOG_BATCH_LINES = 50
# A log line reaches the emit callback at most this long after it was printed.
# Not lower: the cloud worker turns every log event into an HTTP request sent
# from its event loop.
LOG_FLUSH_SECONDS = 1.0
# Longer lines are cut in the log event; the log file keeps them whole.
LOG_EVENT_MAX_LINE_CHARS = 8192
STDERR_TAIL_LIMIT = 4096
# Grace period between SIGTERM and SIGKILL when terminating a cancelled or
# timed-out process group.
TERMINATE_GRACE_SECONDS = 5.0


class CommandOutputLimitError(RuntimeError):
    """An artifact stream exceeded its declared byte limit."""

    def __init__(self, maximum_bytes: int) -> None:
        self.maximum_bytes = maximum_bytes
        super().__init__(f"binary stdout exceeds its {maximum_bytes}-byte output limit")


class CommandOutputError(NodeError):
    """What a tool wrote could not be stored, so the tool was stopped: the disk is full, or the folder is gone."""

    code = "output_not_stored"

    def __init__(self, path: str | Path, reason: OSError) -> None:
        self.path = Path(path)
        super().__init__(
            f"The output of the tool could not be written to {path}: {reason.strerror or reason}. The tool was stopped."
        )

# H2 (audit): environment variables that must NEVER be exposed to untrusted tool
# subprocesses. Matching is case-insensitive against the whole name (exact) or as
# a substring/suffix via the pattern sets below. A workflow node that legitimately
# needs one of these can still pass it explicitly via the `env` argument.
_SENSITIVE_ENV_EXACT = frozenset({
    "DATABASE_URL",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
})
# Substrings — if any appears in the (upper-cased) var name, it is stripped.
_SENSITIVE_ENV_SUBSTRINGS = (
    "SECRET",
    "PASSWORD",
    "API_KEY",
    "APIKEY",
    "TOKEN",
    "PRIVATE_KEY",
    "CREDENTIAL",
)
# Prefixes for whole families of provider/platform credentials.
_SENSITIVE_ENV_PREFIXES = (
    "AWS_",
    "OPENAI_",
    "ANTHROPIC_",
    "NCBI_",
    "CLERK_",
    "STRIPE_",
    "BIONODULO_PROXY",
    "BIONODULO_SESSION",
)


def _is_sensitive_env_name(name: str) -> bool:
    """True if an env var name should be withheld from tool subprocesses (H2)."""
    upper = name.upper()
    if upper in _SENSITIVE_ENV_EXACT:
        return True
    if any(sub in upper for sub in _SENSITIVE_ENV_SUBSTRINGS):
        return True
    if any(upper.startswith(pre) for pre in _SENSITIVE_ENV_PREFIXES):
        return True
    return False


def sanitized_parent_env() -> dict[str, str]:
    """A copy of ``os.environ`` with sensitive credentials removed (audit H2).

    Preserves everything a tool legitimately needs (PATH, HOME, LANG, TMPDIR,
    conda/pixi/locale vars, etc.) while stripping shared LLM keys, cloud
    credentials, DB URLs, and internal proxy/session secrets so an untrusted
    workflow command cannot read them out of its environment and exfiltrate them.
    The helper programs the engine starts for itself (curl, tar, pixi) get it too,
    because another process of the same user can read a program's environment.
    """
    return {
        key: value
        for key, value in os.environ.items()
        if not _is_sensitive_env_name(key)
    }


# A tool's working folder holds what the steps before it wrote, so nothing a
# tool inherits may make it load code from there. Perl has left "." out of
# @INC since 5.26 unless this is set.
_UNSAFE_INHERITED_ENV = frozenset({"PERL_USE_UNSAFE_INC"})

# R reads a person's start-up files from the working folder before the home
# folder: .Rprofile is R code run at start, .Renviron sets variables such as
# R_LIBS_USER. Once one of these variables is set, R reads the file it names
# and searches no further, so a tool's R gets the file in the home folder or
# an empty one. ("Rscript --vanilla" reads neither, as before.)
_R_START_UP_FILES = (("R_PROFILE_USER", ".Rprofile"), ("R_ENVIRON_USER", ".Renviron"))

# On Windows a shell command that somebody typed runs through cmd.exe, which
# looks for a program named without a path in its working folder before PATH,
# with every PATHEXT ending: a python.bat an earlier step left there would
# start instead of python. While this variable is set, to any value, Windows
# looks on PATH only, as bash does. The child's tools inherit it, so a cmd.exe
# they start skips the folder too.
_NO_WORKING_FOLDER_LOOKUP = "NoDefaultCurrentDirectoryInExePath"


def _r_home_folder(environment: dict[str, str]) -> Path | None:
    """The folder R takes a person's own start-up files from: HOME (on Windows R_USER, then HOME)."""
    for name in ("R_USER", "HOME") if os.name == "nt" else ("HOME",):
        if environment.get(name):
            return Path(environment[name])
    try:
        home = Path.home()
    except RuntimeError:
        return None
    # R for Windows falls back to the Documents folder.
    return home / "Documents" if os.name == "nt" else home


def _tool_environment(env: dict[str, str] | None) -> dict[str, str]:
    """The environment of a tool process that inherits the server's.

    The server's environment without credentials (audit H2), without what
    makes an interpreter load code from the working folder and without the
    desktop app's own bytecode cache, then the node's own variables, then R's
    start-up files and, on Windows, the switch that keeps a program out of the
    working folder. A start-up variable or switch the person set for the
    server, or the node sets, is kept.
    """
    environment = {
        key: value for key, value in sanitized_parent_env().items() if key not in _UNSAFE_INHERITED_ENV
    }
    # The desktop app sets both for its own Python, whose sources lie in a
    # folder the person cannot write to. A cache folder the person chose for a
    # server they started themselves is theirs, and stays.
    if environment.get("BIONODULO_LAUNCH_ID"):
        environment.pop("PYTHONPYCACHEPREFIX", None)
    environment.update(env or {})
    home = _r_home_folder(environment)
    for variable, name in _R_START_UP_FILES:
        if variable in environment:
            continue
        own = home / name if home is not None else None
        environment[variable] = str(own) if own is not None and own.is_file() else os.devnull
    # Names are case-insensitive on Windows: a second spelling beside one
    # the person set would leave it to chance which of the two a child sees.
    if os.name == "nt" and not any(key.upper() == _NO_WORKING_FOLDER_LOOKUP.upper() for key in environment):
        environment[_NO_WORKING_FOLDER_LOOKUP] = "1"
    return environment


class CommandCancelledError(NodeCancelledError):
    """Raised when a subprocess is killed because its run was cancelled.

    Distinct from :class:`CommandExecutionError` so the executor can record the
    node as *cancelled* rather than *failed*.

    Attributes:
        cmd: The command line that was cancelled, its passwords masked.
    """

    def __init__(self, cmd: str) -> None:
        self.cmd = cmd
        super().__init__(f"Command cancelled: {cmd}")


class CommandExecutionError(NodeExitCodeError):
    """Raised when a subprocess command exits with a non-zero code.

    Attributes:
        cmd: The command line that failed, its passwords masked.
        returncode: The exit code returned by the process.
        stdout_path: Path to the captured stdout log file.
        stderr_path: Path to the captured stderr log file.
        stderr_tail: Bounded in-memory tail of the captured stderr.
    """

    def __init__(
        self,
        cmd: str,
        returncode: int,
        stdout_path: str | Path,
        stderr_path: str | Path,
        stderr_tail: str = "",
    ) -> None:
        self.cmd = cmd
        self.returncode = returncode
        self.stdout_path = Path(stdout_path)
        self.stderr_path = Path(stderr_path)
        NodeExitCodeError.__init__(
            self,
            exit_code=returncode,
            stderr_tail=stderr_tail,
            message=(
                f"Command failed with exit code {returncode}: {cmd}\n"
                f"  stdout: {self.stdout_path}\n"
                f"  stderr: {self.stderr_path}"
            ),
        )


class CommandOOMError(NodeMemoryError, CommandExecutionError):
    """Non-zero exit that evidence attributes to an out-of-memory condition.

    Subclasses both taxonomy roles: ``NodeMemoryError`` for typed retry
    dispatch, and ``CommandExecutionError`` so existing handlers that read
    ``cmd``/``returncode``/log paths keep working.
    """

    def __init__(
        self,
        cmd: str,
        returncode: int,
        stdout_path: str | Path,
        stderr_path: str | Path,
        stderr_tail: str = "",
    ) -> None:
        CommandExecutionError.__init__(
            self,
            cmd=cmd,
            returncode=returncode,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            stderr_tail=stderr_tail,
        )
        self.evidence = stderr_tail


class _Cancelled(Exception):
    """Internal signal that a cancel_event fired while waiting on a process."""


async def _wait_process(
    process: "asyncio.subprocess.Process",
    timeout: float | None,
    cancel_event: asyncio.Event | None,
) -> int:
    """Wait for *process*, honouring *timeout* and *cancel_event*.

    Raises ``asyncio.TimeoutError`` on timeout and :class:`_Cancelled` when the
    cancel event fires before the process exits.
    """
    wait_task = asyncio.ensure_future(process.wait())
    waiters: list[asyncio.Future[Any]] = [wait_task]
    cancel_task: asyncio.Task[bool] | None = None
    if cancel_event is not None:
        cancel_task = asyncio.ensure_future(cancel_event.wait())
        waiters.append(cancel_task)

    try:
        done, _pending = await asyncio.wait(
            waiters, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
        )
        if not done:
            raise asyncio.TimeoutError
        if cancel_task is not None and cancel_task in done and wait_task not in done:
            raise _Cancelled
        return wait_task.result()
    finally:
        # Detach awaiters we are no longer interested in. The caller terminates
        # the process explicitly on the timeout/cancel paths; cancelling these
        # futures just avoids "pending task destroyed" warnings.
        if cancel_task is not None and not cancel_task.done():
            cancel_task.cancel()
        if not wait_task.done():
            wait_task.cancel()


def _windows_system_program(name: str) -> str:
    """The full name of a program in Windows' own System32 folder.

    CreateProcess looks for a bare program name in the server's program
    folder and its working folder before System32.
    """
    return os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", name)


# The longest path CreateProcess takes for a working folder: MAX_PATH without the
# backslash and the NUL it adds. The system's long path setting does not change it.
_WINDOWS_LONGEST_WORKING_FOLDER = 258


def working_folder(folder: str | Path) -> str:
    """*folder* as a program can be started in it.

    On Windows a folder whose path is too long for that is named by its short
    (8.3) name, which leads to the same place. A drive that keeps no short
    names has none to offer: then an ``OSError`` says what is wrong, instead of
    the system's "The directory name is invalid".
    """
    path = str(folder)
    if sys.platform != "win32" or len(path) <= _WINDOWS_LONGEST_WORKING_FOLDER:
        return path
    import ctypes

    prefix = "" if path.startswith("\\\\?\\") else "\\\\?\\"
    name = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.kernel32.GetShortPathNameW(prefix + path, name, len(name)):
        short = name.value.removeprefix("\\\\?\\")
        if len(short) <= _WINDOWS_LONGEST_WORKING_FOLDER:
            return short
    raise OSError(
        f"Windows starts no program in a folder whose path is longer than {_WINDOWS_LONGEST_WORKING_FOLDER} "
        f"characters, and this one has {len(path)}: {path}. Move the workspace to a folder with a shorter path."
    )


async def _terminate_process(process: "asyncio.subprocess.Process") -> None:
    """Terminate a process group: SIGTERM, grace period, then SIGKILL.

    Falls back to killing just the process when the platform lacks process
    groups or the group is already gone.
    """
    if process.returncode is not None:
        return

    if os.name == "nt" and process.pid is not None:
        # CREATE_NEW_PROCESS_GROUP does not make SIGTERM recursive on Windows.
        # taskkill /T terminates descendants as well as the process itself.
        try:
            killer = await asyncio.create_subprocess_exec(
                _windows_system_program("taskkill.exe"), "/PID", str(process.pid), "/T", "/F",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(killer.wait(), timeout=TERMINATE_GRACE_SECONDS)
            if killer.returncode == 0:
                await process.wait()
                return
        except (OSError, asyncio.TimeoutError):
            pass

    def _signal_group(sig: int) -> None:
        try:
            if os.name != "nt" and process.pid is not None:
                os.killpg(os.getpgid(process.pid), sig)
            else:
                process.send_signal(sig)
        except (ProcessLookupError, PermissionError):
            pass

    try:
        _signal_group(signal.SIGTERM)
    except Exception:
        process.terminate()

    try:
        await asyncio.wait_for(process.wait(), timeout=TERMINATE_GRACE_SECONDS)
        return
    except asyncio.TimeoutError:
        pass

    try:
        _signal_group(signal.SIGKILL)
    except Exception:
        try:
            process.kill()
        except ProcessLookupError:
            pass
    try:
        await process.wait()
    except ProcessLookupError:
        pass


_DOUBLE_QUOTE_ESCAPED_RE = re.compile(r'([\\"$`])')
# What shlex.quote leaves bare.
_NEEDS_QUOTES_RE = re.compile(r"[^\w@%+=:,./-]", re.ASCII)


def display_command(cmd: Iterable[object]) -> str:
    """Show an argument list as one POSIX shell command line with its secrets masked, for logs and error messages only.

    Masking comes before quoting: quoting a password first would hide where
    it ends (``'alice:hunt'"'"'er2'``). So each argument is masked as the
    program gets it (``redact_argument_list``), and one that has to be quoted
    is read with the text rules before it is. Each argument is then quoted
    like ``shlex.quote``, so one holding a blank, "&", ";" or "|" stays one
    word; the mask's own asterisks need no quotes (``-u alice:***``); and an
    argument holding an apostrophe is written in double quotes with
    backslash, double quote, "$" and backtick escaped, which reads better
    than ``'can'"'"'t'``. The text rules then read the whole line, as they
    read a command given as one string.
    """
    return redact_error_text(
        " ".join(
            argument if _is_shown_bare(argument) else quote_shown_argument(redact_error_text(argument))
            for argument in redact_argument_list(cmd, text_rules=False)
        )
    )


def _is_shown_bare(argument: str) -> bool:
    return bool(argument) and not _NEEDS_QUOTES_RE.search(argument.replace(REDACTED, ""))


def quote_shown_argument(argument: str) -> str:
    """Quote one argument, already masked, for the command line that is shown."""
    if _is_shown_bare(argument):
        return argument
    if "'" not in argument:
        return shlex.quote(argument)
    return '"' + _DOUBLE_QUOTE_ESCAPED_RE.sub(r"\\\1", argument) + '"'


async def run_subprocess(
    cmd: str | list[str],
    cwd: str | Path | None = None,
    env: dict[str, str] | None = None,
    replace_env: bool = False,
    stdout_path: str | Path | None = None,
    stderr_path: str | Path | None = None,
    emit: Callable[[str, dict[str, Any]], None] | None = None,
    node_id: str | None = None,
    timeout: float | None = None,
    cancel_event: asyncio.Event | None = None,
    stdout_binary: bool = False,
    stdout_max_bytes: int | None = None,
    shown_cmd: str | None = None,
) -> dict[str, Any]:
    """Run an external command asynchronously with streaming log capture.

    Args:
        cmd: Shell command string or argument list. On Windows a string runs in
            cmd.exe, and in Git Bash when it is a :class:`PosixShellText`.
        cwd: Working directory for the subprocess.
        env: Additional environment variables (merged with current env).
        replace_env: Use exactly the supplied environment, without parent inheritance.
        stdout_path: Path to write captured stdout. If *None*, stdout is
            discarded after streaming.
        stderr_path: Path to write captured stderr. If *None*, stderr is
            discarded after streaming.
        emit: Optional callback for real-time log events.
        node_id: Node identifier included in emitted log events.
        timeout: Maximum seconds to wait for the process.
        cancel_event: When set mid-flight, the process group is terminated
            (SIGTERM then SIGKILL) and :class:`CommandCancelledError` is raised.
        stdout_binary: Treat stdout_path as an exact binary artifact. Write
            chunks without decoding or emitting their contents as log events.
            The in-memory stdout text is empty in this mode.
        stdout_max_bytes: Optional positive artifact byte limit; exceeding it
            terminates the process group without writing excess artifact bytes.
        shown_cmd: The command line to show in the log event and in error
            messages instead of *cmd*, from a caller that quoted *cmd*
            itself and masked it before doing so (see ``display_command``).

    Returns:
        Dictionary with ``returncode``, ``stdout_path``, ``stderr_path`` and a
        bounded in-memory tail of each stream.

    Raises:
        CommandCancelledError: If *cancel_event* fires before the process exits.
        CommandOOMError: Non-zero exit attributed to an out-of-memory condition
            (SIGKILL/137 exit or a known OOM stderr pattern).
        CommandExecutionError: If the process exits with any other non-zero code.
        CommandOutputError: If a stream cannot be written to its file. The
            process group is terminated then.
        NodeTimeoutError: If the process exceeds *timeout* seconds (also an
            ``asyncio.TimeoutError`` for backwards compatibility).
        PosixShellUnavailableError: If *cmd* needs Git Bash and there is none.
    """
    cwd = Path(cwd) if cwd else None
    stdout_path = Path(stdout_path) if stdout_path else None
    stderr_path = Path(stderr_path) if stderr_path else None
    if stdout_binary and stdout_path is None:
        raise ValueError("binary stdout capture requires stdout_path")
    if stdout_max_bytes is not None and (
        not stdout_binary or type(stdout_max_bytes) is not int or stdout_max_bytes < 1
    ):
        raise ValueError("stdout_max_bytes requires binary capture and a positive integer")

    if stdout_path:
        stdout_path.parent.mkdir(parents=True, exist_ok=True)
    if stderr_path:
        stderr_path.parent.mkdir(parents=True, exist_ok=True)

    # Artifact mode must never follow a pre-existing symlink or overwrite a
    # prior artifact. Open before spawning, so failure cannot strand a process
    # blocked on an undrained stdout pipe.
    binary_handle = None

    # H2 (audit): tool subprocesses run untrusted workflow commands, so they must
    # NOT inherit the platform's sensitive environment (shared LLM keys, AWS
    # task-role creds, DB URL, etc.). Previously a None env inherited the FULL
    # parent environment, and an explicit env still merged all of os.environ.
    # Always start from a SANITIZED copy of the parent env; any var the node
    # explicitly declares (env) is layered on top (a node can still opt a
    # specific credential in intentionally). An exact environment (a container's)
    # is the caller's to decide and is used as given.
    if replace_env:
        if env is None:
            raise ValueError("replace_env requires an explicit environment")
        merged_env = dict(env)
    else:
        merged_env = _tool_environment(env)

    # The command line leaves the engine in the log event below and in the
    # message of every error raised here, so it leaves with its passwords
    # masked; the process itself gets the command as given. An argument list
    # is masked argument by argument and then shown with POSIX shell quoting
    # on every platform (see display_command): an argument holding a blank,
    # "&", ";" or "|" is quoted ("-H 'Accept: a; q=1'"), where Windows
    # quoting (list2cmdline) would leave "&" and ";" bare.
    if shown_cmd is not None:
        shown_cmd = redact_error_text(shown_cmd)
    elif isinstance(cmd, str):
        shown_cmd = redact_error_text(cmd)
    else:
        shown_cmd = display_command(cmd)

    if os.name == "nt" and isinstance(cmd, PosixShellText):
        # Looking for the shell can wait for a network folder on PATH.
        cmd = await asyncio.to_thread(posix_shell_command, cmd)

    def _emit(level: str, message: str) -> None:
        if emit:
            emit(
                "log",
                {
                    "node_id": node_id or "subprocess",
                    "level": level,
                    "message": message,
                },
            )

    _emit("info", f"[subprocess] Starting: {shown_cmd}")

    async def _write_binary(stream: asyncio.StreamReader) -> tuple[str, bool]:
        # CommandLineTool stdout can be BAM, gzip or another binary file.
        # A line decoder would corrupt bytes and can overflow StreamReader's
        # line limit. Artifact bytes must not be broadcast as UI logs.
        assert binary_handle is not None
        written = 0
        while chunk := await stream.read(CHUNK_SIZE):
            if stdout_max_bytes is not None and written + len(chunk) > stdout_max_bytes:
                binary_handle.write(chunk[:stdout_max_bytes - written])
                binary_handle.flush()
                raise CommandOutputLimitError(stdout_max_bytes)
            binary_handle.write(chunk)
            written += len(chunk)
        # Some network disks say only now that they are full.
        binary_handle.close()
        return "", False

    async def _write_log(
        stream: asyncio.StreamReader, path: Path | None, level: str, broken: asyncio.Future[None]
    ) -> tuple[str, bool]:
        captured = bytearray()
        truncated = False
        batch: list[str] = []
        splitter = LineSplitter(max_line_chars=LOG_EVENT_MAX_LINE_CHARS)
        loop = asyncio.get_running_loop()
        flush_timer: asyncio.TimerHandle | None = None
        handle = path.open("wb") if path else None

        def _flush() -> None:
            nonlocal flush_timer
            if flush_timer is not None:
                flush_timer.cancel()
                flush_timer = None
            if batch:
                lines = list(batch)
                batch.clear()
                _emit(level, "\n".join(lines))
            if handle:
                handle.flush()

        def _flush_in_time() -> None:
            # Nobody awaits a timer: a tool that prints a line now and then
            # would work on for hours, and its step fail only at the end.
            try:
                _flush()
            except Exception as exc:  # noqa: BLE001 - raised by whoever waits for *broken*
                if not broken.done():
                    broken.set_exception(exc)

        def _queue_lines(lines: list[str]) -> None:
            nonlocal flush_timer
            for line in lines:
                batch.append(line)
                if len(batch) >= LOG_BATCH_LINES:
                    _flush()
            if batch and flush_timer is None:
                flush_timer = loop.call_later(LOG_FLUSH_SECONDS, _flush_in_time)

        try:
            while chunk := await stream.read(CHUNK_SIZE):
                captured.extend(chunk)
                overflow = len(captured) - STREAM_CAPTURE_LIMIT
                if overflow > 0:
                    del captured[:overflow]
                    truncated = True
                if handle:
                    handle.write(chunk)
                _queue_lines(splitter.feed(chunk))
            _queue_lines(splitter.finish())
            _flush()
        finally:
            if flush_timer is not None:
                flush_timer.cancel()
            if handle:
                handle.close()

        return captured.decode("utf-8", errors="replace"), truncated

    async def _drain_stream(
        stream: asyncio.StreamReader | None,
        path: Path | None,
        level: str,
        binary: bool = False,
    ) -> tuple[str, bool]:
        """Write one stream of the tool to its file. When that fails, stop the tool and raise the reason.

        The tool must not be left alone with a pipe nobody reads: it would
        block as soon as the pipe is full, and the step would wait for ever for
        it to end.
        """
        if stream is None:
            return "", False
        broken: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        writer = asyncio.ensure_future(_write_binary(stream) if binary else _write_log(stream, path, level, broken))
        try:
            await asyncio.wait({writer, broken}, return_when=asyncio.FIRST_COMPLETED)
            if broken.done():
                broken.result()
            return writer.result()
        except Exception as exc:
            await _stop(writer)
            termination = asyncio.ensure_future(_terminate_process(process))
            try:
                # Read on while it ends: a tool blocked on a full pipe may not end otherwise.
                while await stream.read(CHUNK_SIZE):
                    pass
            finally:
                await termination
            if isinstance(exc, OSError) and path is not None:
                raise CommandOutputError(path, exc) from exc
            raise
        finally:
            await _stop(writer, broken)

    async def _stop(*tasks: asyncio.Future[Any]) -> None:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    try:
        # Start each process in its own process group (POSIX) / job-control
        # session so cancellation/timeout can terminate the whole tree of
        # children, not just the immediate shell.
        binary_handle = stdout_path.open("xb") if stdout_binary and stdout_path else None
        popen_kwargs: dict[str, Any] = {}
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            popen_kwargs["start_new_session"] = True

        if isinstance(cmd, str):
            shell_kwargs: dict[str, Any] = {}
            if os.name != "nt":
                shell_kwargs["executable"] = "/bin/bash"
            process = await asyncio.create_subprocess_shell(
                cmd,
                cwd=working_folder(cwd) if cwd else None,
                env=merged_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                **shell_kwargs,
                **popen_kwargs,
            )
        else:
            process = await asyncio.create_subprocess_exec(
                *(str(part) for part in cmd),
                cwd=working_folder(cwd) if cwd else None,
                env=merged_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                **popen_kwargs,
            )

        stdout_task = asyncio.create_task(
            _drain_stream(process.stdout, stdout_path, "stdout", binary=stdout_binary)
        )
        stderr_task = asyncio.create_task(
            _drain_stream(process.stderr, stderr_path, "stderr")
        )

        try:
            returncode = await _wait_process(process, timeout, cancel_event)
        except asyncio.TimeoutError:
            _emit("error", f"[subprocess] Timeout after {timeout}s")
            await _terminate_process(process)
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
            raise NodeTimeoutError(timeout_seconds=timeout) from None
        except _Cancelled:
            _emit("error", "[subprocess] Cancelled; terminating process group")
            await _terminate_process(process)
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
            raise CommandCancelledError(shown_cmd)
        except asyncio.CancelledError:
            # Queue shutdown cancels the task itself, rather than signalling
            # cancel_event. The child still needs explicit termination.
            await _terminate_process(process)
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
            raise
        stdout_result, stderr_result = await asyncio.gather(stdout_task, stderr_task)
    finally:
        if binary_handle is not None:
            # Closed already when all of it was written. What is left over from
            # a failed write cannot be written now either.
            with contextlib.suppress(OSError):
                binary_handle.close()

    _emit("info", f"[subprocess] Finished with exit code {returncode}")

    result = {
        "returncode": returncode,
        "stdout": stdout_result[0],
        "stderr": stderr_result[0],
        "stdout_truncated": stdout_result[1],
        "stderr_truncated": stderr_result[1],
        "stdout_path": str(stdout_path) if stdout_path else None,
        "stderr_path": str(stderr_path) if stderr_path else None,
    }

    if returncode != 0:
        stderr_tail = (stderr_result[0] or "")[-STDERR_TAIL_LIMIT:]
        error_kwargs = {
            "cmd": shown_cmd,
            "returncode": returncode,
            "stdout_path": stdout_path or Path("/dev/null"),
            "stderr_path": stderr_path or Path("/dev/null"),
            "stderr_tail": stderr_tail,
        }
        if looks_like_oom(returncode, stderr_tail):
            raise CommandOOMError(**error_kwargs)
        raise CommandExecutionError(**error_kwargs)

    return result
