"""The POSIX shell a tool step's shell command runs in.

A tool step writes its shell command in the language of a POSIX shell
(:class:`PosixShellText`). In an installed environment it runs as
``pixi run ... -- <shell> -c <command>``, and on Windows without one as
``<shell> -c <command>``: cmd.exe, the shell of Windows, reads quotes,
``$``, ``;`` and a line break in another way. On Linux and macOS the shell is
the ``bash`` on PATH.

On Windows a bare ``bash`` is the wrong program. A default Git for Windows
install puts only ``Git\\cmd`` on PATH, so ``bash`` resolves to
``%SYSTEMROOT%\\System32\\bash.exe`` (or the WindowsApps alias), which starts
WSL: the command then runs in a Linux distribution, outside the environment
and with Windows paths. So the shell is Git Bash, found by its full path.

Git's ``bin\\bash.exe`` is the right one of its two: it sets ``MSYSTEM`` and
puts Git's program folder (``/mingw64/bin``, ``/ucrt64/bin`` in newer Gits),
``/usr/bin`` and ``~/bin`` on PATH, without which ``usr\\bin\\bash.exe``
started from outside finds no ``uname``, ``sed`` or ``tr``. It puts them in
FRONT of the PATH ``pixi run`` activated, though, so a program Git also ships
(perl, gzip, tar, curl, openssl, sed, awk) would run as Git's copy instead of
the environment's.
``posix_shell_script`` puts the environment's folders back in front. Without
an activated environment that order stays: it is the one of a Git Bash
window, and Windows has a ``sort`` and a ``find`` of its own that no step means.
"""

from __future__ import annotations

import functools
import itertools
import os
import re
import time
from collections.abc import Iterable, Mapping

_BASH = "bash.exe"
_GIT = "git.exe"

# The folder of a Git install that holds the programs built for Windows. Its
# name is the MSYS2 environment they were built in, which differs by release
# (ucrt64 took over from mingw64) and by processor.
_GIT_PROGRAM_FOLDERS = frozenset({"mingw64", "ucrt64", "clangarm64", "mingw32"})

# How long a search that found no shell counts for the same PATH. One dead
# network folder on PATH costs about 20 seconds per search, which every shell
# step would otherwise wait for again.
_MISS_KEPT_SECONDS = 30.0
_clock = time.monotonic
# The PATH that was searched in vain, and when that search ended.
_missed: tuple[str, float] | None = None

# Moves every PATH entry equal to or under the activated environment
# ($CONDA_PREFIX, which pixi sets) to the front, both groups in their order.
# One line, no subshell around the command that follows, so its exit status
# and an ``exit`` in it behave as without the line.
_ENVIRONMENT_FIRST = (
    'if [ -n "${CONDA_PREFIX:-}" ]'
    ' && __bionodulo_env=$(/usr/bin/cygpath -u "$CONDA_PREFIX" 2>/dev/null)'
    ' && [ -n "$__bionodulo_env" ]; then'
    " __bionodulo_env=${__bionodulo_env%/}; __bionodulo_front=; __bionodulo_back=;"
    " __bionodulo_rest=$PATH:;"
    ' while [ -n "$__bionodulo_rest" ]; do'
    " __bionodulo_dir=${__bionodulo_rest%%:*}; __bionodulo_rest=${__bionodulo_rest#*:};"
    ' case "${__bionodulo_dir,,}/" in'
    ' "${__bionodulo_env,,}"/*) __bionodulo_front=$__bionodulo_front$__bionodulo_dir: ;;'
    " *) __bionodulo_back=$__bionodulo_back$__bionodulo_dir: ;;"
    " esac; done;"
    ' if [ -n "$__bionodulo_front" ]; then'
    " __bionodulo_rest=$__bionodulo_front$__bionodulo_back; PATH=${__bionodulo_rest%:}; fi; fi;"
    " unset __bionodulo_env __bionodulo_front __bionodulo_back __bionodulo_rest __bionodulo_dir"
)


