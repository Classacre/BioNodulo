"""How many nodes of one run execute at once, and the scheduler that keeps to it."""

from __future__ import annotations

import asyncio
import os
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

_Result = TypeVar("_Result")

# How long an inner run that is over its time limit gets to stop by itself,
# with its steps recorded, before it is broken off.
STOP_GRACE_SECONDS = 10.0


def detected_vcpus() -> int:
    """Best-effort count of usable vCPUs on this machine.

    In containers/cgroups, os.cpu_count() reports the host's total;
    reading the cgroup quota is the reliable signal there. On a
    full VM, os.cpu_count() is correct.
    """
    count = os.cpu_count() or 1
    # cgroup v2 (most modern containers): "<quota> <period>" or "max <period>"
    try:
        with open("/sys/fs/cgroup/cpu.max", encoding="ascii") as handle:
            fields = handle.read().split()
        quota = int(fields[0])
        period = int(fields[1])
        if quota > 0 and period > 0:
            count = min(count, max(1, quota // period))
    except (OSError, ValueError, IndexError):
        pass
    # cgroup v1 (older containers)
    if count > 1:
        try:
            with open("/sys/fs/cgroup/cpu/cpu.cfs_quota_us", encoding="ascii") as handle:
                quota = int(handle.read())
            with open("/sys/fs/cgroup/cpu/cpu.cfs_period_us", encoding="ascii") as handle:
                period = int(handle.read())
            if quota > 0 and period > 0:
                count = min(count, max(1, quota // period))
        except (OSError, ValueError):
            pass
    return max(1, count)


def max_parallel_nodes(settings: Any) -> int:
    """Maximum number of nodes to execute concurrently within one run.

    Priority order:
      1. ``BIONODULO_MAX_WORKERS`` env var (explicit override — the
         dispatch/website sets this to match the provisioned VM size)
      2. ``settings.execution.max_workers`` (user configuration)
      3. Auto-detected vCPU count (universal default: use what you pay for)

    Independent branches of the DAG run in parallel up to this bound; set
    to 1 to recover fully serial execution.
    """
    env = os.environ.get("BIONODULO_MAX_WORKERS", "").strip()
    if env:
        try:
            return max(1, int(env))
        except (TypeError, ValueError):
            pass
    execution = getattr(settings, "execution", None) if settings is not None else None
    raw = getattr(execution, "max_workers", None) if execution is not None else None
    if raw is not None:
        try:
            return max(1, int(raw))
        except (TypeError, ValueError):
            pass
    # Universal default: scale with detected vCPUs so the engine uses
    # what the user is paying for. Cloud VMs report their size correctly;
    # local dev machines get their core count too.
    return detected_vcpus()


async def drive_node_scheduler(
    *,
    execution_order: list[str],
    upstream_of: dict[str, list[str]],
    downstream_of: dict[str, list[str]],
    run_node: Callable[[int, str], Any],
    cancel_event: asyncio.Event,
    max_parallel: int,
) -> None:
    """Execute nodes with bounded concurrency while honouring the DAG.

    A node is dispatched only once every one of its predecessors has finished
    processing, so the per-node body still sees complete upstream state.
    Independent branches run concurrently up to ``max_parallel``. When
    ``run_node`` returns ``"stop"`` (a blocking failure or cancellation) no
    further nodes are dispatched; already in-flight nodes are awaited to
    completion rather than abandoned.

    An error in ``run_node`` stops the dispatching in the same way and
    reaches the caller after the nodes already running have finished: none of
    them writes into the folder of a run that has ended. When the task that
    awaits this function is itself cancelled, ``cancel_event`` is set and the
    nodes' tasks are cancelled and awaited before the cancellation goes on.
    """
    idx_of = {node_id: i for i, node_id in enumerate(execution_order)}
    indegree = {
        node_id: len(set(upstream_of.get(node_id, ())))
        for node_id in execution_order
    }
    successors = {
        node_id: list(dict.fromkeys(downstream_of.get(node_id, ())))
        for node_id in execution_order
    }
    ready: deque[str] = deque(
        node_id for node_id in execution_order if indegree.get(node_id, 0) == 0
    )
    sem = asyncio.Semaphore(max(1, max_parallel))
    stop = False
    error: BaseException | None = None

    async def _guarded(node_id: str) -> tuple[str, str]:
        async with sem:
            if stop or cancel_event.is_set():
                return ("stop", node_id)
            outcome = await run_node(idx_of[node_id], node_id)
            return (outcome, node_id)

    pending: set[asyncio.Task[tuple[str, str]]] = set()
    try:
        while True:
            while ready and not stop:
                pending.add(asyncio.create_task(_guarded(ready.popleft())))
            if not pending:
                break
            finished, pending = await asyncio.wait(
                pending, return_when=asyncio.FIRST_COMPLETED
            )
            for task in finished:
                try:
                    outcome, node_id = task.result()
                except BaseException as exc:
                    if error is None:
                        error = exc
                    stop = True
                    continue
                if outcome == "stop":
                    stop = True
                    continue
                for succ in successors.get(node_id, ()):  # newly satisfiable nodes
                    indegree[succ] -= 1
                    if indegree[succ] == 0:
                        ready.append(succ)
            if stop:
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                break
    except asyncio.CancelledError:
        # asyncio.wait leaves the tasks it waits for running. The event also
        # reaches a node body in a worker thread, which no task cancel stops.
        cancel_event.set()
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        raise
    if error is not None:
        raise error


class _OwnCancelEvent(asyncio.Event):
    """The cancel event of a run inside a step. It is set by itself, and whenever the one of the run around it is."""

    def __init__(self, outer: asyncio.Event | None) -> None:
        super().__init__()
        self._outer = outer

    def is_set(self) -> bool:
        # Asked at once and not when follow() has had its turn: no step may start after a Stop.
        return super().is_set() or (self._outer is not None and self._outer.is_set())

    async def follow(self) -> None:
        """Wake whoever waits for this event when the outer one is set."""
        if self._outer is not None:
            await self._outer.wait()
            self.set()


async def run_within(
    seconds: float, outer: asyncio.Event | None, start: Callable[[asyncio.Event], Awaitable[_Result]]
) -> _Result | None:
    """The result of the run *start* begins, a run of its own inside a step; None when it took more than *seconds*.

    *start* is given a cancel event for that run alone. It is set when *outer*
    is, the event of the run around it, and when the time is up; *outer* is
    never set here, so a run that takes too long is a failure of its step and
    ends nothing else.
    """
    own = _OwnCancelEvent(outer)
    follower = asyncio.ensure_future(own.follow())
    run = asyncio.ensure_future(start(own))
    try:
        finished, _ = await asyncio.wait({run}, timeout=seconds)
        if finished:
            return run.result()
        own.set()
        # Its tools are stopped by the event. A body in a worker thread cannot
        # be, and is not waited for: the run is broken off then.
        await asyncio.wait({run}, timeout=STOP_GRACE_SECONDS)
        return None
    finally:
        follower.cancel()
        if not run.done():
            run.cancel()
        await asyncio.gather(run, follower, return_exceptions=True)
