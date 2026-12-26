"""What a program reads about a run: an answer of the API without the credentials the application knows.

An MCP program hands what it reads to an AI model. It asks for
``reader=program``, and the application then masks the answer by the rules and
hides every credential it knows by its value, which only the application can.
The values stay in this process. A person's editor asks without it and gets
the run as it was printed.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Query

from bionodulo.api.app_state import AppState
from bionodulo.core.credentials import read_view
from bionodulo.core.known_values import KnownValues
from bionodulo.core.paths import name_on_disk
from bionodulo.execution.known_credentials import application_credentials

Reader = Annotated[
    Literal["person", "program"],
    Query(description="program: for an MCP program or another AI client; known passwords and keys read ***"),
]


def _known_values(state: AppState, run_ids: Iterable[str]) -> KnownValues:
    """The credentials of these runs and those the application keeps itself."""
    queue = state.run_queue
    known = application_credentials(state.settings, getattr(state.state, "settings_manager", None))
    return KnownValues(known.union(*(queue.credentials_of(run_id) for run_id in run_ids) if queue is not None else ()))


async def for_a_program(state: AppState, answer: dict[str, Any], run_ids: Iterable[str]) -> dict[str, Any]:
    """*answer* as a program reads it, which says something about these runs."""

    def read() -> dict[str, Any]:
        shown: dict[str, Any] = _known_values(state, run_ids).read(answer, read_view(answer, ""))
        return shown

    return await asyncio.to_thread(read)


async def log_page_for_a_program(
    state: AppState, run_dir: Path, logs: list[dict[str, Any]], offset: int, limit: int,
) -> list[dict[str, Any]]:
    """One page of the lines of the log in a run's folder as a program reads it.

    The lines of one stream are read as the one text they are, with those next
    to the page: a value may be split over the end of the page. The run is the
    one the folder belongs to, however the request spelled its id.
    """
    return await asyncio.to_thread(_log_page, state, run_dir, logs, offset, limit)


def _log_page(state: AppState, run_dir: Path, logs: list[dict[str, Any]], offset: int, limit: int) -> list[dict[str, Any]]:
    known = _known_values(state, [name_on_disk(run_dir)])
    offset, last = min(offset, len(logs)), min(offset + limit, len(logs))
    first = _further(logs, range(offset - 1, -1, -1), known.reach, offset)
    streams: dict[tuple[str, str], list[int]] = {}
    for index in range(first, _further(logs, range(last, len(logs)), known.reach, last - 1) + 1):
        streams.setdefault((logs[index]["node_id"], logs[index]["stream"]), []).append(index)
    page = {index: dict(logs[index]) for index in range(offset, last)}
    for stream in streams.values():
        for index, line in zip(stream, known.read_log_lines([logs[index]["message"] for index in stream])):
            if index in page:
                page[index]["message"] = line
    for entry in page.values():
        if "error" in entry:
            entry["error"] = known.read_text(entry["error"])
    return list(page.values())


def _further(logs: list[dict[str, Any]], indices: range, characters: int, start: int) -> int:
    """The last of *indices* that is needed for *characters* more, or *start* without any."""
    reached = start
    for index in indices:
        if characters <= 0:
            break
        characters -= len(logs[index]["message"])
        reached = index
    return reached
