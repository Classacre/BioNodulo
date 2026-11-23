"""Names of the events the engine publishes, and how each kind is treated.

Every event the run queue, the executor, the dependency installer and the API
send to WebSocket clients is named here once, with the value it has always
had: the editor, the MCP desktop tools, the website and the cloud worker match
these strings, so a value never changes without all of them.

A client reads ``PROTOCOL_VERSION`` from the ``snapshot`` message and from
``GET /api/config`` (``apiVersion``). It rises only when a name or a payload
field that clients read changes meaning; new events and new fields do not
raise it.
"""

from __future__ import annotations

PROTOCOL_VERSION = 1

# Sent by /ws itself.
CONNECTED = "connected"
SNAPSHOT = "snapshot"
PING = "ping"
# Put on a subscriber's queue in place of events it was too slow to take; /ws
# answers it with a fresh snapshot instead of forwarding it.
RESYNC = "resync"

# Run lifecycle from the queue. QUEUE_REQUEUED is only written to the durable
# run-event log (a pending run put back after a restart).
QUEUE_SUBMIT = "queue_submit"
QUEUE_REQUEUED = "queue_requeued"
QUEUE_START = "queue_start"
QUEUE_FINISH = "queue_finish"
QUEUE_ERROR = "queue_error"
QUEUE_CANCEL = "queue_cancel"
QUEUE_CLEAR = "queue_clear"
QUEUE_REORDER = "queue_reorder"
QUEUE_STATE = "queue_state"
RUN_SUBMITTED = "execution.run_submitted"

# Run lifecycle from the executor.
RUN_START = "start"
RUN_COMPLETE = "complete"
RUN_CANCELLED = "cancelled"
RUN_ERROR = "error"

# One node of a run. NODE_FINISHED and NODE_SKIPPED_CANCELLED are only written
# to the durable log; live clients see NODE_COMPLETE and NODE_SKIP for them.
NODE_START = "node_start"
NODE_COMPLETE = "node_complete"
NODE_FINISHED = "node_finished"
NODE_CACHE_HIT = "node_cache_hit"
NODE_ERROR = "node_error"
NODE_SKIP = "node_skip"
NODE_SKIPPED_CANCELLED = "node_skipped_cancelled"
NODE_BYPASS = "node_bypass"
NODE_RESUME = "node_resume"
NODE_RETRY = "node_retry"
NODE_ESCALATE = "node_escalate"
NODE_DOWNLOAD_PROGRESS = "node_download_progress"

# Output while a run or an installation works.
LOG = "log"
PREVIEW = "preview"
INSTALL_LOG = "install.log"
INSTALL_PROGRESS = "install.progress"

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
