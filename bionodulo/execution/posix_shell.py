"""The POSIX shell a tool step's shell command runs in inside its environment.

A shell command of a step in an installed environment runs as
``pixi run ... -- <shell> -c <command>``. On Linux and macOS that shell is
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
``posix_shell_script`` puts the environment's folders back in front.
"""

from __future__ import annotations

import functools
import os
from collections.abc import Iterable, Mapping

_BASH = "bash.exe"
_GIT = "git.exe"

# The folder of a Git install that holds the programs built for Windows. Its
# name is the MSYS2 environment they were built in, which differs by release
# (ucrt64 took over from mingw64) and by processor.
_GIT_PROGRAM_FOLDERS = frozenset({"mingw64", "ucrt64", "clangarm64", "mingw32"})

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


class PosixShellUnavailableError(RuntimeError):
    """No usable POSIX shell for a shell step inside a tool environment on Windows."""

    def __init__(self) -> None:
        super().__init__(
            "A shell step inside a tool environment needs Git Bash (Git for Windows) on Windows, "
            "and none was found. The bash in Windows\\System32 starts WSL, outside the tool "
            "environment, so it is not used. Install Git for Windows (https://git-scm.com/download/win) "
            "and run the step again."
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


def _git_root(git: str) -> str:
    folder = os.path.dirname(git)
    if os.path.basename(folder).lower() == "cmd":
        return os.path.dirname(folder)
    if os.path.basename(folder).lower() == "bin":
        parent = os.path.dirname(folder)
        if os.path.basename(parent).lower() in _GIT_PROGRAM_FOLDERS:
            return os.path.dirname(parent)
        return parent
    return folder


def find_posix_shell(path_entries: Iterable[str], environ: Mapping[str, str]) -> str | None:
    """The full path of the bash a shell step on Windows runs in, or ``None``.

    Every PATH entry is looked at, not only the first ``bash.exe`` on it,
    which on a default install is the WSL launcher. A ``bash.exe`` under
    ``%SYSTEMROOT%`` or in a WindowsApps folder is never taken. A
    ``usr\\bin\\bash.exe`` of a Git install gives way to the ``bin\\bash.exe``
    beside it. Then Git's own bash is found from ``git.exe`` on PATH, and
    last in the usual install folders. A ``bin\\bash.exe`` in any of these
    comes before every ``usr\\bin\\bash.exe``: MSYS2 ships a ``git.exe`` too,
    but only the bare shell with it.
    """
    system_root = _setting(environ, "SYSTEMROOT") or r"C:\Windows"
    entries = [entry.strip().strip('"') for entry in path_entries]
    usable = [entry for entry in entries if os.path.isabs(entry) and not _in_windows_folders(entry, system_root)]

    for entry in usable:
        candidate = os.path.join(entry, _BASH)
        if not os.path.isfile(candidate):
            continue
        usr = os.path.dirname(entry)
        if os.path.basename(entry).lower() == "bin" and os.path.basename(usr).lower() == "usr":
            launcher = os.path.join(os.path.dirname(usr), "bin", _BASH)
            if os.path.isfile(launcher) and os.path.isfile(os.path.join(os.path.dirname(usr), "cmd", _GIT)):
                return launcher
        return candidate

    roots = [_git_root(os.path.join(entry, _GIT)) for entry in usable if os.path.isfile(os.path.join(entry, _GIT))]
    for name in ("ProgramFiles", "ProgramW6432"):
        if base := _setting(environ, name):
            roots.append(os.path.join(base, "Git"))
    if local := _setting(environ, "LOCALAPPDATA"):
        roots.append(os.path.join(local, "Programs", "Git"))
    for folder in ("bin", os.path.join("usr", "bin")):
        for root in roots:
            bash = os.path.join(root, folder, _BASH)
            if os.path.isfile(bash) and not _in_windows_folders(bash, system_root):
                return bash
    return None


@functools.cache
def posix_shell_program() -> str:
    """The shell program for ``<shell> -c <command>`` inside a tool environment.

    ``bash`` off Windows. On Windows the full path of Git Bash, found once
    per process; a miss raises and is not remembered, so installing Git for
    Windows takes effect without a restart.
    """
    if os.name != "nt":
        return "bash"
    found = find_posix_shell(os.environ.get("PATH", "").split(os.pathsep), os.environ)
    if found is None:
        raise PosixShellUnavailableError()
    return found


def posix_shell_script(cmd: str) -> str:
    """The ``-c`` argument that runs ``cmd`` with the environment's programs first.

    ``cmd`` itself off Windows. On Windows one line that puts the activated
    environment's folders back in front of Git's, then ``cmd`` unchanged.
    """
    if os.name != "nt":
        return cmd
    return f"{_ENVIRONMENT_FIRST}\n{cmd}"
