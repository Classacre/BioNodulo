"""What an attempt of a step leaves in its folder, and what of it goes before the next one.

A tool that refuses to write into a folder it did not make itself fails every
further attempt for a reason that has nothing to do with the first failure, so
a step that is tried again starts from what was there before its first attempt.

The steps of a subgraph work in folders below the subgraph's own. What one of
them finished is not the subgraph's to delete when it is tried again: the
result is stored, so another step of the run may be reading its files, and the
next attempt replays it.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path

from bionodulo.core.paths import leads_elsewhere

logger = logging.getLogger(__name__)


class FinishedSteps:
    """The folders of the steps that finished below one outermost subgraph, over all its attempts.

    Its inner runs, loop passes and try/catch branches share the one record.
    """

    def __init__(self) -> None:
        self._finished: dict[Path, int] = {}
        self._count = 0
        self._last_stored = 0

    def add(self, folder: Path, *, stored: bool) -> None:
        """Note that the step working in *folder* finished, and whether its result went into the cache."""
        self._count += 1
        self._finished[folder] = self._count
        if stored:
            self._last_stored = self._count

    def below(self, folder: Path) -> frozenset[Path]:
        """The folders of finished steps below *folder*."""
        return frozenset(finished for finished in self._finished if folder in finished.parents)

    def nobody_holds(self, folder: Path) -> bool:
        """Whether a step finished in *folder* and no result that was stored can lead to its files.

        Only stored results get out of a subgraph that failed, and one can
        name or link to no file that was made after it. A step whose own
        result was not stored runs again in the next attempt.
        """
        return self._finished.get(folder, 0) > self._last_stored


@dataclass(frozen=True)
class Cleared:
    """What :func:`clear_attempt` did: how many files, links and folders it removed, and where the logs are."""

    removed: int
    log_folder: str | None


def folder_entries(folder: Path) -> frozenset[str]:
    """The names in *folder*, or nothing where it cannot be read."""
    try:
        with os.scandir(folder) as entries:
            return frozenset(entry.name for entry in entries)
    except OSError:
        return frozenset()


def clear_attempt(
    folder: Path,
    attempt: int,
    *,
    staged: Collection[str] = (),
    kept: Collection[Path] = (),
    taken: Collection[str] = (),
    stop: Callable[[], bool] = lambda: False,
) -> Cleared:
    """Empty a step's *folder* of what attempt number *attempt* left in it, and set its logs aside.

    The entries named in *staged* were there before the first attempt and
    stay, and so do the folders in *kept*, with everything in them. The
    attempt's ``*.log`` files, which say why it failed, move at any depth to
    ``attempt-1`` (``attempt-2`` and so on), below the path they had: the
    next attempt opens files of the same names anew. *taken* are names the
    folder with the logs may not have, because a step has them.

    A link is removed and what it leads to is not touched. The files can be
    many, so callers run this in a worker thread; *stop* is asked before each
    file, and when it answers True the rest stays.
    """
    on_the_way = {parent for place in kept for parent in place.parents}
    log_folder = _free_name(folder, attempt, taken)
    logs_kept = False
    removed = 0
    problems: list[OSError] = []
    pending, seen = [folder], []

    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as listing:
                entries = list(listing)
        except OSError as exc:
            problems.append(exc)
            continue
        for entry in entries:
            if stop():
                return Cleared(removed, log_folder if logs_kept else None)
            if current is folder and entry.name in staged:
                continue
            try:
                link = leads_elsewhere(entry)
                if not link and entry.is_dir(follow_symlinks=False):
                    inner = Path(entry.path)
                    if inner not in kept:
                        pending.append(inner)
                        seen.append(inner)
                    continue
                if not link and entry.name.lower().endswith(".log"):
                    log = Path(entry.path)
                    if _set_aside(log, folder / log_folder / log.relative_to(folder)):
                        logs_kept = True
                        continue
                os.unlink(entry.path)
                removed += 1
            except OSError as exc:
                problems.append(exc)

    for place in reversed(seen):  # A folder stands behind the one it lies in.
        if place in on_the_way:
            continue
        try:
            place.rmdir()
            removed += 1
        except OSError as exc:
            problems.append(exc)
    if problems:
        logger.warning(
            "%s: %d item(s) of a failed attempt could not be removed, the first: %s", folder, len(problems), problems[0]
        )
    return Cleared(removed, log_folder if logs_kept else None)


def _free_name(folder: Path, attempt: int, taken: Collection[str]) -> str:
    """``attempt-N`` with the first number from *attempt* on that nothing in *folder* and nothing in *taken* has."""
    reserved = {name.casefold() for name in taken}
    while f"attempt-{attempt}" in reserved or os.path.lexists(folder / f"attempt-{attempt}"):
        attempt += 1
    return f"attempt-{attempt}"


def _set_aside(log: Path, place: Path) -> bool:
    """Move *log* to *place*. Where that fails it goes with the rest: a clean folder is what the next attempt needs."""
    try:
        place.parent.mkdir(parents=True, exist_ok=True)
        os.replace(log, place)
    except OSError as exc:
        logger.warning("The log %s of a failed attempt could not be kept: %s", log, exc)
        return False
    return True
