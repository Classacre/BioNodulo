"""The website's API as the editor, the desktop app and the MCP clients use it.

Each model is what the website answers today. A field no client reads is
optional, so a website that stops sending it does not break the contract.
``CLOUD_API`` names, per route, the body a client sends and the answer it gets.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Generic, Literal, TypeVar

from pydantic import Field

from bionodulo.contract._base import ContractModel, example
from bionodulo.contract.progress import RunStatus
from bionodulo.contract.run_events import RunEvent
from bionodulo.contract.workflow import Workflow

T = TypeVar("T")

_UUID = "0b3c8f4e-6a2d-4f1b-9c7e-2d5a8e1f6b30"
_TEAM = "7f1e2d3c-4b5a-4968-8776-655443322110"
_RUN = "f3c1d6a0-2b1e-4c8e-9a51-0d6c2f1e8b7a"
_WHEN = "2026-11-20T09:14:31.512Z"
_WORKFLOW_DEFINITION = {
    "version": "2.0",
    "app": "bionodulo",
    "nodes": [{"id": "fastqc", "type": "fastqc", "position": [320, 80], "params": {}}],
    "edges": [],
}


class ApiEnvelope(ContractModel, Generic[T]):
    """How most website routes answer: ``data`` on success, ``error`` on failure.

    GET /api/runs/{id}, GET /api/billing/credits and POST /api/billing/estimate
    answer their object bare instead, and ``{"error": ...}`` on failure.
    """

    success: bool
    data: T | None = None
    error: str | None = None
    code: str | None = Field(default=None, description="A failure's machine-readable reason, when the route names one.")
    details: Any = Field(default=None, description="A failure's structured detail (POST /api/runs: the preflight verdict).")
    issues: list[dict[str, Any]] | None = Field(
        default=None, description="A body that failed its schema: one entry per problem (400 only).",
    )


class MeTeam(ContractModel):
    """The team a website request acts for."""

    model_config = example({"id": _TEAM, "name": "Genomics Lab", "clerkOrgId": "org_2abc"})

    id: str
    name: str
    clerkOrgId: str | None = None


class Me(ContractModel):
    """The signed-in user (GET /api/me)."""

    model_config = example({
        "id": "5e4d3c2b-1a09-4877-8665-544332211009",
        "clerkUserId": "user_2xyz",
        "name": "Ada Lovelace",
        "email": "ada@example.org",
        "team": {"id": _TEAM, "name": "Genomics Lab", "clerkOrgId": "org_2abc"},
    })

    id: str = Field(description="The website's user id.")
    clerkUserId: str | None = None
    name: str | None
    email: str | None
    team: MeTeam


class WorkflowSummary(ContractModel):
    """A saved workflow in the team's list, without its definition (GET /api/workflows)."""

    model_config = example({
        "id": _UUID, "name": "Read quality", "description": None, "version": 1,
        "createdAt": _WHEN, "updatedAt": _WHEN,
    })

    id: str
    name: str
    description: str | None
    updatedAt: str
    version: int | None = None
    createdAt: str | None = None


class WorkflowRow(ContractModel):
    """A saved workflow with its definition (GET /api/workflows/{id}; POST /api/workflows answers it too)."""

    model_config = example({
        "id": _UUID, "teamId": _TEAM, "name": "Read quality", "description": None,
        "definition": _WORKFLOW_DEFINITION, "isPublic": False, "tags": [], "version": 1, "createdBy": None,
        "createdAt": _WHEN, "updatedAt": _WHEN,
    })

    id: str
    name: str
    description: str | None
    definition: Workflow
    updatedAt: str = Field(description="The row's revision: name it as expectedUpdatedAt to refuse a lost update.")
    createdAt: str | None = None
    teamId: str | None = None
    isPublic: bool | None = None
    tags: list[str] | None = None
    version: int | None = None
    createdBy: str | None = None


class WorkflowCreate(ContractModel):
    """Body of POST /api/workflows."""

    model_config = example({
        "name": "Read quality",
        "clientRequestId": "9b2f6c1e-3d4a-4b5c-8d6e-7f8091a2b3c4",
        "expectedUserId": "5e4d3c2b-1a09-4877-8665-544332211009",
        "expectedTeamId": _TEAM,
        "definition": _WORKFLOW_DEFINITION,
    })

    name: str
    description: str | None = None
    clientRequestId: str | None = Field(
        default=None, description="A UUID: sending it again answers the row it created instead of a second one.",
    )
    expectedUserId: str | None = None
    expectedTeamId: str | None = None
    definition: Workflow | None = None


