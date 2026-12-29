"""Closing the queue: the run history is closed even when another part fails on the way out."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from bionodulo.execution.queue import RunQueue


class _Cache:
    def __init__(self, raises: bool) -> None:
        self._raises = raises
        self.closed = 0

    def close(self) -> None:
        self.closed += 1
        if self._raises:
            raise RuntimeError("the result cache could not be closed")


class _Executor:
    """Not a WorkflowExecutor, so the queue leaves it alone apart from its cache."""

    def __init__(self, cache: _Cache) -> None:
        self.cache = cache

    async def execute(self, **_: Any) -> dict[str, Any]:
        return {"status": "completed"}


class _Store:
    def __init__(self) -> None:
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


async def _worker(raises: bool) -> None:
    await asyncio.sleep(0.01)
    if raises:
        raise RuntimeError("the queue worker fell over")


def _queue(*, worker_raises: bool, cache_raises: bool) -> tuple[RunQueue, _Store, _Cache]:
    cache = _Cache(cache_raises)
    store = _Store()
    queue = RunQueue(executor=_Executor(cache), max_concurrent=1, store=store)  # type: ignore[arg-type]
    # A worker that has not ended when the app closes: shutdown waits for it,
    # and an exception of the worker arrives on that wait.
    queue._worker_task = asyncio.get_event_loop().create_task(_worker(worker_raises))
    return queue, store, cache


@pytest.mark.asyncio
async def test_the_run_history_is_closed_when_the_worker_raises() -> None:
    queue, store, cache = _queue(worker_raises=True, cache_raises=False)

    await queue.shutdown()

    assert store.closed == 1
    assert cache.closed == 1


@pytest.mark.asyncio
async def test_the_run_history_is_closed_when_the_result_cache_raises() -> None:
    queue, store, cache = _queue(worker_raises=False, cache_raises=True)

    await queue.shutdown()

    assert store.closed == 1
    assert cache.closed == 1


@pytest.mark.asyncio
async def test_the_run_history_is_closed_when_the_worker_and_the_cache_raise() -> None:
    queue, store, cache = _queue(worker_raises=True, cache_raises=True)

    await queue.shutdown()

    assert store.closed == 1
    assert cache.closed == 1
