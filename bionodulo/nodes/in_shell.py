"""What a step does besides its tool, or instead of one, written for a POSIX shell.

A pipeline that is exported from a workflow (:mod:`bionodulo.converter`) can
run a step without BioNodulo when everything about it is a command. The checks
that several steps make of their files stand here, each as one line that ends
with an error and a word about the file when the check fails.
"""

from __future__ import annotations

import shlex
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from typing import Any, TypeVar

_Check = TypeVar("_Check", bound=Callable[..., Any])


class ReadsAFile(BaseException):
    """A check has come to what a shell cannot do. No ``except Exception`` of a step takes it for an error."""


# What watches the step whose command is being written down, if one is.
_WATCH: ContextVar[Any] = ContextVar("bionodulo_watch", default=None)


@contextmanager
def watched_by(look: Any) -> Iterator[None]:
    token = _WATCH.set(look)
    try:
        yield
    finally:
        _WATCH.reset(token)


def left_out_in_a_shell(answer: Any) -> Callable[[_Check], _Check]:
    """Say of a check that a pipeline without BioNodulo can go on where it reads what a file holds.

    For a check that only says sooner, or in better words, what the tool or the
    step behind it stumbles over. What it asks before it reads, such as whether
    the files are there and hold anything, stays a check of the pipeline.
    *answer* is what the function returns when all is well. Not for a check
    without which the tool gives another result and no error.
    """

    def mark(check: _Check) -> _Check:
        @wraps(check)
        def checked(*args: Any, **kwargs: Any) -> Any:
            look = _WATCH.get()
            if look is None:
                return check(*args, **kwargs)
            look.lenient += 1
            try:
                return check(*args, **kwargs)
            except ReadsAFile:
                return answer
            finally:
                look.lenient -= 1

        return checked  # type: ignore[return-value]

    return mark


@dataclass(frozen=True)
class ShellStep:
    """What ``run`` of a step without a tool does (:meth:`~bionodulo.nodes.base.BaseNode.IN_A_SHELL`)."""

    commands: tuple[str, ...] = ()
    """Lines for a POSIX shell, run one after the other until one fails."""
    packages: tuple[str, ...] = ()
    """The conda packages that bring their programs, when not every computer has them."""


def for_each(paths: Iterable[str], test: str, otherwise: str = "") -> str:
    """A line that ends with *otherwise* as its error at the first of *paths*, ``"$file"`` in *test*, that fails the test."""
    start = f"(for file in {shlex.join(paths)}; do {test} || "
    return f"{start}exit 1; done)" if not otherwise else (
        f"{start}"
        f'{{ echo "$file" {shlex.quote(otherwise)} >&2; exit 1; }}; done)'
    )


# The first bytes of a file: gzip, then bzip2, xz and zstd.
_BEGINS = "\"$(head -c 6 \"$file\" | od -An -tx1 | tr -d ' \\n')\""
_OTHER_PACKINGS = "425a683[1-9]*|fd377a585a00*|28b52ffd*"


def not_packed(paths: Iterable[str]) -> str:
    """Stops at a file that is packed, whatever its name says."""
    return for_each(
        paths, f"case {_BEGINS} in 1f8b*|{_OTHER_PACKINGS}) false;; esac",
        "is packed, and the program would take that for text: unpack it first",
    )


def packed_with_gzip(paths: Iterable[str]) -> str:
    """Stops at a file that is not packed with gzip."""
    return for_each(paths, f"case {_BEGINS} in 1f8b*) ;; *) false;; esac", "is not packed with gzip, as its name says")


def whole(paths: Iterable[str], *, nothing_behind: bool = False) -> str:
    """Stops at a file that is packed with gzip and breaks off, and at one packed in a way that nobody can look into here.

    gzip ends with 2 at a few bytes behind the packed data. With
    *nothing_behind* they are an error too.
    """
    enough = "" if nothing_behind else " || [ $? -eq 2 ]"
    return for_each(
        paths, f"case {_BEGINS} in 1f8b*) gzip -cd < \"$file\" > /dev/null{enough};; {_OTHER_PACKINGS}) false;; esac",
        "breaks off, is damaged, or is packed in another way than with gzip",
    )


def whole_in_folder(folder: str) -> str:
    """Stops at a file below *folder* whose name says that it is packed and that breaks off."""
    named = " -o ".join(f"-iname '*{ending}'" for ending in (".gz", ".bgz", ".tgz", ".bam"))
    others = " -o ".join(f"-iname '*{ending}'" for ending in (".bz2", ".tbz2", ".xz", ".txz"))
    inner = (
        'for file; do case "$file" in *.[bB][zZ]2|*.[tT][bB][zZ]2) program=bzip2; fine=0;; '
        '*.[xX][zZ]|*.[tT][xX][zZ]) program=xz; fine=0;; *) program="gzip -f"; fine=2;; esac; '
        '$program -cd < "$file" > /dev/null; code=$?; [ $code -eq 0 ] || [ $code -eq $fine ] || '
        '{ echo "$file breaks off or is damaged" >&2; exit 1; }; done'
    )
    return f"find -L {shlex.quote(folder)} -type f \\( {named} -o {others} \\) -exec sh -c {shlex.quote(inner)} sh {{}} +"