class WorkflowWrite(ContractModel):
    """Body of PUT /api/workflows/{id}."""

    model_config = example({
        "name": "Read quality",
        "description": None,
        "definition": _WORKFLOW_DEFINITION,
        "expectedUpdatedAt": _WHEN,
        "expectedUserId": "5e4d3c2b-1a09-4877-8665-544332211009",
        "expectedTeamId": _TEAM,
    })

    name: str | None = None
    description: str | None = None
    definition: Workflow | None = None
    takenByOthers: bool | None = Field(
        default=None,
        description="Somebody else in a live session took steps or links of the saved workflow away, "
        "and this save would lose them: the state it replaces is worth a version sooner than usual.",
    )
    expectedUpdatedAt: str | None = Field(
        default=None, description="Refuse the write (409) when the row is no longer at this revision.",
    )
    expectedUserId: str | None = None
    expectedTeamId: str | None = None


class WorkflowSaved(ContractModel):
    """Answer of PUT /api/workflows/{id}: the saved row without its definition."""

    model_config = example({"id": _UUID, "name": "Read quality", "description": None, "updatedAt": _WHEN, "version": 1})

    id: str
    name: str
    description: str | None
    updatedAt: str
    version: int | None = None


_VERSION = {
    "id": "5c2f7a19-8e4d-4b63-a1f0-93d7c6e2b84a", "name": "Before the new filter", "automatic": False,
    "savedAt": _WHEN, "savedBy": "Ada", "nodeCount": 12, "edgeCount": 14,
}


class WorkflowVersion(ContractModel):
    """An earlier state of a saved workflow, without its definition (GET /api/workflows/{id}/versions, newest first)."""

    model_config = example(_VERSION)

    id: str
    name: str | None = Field(description="What a person called it; null for one that was made by itself.")
    automatic: bool = Field(description="Made by itself, also when a person gave it a name later.")
    savedAt: str = Field(description="When the workflow was like this.")
    savedBy: str | None = Field(description="The name of the person whose state it is; null when it is not known.")
    nodeCount: int
    edgeCount: int


class WorkflowVersionContent(WorkflowVersion):
    """One version with its definition (GET /api/workflows/{id}/versions/{versionId})."""

    model_config = example({**_VERSION, "definition": _WORKFLOW_DEFINITION})

    definition: Workflow


class WorkflowVersionSave(ContractModel):
    """Body of POST /api/workflows/{id}/versions: keep the saved workflow as it is now under a name."""

    model_config = example({
        "name": "Before the new filter",
        "expectedUpdatedAt": _WHEN,
        "expectedUserId": "5e4d3c2b-1a09-4877-8665-544332211009",
        "expectedTeamId": _TEAM,
    })

    name: str
    expectedUpdatedAt: str | None = Field(
        default=None, description="Refuse (409) when the row is no longer at this revision.",
    )
    expectedUserId: str | None = None
    expectedTeamId: str | None = None


class WorkflowVersionRename(ContractModel):
    """Body of PUT /api/workflows/{id}/versions/{versionId}."""

    model_config = example({
        "name": "Before the new filter",
        "expectedUserId": "5e4d3c2b-1a09-4877-8665-544332211009",
        "expectedTeamId": _TEAM,
    })

    name: str
    expectedUserId: str | None = None
    expectedTeamId: str | None = None


class WorkflowVersionRestore(ContractModel):
    """Body of POST /api/workflows/{id}/versions/{versionId}/restore, which answers the workflow as it is then."""

    model_config = example({
        "expectedUpdatedAt": _WHEN,
        "expectedUserId": "5e4d3c2b-1a09-4877-8665-544332211009",
        "expectedTeamId": _TEAM,
    })

    expectedUpdatedAt: str | None = Field(
        default=None, description="Refuse (409) when the row is no longer at this revision.",
    )
    expectedUserId: str | None = None
    expectedTeamId: str | None = None


class ComputeSize(ContractModel):
    """A custom machine size."""

    model_config = example({"vcpu": 4, "ramGb": 16})

    vcpu: float = Field(gt=0)
    ramGb: float = Field(gt=0)