# Git's programs read their command line in their own way. Two backslashes are
# one to them, also where Windows, and so Python and pixi that write that line,
# means two: in front of anything but a double quote and the end of the argument.
_READ_AS_HALF = re.compile(r'\\{2,}(?!["\\]|\Z)')
# And they cut an argument off behind some 8,190 characters, without a word.
# So a longer command goes in parts, which bash puts together and runs. Each
# begins with a blank: only an argument with a blank is written in quotes, and
# outside of quotes backslashes are read in yet another way.
_PART_LENGTH = 4_000
_RUN_THE_PARTS = (
    "__bionodulo_command=;"
    " for __bionodulo_part; do __bionodulo_command=$__bionodulo_command${__bionodulo_part# }; done; set --;"
    ' eval "unset __bionodulo_command __bionodulo_part; $__bionodulo_command"'
)

# What is syntax to a POSIX shell and not to cmd.exe.
_POSIX_ONLY = re.compile(r"['$`;\r\n]")


class PosixShellText(str):
    """A shell command that a tool step wrote for a POSIX shell.

    On Windows ``run_subprocess`` starts it in Git Bash. A plain text is what
    somebody typed for the shell of their computer (Shell Command) and goes to
    cmd.exe there.
    """


class PosixShellUnavailableError(RuntimeError):
    """No usable POSIX shell for the shell command of a tool step on Windows."""

    def __init__(self) -> None:
        super().__init__(
            "A step that runs a shell command needs Git Bash (Git for Windows) on Windows, "
            "and none was found. The bash in Windows\\System32 starts WSL, which has neither the "
            "step's tools nor its paths, so it is not used. Install Git for Windows "
            "(https://git-scm.com/download/win) and run the step again."
        )


def _setting(environ: Mapping[str, str], name: str) -> str:
    # Windows names its variables without regard to case; a plain mapping does not.
    for key, value in environ.items():
        if key.upper() == name.upper():
            return value
    return ""


def _folded(path: str) -> str:
    return os.path.normpath(path).lower()


def _in_windows_folders(path: str, system_root: str) -> bool:
    folded = _folded(path)
    root = _folded(system_root)
    return folded == root or folded.startswith(root + os.sep) or "windowsapps" in folded


def _git_root(folder: str) -> str:
    """The install folder of the Git whose ``cmd``, ``bin``, ``usr\\bin`` or program folder ``folder`` is."""
    name = os.path.basename(folder).lower()
    parent = os.path.dirname(folder)
    if name == "bin" and os.path.basename(parent).lower() in _GIT_PROGRAM_FOLDERS | {"usr"}:
        return os.path.dirname(parent)
    return parent if name in {"cmd", "bin"} else folder


def _bash_of_git(roots: Iterable[str], system_root: str) -> str | None:
    """The first ``bin\\bash.exe`` under ``roots``, or without one the first ``usr\\bin\\bash.exe``.

    The roots behind the one that answers are not looked at.
    """
    bare_shell = None
    for root in roots:
        launcher = os.path.join(root, "bin", _BASH)
        if _in_windows_folders(launcher, system_root):
            continue
        if os.path.isfile(launcher):
            return launcher
        bare = os.path.join(root, "usr", "bin", _BASH)
        if bare_shell is None and os.path.isfile(bare):
            bare_shell = bare
    return bare_shell


