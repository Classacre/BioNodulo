"""What the cloud worker reports while it runs a workflow (POST /api/runs/{id}/progress)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import Field

from bionodulo.contract._base import ContractModel, example
from bionodulo.contract.run_events import LogLevel, RunEventType


class RunStatus(StrEnum):
    """The state of a cloud run, as the website stores and answers it."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class LogEntry(ContractModel):
    """One log line in a progress report; the website appends it to the run's log."""

    model_config = example({
        "timestamp": "2026-11-20T09:15:01.002+00:00",
        "level": "INFO",
        "message": "node Quality report started [node:fastqc]",
    })

    timestamp: str
    level: LogLevel
    message: str


class ResourceUsage(ContractModel):
    """What the worker measured. It sends the figures it has; CPU is left out on purpose."""

    model_config = example({"runtimeSeconds": 312.4, "ramGb": 3.21})

    cpuPercent: float | None = None
    ramGb: float | None = None
    ramLimitGb: float | None = None
    runtimeSeconds: float | None = None


class ProgressEvent(ContractModel):
    """An engine event the worker appends to the website's run-event log."""

    model_config = example({
        "seq": 3,
        "type": "node_retry",
        "payload": {"run_id": "f3c1d6a0-2b1e-4c8e-9a51-0d6c2f1e8b7a", "node_id": "fastqc", "attempt": 2},
    })

    seq: int | None = Field(
        default=None, ge=1,
        description="Kept increasing by the worker; a retried report with the same seq is stored once.",
    )
    type: RunEventType
    payload: dict[str, Any] = Field(default_factory=dict)


class ProgressUpdate(ContractModel):
    """One progress report of the cloud worker; every field but ``status`` is optional."""

    model_config = example({
        "status": "running",
        "progressPercent": 50.0,
        "nodeId": "fastqc",
        "nodeName": "Quality report",
        "currentStep": "running Quality report",
        "logs": [{
            "timestamp": "2026-11-20T09:15:01.002+00:00",
            "level": "INFO",
            "message": "node Quality report started [node:fastqc]",
        }],
        "resources": None,
        "timestamp": "2026-11-20T09:15:01.010+00:00",
    })

    status: RunStatus = Field(description="The worker sends running, completed, failed or interrupted.")
    progressPercent: float | None = Field(default=None, ge=0, le=100)
    nodeId: str | None = None
    nodeName: str | None = None
    currentStep: str | None = None
    logs: list[LogEntry] | None = None
    resources: ResourceUsage | None = None
    outputLocation: str | None = Field(default=None, description="The run's output prefix; sent with completed.")
    errorMessage: str | None = Field(default=None, description="Sent with failed and interrupted.")
    timestamp: str | None = None
    events: list[ProgressEvent] | None = None