class RunCompute(ContractModel):
    """The machine a cloud run asks for (POST /api/billing/estimate takes it as its body)."""

    model_config = example({"resourceProfile": "gpu", "customVcpu": 8, "customMemoryGb": 64, "gpuCount": 1})

    resourceProfile: str | None = Field(default=None, description=(
        "\"gpu\" for an A10 worker; a retired CPU name runs as a fixed size (vCPU / GB RAM): micro 1/4, small 2/16, "
        "medium 8/64, large 16/128, xlarge 32/256, extreme 64/1024. With no name and no size, the size of small."
    ))
    compute: ComputeSize | None = None
    customVcpu: float | None = Field(default=None, description="Same as compute.vcpu (the GPU profile's sizing).")
    customMemoryGb: float | None = Field(default=None, description="Same as compute.ramGb.")
    gpuCount: int | None = Field(default=None, ge=1, le=4, description="GPU profile only.")


class RunInputArtifact(ContractModel):
    """An uploaded file or folder a cloud run reads."""

    model_config = example({"uploadKey": f"uploads/{_TEAM}/9f8e7d6c__reads.fastq.gz", "kind": "file"})

    uploadKey: str
    kind: Literal["file", "directory"]


class RunInputs(ContractModel):
    """The uploads a cloud run reads, by the exact text the workflow holds for them."""

    model_config = example({"artifacts": {
        "data/reads.fastq.gz": {"uploadKey": f"uploads/{_TEAM}/9f8e7d6c__reads.fastq.gz", "kind": "file"},
    }})

    artifacts: dict[str, RunInputArtifact] | None = None


class RunSubmit(RunCompute):
    """Body of POST /api/runs."""

    model_config = example({
        "workflowId": _UUID,
        "expectedWorkflowUpdatedAt": _WHEN,
        "resourceProfile": "small",
        "inputs": {"artifacts": {
            "data/reads.fastq.gz": {"uploadKey": f"uploads/{_TEAM}/9f8e7d6c__reads.fastq.gz", "kind": "file"},
        }},
        "parameters": {"sample": "S1"},
    })

    workflowId: str
    expectedWorkflowUpdatedAt: str | None = Field(
        default=None, description="Refuse the run (409) when the workflow is no longer at this revision.",
    )
    inputs: RunInputs | None = None
    parameters: dict[str, Any] | None = None


class RunSubmitted(ContractModel):
    """Answer of POST /api/runs."""

    model_config = example({"runId": _RUN, "status": "queued"})

    runId: str
    status: RunStatus


class RunCancelled(ContractModel):
    """Answer of POST /api/runs/{id}/cancel."""

    model_config = example({"runId": _RUN, "status": "cancelled"})

    runId: str
    status: Literal["cancelled"]


class RunSubmissionContext(ContractModel):
    """What the website recorded about the workflow when the run was submitted."""

    model_config = example({"schemaVersion": 1, "workflowName": "Read quality", "executionNodeIds": ["reads", "fastqc"]})

    schemaVersion: Literal[1]
    workflowName: str | None
    executionNodeIds: list[str] | None = Field(description="null for a run older than this record.")


class RunSnapshot(ContractModel):
    """A cloud run and its log (GET /api/runs/{id}, answered bare).

    ``?logsFrom=N`` answers the log text after offset N (JavaScript string
    length); ``logsReset`` then says the text is the whole log. ``?logs=none``
    leaves ``logs`` out.
    """

    model_config = example({
        "id": _RUN,
        "workflowId": _UUID,
        "workflowContext": {"schemaVersion": 1, "workflowName": "Read quality", "executionNodeIds": ["reads", "fastqc"]},
        "status": "running",
        "logs": "[2026-11-20T09:15:01.002+00:00] INFO: node Quality report started [node:fastqc]",
        "logsLength": 76,
        "mine": True,
        "errorMessage": None,
        "outputLocation": None,
        "durationMs": None,
        "creditsUsed": None,
        "createdAt": _WHEN,
        "completedAt": None,
    })

    id: str
    workflowId: str | None
    workflowContext: RunSubmissionContext | None
    status: RunStatus
    logs: str | None = None
    logsReset: Literal[True] | None = None
    logsLength: int = Field(ge=0, description="Length of the whole stored log: the next logsFrom.")
    mine: bool = Field(description="The caller submitted this run.")
    errorMessage: str | None
    outputLocation: str | None
    durationMs: int | None
    creditsUsed: int | None
    createdAt: str | None
    completedAt: str | None


