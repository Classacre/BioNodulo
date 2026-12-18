"""Names and shapes of the events a run produces.

The engine publishes these names on its WebSocket (``/ws``) and writes some of
them to the run-event log (``GET /api/runs/{id}/events``); the cloud worker
forwards them to the website, which keeps them in its own run-event log. The
names never change meaning without a new ``PROTOCOL_VERSION`` in
``bionodulo.execution.events``, which also holds the groupings (which events
end a run, which are durable, which a slow client may lose).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import Field

from bionodulo.contract._base import ContractModel, OpenModel, example


class RunEventType(StrEnum):
    """Every event name the run queue, the executor and the environment installer publish."""

    # Run lifecycle from the queue. QUEUE_REQUEUED is written to the durable
    # log only: a pending run put back after a restart.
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

    # One node of a run. NODE_FINISHED and NODE_SKIPPED_CANCELLED are written
    # to the durable log only; live clients see NODE_COMPLETE and NODE_SKIP.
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

    # Output while a run or an environment installation works.
    LOG = "log"
    PREVIEW = "preview"
    INSTALL_LOG = "install.log"
    INSTALL_PROGRESS = "install.progress"


class NodeScope(StrEnum):
    """Where the node of a node event runs.

    Only ``outer`` nodes are steps of the run's own graph, the ones a
    progress count is made of. A node in the body of a loop or in a branch
    of a try/catch node is run by that node, once per pass, and a node inside
    a subgraph belongs to the subgraph's step.
    """

    OUTER = "outer"
    LOOP_BODY = "loop_body"
    TRY_CATCH = "try_catch"
    SUBGRAPH = "subgraph"


class LogLevel(StrEnum):
    """Level of a log line the worker reports."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARN = "WARN"
    ERROR = "ERROR"


class SocketMessageType(StrEnum):
    """Messages ``/ws`` sends by itself, next to the run events."""

    CONNECTED = "connected"
    SNAPSHOT = "snapshot"
    PING = "ping"


class RunEvent(ContractModel):
    """One row of a cloud run's event log (GET /api/runs/{id}/events).

    ``type`` is a ``RunEventType`` forwarded by the worker, or an event the
    website writes itself (``run_submission_context`` at sequence 0).
    """

    model_config = example({
        "seq": 4,
        "type": "node_error",
        "payload": {"run_id": "f3c1d6a0-2b1e-4c8e-9a51-0d6c2f1e8b7a", "node_id": "fastqc",
                    "node_name": "Quality report", "error": "FastQC exited with status 2"},
        "createdAt": "2026-11-20T09:15:02.418Z",
    })

    seq: int = Field(ge=0)
    type: str
    payload: Any
    createdAt: str


class NodeEventPayload(OpenModel):
    """Payload of a node event in a cloud run's event log: the engine's fields plus the node's name."""

    model_config = example({
        "run_id": "f3c1d6a0-2b1e-4c8e-9a51-0d6c2f1e8b7a",
        "node_id": "fastqc",
        "node_name": "Quality report",
        "node_type": "fastqc",
    })

    node_id: str
    node_name: str | None = Field(default=None, description="The node's title in the workflow, added by the worker.")
    scope: NodeScope | None = Field(
        default=None,
        description="Where the node runs; absent in events of engines that do not say. Count progress from outer only.",
    )
    scoped_id: str | None = Field(
        default=None,
        description=(
            "The node's place when it does not run in the run's own graph: the steps around it and its id, "
            "joined by '/', a loop pass as <loop id>@<pass number> and a try/catch branch as <id>@try-<attempt> "
            "or <id>@catch (for example 'loop@0003/align')."
        ),
    )


class LogLine(ContractModel):
    """One line of a log batch."""

    model_config = example({
        "ts": "2026-11-20T09:15:01.002Z",
        "level": "INFO",
        "message": "Started analysis of reads.fastq.gz",
        "node_id": "fastqc",
    })

    ts: str
    level: LogLevel
    message: str
    node_id: str | None = None


class LogBatchPayload(ContractModel):
    """Payload of a ``log`` event in a cloud run's event log: a bounded batch of lines."""

    model_config = example({"lines": [{
        "ts": "2026-11-20T09:15:01.002Z",
        "level": "INFO",
        "message": "Started analysis of reads.fastq.gz",
        "node_id": "fastqc",
    }]})

    lines: list[LogLine]
