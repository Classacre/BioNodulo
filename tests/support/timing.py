"""Timing assertions that hold on a busy machine.

A fixed limit in seconds measures the machine as much as the code: the same
test passes on a quiet laptop and fails when ten other jobs share the CPUs.
What such a test defends against is super-linear growth (a pattern that reads
the rest of the text again from every match), and growth does not depend on
how fast the machine is: an input eight times as long must cost about eight
times as much, where a quadratic operation costs sixty-four times as much.
(Caches make a linear operation read up to about fifteen times as much here.)

The cost is counted in processor time of the calling thread, so time spent
waiting for a CPU does not count. Windows keeps ``time.process_time`` and
``time.thread_time`` in steps of 16 ms, too coarse to compare short runs, so
the thread's cycle counter is read there.
"""

from __future__ import annotations

import faulthandler
import gc
import sys
import time
from collections.abc import Callable
from typing import TypeVar

Input = TypeVar("Input")
Result = TypeVar("Result")

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.GetCurrentThread.restype = wintypes.HANDLE
    _kernel32.QueryThreadCycleTime.argtypes = (wintypes.HANDLE, ctypes.POINTER(ctypes.c_uint64))
    _kernel32.QueryThreadCycleTime.restype = wintypes.BOOL

    def _processor_ticks() -> int:
        ticks = ctypes.c_uint64()
        if not _kernel32.QueryThreadCycleTime(_kernel32.GetCurrentThread(), ctypes.byref(ticks)):
            raise ctypes.WinError(ctypes.get_last_error())
        return ticks.value

    # Cycles; about a millisecond at the clock rates of current processors.
    _FLOOR_TICKS = 3_000_000
else:

    def _processor_ticks() -> int:
        return time.thread_time_ns()

    _FLOOR_TICKS = 1_000_000

# A small run faster than the floor counts as the floor: the large run is then allowed a
# few milliseconds, which no operation that matters here stays under once it is quadratic.

_ATTEMPTS = 5
# An exponential pattern never returns, so it cannot fail an assertion. After this long the
# process is ended with a traceback of where it was.
_HANG_SECONDS = 300
_hang_report_fd: int | None = None


def report_hangs_to(fd: int) -> None:
    """Write the traceback of a hang to ``fd`` instead of the current stderr.

    Pytest redirects file descriptor 2 while a test runs, and what it holds
    back is lost when the process is ended: conftest.py passes a copy of the
    terminal's descriptor, taken before that.
    """
    global _hang_report_fd
    _hang_report_fd = fd


def _run(operation: Callable[[Input], Result], value: Input) -> tuple[int, Result]:
    started = _processor_ticks()
    result = operation(value)
    return _processor_ticks() - started, result


def assert_scales_linearly(
    operation: Callable[[Input], Result],
    make_input: Callable[[int], Input],
    *,
    large: int,
    factor: int = 8,
    slack: float = 3.0,
) -> Result:
    """Fail unless the cost of ``operation`` grows about linearly; return its result for the large input.

    ``make_input(size)`` builds the input, outside the measured region. The operation runs on
    ``make_input(large // factor)`` and ``make_input(large)``: the large run may cost up to
    ``slack`` times the linear prediction of ``factor`` times the small one. The two sizes are
    measured in turn and the cheapest run of each counts, since interference only adds cost.
    """
    assert factor >= 4 and factor > slack, "the sizes are too close to tell linear from quadratic growth"
    small_input, large_input = make_input(large // factor), make_input(large)
    report = sys.stderr if _hang_report_fd is None else _hang_report_fd
    faulthandler.dump_traceback_later(_HANG_SECONDS, exit=True, file=report)
    # A collection triggered by one run walks the whole heap of the test process and would be
    # charged to that run alone.
    collecting = gc.isenabled()
    gc.disable()
    try:
        operation(small_input)  # compile patterns and fill caches before measuring
        small_best = large_best = float("inf")
        for attempt in range(_ATTEMPTS):
            small_best = min(small_best, _run(operation, small_input)[0])
            ticks, result = _run(operation, large_input)
            large_best = min(large_best, ticks)
            growth = large_best / max(small_best, _FLOOR_TICKS)
            # Not after the first pair: one slowed small run would let anything pass. Twice the
            # allowance is no measuring error, and more runs of a quadratic operation take long.
            if attempt and growth <= factor * slack:
                return result
            if attempt and growth > 2 * factor * slack:
                break
    finally:
        if collecting:
            gc.enable()
        faulthandler.cancel_dump_traceback_later()
    raise AssertionError(
        f"the input of size {large} cost {growth:.1f} times the input of size {large // factor}; "
        f"linear growth allows {factor * slack:.0f} times"
    )