def find_posix_shell(path_entries: Iterable[str], environ: Mapping[str, str]) -> str | None:
    """The full path of the bash a shell step on Windows runs in, or ``None``.

    Git for Windows comes first, wherever it stands on PATH: the bash of an
    unrelated MSYS2, Cygwin or conda folder in front of it would run the step
    with other programs from one PC to the next. A PATH folder belongs to a
    Git for Windows install when that install holds ``cmd\\git.exe``; MSYS2 and
    Cygwin ship a ``git.exe`` too, but not there. Then come the usual install
    folders, and only without any Git another ``bash.exe`` on PATH, in its
    order, and last the bash beside a ``git.exe`` of another kind.

    Of Git's two shells ``bin\\bash.exe`` comes before every
    ``usr\\bin\\bash.exe``. A ``bash.exe`` under ``%SYSTEMROOT%`` or in a
    WindowsApps folder, which starts WSL, is never taken.
    """
    system_root = _setting(environ, "SYSTEMROOT") or r"C:\Windows"
    # An empty entry stays out: normalised it would be ".", the working folder.
    entries = [entry.strip().strip('"') for entry in path_entries]
    normalised = [os.path.normpath(entry) for entry in entries if entry]
    folders = [
        folder for folder in normalised if os.path.isabs(folder) and not _in_windows_folders(folder, system_root)
    ]

    on_path = (root for root in map(_git_root, folders) if os.path.isfile(os.path.join(root, "cmd", _GIT)))
    installed = [os.path.join(base, "Git") for name in ("ProgramFiles", "ProgramW6432") if (base := _setting(environ, name))]
    if local := _setting(environ, "LOCALAPPDATA"):
        installed.append(os.path.join(local, "Programs", "Git"))
    if gits_own := _bash_of_git(itertools.chain(on_path, installed), system_root):
        return gits_own

    for folder in folders:
        other = os.path.join(folder, _BASH)
        if os.path.isfile(other):
            return other
    return _bash_of_git(
        (_git_root(folder) for folder in folders if os.path.isfile(os.path.join(folder, _GIT))), system_root
    )


@functools.cache
def posix_shell_program() -> str:
    """The shell program for ``<shell> -c <command>`` inside a tool environment.

    ``bash`` off Windows. On Windows the full path of Git Bash or, without
    Git for Windows, of another bash on PATH. A find counts for the life of
    the process. A miss raises, and counts for 30 seconds and the same PATH
    only, so installing Git for Windows takes effect without a restart. The
    search reads the disk and can block for many seconds: call it off the
    event loop.
    """
    global _missed
    if os.name != "nt":
        return "bash"
    path = os.environ.get("PATH", "")
    if _missed is not None and _missed[0] == path and _clock() - _missed[1] < _MISS_KEPT_SECONDS:
        raise PosixShellUnavailableError()
    found = find_posix_shell(path.split(os.pathsep), os.environ)
    if found is None:
        _missed = (path, _clock())
        raise PosixShellUnavailableError()
    return found


def posix_shell_script(cmd: str) -> str:
    """What the shell runs for ``cmd``, with the environment's programs first.

    ``cmd`` itself off Windows. On Windows one line that puts the activated
    environment's folders back in front of Git's, then ``cmd`` unchanged.
    """
    if os.name != "nt":
        return cmd
    return f"{_ENVIRONMENT_FIRST}\n{cmd}"


def posix_shell_arguments(cmd: str) -> list[str]:
    """The arguments that make the shell of :func:`posix_shell_program` run ``cmd``.

    ``-c`` and ``cmd`` itself off Windows. On Windows ``-c`` and
    :func:`posix_shell_script`, written so that Git Bash gets every character
    of it.
    """
    if os.name != "nt":
        return ["-c", cmd]
    script = posix_shell_script(cmd)
    if len(script) <= _PART_LENGTH:
        return ["-c", _as_read(script)]
    parts = [script[start:start + _PART_LENGTH] for start in range(0, len(script), _PART_LENGTH)]
    return ["-c", _RUN_THE_PARTS, "bash", *(_as_read(f" {part}") for part in parts)]


def _as_read(argument: str) -> str:
    """*argument* written so that a program of Git, which reads two backslashes as one, gets it unchanged."""
    return _READ_AS_HALF.sub(lambda run: run[0] * 2, argument)


def posix_shell_command(cmd: PosixShellText) -> str | list[str]:
    """How *cmd* is started on Windows outside a tool environment: the argument list of Git Bash.

    Without Git Bash a command that cmd.exe reads the same way goes there, as
    a plain text; any other raises :class:`PosixShellUnavailableError`.
    Searches the disk like :func:`posix_shell_program`.
    """
    try:
        shell = posix_shell_program()
    except PosixShellUnavailableError:
        if _POSIX_ONLY.search(cmd):
            raise
        return str(cmd)
    return [shell, *posix_shell_arguments(cmd)]
