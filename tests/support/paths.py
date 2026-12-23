"""Paths compared the same way on every platform.

A node builds its paths with ``pathlib``, so on Windows the command or the
planned output holds ``\\`` where the expected value in a test says ``/``.
"""

from __future__ import annotations

import os
import re
import shlex
from typing import Any


def posix(value: Any) -> Any:
    """*value* with this platform's separator written as ``/`` in every string it holds.

    On POSIX this changes nothing, so an assertion keeps its full strength there.
    """
    if isinstance(value, str):
        return value.replace(os.sep, "/")
    if isinstance(value, list):
        return [posix(item) for item in value]
    if isinstance(value, tuple):
        return tuple(posix(item) for item in value)
    if isinstance(value, dict):
        return {key: posix(item) for key, item in value.items()}
    return value


_QUOTED = re.compile(r"'([^']*)'")


def posix_command(command: str) -> str:
    """A shell command as POSIX renders it.

    Windows paths need quoting for their separators alone, so a quoted word that
    holds one is quoted again after the separators are replaced.
    """
    if os.sep == "/":
        return command
    return posix(_QUOTED.sub(lambda word: shlex.quote(posix(word[1])) if os.sep in word[1] else word[0], command))
