"""Submitting runs, the queue, the history and one run's record and events."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from bionodulo.api.deps import RequireExecute, RunQueueDep, State, require_execute_permission
from bionodulo.api.program_readers import Reader, for_a_program
from bionodulo.api.routes.audit import log_run
from bionodulo.api.routes.runtime_artifacts import resolve_resume_checkpoint
from bionodulo.api.schemas import QueueReorderRequest, RunCreateRequest
from bionodulo.core.paths import new_run_id, safe_run_dir
from bionodulo.execution.events import RUN_SUBMITTED
from bionodulo.execution.queue import RunStatus
from bionodulo.workflow.validation import RunRefusal, RunRefusedError, validate_for_run

router = APIRouter()


def run_refusal_error(refusal: RunRefusal) -> HTTPException:
    """The answer to a run that :func:`validate_for_run` refused.

    A workflow that is not valid is 422 with the errors by node; the other
    refusals keep the 400 answers they have always had.
    """
    if refusal.kind == "invalid":
        result = refusal.detail
        return HTTPException(status_code=422, detail={
            "message": "The workflow is not valid: fix these before running it",
            "errors": result.errors,
            "node_errors": result.node_errors,
            "graph_errors": result.graph_errors,
        })
    if refusal.kind == "blocked":
        return HTTPException(status_code=400, detail={
            "message": "Generated registry definitions require an executable binding before running",
            "blockers": refusal.detail,
        })
    if refusal.kind == "semantics":
        return HTTPException(status_code=400, detail={
            "message": "Workflow violates semantic contracts",
            "semantics": refusal.detail.to_dict(),
        })
    return HTTPException(status_code=400, detail=refusal.detail)


@router.post("/runs")
async def create_run(request: Request, state: State, body: RunCreateRequest) -> dict[str, Any]:
    """Submit a workflow for execution, or preview it when dry_run is true."""
    workflow_id = body.workflow_id or body.workflow.get("id")
    person = require_execute_permission(request, workflow_id)
    wf_name = body.workflow.get("name", body.name or "Untitled")
    run_id = new_run_id(str(wf_name))
    execution_options = {
        **({"target_nodes": body.target_nodes} if body.target_nodes else {}),
        **({"parameters": body.parameters} if body.parameters else {}),
    }
    # A workflow that cannot run is refused before anything else, also where
    # no run queue is configured. The node classes come from the registry the
    # engine runs with. Validation may import node modules: keep it off the
    # event loop.
    configured = state.run_queue
    executor = configured.executor if configured is not None else None
    refusal = await asyncio.to_thread(
        validate_for_run,
        body.workflow,
        getattr(executor, "registry", None) if executor is not None else state.registry,
        check_semantics=getattr(executor, "check_semantics", None),
        options=execution_options,
    )
    if refusal is not None:
        raise run_refusal_error(refusal)
    queue = state.require_run_queue()
    settings = state.settings
    resume_checkpoint = resolve_resume_checkpoint(settings, body.resume_checkpoint)
    if resume_checkpoint:
        execution_options["resume_checkpoint"] = resume_checkpoint
    if body.dry_run:
        preview = await queue.executor.dry_run(
            run_id=run_id,
            workflow=body.workflow,
            options=execution_options,
            force=body.no_cache,
            force_nodes=set(body.force_nodes),
        )
        preview.setdefault("workflow_name", wf_name)
        preview.setdefault("name", body.name)
        return preview

    state.event_hub.publish(
        RUN_SUBMITTED,
        {"run_id": run_id, "name": body.name, "timestamp": datetime.now(timezone.utc).isoformat()},
        source=run_id,
    )

    metadata: dict[str, Any] = {
        "name": body.name,
        "environment": body.environment,
        "target_nodes": body.target_nodes,
        "force_nodes": body.force_nodes,
        "parameters": body.parameters,
        "resume_checkpoint": resume_checkpoint,
    }
    if body.client_session_id:
        metadata["client_session_id"] = body.client_session_id
    await queue.submit(
        run_id=run_id,
        workflow=body.workflow,
        metadata=metadata,
        options=execution_options,
        force=body.no_cache,
        force_nodes=set(body.force_nodes),
    )
    await asyncio.to_thread(
        log_run, request, state, run_id, str(workflow_id or ""), person=person, sheet=body.audit.sheet)

    return {"run_id": run_id, "status": "queued", "name": body.name, "workflow_name": wf_name}


@router.get("/queue")
async def get_queue_state(state: State, queue: RunQueueDep, reader: Reader = "person") -> dict[str, Any]:
    """Get the current queue state (pending and running jobs)."""
    answer = queue.queue_state()
    if reader == "program":
        return await for_a_program(state, answer, _failed_somewhere(answer["running"]))
    return answer


def _failed_somewhere(runs: list[dict[str, Any]]) -> list[str]:
    """The runs in a list of which it holds more than names and states: the reason why a step failed."""
    return [run["run_id"] for run in runs if any("error" in node for node in run["node_statuses"])]


@router.post("/queue/clear", dependencies=[RequireExecute])
async def clear_queue(queue: RunQueueDep) -> dict[str, Any]:
    """Clear all pending jobs from the queue."""
    cleared = await queue.clear_pending()
    return {"status": "cleared", "cleared": cleared}


@router.post("/queue/{run_id}/cancel", dependencies=[RequireExecute])
async def cancel_queued_run(queue: RunQueueDep, run_id: str) -> dict[str, Any]:
    """Cancel a pending or running job.

    Returns 200 with ``status: "cancelled"`` for active cancels, and 200
    with ``status: "already_finished"`` when the run has already moved into
    history (so a slightly-late click from the UI is a no-op instead of an
    error toast). Only an unknown ``run_id`` is treated as 404.
    """
    if await queue.cancel(run_id):
        return {"run_id": run_id, "status": "cancelled"}
    if queue.classify(run_id) == "terminal":
        return {"run_id": run_id, "status": "already_finished"}
    raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")


@router.post("/queue/reorder", dependencies=[RequireExecute])
async def reorder_pending_run(queue: RunQueueDep, body: QueueReorderRequest) -> dict[str, Any]:
    """Move a pending job within the queue."""
    try:
        pending = await queue.reorder_pending(
            run_id=body.run_id,
            index=body.index,
            before_run_id=body.before_run_id,
            after_run_id=body.after_run_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'")) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "reordered", "pending": pending}


@router.get("/history")
async def get_history(
    state: State,
    queue: RunQueueDep,
    limit: int | None = Query(None, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    reader: Reader = "person",
) -> dict[str, Any]:
    """Finished runs held in memory, newest first.

    Without ``limit`` and ``offset`` the whole list is returned, as it always
    was. With them the answer is one page and says whether more follow.
    """
    history = queue.list_history(limit=limit, offset=offset)
    if reader == "program":
        history = (await for_a_program(state, {"history": history}, _failed_somewhere(history)))["history"]
    if limit is None and offset == 0:
        return {"history": history, "count": len(history)}
    return {
        "history": history,
        "count": len(history),
        "offset": offset,
        "limit": limit,
        "has_more": len(queue.list_history(limit=1, offset=offset + len(history))) > 0,
    }


@router.post("/history/clear", dependencies=[RequireExecute])
async def clear_history(queue: RunQueueDep) -> dict[str, Any]:
    """Remove all completed runs from history."""
    cleared = queue.clear_history()
    return {"status": "cleared", "cleared": cleared}


@router.delete("/history/{run_id}", dependencies=[RequireExecute])
async def delete_history_entry(queue: RunQueueDep, run_id: str) -> dict[str, Any]:
    """Remove a single completed run from history."""
    if not queue.delete_history_entry(run_id):
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not in history")
    return {"run_id": run_id, "status": "deleted"}


_RUN_STATUSES = frozenset(status.value for status in RunStatus)


@router.get("/runs")
async def list_runs(
    state: State,
    status: str = Query("", max_length=128),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """Every run this backend holds, newest first, one page at a time.

    A summary carries no workflow and no result (``GET /runs/{id}`` has
    them). ``status`` filters by one status or a comma-separated list. Runs
    that left the in-memory history are included: they are read from the run
    store.
    """
    statuses = sorted({part.strip() for part in status.split(",") if part.strip()})
    unknown = [value for value in statuses if value not in _RUN_STATUSES]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown run status: {', '.join(unknown)}")
    runs, has_more = await state.require_run_queue().list_summaries(statuses or None, limit, offset)
    return {"runs": runs, "offset": offset, "limit": limit, "has_more": has_more}


@router.get("/runs/{run_id}")
async def get_run_details(state: State, run_id: str, reader: Reader = "person") -> dict[str, Any]:
    """Get details for a specific run; a program gets the number of its nodes instead of the workflow."""
    run = state.require_run_queue().get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    # Where the outputs are on this computer. A shared editor never
    # executes runs, so it has no local directory to point at.
    if not state.cloud_settings.editor_mode:
        try:
            run_dir: Path | None = safe_run_dir(state.settings.project_root / "runs", run_id)
        except ValueError:
            run_dir = None
        if run_dir is not None and run_dir.is_dir():
            run = {**run, "run_dir": str(run_dir.resolve())}
    if reader == "program":
        workflow = run.pop("workflow")
        nodes = workflow.get("nodes") if isinstance(workflow, dict) else None
        run["node_count"] = len(nodes) if isinstance(nodes, (list, dict)) else 0
        return await for_a_program(state, run, [run_id])
    return run


@router.get("/runs/{run_id}/events")
async def get_run_events(queue: RunQueueDep, run_id: str, limit: int = 1000) -> dict[str, Any]:
    """Durable run-event log for a run, ordered by per-run sequence."""
    if queue.classify(run_id) == "unknown":
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    events = queue.get_run_events(run_id, limit) or []
    return {"run_id": run_id, "events": events, "event_count": len(events)}


@router.post("/runs/{run_id}/retry")
async def retry_run(
    request: Request, state: State, queue: RunQueueDep, run_id: str, person: dict[str, Any] | None = RequireExecute,
) -> dict[str, Any]:
    """Retry a stored pending, running, or historic run; refused as ``POST /runs`` refuses its workflow."""
    try:
        new_run_id = await queue.retry(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'")) from exc
    except RunRefusedError as exc:
        raise run_refusal_error(exc.refusal) from exc
    await asyncio.to_thread(log_run, request, state, new_run_id, person=person)
    return {"run_id": new_run_id, "retry_of": run_id, "status": "queued"}