class RunSummary(ContractModel):
    """A cloud run in the team's list (GET /api/runs?view=summary)."""

    model_config = example({
        "id": _RUN, "workflowId": _UUID, "workflowName": "Read quality", "status": "completed",
        "createdAt": _WHEN, "startedAt": _WHEN, "completedAt": "2026-11-20T09:20:12.007Z",
        "durationMs": 340495, "creditsUsed": 3, "mine": True,
    })

    id: str
    workflowId: str | None
    workflowName: str | None
    status: RunStatus
    createdAt: str | None
    startedAt: str | None
    completedAt: str | None
    durationMs: int | None
    creditsUsed: int | None
    mine: bool


class RunOutput(ContractModel):
    """A verified output file of a completed cloud run, with a short-lived download URL."""

    model_config = example({
        "key": f"{_TEAM}/{_RUN}/fastqc/reads_fastqc.html",
        "name": "fastqc/reads_fastqc.html",
        "size": 612034,
        "sha256": "3a7bd3e2360a3d29eea436fcfb7e44c735d117c42d1c1835420b6b9942dd4f1b",
        "contentType": "text/html",
        "url": "https://storage.example.org/outputs/reads_fastqc.html?X-Amz-Signature=example",
    })

    key: str
    name: str
    size: int
    sha256: str
    contentType: str
    url: str


class RunOutputs(ContractModel):
    """Answer of GET /api/runs/{id}/outputs."""

    model_config = example({"outputs": [{
        "key": f"{_TEAM}/{_RUN}/fastqc/reads_fastqc.html",
        "name": "fastqc/reads_fastqc.html",
        "size": 612034,
        "sha256": "3a7bd3e2360a3d29eea436fcfb7e44c735d117c42d1c1835420b6b9942dd4f1b",
        "contentType": "text/html",
        "url": "https://storage.example.org/outputs/reads_fastqc.html?X-Amz-Signature=example",
    }]})

    outputs: list[RunOutput]


class RunEventPage(ContractModel):
    """Answer of GET /api/runs/{id}/events?after_seq=N&limit=K, in seq order."""

    model_config = example({"events": [{
        "seq": 4, "type": "node_error",
        "payload": {"run_id": _RUN, "node_id": "fastqc", "error": "FastQC exited with status 2"},
        "createdAt": "2026-11-20T09:15:02.418Z",
    }]})

    events: list[RunEvent]
    nextAfterSeq: int | None = Field(default=None, description="The after_seq that continues after this page.")
    truncated: bool | None = Field(
        default=None, description="True when a stored event follows this page: continue from nextAfterSeq.",
    )


class CloudFile(ContractModel):
    """A stored file of the team: an upload or a run output."""

    model_config = example({
        "key": f"uploads/{_TEAM}/9f8e7d6c__reads.fastq.gz",
        "name": "reads.fastq.gz",
        "size": 104857600,
        "updatedAt": _WHEN,
        "url": "https://storage.example.org/uploads/reads.fastq.gz?X-Amz-Signature=example",
        "source": "upload",
        "runId": None,
    })

    key: str
    name: str
    size: int
    updatedAt: str
    url: str | None = Field(default=None, description="A presigned GET; absent when the list was asked with presign=0.")
    source: Literal["upload", "output"]
    runId: str | None
    verificationPending: bool | None = Field(
        default=None, description="An upload whose bytes were not confirmed yet (POST /api/files/complete).",
    )


class CloudFilePage(ApiEnvelope[list[CloudFile]]):
    """Answer of GET /api/files: one page; follow ``nextCursor`` while ``truncated``."""

    model_config = example({
        "success": True,
        "data": [{
            "key": f"uploads/{_TEAM}/9f8e7d6c__reads.fastq.gz",
            "name": "reads.fastq.gz",
            "size": 104857600,
            "updatedAt": _WHEN,
            "source": "upload",
            "runId": None,
        }],
        "truncated": False,
        "nextCursor": None,
    })

    truncated: bool | None = None
    nextCursor: str | None = None


class PresignRequest(ContractModel):
    """Body of POST /api/files/presign."""

    model_config = example({"filename": "reads.fastq.gz", "contentType": "application/gzip", "size": 104857600})

    filename: str
    contentType: str | None = None
    size: int = Field(ge=0)


