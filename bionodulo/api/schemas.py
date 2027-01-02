"""Pydantic models for all API request/response schemas in BioNodulo.

ValidationRequest, RunCreateRequest, AIChatRequest, workflow import/export,
environment manager requests, settings and collaboration.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from bionodulo.ai.hosted import PRIVATE_MODEL_PREFIX
from bionodulo.contract.preflight import CloudRunValues

# Upper bound on nodes in a single submitted workflow — a sanity guard against
# absurd payloads, well above any realistic pipeline.
MAX_WORKFLOW_NODES = 10000


def _bound_workflow_size(value: dict[str, Any]) -> dict[str, Any]:
    nodes = value.get("nodes")
    count = len(nodes) if isinstance(nodes, (list, dict)) else 0
    if count > MAX_WORKFLOW_NODES:
        raise ValueError(f"workflow has too many nodes ({count} > {MAX_WORKFLOW_NODES})")
    return value


# Every request field that carries a workflow.
WorkflowPayload = Annotated[dict[str, Any], AfterValidator(_bound_workflow_size)]

# AI chat bounds. The editor caps each attachment at 5 MB, sent as a base64 data
# URL (4/3 of the bytes plus a short prefix); the assistant only ever uses the
# last few history turns.
AI_MAX_MESSAGE_CHARS = 200_000
AI_MAX_HISTORY_ITEMS = 200
AI_MAX_FILES = 5
AI_MAX_FILE_CONTENT_CHARS = 7_000_000
#: The id of a private model, as the website lists it in ``Credits.assistant``.
_ASSISTANT_MODEL_PATTERN = rf"^{PRIVATE_MODEL_PREFIX}[a-z0-9][a-z0-9._-]{{0,63}}$"
_TEAM_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"

_HistoryValue = Annotated[str, StringConstraints(max_length=AI_MAX_MESSAGE_CHARS)]


# ---------------------------------------------------------------------------
# Workflow requests
# ---------------------------------------------------------------------------

class ValidationRequest(BaseModel):
    """Request body for POST /workflow/validate."""

    workflow: WorkflowPayload = Field(..., description="Workflow JSON object")
    target_nodes: list[str] = Field(
        default_factory=list,
        description="Check only what a run of these nodes executes: them and every node they read from",
    )
    cloud_run: CloudRunValues | None = Field(
        None,
        description="The parameters and uploads of the cloud run asked about, for the files it would lack",
    )


class RunAudit(BaseModel):
    """What the audit log is told of a run. A mark that is not known is passed over, as the website does."""

    sheet: bool = Field(False, description="A row of a sample sheet")


class RunCreateRequest(BaseModel):
    """Request body for POST /runs."""

    workflow: WorkflowPayload = Field(..., description="Workflow JSON object to execute")
    workflow_id: str | None = Field(None, description="Collaborative workflow UUID, when applicable")
    name: str = Field("Untitled", max_length=512, description="Human-readable run name")
    environment: str | None = Field(None, description="Conda env or container to use")
    no_cache: bool = Field(False, description="Force re-execution by bypassing cache")
    dry_run: bool = Field(
        False,
        description="Resolve the workflow and return command/output/cache previews without submitting execution",
    )
    resume_checkpoint: dict[str, Any] | None = Field(
        None,
        description="Checkpoint descriptor used to resume downstream execution from a checkpoint node",
    )
    force_nodes: list[str] = Field(
        default_factory=list,
        description="Specific node IDs to force re-execution",
    )
    target_nodes: list[str] = Field(
        default_factory=list,
        description="Node IDs to execute, together with their upstream dependencies",
    )
    parameters: dict[str, Any] = Field(
        default_factory=dict,
        description="Runtime workflow parameter overrides keyed by parameter name",
    )
    client_session_id: str | None = Field(
        None,
        max_length=128,
        description="Id of the editor session submitting the run, returned with the run so it can recognise its own runs",
    )
    audit: RunAudit = Field(default_factory=RunAudit, description="What the workflow's audit log says of the run besides")
class QueueReorderRequest(BaseModel):
    """Request body for POST /queue/reorder."""

    run_id: str = Field(..., description="Pending run ID to move")
    index: int | None = Field(None, ge=0, description="Zero-based destination index")
    before_run_id: str | None = Field(None, description="Move before this pending run ID")
    after_run_id: str | None = Field(None, description="Move after this pending run ID")


class PauseRequestResolveRequest(BaseModel):
    """Request body for POST /pause_requests/resolve."""

    action: Literal["approve", "reject"] = Field(..., description="Review decision to persist")
    run_id: str | None = Field(None, description="Run ID whose pause request should be resolved")
    node_id: str | None = Field(None, description="Node ID whose pause request should be resolved")
    pause_file: str | None = Field(None, description="Pause request JSON path relative to workspace")
    reviewer: str = Field("", description="Reviewer name or identifier")
    comment: str = Field("", description="Optional review comment")


class WorkflowTriggerConfirmRequest(BaseModel):
    """Request body for POST /workflow_triggers/confirm."""

    name: str = Field(..., min_length=1, description="The name of the record, as GET /workflow_triggers gives it")
    fingerprint: str = Field(..., min_length=1, description="The fingerprint of the record the person looked at")


class WorkflowTriggerRemoveRequest(BaseModel):
    """Request body for POST /workflow_triggers/remove."""

    name: str = Field(..., min_length=1, description="The name of the record, as GET /workflow_triggers gives it")


class WorkflowTriggerEvaluateRequest(BaseModel):
    """Request body for POST /workflow_triggers/evaluate."""

    now: str | None = Field(
        None,
        description="Optional ISO timestamp used to evaluate due scheduled triggers",
    )
    submit_runs: bool = Field(
        False,
        description="Submit due trigger workflows to the run queue when trigger records include embedded workflows",
    )


class WorkflowExportRequest(BaseModel):
    """Request body for POST /workflow/export."""

    workflow: WorkflowPayload = Field(..., description="Workflow JSON to export")
    format: Literal["snakemake", "nextflow", "cwl", "galaxy", "json", "ris", "bibtex", "csv"] = Field(
        ..., description="Target export format"
    )
    name: str = Field("workflow", description="Output filename base")


class ImportWorkflowRequest(BaseModel):
    """Request body for POST /workflow/import."""

    source: str = Field(..., description="Source format (snakemake, nextflow, cwl, galaxy)")
    content: str | None = Field(None, description="File content as string")
    file_path: str | None = Field(None, description="Path to uploaded file")


# ---------------------------------------------------------------------------
# AI assistant requests
# ---------------------------------------------------------------------------

class AIChatFile(BaseModel):
    """An attached file sent with an AI chat message."""

    name: str = Field(..., max_length=255, description="Original file name")
    mime_type: str = Field(..., max_length=255, description="MIME type")
    content: str = Field(
        ...,
        max_length=AI_MAX_FILE_CONTENT_CHARS,
        description="Base64-encoded file content (data URL, at most 5 MB of file data)",
    )


class AIChatRequest(BaseModel):
    """Request body for POST /ai/chat/stream."""

    message: str = Field(..., max_length=AI_MAX_MESSAGE_CHARS, description="User message text")
    workflow: WorkflowPayload | None = Field(None, description="Current workflow context")
    workflow_id: str | None = Field(None, description="Stable ID of the active workflow")
    history: list[dict[str, _HistoryValue]] = Field(
        default_factory=list,
        description=f"Previous conversation messages (only the last {AI_MAX_HISTORY_ITEMS} are kept)",
    )
    provider: str | None = Field(None, description="LLM provider override")
    model: str | None = Field(None, description="Model name override")
    # Both are read only when the hosted assistant answers, and the website checks them again.
    assistant_model: str | None = Field(None, pattern=_ASSISTANT_MODEL_PATTERN, description="Private model of the hosted assistant")
    team_id: str | None = Field(None, pattern=_TEAM_ID_PATTERN, description="Team the person works in, for the hosted assistant")
    files: list[AIChatFile] = Field(default_factory=list, max_length=AI_MAX_FILES, description="Attached files")

    @field_validator("history", mode="before")
    @classmethod
    def _keep_recent_history(cls, value: Any) -> Any:
        # The editor sends the whole session; the assistant reads only the most
        # recent turns, so older ones are dropped instead of failing the request.
        if isinstance(value, list) and len(value) > AI_MAX_HISTORY_ITEMS:
            return value[-AI_MAX_HISTORY_ITEMS:]
        return value


# ---------------------------------------------------------------------------
# Settings requests
# ---------------------------------------------------------------------------

class SettingsSaveRequest(BaseModel):
    """Request body for POST /settings (bulk save)."""

    settings: dict[str, Any] = Field(..., description="Settings key-value pairs to save")


# ---------------------------------------------------------------------------
# Environment manager requests
# ---------------------------------------------------------------------------

class ManagerDiagnoseRequest(BaseModel):
    """Request body for POST /manager/diagnose."""

    workflow: WorkflowPayload = Field(..., description="Workflow to diagnose")


class DependencyTreeRequest(BaseModel):
    """Request body for POST /manager/resolve and /manager/ensure-workflow-env."""

    workflow: WorkflowPayload = Field(..., description="Workflow to analyze")


# ---------------------------------------------------------------------------
# Collaboration requests / responses
# ---------------------------------------------------------------------------

class ShareWorkflowRequest(BaseModel):
    """Request body for POST /api/collab/share."""

    workflow_id: str = Field(..., description="Workflow UUID to share")
    user_id: str = Field(..., description="User to invite")
    role: Literal["owner", "editor", "viewer", "commenter"] = Field(
        "viewer", description="Permission level"
    )


class ShareWorkflowResponse(BaseModel):
    """Response for a successful share operation."""

    share_id: str = Field(..., description="Unique share record ID")
    workflow_id: str = Field(..., description="Workflow UUID")
    user_id: str = Field(..., description="Invited user")
    role: str = Field(..., description="Granted role")
    invited_by: str = Field("", description="User who sent the invite")
    invited_at: str = Field(..., description="ISO timestamp of invitation")


class CreateCollabRoomRequest(BaseModel):
    """Request body for POST /api/collab/rooms."""

    workflow_id: str = Field(..., min_length=1, max_length=160, description="Workflow room ID")
    role: Literal["editor", "viewer", "commenter"] = Field(
        "editor",
        description="Role granted to visitors who open the generated link",
    )


class CreateCollabRoomResponse(BaseModel):
    """Temporary invite link metadata for a collaboration room."""

    workflow_id: str = Field(..., description="Workflow room ID")
    invite_token: str = Field(..., description="Temporary invite token")
    role: str = Field(..., description="Role granted by the invite")
    created_by: str = Field(..., description="User who created the room")
    created_at: str = Field(..., description="ISO timestamp of room creation")
    public_url: str | None = Field(
        None,
        description="Public app base URL to use for invite links when the server is already tunneled",
    )


class CollabTunnelResponse(BaseModel):
    """Current public collaboration URL status."""

    public_url: str | None = Field(None, description="Public app base URL when available")
    provider: str | None = Field(None, description="Tunnel provider, if one is active")
    status: Literal["public", "local", "unavailable"] = Field(..., description="Public-link availability")
    message: str = Field(..., description="Human-readable status detail")


class EndCollabRoomsRequest(BaseModel):
    """Request body for POST /api/collab/rooms/end."""

    workflow_ids: list[str] = Field(..., max_length=200, description="The rooms whose session the host ends")


class JoinCollabRoomRequest(BaseModel):
    """Request body for POST /api/collab/rooms/join."""

    workflow_id: str = Field(..., min_length=1, max_length=160, description="Workflow room ID")
    invite_token: str | None = Field(None, description="Temporary invite token from a share link")


class JoinCollabRoomResponse(BaseModel):
    """Response for joining a collaboration room."""

    workflow_id: str = Field(..., description="Workflow room ID")
    user_id: str = Field(..., description="Joined user ID")
    role: str = Field(..., description="Granted or existing role")
    joined_at: str = Field(..., description="ISO timestamp of the join")


# ---------------------------------------------------------------------------
# Authentication requests / responses
# ---------------------------------------------------------------------------

class AuthTokenRequest(BaseModel):
    """Request body for POST /api/auth/token."""

    name: str = Field(..., description="Human-readable display name")
    invite_token: str | None = Field(
        None,
        description="Room invite from the link the guest opened; required through the collaboration tunnel",
    )


class AuthTokenResponse(BaseModel):
    """Response for POST /api/auth/token."""

    token: str = Field(..., description="Signed JWT string")
    user_id: str = Field(..., description="Opaque user identifier")
    name: str = Field(..., description="Display name from request")


class AuthMeResponse(BaseModel):
    """Response for GET /api/auth/me."""

    user_id: str = Field(..., description="User identifier from token sub claim")
    name: str = Field(..., description="Display name from token")
    role: str = Field(..., description="Role from token (owner/editor/viewer/commenter)")


# ---------------------------------------------------------------------------
# Phase 3 collaboration request models
# ---------------------------------------------------------------------------


VersionName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class CreateVersionRequest(BaseModel):
    """Request body for POST /api/collab/workflows/{id}/versions."""

    name: str | None = Field(None, description="Version name; None for auto-generated")
    before_restore: bool = Field(False, description="Keep the state a restore is about to replace; it gets no name")


class RenameVersionRequest(BaseModel):
    """Request body for PUT /api/workflow_versions/{id} and PUT /api/collab/versions/{id}."""

    name: VersionName


class KeepVersionRequest(BaseModel):
    """Request body for POST /api/workflow_versions: a state of a workflow the editor keeps."""

    workflow_id: str = Field(min_length=1, max_length=500)
    definition: dict[str, Any] = Field(description="The workflow document")
    kind: Literal["replaced", "before_restore", "named"] = Field(
        description="A save replaced it (kept only when one is due), a restore is about to, or the person names it",
    )
    name: VersionName | None = Field(None, description="What the person calls it; for kind 'named'")
    saved_at: str | None = Field(None, description="When the workflow was last like this (ISO 8601); now when left out")
    taken_by_others: bool = Field(
        False, description="Somebody else in a shared session took steps or links of it away; for kind 'replaced'",
    )
    saved_by: str = Field("", max_length=200, description="The person's display name, when the editor knows one")

    @model_validator(mode="after")
    def _named_has_a_name(self) -> KeepVersionRequest:
        if (self.kind == "named") != (self.name is not None):
            raise ValueError("name goes with kind 'named', and only with it")
        return self


# The limits of web/src/features/auditLog/workflowChanges.ts, which makes these.
_Few = Field(max_length=40)
_Count = Annotated[int, Field(ge=0, le=1_000_000)]


class AuditedStep(BaseModel):
    """A step an edit added or removed, by its names."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(max_length=200)
    type: str = Field(max_length=200)
    title: str | None = Field(None, max_length=80)


