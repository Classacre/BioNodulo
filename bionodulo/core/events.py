"""Fan-out of server events to the WebSocket clients.

Each client subscribes and reads its own bounded queue. ``publish`` is
synchronous and may be called from any thread: on the event loop that owns
the queues it delivers at once, from anywhere else it hands the event to that
loop (node bodies run on worker threads, some inside a private event loop).

A client that does not keep up loses output first: when its queue is full the
oldest droppable event (a log line, a preview, a progress tick) makes room.
When nothing in the backlog may be dropped, the backlog is discarded and a
single ``resync`` event takes its place, so the client is told to reload the
state rather than silently miss the end of a run.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any

from bionodulo.execution.events import DROPPABLE_EVENTS, RESYNC

SUBSCRIBER_QUEUE_SIZE = 1000


@dataclass
class Event:
    """One published event as a subscriber receives it."""

    type: str
    data: dict[str, Any] = field(default_factory=dict)
    source: str = ""
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))


class EventQueue(asyncio.Queue[Event]):
    """A subscriber's queue, with the overflow rule of the hub."""

    def offer(self, event: Event) -> None:
        if self.full() and not self._drop_oldest_droppable():
            self._discard_backlog()
            self.put_nowait(Event(type=RESYNC))
        self.put_nowait(event)

    def _drop_oldest_droppable(self) -> bool:
        backlog = self._queue  # type: ignore[attr-defined]
        for index, queued in enumerate(backlog):
            if queued.type in DROPPABLE_EVENTS:
                del backlog[index]
                return True
        return False

    def _discard_backlog(self) -> None:
        while not self.empty():
            self.get_nowait()


class EventHub:
    """Delivers each published event to every subscriber's queue."""

    def __init__(self, queue_size: int = SUBSCRIBER_QUEUE_SIZE) -> None:
        # Room for the resync marker and the event that overflowed.
        self._queue_size = max(2, queue_size)
        self._queues: set[EventQueue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def subscribe(self) -> EventQueue:
        """A new queue that receives every event published from now on.

        Called on the event loop that serves the subscriber, which becomes the
        loop events are delivered on.
        """
        self._loop = asyncio.get_running_loop()
        queue = EventQueue(maxsize=self._queue_size)
        self._queues.add(queue)
        return queue

    def unsubscribe(self, queue: EventQueue) -> None:
        self._queues.discard(queue)

    def publish(self, event_type: str, data: dict[str, Any], source: str = "") -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return  # nobody has subscribed yet
        event = Event(type=event_type, data=data, source=source)
        try:
            on_owner_loop = asyncio.get_running_loop() is loop
        except RuntimeError:
            on_owner_loop = False
        if on_owner_loop:
            self._deliver(event)
        else:
            try:
                loop.call_soon_threadsafe(self._deliver, event)
            except RuntimeError:
                pass  # the loop closed in the meantime: the app is shutting down

    def _deliver(self, event: Event) -> None:
        for queue in tuple(self._queues):
            queue.offer(event)