class PresignResponse(ContractModel):
    """Answer of POST /api/files/presign: PUT the bytes to ``url``, then confirm the key."""

    model_config = example({
        "url": "https://storage.example.org/uploads/reads.fastq.gz?X-Amz-Signature=example",
        "key": f"uploads/{_TEAM}/9f8e7d6c__reads.fastq.gz",
        "method": "PUT",
    })

    url: str
    key: str
    method: Literal["PUT"]


class UploadKey(ContractModel):
    """Body and answer of POST /api/files/complete: the upload whose bytes are in place."""

    model_config = example({"key": f"uploads/{_TEAM}/9f8e7d6c__reads.fastq.gz"})

    key: str


class UploadKeyList(ContractModel):
    """Body and answer of POST /api/files/verify: the body names upload keys; the answer holds those of them that are verified uploads of the team the caller may run, in the order asked."""

    model_config = example({"keys": [
        f"uploads/{_TEAM}/9f8e7d6c__reads_R1.fastq.gz",
        f"uploads/{_TEAM}/3b2a1c0d__reads_R2.fastq.gz",
    ]})

    keys: list[str] = Field(max_length=256)


class AssistantModel(ContractModel):
    """A model the hosted assistant can be asked for by its id."""

    model_config = example({
        "id": "bionodulo-private-claude-sonnet", "name": "Claude Sonnet 5.5", "maker": "Anthropic", "creditsPerAnswer": 15,
    })

    id: str
    name: str
    #: The company that made it. It is not the one that runs it, and gets nothing of a question.
    maker: str
    #: What a usual answer costs, for the person choosing; what is charged is the real cost.
    creditsPerAnswer: int


class AssistantService(ContractModel):
    """Who answers the hosted assistant for this caller.

    ``private``: models that run where nothing is stored, paid with credits. Otherwise free services, which may keep
    what they get. ``models`` is empty then; the first one is used when a request names none.
    """

    model_config = example({
        "private": True,
        "models": [{"id": "bionodulo-private-claude-sonnet", "name": "Claude Sonnet 5.5", "maker": "Anthropic", "creditsPerAnswer": 15}],
    })

    private: bool
    models: list[AssistantModel]


class Credits(ContractModel):
    """The team's credit balance (GET /api/billing/credits, answered bare)."""

    model_config = example({
        "monthlyCredits": 1000, "usedCredits": 120, "remaining": 880, "percentUsed": 12.0,
        "plan": "starter", "aiAnalysisQuota": 50, "aiAnalysisUsed": 3,
        "assistant": {
            "private": True,
            "models": [{"id": "bionodulo-private-claude-sonnet", "name": "Claude Sonnet 5.5", "maker": "Anthropic", "creditsPerAnswer": 15}],
        },
    })

    remaining: int
    monthlyCredits: int
    usedCredits: int
    plan: str
    percentUsed: float | None = None
    aiAnalysisQuota: int | None = None
    aiAnalysisUsed: int | None = None
    assistant: AssistantService | None = None


class ComputeCaps(ContractModel):
    """The largest machine the team's plan allows."""

    model_config = example({
        "maxRamGb": 64, "maxVcpu": 16, "allowsCustom": True, "allowedProfiles": ["micro", "small", "medium", "gpu"],
    })

    maxRamGb: float
    maxVcpu: float
    allowsCustom: bool
    allowedProfiles: list[str]


class GpuRates(ContractModel):
    """What a GPU worker costs on top of its machine, and the sizes it may have."""

    model_config = example({
        "creditPerSecondPerGpu": 0.025, "minVcpu": 4, "maxVcpu": 64, "minRamGb": 16, "maxRamGb": 256, "maxGpuCount": 4,
    })

    creditPerSecondPerGpu: float
    minVcpu: float
    maxVcpu: float
    minRamGb: float
    maxRamGb: float
    maxGpuCount: int


class ComputeRates(ContractModel):
    """The rates every price is computed from.

    A machine costs max(vCPU * creditPerVcpuSecond, GB * creditPerGbSecond)
    credits per second; a GPU worker adds gpu.creditPerSecondPerGpu per GPU.
    """

    model_config = example({
        "creditPerVcpuSecond": 0.00127, "creditPerGbSecond": 0.000195,
        "gpu": {"creditPerSecondPerGpu": 0.025, "minVcpu": 4, "maxVcpu": 64, "minRamGb": 16, "maxRamGb": 256,
                "maxGpuCount": 4},
    })

    creditPerVcpuSecond: float
    creditPerGbSecond: float
    gpu: GpuRates


