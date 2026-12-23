"""Checks that blocking work stays off the event loop."""

from __future__ import annotations

import asyncio
import threading


def assert_loop_not_blocked(loop: asyncio.AbstractEventLoop, within: float = 30.0) -> None:
    """Call from the stand-in for a blocking step; fail if that step holds *loop*.

    The loop is asked to set an event and the caller waits for it. Code that runs
    off the loop gets it at once. Code that runs on the loop's own thread can
    never get it, so the outcome does not depend on how busy the machine is;
    ``within`` only bounds how long the failure takes to show.
    """
    served = threading.Event()
    loop.call_soon_threadsafe(served.set)
    if not served.wait(within):
        raise AssertionError("the event loop was blocked while this step ran")
