"""What checkpoint, pause and trigger nodes leave in the workspace: checkpoints, review requests, trigger registrations."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Request

from bionodulo.api.deps import State, require_execute_permission
from bionodulo.api.schemas import PauseRequestResolveRequest, WorkflowTriggerEvaluateRequest
from bionodulo.core.config import Settings
from bionodulo.core.credentials import redact_tree
from bionodulo.core.paths import new_run_id
from bionodulo.execution.checkpoints import CheckpointManifest
from bionodulo.execution.pause_state import PauseStateStore

if TYPE_CHECKING:
    from bionodulo.nodes.registry import NodeRegistry
    from bionodulo.workflow.trigger_runner import WorkflowTriggerRunner

router = APIRouter()


def _pause_requests_dir(settings: Settings) -> Path:
    return settings.project_root / "pause_requests"


def _workflow_triggers_dir(settings: Settings) -> Path:
    return settings.project_root / "workflow_triggers"


def _trigger_runner_class(registry: NodeRegistry) -> type[WorkflowTriggerRunner]:
    """The trigger runner class, imported once the builtin families its module needs are loaded.

    Builtin node modules are imported only through the registry, which does it
    under its import lock and retries a failure caused by another thread's
    import of the same family. The runner module imports a builtin facade at
    module level, so importing it first would load the families outside that
    lock. It cannot be imported at module level here either: starting the
    backend imports no builtin node module (tests/test_registry_lazy.py).
    Blocking: call it from a worker thread.
    """
    # The node class is not needed; looking it up completes its family and the
    # families its code imports inside functions. When the family cannot be
    # imported the runner import below raises the real error.
    registry.get("workflow_trigger")
    from bionodulo.workflow.trigger_runner import WorkflowTriggerRunner

    return WorkflowTriggerRunner


def _checkpoint_resume_contract() -> dict[str, Any]:
    return {
        "resume_manifest_supported": True,
        "resume_supported": True,
        "resume_note": "Checkpoint artifact resolution and downstream executor resume are supported for checkpoint nodes.",
    }


def _checkpoint_artifact_path(settings: Settings, checkpoint_path: Any) -> Path:
    if checkpoint_path is None or str(checkpoint_path).strip() == "":
        raise HTTPException(status_code=400, detail="resume checkpoint descriptor requires checkpoint_path")

    raw_path = Path(str(checkpoint_path)).expanduser()
    resolved = raw_path.resolve() if raw_path.is_absolute() else (settings.project_root / raw_path).resolve()
    try:
        resolved.relative_to(settings.project_root.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="resume checkpoint path must be within the workspace") from exc
    return resolved


def resolve_resume_checkpoint(settings: Settings, descriptor: dict[str, Any] | None) -> dict[str, Any] | None:
    """The checkpoint a run asks to resume from, with its artifact path checked; None when it names none."""
    if descriptor is None:
        return None
    if not isinstance(descriptor, dict):
        raise HTTPException(status_code=400, detail="resume_checkpoint must be an object")

    if descriptor.get("checkpoint_path"):
        checkpoint = dict(descriptor)
    else:
        try:
            checkpoint = CheckpointManifest(settings.project_root).resolve(
                run_id=str(descriptor.get("run_id", "") or ""),
                node_id=str(descriptor.get("node_id", "") or ""),
                checkpoint_name=str(descriptor.get("checkpoint_name", "") or ""),
            )
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        if not checkpoint:
            raise HTTPException(status_code=404, detail="resume checkpoint was not found")

    if not str(checkpoint.get("node_id", "") or "").strip():
        raise HTTPException(status_code=400, detail="resume checkpoint descriptor requires node_id")

    checkpoint_path = _checkpoint_artifact_path(settings, checkpoint.get("checkpoint_path"))
    if not checkpoint_path.is_file():
        raise HTTPException(status_code=404, detail="resume checkpoint artifact was not found")

    checkpoint["checkpoint_path"] = str(checkpoint_path)
    return checkpoint


def _pause_runtime_contract() -> dict[str, Any]:
    return {
        "review_decision_supported": True,
        "engine_pause_supported": True,
        "pause_note": "Review request decisions and executor-level blocking pause/resume are supported.",
    }


def _workflow_trigger_runtime_contract() -> dict[str, Any]:
    return {
        "scheduler_runner_contract_supported": True,
        "durable_scheduler_supported": True,
        "file_watch_runner_contract_supported": True,
        "polling_file_watcher_supported": True,
        "durable_trigger_runner_supported": True,
        "run_submission_supported": False,
        "workflow_trigger_note": (
            "Workflow trigger registrations are pollable metadata; the durable polling runner can evaluate "
            "schedule and file-watch triggers and submit embedded workflows."
        ),
    }


def _normalize_pause_contract(pause_request: dict[str, Any]) -> dict[str, Any]:
    pause_request.setdefault("review_decision_supported", True)
    pause_request.setdefault("engine_pause_supported", True)
    pause_request.setdefault(
        "note",
        "Review request recorded with persistent approval metadata; executor-level blocking pause/resume is supported.",
    )
    return pause_request


def _read_pause_request_file(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"pause request file is not valid JSON: {path}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"pause request file must contain a JSON object: {path}")
    data.setdefault("pause_file", str(path))
    return _normalize_pause_contract(data)


def _read_workflow_trigger_file(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"workflow trigger file is not valid JSON: {path}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"workflow trigger file must contain a JSON object: {path}")
    data.setdefault("trigger_file", str(path))
    return data


def _resolve_pause_request_path(settings: Settings, body: PauseRequestResolveRequest) -> Path:
    pause_dir = _pause_requests_dir(settings).resolve()
    # The names the pause node writes its requests under.
    store = PauseStateStore(pause_dir)
    required = "run_id and node_id, node_id, or pause_file is required"
    try:
        if body.pause_file:
            candidate = (settings.project_root / body.pause_file).resolve()
        elif body.run_id and body.node_id:
            candidate = store.path_for(body.run_id, body.node_id).resolve()
        elif body.node_id:
            candidate = store.path_for("", body.node_id).resolve()
        else:
            raise HTTPException(status_code=400, detail=required)
    except ValueError as exc:
        # A node id of blanks names no request.
        raise HTTPException(status_code=400, detail=required) from exc

    try:
        candidate.relative_to(pause_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="pause request must be inside the workspace pause_requests directory") from exc
    if not candidate.exists() and body.run_id and body.node_id and not body.pause_file:
        legacy_candidate = store.path_for("", body.node_id).resolve()
        try:
            legacy_candidate.relative_to(pause_dir)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="pause request must be inside the workspace pause_requests directory") from exc
        if legacy_candidate.exists():
            candidate = legacy_candidate
    if not candidate.exists():
        raise HTTPException(status_code=404, detail=f"Pause request not found: {candidate.name}")
    return candidate


@router.get("/checkpoints/manifest")
async def get_checkpoint_manifest(state: State) -> dict[str, Any]:
    """Return the persisted checkpoint manifest for the current workspace."""
    checkpoints = CheckpointManifest(state.settings.project_root)
    try:
        manifest = checkpoints.load()
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "exists": checkpoints.path.exists(),
        "manifest_path": str(checkpoints.path),
        "manifest": manifest,
        **_checkpoint_resume_contract(),
    }


@router.get("/checkpoints/resolve")
async def resolve_checkpoint(
    state: State,
    run_id: str = "",
    node_id: str = "",
    checkpoint_name: str = "",
) -> dict[str, Any]:
    """Resolve a checkpoint by run/node pair or checkpoint name."""
    checkpoints = CheckpointManifest(state.settings.project_root)
    try:
        checkpoint = checkpoints.resolve(run_id=run_id, node_id=node_id, checkpoint_name=checkpoint_name)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "found": bool(checkpoint),
        "manifest_path": str(checkpoints.path),
        "checkpoint": checkpoint,
        **_checkpoint_resume_contract(),
    }


@router.get("/pause_requests")
async def list_pause_requests(state: State) -> dict[str, Any]:
    """List persisted pause/resume review requests for the current workspace."""
    pause_dir = _pause_requests_dir(state.settings)
    pause_requests: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    if pause_dir.exists():
        for path in sorted(pause_dir.glob("*.json")):
            try:
                pause_requests.append(_read_pause_request_file(path))
            except ValueError as exc:
                errors.append({"pause_file": str(path), "error": str(exc)})
    return {
        "pause_requests_dir": str(pause_dir),
        "pause_requests": pause_requests,
        "count": len(pause_requests),
        "errors": errors,
        **_pause_runtime_contract(),
    }


@router.post("/pause_requests/resolve")
async def resolve_pause_request(state: State, body: PauseRequestResolveRequest) -> dict[str, Any]:
    """Persist an approve/reject decision for a workspace pause request."""
    pause_file = _resolve_pause_request_path(state.settings, body)
    try:
        pause_request = PauseStateStore(pause_file.parent).resolve(
            pause_file=pause_file,
            action=body.action,
            reviewer=body.reviewer,
            comment=body.comment,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    pause_request["pause_file"] = str(pause_file)
    _normalize_pause_contract(pause_request)
    return {"pause_request": pause_request}


@router.get("/workflow_triggers")
async def list_workflow_triggers(state: State) -> dict[str, Any]:
    """List persisted workflow trigger registrations for the current workspace."""
    trigger_dir = _workflow_triggers_dir(state.settings)
    triggers: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    if trigger_dir.exists():
        for path in sorted(trigger_dir.glob("*.json")):
            try:
                triggers.append(redact_tree(_read_workflow_trigger_file(path)))
            except ValueError as exc:
                errors.append({"trigger_file": str(path), "error": str(exc)})
    return {
        "trigger_dir": str(trigger_dir),
        "triggers": triggers,
        "count": len(triggers),
        "errors": errors,
        **_workflow_trigger_runtime_contract(),
    }


@router.post("/workflow_triggers/evaluate")
async def evaluate_workflow_triggers(
    request: Request, state: State, body: WorkflowTriggerEvaluateRequest
) -> dict[str, Any]:
    """Evaluate schedule and file-watch trigger registrations."""
    # Evaluating with submit_runs=True enqueues real executions, so gate it the
    # same way as POST /runs when collaboration is enabled.
    if body.submit_runs:
        require_execute_permission(request, None)
    # The runner reads its schedules through the trigger node's code, which the
    # registry loads on first use rather than at start-up.
    runner_class = await asyncio.to_thread(_trigger_runner_class, state.registry)

    trigger_dir = _workflow_triggers_dir(state.settings)
    errors: list[dict[str, str]] = []
    try:
        runner = runner_class(
            trigger_dir=trigger_dir,
            queue=state.require_run_queue(),
            run_id_factory=lambda workflow, trigger: new_run_id(
                str(workflow.get("name") or trigger.get("target_workflow") or "triggered_workflow")
            ),
        )
        evaluation = await runner.evaluate(now=body.now, submit_runs=body.submit_runs)
    except ValueError as exc:
        evaluation = {
            "trigger_dir": str(trigger_dir),
            "due_schedule_triggers": [],
            "due_schedule_count": 0,
            "due_file_watch_triggers": [],
            "due_file_watch_count": 0,
            "submitted_runs": [],
            "submitted_run_count": 0,
            "errors": [],
        }
        errors.append({"kind": "evaluation", "error": str(exc)})
    errors.extend(evaluation.get("errors", []))
    return {
        "trigger_dir": evaluation["trigger_dir"],
        "due_schedule_triggers": redact_tree(evaluation["due_schedule_triggers"]),
        "due_schedule_count": evaluation["due_schedule_count"],
        "due_file_watch_triggers": redact_tree(evaluation["due_file_watch_triggers"]),
        "due_file_watch_count": evaluation["due_file_watch_count"],
        "submitted_runs": redact_tree(evaluation["submitted_runs"]),
        "submitted_run_count": evaluation["submitted_run_count"],
        "errors": errors,
        **{
            **_workflow_trigger_runtime_contract(),
            "run_submission_supported": bool(body.submit_runs),
            "workflow_trigger_note": (
                "Workflow trigger evaluation submitted embedded workflows for due triggers."
                if body.submit_runs
                else _workflow_trigger_runtime_contract()["workflow_trigger_note"]
            ),
        },
    }