class ComputeEstimate(ContractModel):
    """What a machine costs and whether the plan allows it (POST /api/billing/estimate, answered bare)."""

    model_config = example({
        "allowed": True, "error": None, "creditPerSecond": 0.0035, "creditsPerHour": 13,
        "vcpu": 4, "ramGb": 16, "gpuCount": None,
        "caps": {"maxRamGb": 64, "maxVcpu": 16, "allowsCustom": True, "allowedProfiles": ["micro", "small", "medium", "gpu"]},
        "plan": "starter",
        "rates": {
            "creditPerVcpuSecond": 0.00127, "creditPerGbSecond": 0.000195,
            "gpu": {"creditPerSecondPerGpu": 0.025, "minVcpu": 4, "maxVcpu": 64, "minRamGb": 16, "maxRamGb": 256,
                    "maxGpuCount": 4},
        },
    })

    allowed: bool
    creditsPerHour: int | None
    vcpu: float | None
    ramGb: float | None
    gpuCount: int | None
    error: str | None = None
    creditPerSecond: float | None = None
    caps: ComputeCaps | None = None
    plan: str | None = None
    rates: ComputeRates | None = None


_ROOM_PROTOCOL_HELP = (
    "The room protocol of the editor that asks. Editors with different numbers get rooms of their own "
    "for the same workflow. Absent: 1, the editors from before the number existed."
)


class CollabTokenRequest(ContractModel):
    """Body of POST /api/collab/token. A guest may leave it out."""

    model_config = example({"workflowId": _UUID, "protocol": 2})

    workflowId: str | None = None
    protocol: int | None = Field(default=None, description=_ROOM_PROTOCOL_HELP)


class CollabToken(ContractModel):
    """A room token for live collaboration on one workflow (POST /api/collab/token).

    A team member asks with ``{workflowId}``. A guest renews with its
    ``renewalToken`` as the bearer and gets the next one back: replace the
    stored one with every answer, and treat 401 or 404 as the end of the visit.
    """

    model_config = example({
        "room": f"team:{_TEAM}:workflow:{_UUID}",
        "token": "1763631000.editor.c2lnbmF0dXJl",
        "host": "collab.example.org",
        "expiresAt": 1763631000,
    })

    room: str
    token: str
    host: str
    expiresAt: int = Field(description="Unix time in seconds.")
    renewalToken: str | None = Field(
        default=None, description="Guests only: the invite session (bns_...) that renews the room token.",
    )
    runToken: str | None = Field(
        default=None, description="The same value as renewalToken, under the name editors read before it was renamed.",
    )


class CollabJoinRequest(ContractModel):
    """Body of POST /api/collab/join."""

    model_config = example({"invite": "bni_8c2d4e6f8a0b1c3d5e7f9a1b", "name": "Ada", "protocol": 2})

    invite: str
    name: str | None = Field(default=None, description="The name a guest wants to be shown as.")
    protocol: int | None = Field(default=None, description=_ROOM_PROTOCOL_HELP)


class CollabGuest(ContractModel):
    """How a guest appears to the other people in the room."""

    model_config = example({"name": "Guest 4821", "kind": "guest"})

    name: str
    kind: Literal["guest"]


class CollabWorkflow(ContractModel):
    """The workflow an invite opens."""

    model_config = example({
        "id": _UUID, "name": "Read quality", "definition": _WORKFLOW_DEFINITION,
        "updatedAt": "2026-11-20T09:12:44.000Z",
    })

    id: str
    name: str
    definition: Workflow
    updatedAt: str | None = Field(
        default=None,
        description=(
            "The revision of the saved workflow this content is, as GET /api/workflows/{id} names it. "
            "Absent from a website that does not say."
        ),
    )


