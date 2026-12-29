"""The events the engine publishes, and how each kind is treated.

The names are declared once in the contract (``RunEventType`` and
``SocketMessageType`` in :mod:`bionodulo.contract.run_events`), because the
editor, the MCP desktop tools, the website and the cloud worker match the same
strings; a value never changes without all of them. Engine code imports the
constants below; this module adds the groupings the engine acts on.

A client reads ``PROTOCOL_VERSION`` from the ``snapshot`` message and from
``GET /api/config`` (``apiVersion``). It rises only when a name or a payload
field that clients read changes meaning; new events and new fields do not
raise it.
"""

from __future__ import annotations

from bionodulo.contract.run_events import NodeScope, RunEventType, SocketMessageType

PROTOCOL_VERSION = 1

# Sent by /ws itself.
CONNECTED = SocketMessageType.CONNECTED.value
SNAPSHOT = SocketMessageType.SNAPSHOT.value
PING = SocketMessageType.PING.value
# Put on a subscriber's queue in place of events it was too slow to take; /ws
# answers it with a fresh snapshot instead of forwarding it.
RESYNC = "resync"

# Run lifecycle from the queue. QUEUE_REQUEUED is only written to the durable
# run-event log (a pending run put back after a restart).
QUEUE_SUBMIT = RunEventType.QUEUE_SUBMIT.value
QUEUE_REQUEUED = RunEventType.QUEUE_REQUEUED.value
QUEUE_START = RunEventType.QUEUE_START.value
QUEUE_FINISH = RunEventType.QUEUE_FINISH.value
QUEUE_ERROR = RunEventType.QUEUE_ERROR.value
QUEUE_CANCEL = RunEventType.QUEUE_CANCEL.value
QUEUE_CLEAR = RunEventType.QUEUE_CLEAR.value
QUEUE_REORDER = RunEventType.QUEUE_REORDER.value
QUEUE_STATE = RunEventType.QUEUE_STATE.value
RUN_SUBMITTED = RunEventType.RUN_SUBMITTED.value

# Run lifecycle from the executor.
RUN_START = RunEventType.RUN_START.value
RUN_COMPLETE = RunEventType.RUN_COMPLETE.value
RUN_CANCELLED = RunEventType.RUN_CANCELLED.value
RUN_ERROR = RunEventType.RUN_ERROR.value

# One node of a run. NODE_FINISHED and NODE_SKIPPED_CANCELLED are only written
# to the durable log; live clients see NODE_COMPLETE and NODE_SKIP for them.
NODE_START = RunEventType.NODE_START.value
NODE_COMPLETE = RunEventType.NODE_COMPLETE.value
NODE_FINISHED = RunEventType.NODE_FINISHED.value
NODE_CACHE_HIT = RunEventType.NODE_CACHE_HIT.value
NODE_ERROR = RunEventType.NODE_ERROR.value
NODE_SKIP = RunEventType.NODE_SKIP.value
NODE_SKIPPED_CANCELLED = RunEventType.NODE_SKIPPED_CANCELLED.value
NODE_BYPASS = RunEventType.NODE_BYPASS.value
NODE_RESUME = RunEventType.NODE_RESUME.value
NODE_RETRY = RunEventType.NODE_RETRY.value
NODE_ESCALATE = RunEventType.NODE_ESCALATE.value
NODE_DOWNLOAD_PROGRESS = RunEventType.NODE_DOWNLOAD_PROGRESS.value

# Every event about one node. Each carries ``scope``, where that node runs:
# in the run's own graph, in the body of a loop, in a branch of a try/catch
# node or inside a subgraph (the workflow of a Sub-Workflow step counts as
# one). An event from anywhere but the run's own graph also carries
# ``scoped_id``, the node's id behind the steps it runs in ("loop@0003/align",
# "guard@try-1/fetch", "sub/align"). A node id alone repeats there, once per
# pass through a body, so whoever counts the steps of a run counts the events
# whose scope is SCOPE_OUTER.
NODE_EVENTS = frozenset({
    NODE_START,
    NODE_COMPLETE,
    NODE_FINISHED,
    NODE_CACHE_HIT,
    NODE_ERROR,
    NODE_SKIP,
    NODE_SKIPPED_CANCELLED,
    NODE_BYPASS,
    NODE_RESUME,
    NODE_RETRY,
    NODE_ESCALATE,
    NODE_DOWNLOAD_PROGRESS,
})
SCOPE_OUTER = NodeScope.OUTER.value
SCOPE_LOOP_BODY = NodeScope.LOOP_BODY.value
SCOPE_TRY_CATCH = NodeScope.TRY_CATCH.value
SCOPE_SUBGRAPH = NodeScope.SUBGRAPH.value

# Output while a run or an installation works.
LOG = RunEventType.LOG.value
PREVIEW = RunEventType.PREVIEW.value
INSTALL_LOG = RunEventType.INSTALL_LOG.value
INSTALL_PROGRESS = RunEventType.INSTALL_PROGRESS.value

# The queue's events that end a run, the ones a client waits for. Every run
# the queue started ends with QUEUE_FINISH (QUEUE_ERROR just before it when the
# run failed, QUEUE_CANCEL before it when it was stopped while running); a
# waiting run ends with QUEUE_CANCEL, or with QUEUE_CLEAR when the whole wait
# list is cleared. The executor's own run events are not in this set: each is
# followed by the queue's end of the same run, and RUN_CANCELLED is sent per
# node that sees the cancellation, before the executor's RUN_COMPLETE.
RUN_TERMINAL_EVENTS = frozenset({QUEUE_FINISH, QUEUE_ERROR, QUEUE_CANCEL, QUEUE_CLEAR})

# A node has reached its final state, live or in the durable log.
NODE_TERMINAL_EVENTS = frozenset({
    NODE_COMPLETE,
    NODE_FINISHED,
    NODE_CACHE_HIT,
    NODE_ERROR,
    NODE_SKIP,
    NODE_SKIPPED_CANCELLED,
    NODE_BYPASS,
})

# What the queue and the executor write to the durable run-event log
# (RunStore.append_event, read back by GET /api/runs/{id}/events).
DURABLE_EVENTS = frozenset({
    QUEUE_SUBMIT,
    QUEUE_REQUEUED,
    QUEUE_START,
    QUEUE_FINISH,
    QUEUE_ERROR,
    NODE_START,
    NODE_FINISHED,
    NODE_CACHE_HIT,
    NODE_ERROR,
    NODE_SKIPPED_CANCELLED,
    NODE_RETRY,
    NODE_ESCALATE,
})

# A client that falls behind may lose these: each is followed by newer output
# of the same kind or by the stored log, and none of them changes run state.
DROPPABLE_EVENTS = frozenset({LOG, PREVIEW, NODE_DOWNLOAD_PROGRESS, INSTALL_LOG})
