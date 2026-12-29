"""How many nodes of one run execute at once, and the scheduler that keeps to it."""

from __future__ import annotations

import asyncio
import os
import random
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, TypeVar

from bionodulo.execution.errors import NodeCancelledError
from bionodulo.execution.subprocess_runner import run_subprocess

_Result = TypeVar("_Result")

# How long an inner run that is over its time limit gets to stop by itself,
# with its steps recorded, before it is broken off.
STOP_GRACE_SECONDS = 10.0

# A step sees the stop of its run as well. One that does something about it, as
# a review request that is withdrawn, gets this long before its wait is ended.
WAIT_GRACE_SECONDS = 0.5
_LOOK_AGAIN_SECONDS = 0.1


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
    completion rather than abandoned. After ``"refused"`` only the nodes
    behind that one are never dispatched.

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
                if outcome == "refused":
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


# What goes on when the step that waits for it is broken off: a worker thread,
# a program, a run inside the step. A program and a run are ended by the stop
# itself, and a thread by nobody; it would write into the folder of a run that
# has ended.
_OUTLIVES_ITS_STEP = frozenset(
    function.__code__
    for function in (
        asyncio.to_thread,
        asyncio.subprocess.Process.wait,
        asyncio.subprocess.Process.communicate,
        # How the output of a program is read. A network stream looks the same.
        asyncio.StreamReader.read,
        asyncio.StreamReader.readline,
        asyncio.StreamReader.readuntil,
        asyncio.StreamReader.readexactly,
        run_subprocess,
        run_within,
        drive_node_scheduler,
    )
)


def _waits_in(work: Any) -> list[asyncio.Future[Any]] | None:
    """What to cancel, besides its own task, to end the coroutine *work* where it stands now, outermost first.

    ``None`` when it may not be ended now, because something would go on without it.
    """
    inner: list[asyncio.Future[Any]] = []
    while work is not None:
        code = getattr(work, "cr_code", None) or getattr(work, "gi_code", None)
        if code in _OUTLIVES_ITS_STEP:
            return None
        if code is asyncio.wait_for.__code__:
            # Python 3.11 runs what it waits for in a task of its own, where the chain of
            # coroutines ends, and drops a cancel of the outer task that meets the answer.
            answer = work.cr_frame.f_locals.get("fut")
            if isinstance(answer, asyncio.Future):
                inner.append(answer)
                work = answer.get_coro() if isinstance(answer, asyncio.Task) and not answer.done() else None
                continue
        work = getattr(work, "cr_await", None) or getattr(work, "gi_yieldfrom", None)
    return inner


async def until_stopped(
    work: Coroutine[Any, Any, _Result],
    stop: asyncio.Event,
    *,
    starts_programs: Callable[[], bool],
    name: str,
) -> _Result:
    """The result of *work*, the own work of step *name*; ``NodeCancelledError`` when *stop* ended it.

    Once *stop* is set, work that only waits (for a clock, a file, an answer
    from the network) is broken off, whatever step it belongs to. Work with a
    program, a worker thread or a run of its own is left to end that first;
    *starts_programs* tells of programs that run in tasks beside *work*. A
    thread started in such a task is not seen.

    An error after the stop counts as the stop, so that no retry and no catch
    branch takes it for a failure. A result that *work* reached by itself counts.
    """
    task = asyncio.current_task()
    assert task is not None
    cancelled_before = task.cancelling()
    broken_off = False

    async def break_off() -> None:
        nonlocal broken_off
        await stop.wait()
        await asyncio.sleep(WAIT_GRACE_SECONDS)
        while True:
            # Being cancelled already, it is putting things in order: for somebody else, who
            # ends it, or for an asyncio.timeout of its own, after which it may go on.
            if task.cancelling() > cancelled_before or starts_programs() or (inner := _waits_in(work)) is None:
                # Not at a fixed beat, which a time limit of 0.05 s in the step could keep pace with.
                await asyncio.sleep(_LOOK_AGAIN_SECONDS * random.uniform(0.5, 1))
            elif any(waiting.done() for waiting in inner):
                await asyncio.sleep(0)  # It takes the answer in the next turns of the loop.
            else:
                break
        broken_off = True
        for waiting in (task, *inner):
            waiting.cancel()

    stopped = f"Node '{name}' was stopped with its run"
    watcher = asyncio.create_task(break_off())
    try:
        result = await work
        if broken_off:
            # It went on after it was broken off, and this is what it had by then.
            raise NodeCancelledError(stopped)
        return result
    except asyncio.CancelledError:
        if not broken_off or task.cancelling() > cancelled_before + 1:
            raise  # Somebody else cancelled this task: the loop closes, or the run is broken off.
        raise NodeCancelledError(stopped) from None
    except NodeCancelledError:
        raise
    except Exception as exc:
        if stop.is_set():
            raise NodeCancelledError(stopped) from exc
        raise
    finally:
        watcher.cancel()
        if broken_off:
            task.uncancel()