class CollabJoin(ContractModel):
    """Answer of POST /api/collab/join for an invite (``{invite: "bni_...", name?}``).

    A member of the owning team gets ``member: true`` and opens the workflow
    as usual; a guest gets an identity and a ``renewalToken``.
    """

    model_config = example({
        "member": False,
        "role": "editor",
        "identity": {"name": "Guest 4821", "kind": "guest"},
        "workflow": {
            "id": _UUID, "name": "Read quality", "definition": _WORKFLOW_DEFINITION,
            "updatedAt": "2026-11-20T09:12:44.000Z",
        },
        "room": f"team:{_TEAM}:workflow:{_UUID}",
        "token": "1763631000.editor.c2lnbmF0dXJl",
        "host": "collab.example.org",
        "expiresAt": 1763631000,
        "renewalToken": "bns_eyJpbnZpdGUiOiJleGFtcGxlIn0.c2lnbmF0dXJl",
        "runToken": "bns_eyJpbnZpdGUiOiJleGFtcGxlIn0.c2lnbmF0dXJl",
    })

    member: bool
    role: Literal["viewer", "editor"]
    identity: CollabGuest | None = None
    workflow: CollabWorkflow
    room: str
    token: str
    host: str
    expiresAt: int = Field(description="Unix time in seconds.")
    renewalToken: str | None = Field(default=None, description="Guests only; see CollabToken.")
    runToken: str | None = Field(default=None, description="Guests only; the same value as renewalToken.")


class DesktopDiscovery(ContractModel):
    """``backend.json`` in the desktop app's data folder, present while its backend runs.

    Other programs on the machine (the desktop MCP server) find the backend
    here and confirm it with GET /api/health before they use it.
    """

    model_config = example({
        "schema": 1, "url": "http://127.0.0.1:8188", "port": 8188, "app_version": "0.1.1-alpha.10",
        "started_at": 1763630071,
    })

    schema_: Literal[1] = Field(alias="schema")
    url: str = Field(description="Always the loopback address.")
    port: int
    app_version: str
    started_at: int = Field(description="Unix time in seconds.")


@dataclass(frozen=True)
class CloudRoute:
    """One website route a client of the contract calls."""

    method: Literal["GET", "POST", "PUT", "DELETE"]
    path: str
    response: Any
    """What the route answers in ``ApiEnvelope.data``, or the whole answer when ``envelope`` is false."""
    request: Any = None
    """The JSON body, when the route takes one."""
    envelope: bool = True


CLOUD_API: tuple[CloudRoute, ...] = (
    CloudRoute("GET", "/api/me", Me),
    CloudRoute("GET", "/api/billing/credits", Credits, envelope=False),
    CloudRoute("POST", "/api/billing/estimate", ComputeEstimate, RunCompute, envelope=False),
    CloudRoute("GET", "/api/workflows", list[WorkflowSummary]),
    CloudRoute("POST", "/api/workflows", WorkflowRow, WorkflowCreate),
    CloudRoute("GET", "/api/workflows/{id}", WorkflowRow),
    CloudRoute("PUT", "/api/workflows/{id}", WorkflowSaved, WorkflowWrite),
    CloudRoute("DELETE", "/api/workflows/{id}", None),
    CloudRoute("GET", "/api/workflows/{id}/versions", list[WorkflowVersion]),
    CloudRoute("POST", "/api/workflows/{id}/versions", WorkflowVersion, WorkflowVersionSave),
    CloudRoute("GET", "/api/workflows/{id}/versions/{versionId}", WorkflowVersionContent),
    CloudRoute("PUT", "/api/workflows/{id}/versions/{versionId}", WorkflowVersion, WorkflowVersionRename),
    CloudRoute("DELETE", "/api/workflows/{id}/versions/{versionId}", None),
    CloudRoute("POST", "/api/workflows/{id}/versions/{versionId}/restore", WorkflowRow, WorkflowVersionRestore),
    CloudRoute("GET", "/api/runs?view=summary", list[RunSummary]),
    CloudRoute("POST", "/api/runs", RunSubmitted, RunSubmit),
    CloudRoute("GET", "/api/runs/{id}", RunSnapshot, envelope=False),
    CloudRoute("GET", "/api/runs/{id}/events", RunEventPage),
    CloudRoute("GET", "/api/runs/{id}/outputs", RunOutputs),
    CloudRoute("POST", "/api/runs/{id}/cancel", RunCancelled),
    CloudRoute("GET", "/api/files", CloudFilePage, envelope=False),
    CloudRoute("POST", "/api/files/presign", PresignResponse, PresignRequest),
    CloudRoute("POST", "/api/files/complete", UploadKey, UploadKey),
    CloudRoute("POST", "/api/files/verify", UploadKeyList, UploadKeyList),
    CloudRoute("POST", "/api/collab/token", CollabToken, CollabTokenRequest),
    CloudRoute("POST", "/api/collab/join", CollabJoin, CollabJoinRequest),
)
"""Per website route, the body a client sends and the answer it gets; exported to TypeScript as ``CloudApi``."""
