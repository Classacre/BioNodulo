"""Whether a step may use what a server answered before.

The downloads of the input steps and the answers of the web services are kept
beside the store of results. So whoever switches the cache off, forces a step
or empties the store means them as well: the step then asks the server, once
for each thing in a run, also when several steps or passes of a loop want it.

The engine says for each step it runs what holds for it (:func:`asking_for`).
Whoever keeps an answer asks :func:`may_use` before using it, says
:func:`note_asked` after getting a new one, and keeps :func:`last_cleared` with
it to give it to :func:`may_use` later.
"""

from __future__ import annotations

import contextvars
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field


@dataclass
class Asking:
    """What holds for the step that works now."""

    again: bool = False
    """A person asked for a new result of it."""
    asked: set[str] = field(default_factory=set)
    """What was asked for anew in this run, with the runs inside it."""
    cleared: str | None = None
    """The last time the store of results was emptied (:meth:`~bionodulo.execution.cache.CacheStore.last_cleared`)."""


_ASKING: contextvars.ContextVar[Asking] = contextvars.ContextVar("bionodulo_asking")


def _now() -> Asking:
    return _ASKING.get(None) or Asking()


@contextmanager
def asking_for(asking: Asking) -> Iterator[None]:
    """Let *asking* hold in this block, also in a thread or task it starts."""
    token = _ASKING.set(asking)
    try:
        yield
    finally:
        _ASKING.reset(token)


def last_cleared() -> str | None:
    """What to keep with an answer, so that it no longer counts once the store of results was emptied."""
    return _now().cleared


def may_use(what: str, cleared: object) -> bool:
    """Whether the kept answer to *what* counts, which was kept with *cleared*."""
    now = _now()
    return cleared == now.cleared and (not now.again or what in now.asked)


def note_asked(what: str) -> None:
    """Note that there is a new answer to *what*, which the other steps of the run take."""
    _now().asked.add(what)


def asked_in_this_run() -> set[str]:
    """What the run of the step that works now has asked for anew. A run inside a step goes on with it."""
    return _now().asked