class AuditedStepChange(AuditedStep):
    """A step an edit changed: the settings by name, never a value."""

    params: Annotated[list[Annotated[str, Field(max_length=80)]], _Few]
    renamed: Literal[True] | None = None
    state: Literal[True] | None = None


class AuditedChanges(BaseModel):
    """What an edit changed in a workflow. A field that is not known is refused: it could hold a value."""

    model_config = ConfigDict(extra="forbid")

    added: Annotated[list[AuditedStep], _Few]
    removed: Annotated[list[AuditedStep], _Few]
    changed: Annotated[list[AuditedStepChange], _Few]
    linksAdded: _Count
    linksRemoved: _Count
    moved: _Count
    renamed: Literal[True] | None = None
    described: Literal[True] | None = None
    other: Literal[True] | None = None
    more: _Count | None = None


class AuditRequest(BaseModel):
    """Request body for POST /api/workflow_audit: what somebody did to a workflow the editor keeps."""

    workflow_id: str = Field(min_length=1, max_length=500)
    action: Literal["create", "update", "version_save", "version_restore", "version_delete"]
    changes: AuditedChanges | None = None
    assistant: bool = Field(False, description="The editor's own AI assistant did it")
    by_others: bool = Field(False, description="Somebody else in a shared session did it, not the person at this computer")
    notes: list[Literal["others", "converted", "sheet"]] = Field(
        default_factory=list, max_length=3,
        description="It may hold changes of others, the editor brought the workflow up to date, a sample sheet did it",
    )
    person: str = Field("", max_length=200, description="The person's display name, when the editor knows one")
