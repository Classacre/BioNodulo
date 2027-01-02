"""BioNodulo MCP server.

Exposes the BioNodulo cloud platform (bionodulo.com — the website and cloud
backend) and, optionally, a locally running BioNodulo desktop app as MCP
tools for AI agents.

Covers: user account, teams, credits/billing, workflow runs and their
status, workflows, files, hosted AI, collaboration invites, and the local
desktop execution engine (run queue, node catalog, templates, run logs).
"""

from __future__ import annotations

import functools
import json
from typing import Any

import os

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from .auth import AuthError, build_token_provider
from .client import ApiError, CloudClient, DesktopClient
from .config import DesktopLocator, env_flag, load_settings
from ._vendored.credentials import is_only_a_mask
from .masking import mask_definition, mask_run, may_hold_a_mask, restore_definition, with_words_for_masks


def _http_auth():
    """Bearer-token verifier for the loopback-only personal HTTP transport.

    The entry point refuses HTTP without BIONODULO_MCP_TOKEN. Cloud users
    should connect to the hosted OAuth MCP endpoint instead.
    """
    token = os.environ.get("BIONODULO_MCP_TOKEN")
    if not token:
        return None
    from fastmcp.server.auth import StaticTokenVerifier

    return StaticTokenVerifier(
        tokens={token: {"client_id": "bionodulo-mcp-user", "scopes": []}}
    )


_cloud_enabled = env_flag("BIONODULO_CLOUD", True)

mcp = FastMCP(
    "BioNodulo",
    auth=_http_auth(),
    instructions=(
        "BioNodulo is a visual bioinformatics workflow platform. Use these tools "
        "to inspect the user's account, credits and billing, list and manage "
        "cloud workflow runs (submit, poll status, fetch events/outputs, cancel), "
        "manage workflows and files, use the hosted AI, manage collaboration "
        "invites and team members, and — when the desktop app is running — "
        "interact with the local execution engine (desktop_* tools)."
    ) if _cloud_enabled else (
        "Use desktop_* tools to inspect and operate the local BioNodulo app. "
        "Cloud account, billing, and team tools are disabled in this connector."
    ),
)

# An AI calls these tools: the audit log of the workflow is told so with every change and every run.
_BY_AN_AI: dict[str, Any] = {"audit": {"app": True}}

_settings = load_settings()
_cloud: CloudClient | None = None
_desktop: DesktopClient | None = None
_desktop_locator = DesktopLocator()


def _cloud_client() -> CloudClient:
    global _cloud
    if _cloud is None:
        provider = build_token_provider(
            auth_token=_settings.auth_token,
            clerk_secret_key=_settings.clerk_secret_key,
            clerk_user_id=_settings.clerk_user_id,
            clerk_user_email=_settings.clerk_user_email,
        )
        _cloud = CloudClient(
            base_url=_settings.api_url, token_provider=provider, team_id=_settings.team_id
        )
    return _cloud


async def _desktop_client() -> DesktopClient:
    """The client of the backend the desktop app runs now; a new one when it moved."""
    client, _found_by = await _found_desktop()
    return client


async def _found_desktop() -> tuple[DesktopClient, str]:
    """The same client, with how its address was found."""
    global _desktop
    if not _settings.desktop_enabled:
        raise ApiError(
            "Desktop integration is disabled (BIONODULO_DESKTOP=0). "
            "Enable it or use the cloud tools instead."
        )
    url, found_by = await _desktop_locator.url()
    client = _desktop
    if client is None or client.base_url != url.rstrip("/"):
        previous, _desktop = client, (client := DesktopClient(url))
        if previous is not None:
            await previous.aclose()
    return client, found_by


def _guard(func):
    """Raise MCP tool errors so clients receive isError=true."""

    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        try:
            result = await func(*args, **kwargs)
            if isinstance(result, dict) and result.get("ok") is False:
                raise ToolError(str(result.get("error") or "The operation failed."))
            return result
        except (ApiError, AuthError) as exc:
            raise ToolError(str(exc)) from exc

    return wrapper


def _cloud_registration(decorator):
    """Omit personal cloud tools in desktop-only packages."""
    return decorator if _cloud_enabled else (lambda func: func)


# ---------------------------------------------------------------------------
# Account, health & billing
# ---------------------------------------------------------------------------


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def get_account_info() -> Any:
    """Get the signed-in BioNodulo user's account info.

    Returns the user's id, name, email and current team (id + name).
    """
    return await _cloud_client().get("/api/me")


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def get_service_health() -> Any:
    """Check the BioNodulo cloud service health (public endpoint, no auth)."""
    return await CloudClient(_settings.api_url, token_provider=None).get("/api/health")


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def get_credit_balance() -> Any:
    """Get the team's credit balance and plan.

    Returns monthlyCredits, usedCredits, remaining, percentUsed, the plan
    name, the AI paper-analysis quota (aiAnalysisQuota/aiAnalysisUsed), and
    who answers the hosted AI (assistant: whether it is private AI, and its
    models with their maker and what an answer of each costs in credits).
    """
    return await _cloud_client().get("/api/billing/credits")


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def get_credit_usage() -> Any:
    """Get the team's credit ledger: runs, private AI, stored files, data sent out, grants and top-ups."""
    return await _cloud_client().get("/api/billing/usage")


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def get_usage_analytics(days: int = 30) -> Any:
    """Get dashboard usage analytics (credit consumption over time).

    Args:
        days: Lookback window in days; one of 7, 30, 90 or 180.
    """
    if days not in (7, 30, 90, 180):
        return {"ok": False, "error": "days must be one of 7, 30, 90, 180"}
    return await _cloud_client().get("/api/dashboard/usage", params={"days": days})


_RESOURCE_PROFILES = ("micro", "small", "medium", "large", "gpu", "xlarge", "extreme")


def _sizing(
    vcpu: float | None, ram_gb: float | None, resource_profile: str | None, gpu_count: int | None
) -> dict[str, Any]:
    """The website's compute fields of a run size, or {"error": ...} for a size it would refuse."""
    body: dict[str, Any] = {}
    if resource_profile:
        if resource_profile not in _RESOURCE_PROFILES:
            return {"error": f"resource_profile must be one of: {', '.join(_RESOURCE_PROFILES)}"}
        body["resourceProfile"] = resource_profile
    if vcpu is not None or ram_gb is not None:
        if vcpu is None or ram_gb is None:
            return {"error": "vcpu and ram_gb must be provided together"}
        body["compute"] = {"vcpu": vcpu, "ramGb": ram_gb}
    if gpu_count is not None:
        if resource_profile != "gpu" or not 1 <= gpu_count <= 4:
            return {"error": "gpu_count must be 1 to 4, with resource_profile gpu"}
        body["gpuCount"] = gpu_count
    return body


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def estimate_run_cost(
    vcpu: float | None = None,
    ram_gb: float | None = None,
    resource_profile: str | None = None,
    gpu_count: int | None = None,
) -> Any:
    """Get the credit rate per second/hour of a machine size and whether the plan allows it.

    There is a fixed list of machines. Ask for what the workflow needs: the run
    gets, and is charged for, the smallest machine that covers it. `vcpu` and
    `ramGb` in the answer are that machine, `requested` is what was asked for,
    `notice` says when the machine is larger (tell the user), and `machines`
    lists them all, cheapest first. Also returns the plan's limits and the
    rates every price is computed from. Size the machine with vcpu and ram_gb,
    or resource_profile "gpu" for a GPU worker; with no size the estimate is
    for 2 vCPU / 16 GB. This is a rate, not a prediction of the total. You pay
    by the second from the moment your machine has started until it is switched
    off, also when you cancel. Looking for a machine is free.

    Args:
        vcpu: Virtual CPUs needed, up to 128 (with ram_gb).
        ram_gb: RAM needed in GB, up to 1024 (with vcpu).
        resource_profile: "gpu" for an A10 worker (vcpu and ram_gb then size its
            CPU and RAM). The other names are retired presets that run on fixed
            machines (vCPU / GB RAM): micro 2/8, small 2/16, medium 8/64,
            large 16/128, xlarge 32/256, extreme 128/1024.
        gpu_count: A10 GPUs, 1 to 4; only with resource_profile "gpu".
    """
    sizing = _sizing(vcpu, ram_gb, resource_profile, gpu_count)
    if "error" in sizing:
        return {"ok": False, "error": sizing["error"]}
    return await _cloud_client().post("/api/billing/estimate", json=sizing)


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def list_invoices() -> Any:
    """List the team's billing invoices (Stripe top-ups and subscriptions)."""
    return await _cloud_client().get("/api/billing/invoices")


# ---------------------------------------------------------------------------
# Runs (cloud execution)
# ---------------------------------------------------------------------------


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def list_runs() -> Any:
    """List the team's recent workflow runs, newest first, without their logs.

    Each run includes its id, status (queued | running | completed | failed |
    cancelled | interrupted), workflow id, timestamps and credits used.
    """
    return await _cloud_client().get("/api/runs", params={"view": "summary"})


# What this server hands on is read by an AI model. The website and the desktop app know the passwords and keys of a run
# and leave them out of the answer when they are told who reads it, however a step printed them. An older one takes no
# notice, and the rules of this package hide what they recognise.
_FOR_A_PROGRAM = {"reader": "program"}


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def get_run_status(run_id: str) -> Any:
    """Get a run's current status snapshot.

    Returns id, status, recent logs, errorMessage (if failed), outputLocation,
    durationMs, creditsUsed, createdAt and completedAt. While a run waits for
    its machine, `startup` says how far that is; `charged` on its steps says
    whether the start-up of that machine is paid for. Passwords, tokens and
    keys in the logs read ***.

    Args:
        run_id: The run id returned by submit_run or list_runs.
    """
    return mask_run(await _cloud_client().get(f"/api/runs/{run_id}", params=_FOR_A_PROGRAM))


# A page of the website's event log holds at most 500 events (about 1 MiB);
# a search by type reads at most this many pages per call.
_EVENT_PAGE_MAX = 500
RUN_EVENT_SEARCH_PAGES = 10


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def get_run_events(
    run_id: str, after_seq: int = 0, limit: int = 100, types: list[str] | None = None
) -> Any:
    """Get a page of a run's durable events (lifecycle, node and log events), in order.

    Returns {events, nextAfterSeq, truncated}. truncated: true means stored
    events follow: call again with after_seq=nextAfterSeq. A failing node's
    node_error can lie behind many log events; give types=["node_error"] to
    search several pages for it. Passwords, tokens and keys in the logs read ***.

    Args:
        run_id: The run id.
        after_seq: Return events after this sequence number (0 for the start).
        limit: Events to return, 1 to 500.
        types: Only events of these types (for example node_error, run_failed);
            up to limit of them are searched for across several pages.
    """
    if after_seq < 0 or not 1 <= limit <= _EVENT_PAGE_MAX:
        return {"ok": False, "error": f"after_seq must not be negative and limit must be 1 to {_EVENT_PAGE_MAX}"}
    client = _cloud_client()

    async def page(after: int, size: int) -> dict[str, Any]:
        found = await client.get(
            f"/api/runs/{run_id}/events", params={"after_seq": after, "limit": size, **_FOR_A_PROGRAM})
        if not isinstance(found, dict) or not isinstance(found.get("events"), list):
            raise ApiError("BioNodulo returned an invalid event page.")
        return found

    if not types:
        return mask_run(await page(after_seq, limit))
    wanted = set(types)
    events: list[dict[str, Any]] = []
    cursor = after_seq
    for _ in range(RUN_EVENT_SEARCH_PAGES):
        found = await page(cursor, _EVENT_PAGE_MAX)
        for index, event in enumerate(found["events"]):
            if not isinstance(event, dict) or event.get("type") not in wanted:
                continue
            events.append(event)
            if len(events) == limit:
                more = index < len(found["events"]) - 1 or found.get("truncated") is True
                return mask_run({"events": events, "nextAfterSeq": event.get("seq"), "truncated": more})
        cursor = found.get("nextAfterSeq", cursor)
        if found.get("truncated") is not True:
            return mask_run({"events": events, "nextAfterSeq": cursor, "truncated": False})
    return mask_run({"events": events, "nextAfterSeq": cursor, "truncated": True})


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def get_run_outputs(run_id: str) -> Any:
    """List the output files produced by a run (with download locations).

    Args:
        run_id: The run id.
    """
    # Not masked: a download link carries its own signature and would not open without it.
    return await _cloud_client().get(f"/api/runs/{run_id}/outputs")


@_cloud_registration(mcp.tool(annotations={"openWorldHint": True, "idempotentHint": False}))
@_guard
async def submit_run(
    workflow_id: str,
    vcpu: float | None = None,
    ram_gb: float | None = None,
    resource_profile: str | None = None,
    gpu_count: int | None = None,
    parameters: dict[str, Any] | None = None,
    inputs: dict[str, Any] | None = None,
) -> Any:
    """Submit a workflow for cloud execution. Consumes credits.

    Returns {runId, status: "queued"} — poll with get_run_status. Size the
    machine with vcpu and ram_gb, or resource_profile "gpu" for a GPU worker;
    with no size the run gets 2 vCPU / 16 GB. The run gets, and is charged for,
    the smallest machine that covers the size: `machine` in the answer names
    it, and `notice` says when it is larger than asked for (tell the user).
    estimate_run_cost shows it before the run. A run is charged until its
    machine is switched off, also when it is cancelled.

    Args:
        workflow_id: Id of a saved workflow (see list_workflows).
        vcpu: Virtual CPUs needed, up to 128 (with ram_gb).
        ram_gb: RAM needed in GB, up to 1024 (with vcpu).
        resource_profile: "gpu" for an A10 worker (vcpu and ram_gb then size its
            CPU and RAM). The other names are retired presets that run on fixed
            machines (vCPU / GB RAM): micro 2/8, small 2/16, medium 8/64,
            large 16/128, xlarge 32/256, extreme 128/1024.
        gpu_count: A10 GPUs, 1 to 4; only with resource_profile "gpu".
        parameters: Workflow parameter overrides.
        inputs: Uploads the run reads: {"artifacts": {"<the exact text the step or
            parameter holds, e.g. data/reads.fastq.gz>": {"uploadKey":
            "uploads/<team>/<file>", "kind": "file"}}}; kind is "file" or "directory",
            upload keys come from list_files. A run that names other local files is
            refused; the refusal names them. With the desktop app running,
            desktop_validate_workflow lists them beforehand (preflight.cloud_missing_files).
    """
    sizing = _sizing(vcpu, ram_gb, resource_profile, gpu_count)
    if "error" in sizing:
        return {"ok": False, "error": sizing["error"]}
    body: dict[str, Any] = {"workflowId": workflow_id, **sizing, **_BY_AN_AI}
    if parameters:
        body["parameters"] = parameters
    if inputs:
        body["inputs"] = inputs
    return await _cloud_client().post("/api/runs", json=body)


@_cloud_registration(mcp.tool(annotations={"openWorldHint": True, "destructiveHint": True}))
@_guard
async def cancel_run(run_id: str) -> Any:
    """Cancel a queued or running cloud run.

    The run is charged up to the cancel and until its machine has stopped, also
    while the machine is still starting; before there is a machine it costs
    nothing.

    Args:
        run_id: The run id to cancel.
    """
    return await _cloud_client().post(f"/api/runs/{run_id}/cancel", json=_BY_AN_AI)


# ---------------------------------------------------------------------------
# Workflows
# ---------------------------------------------------------------------------


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def list_workflows() -> Any:
    """List the team's saved workflows (id, name, description, updated time)."""
    return await _cloud_client().get("/api/workflows")


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def get_workflow(workflow_id: str) -> Any:
    """Get a saved workflow, including its node-graph definition.

    Secrets in node fields (passwords, tokens, API keys, webhook addresses)
    and credentials inside URLs, request bodies and commands read as *** when
    set; write the value back unchanged to keep it.

    Args:
        workflow_id: The workflow id.
    """
    workflow = await _cloud_client().get(f"/api/workflows/{workflow_id}")
    if isinstance(workflow, dict) and "definition" in workflow:
        return {**workflow, "definition": mask_definition(workflow["definition"])}
    return workflow


def _some_of(places: list[str]) -> str:
    return ", ".join(places[:3]) + (f" and {len(places) - 3} more" if len(places) > 3 else "")


def _credential_lost(refused: list[str]) -> dict[str, Any]:
    return {"ok": False, "error": (
        f"Nothing was saved: {_some_of(refused)} would lose a credential you read as *** (or as omitted). A *** keeps "
        "its value only at the node id and parameter where you read it: write it back there unchanged, or ask the user "
        "to change it in the editor."
    )}


def _with_unset_warning(result: Any, unset: list[str]) -> Any:
    """The answer of a save, with the places that hold a mask nothing is stored for named in front."""
    if not unset or not isinstance(result, dict):
        return result
    return {"warning": (
        f"Saved, but {_some_of(unset)} has no value where you wrote ***: a *** read at another place is not copied. Ask "
        "the user to enter it in the editor. If you meant the asterisks as text, nothing is missing."
    ), **result}


@_cloud_registration(mcp.tool(annotations={"openWorldHint": True, "idempotentHint": False}))
@_guard
async def create_workflow(
    name: str,
    description: str | None = None,
    definition: dict[str, Any] | None = None,
) -> Any:
    """Create a new workflow in the team's workspace.

    A secret copied as *** from get_workflow has no value here: the answer's
    warning names each such field, and the user enters it in the editor.

    Args:
        name: Workflow name.
        description: Optional description.
        definition: Optional node-graph definition ({nodes: [...], edges: [...]}).
    """
    body: dict[str, Any] = {"name": name, **_BY_AN_AI}
    if description is not None:
        body["description"] = description
    unset: list[str] = []
    if definition is not None:
        body["definition"], refused, unset = restore_definition(definition, {})
        if refused:
            return _credential_lost(refused)
    return _with_unset_warning(await _cloud_client().post("/api/workflows", json=body), unset)


@_cloud_registration(mcp.tool(annotations={"openWorldHint": True, "idempotentHint": True}))
@_guard
async def update_workflow(
    workflow_id: str,
    name: str | None = None,
    description: str | None = None,
    definition: dict[str, Any] | None = None,
) -> Any:
    """Update a workflow's name, description and/or node-graph definition.

    A value written back as get_workflow returned it keeps the stored secret.
    A value changed around a ***, or moved to another node id or parameter, is
    refused and nothing is saved. A *** at a new place (a copied node) has no
    value: the answer's warning names it, and the user enters it in the editor.

    Args:
        workflow_id: The workflow id.
        name: New name (optional).
        description: New description (optional).
        definition: New node-graph definition (optional).
    """
    body: dict[str, Any] = {}
    if name is not None:
        body["name"] = name
    if description is not None:
        body["description"] = description
    if definition is not None:
        body["definition"] = definition
    if not body:
        return {"ok": False, "error": "Provide at least one of name, description, definition"}
    body.update(_BY_AN_AI)
    client = _cloud_client()
    unset: list[str] = []
    if may_hold_a_mask(definition):
        stored = await client.get(f"/api/workflows/{workflow_id}")
        body["definition"], refused, unset = restore_definition(
            definition, stored.get("definition") if isinstance(stored, dict) else None)
        if refused:
            return _credential_lost(refused)
    return _with_unset_warning(await client.put(f"/api/workflows/{workflow_id}", json=body), unset)


@_cloud_registration(mcp.tool(annotations={"openWorldHint": True, "destructiveHint": True}))
@_guard
async def delete_workflow(workflow_id: str) -> Any:
    """Delete a workflow. This cannot be undone.

    Args:
        workflow_id: The workflow id to delete.
    """
    return await _cloud_client().delete(f"/api/workflows/{workflow_id}")


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


# One answer of GET /api/files reads a bounded number of storage pages, so it
# can be short or empty while more files follow; a listing follows the cursor
# this many times at most.
FILE_LIST_REQUESTS = 5
_FILE_LIST_MAX = 2000


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def list_files(limit: int = 500) -> Any:
    """List the team's files: uploads and run outputs (key, name, size, source), newest first.

    Returns {items, truncated}; truncated: true means the team has more files
    than were listed. Rows carry no download link: get one for a file with
    get_download_url.

    Args:
        limit: Files to list at most, 1 to 2000.
    """
    if not 1 <= limit <= _FILE_LIST_MAX:
        return {"ok": False, "error": f"limit must be 1 to {_FILE_LIST_MAX}"}
    client = _cloud_client()
    files: list[Any] = []
    truncated = False
    params: dict[str, Any] = {"presign": "0", "limit": limit}
    for _ in range(FILE_LIST_REQUESTS):
        page = await client.get("/api/files", params=params, envelope=True)
        rows = page.get("data") if isinstance(page, dict) else None
        if not isinstance(rows, list):
            raise ApiError("BioNodulo returned an invalid file listing.")
        room = limit - len(files)
        files.extend(rows[:room])
        truncated = page.get("truncated") is True or len(rows) > room
        cursor = page.get("nextCursor")
        if not truncated or not isinstance(cursor, str) or not cursor or len(files) >= limit:
            break
        params = {"presign": "0", "cursor": cursor, "limit": limit - len(files)}
    files.sort(key=lambda row: str(row.get("updatedAt", "")) if isinstance(row, dict) else "", reverse=True)
    return {"items": files, "truncated": truncated}


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def get_download_url(key: str, source: str = "upload") -> Any:
    """Get a temporary download link (15 minutes) for one file of list_files.

    The link grants access to the file: share it only with the user.

    Args:
        key: Storage key from list_files.
        source: The file source from list_files, either upload or output.
    """
    if source not in {"upload", "output"}:
        raise ToolError("source must be upload or output")
    url = await _cloud_client().redirect_target("/api/files/download", params={"key": key, "source": source})
    return {"key": key, "source": source, "url": url, "expires_in_seconds": 900}


@_cloud_registration(mcp.tool(annotations={"openWorldHint": True, "idempotentHint": False}))
@_guard
async def get_upload_url(filename: str, size: int, content_type: str = "application/octet-stream") -> Any:
    """Get a presigned URL to upload a file to the team's storage.

    Args:
        filename: Name of the file to upload.
        size: Exact file size in bytes; the server verifies this after upload.
        content_type: MIME type of the file.
    """
    if size < 0:
        raise ToolError("size must be non-negative")
    return await _cloud_client().post(
        "/api/files/presign", json={"filename": filename, "size": size, "contentType": content_type}
    )


@_cloud_registration(mcp.tool(annotations={"openWorldHint": True, "idempotentHint": True}))
@_guard
async def complete_file_upload(key: str) -> Any:
    """Verify and finish an upload after PUT succeeds at the presigned URL.

    Args:
        key: Storage key returned by get_upload_url.
    """
    return await _cloud_client().post("/api/files/complete", json={"key": key})


@_cloud_registration(mcp.tool(annotations={"openWorldHint": True, "destructiveHint": True}))
@_guard
async def delete_file(key: str, source: str = "upload") -> Any:
    """Delete a file from the team's storage.

    Args:
        key: Storage key from list_files.
        source: The file source from list_files, either upload or output.
    """
    if source not in {"upload", "output"}:
        raise ToolError("source must be upload or output")
    return await _cloud_client().post("/api/files/delete", json={"key": key, "source": source})


# ---------------------------------------------------------------------------
# Hosted AI
# ---------------------------------------------------------------------------


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def get_ai_analysis(
    analysis_id: str | None = None, doi: str | None = None
) -> Any:
    """Get the status/result of an AI paper analysis (paper -> workflow).

    Analyses are started from the website's /build DOI flow. Provide exactly
    one of analysis_id or doi.

    Args:
        analysis_id: Id of a previously started analysis.
        doi: DOI of the analyzed paper (looks up your team's analysis).
    """
    if bool(analysis_id) == bool(doi):
        return {"ok": False, "error": "Provide exactly one of analysis_id or doi"}
    params = {"id": analysis_id} if analysis_id else {"doi": doi}
    return await _cloud_client().get("/api/ai/status", params=params)


#: The website ends an answer itself after 280 seconds. One that is given up before is charged all the same.
AI_ANSWER_SECONDS = 290


@_cloud_registration(mcp.tool(annotations={"openWorldHint": True, "idempotentHint": False}))
@_guard
async def chat_with_bionodulo_ai(
    message: str,
    system_prompt: str | None = None,
    model: str = "bionodulo-ai",
) -> Any:
    """Send a chat message to the hosted BioNodulo AI (OpenAI-compatible).

    Who answers depends on the plan. On the free plan free services of third
    parties do, at no cost; they may keep what they are sent and train on it.
    On a paid plan private AI does: nothing is stored, and every answer costs
    credits of the team. Without BIONODULO_TEAM_ID a paid team of the user pays.

    Args:
        message: The user message.
        system_prompt: Optional system prompt.
        model: 'bionodulo-ai' leaves the choice to the service. On a paid plan
            also the id of a model that get_credit_balance lists (assistant).
    """
    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": message})
    # Only private AI answers at the address of its own: a website from before it does
    # not know that address, and would have a free service answer at the other one.
    private = "private/" if model.startswith("bionodulo-private-") else ""
    return await _cloud_client().post(
        f"/api/ai/proxy/{private}v1/chat/completions",
        json={"model": model, "messages": messages, "stream": False},
        timeout=AI_ANSWER_SECONDS,
    )


# ---------------------------------------------------------------------------
# Collaboration & team
# ---------------------------------------------------------------------------


@_cloud_registration(mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": True}))
@_guard
async def list_collab_invites(workflow_id: str) -> Any:
    """List share-link invites for a workflow.

    Args:
        workflow_id: The workflow id.
    """
    return await _cloud_client().get(
        "/api/collab/invites", params={"workflowId": workflow_id}
    )


@_cloud_registration(mcp.tool(annotations={"openWorldHint": True, "idempotentHint": False}))
@_guard
async def create_collab_invite(workflow_id: str, role: str = "viewer") -> Any:
    """Create a share link (bni_ token) for a workflow.

    Args:
        workflow_id: The workflow id.
        role: 'viewer' or 'editor'.
    """
    if role not in ("viewer", "editor"):
        return {"ok": False, "error": "role must be 'viewer' or 'editor'"}
    return await _cloud_client().post(
        "/api/collab/invites", json={"workflowId": workflow_id, "role": role}
    )


@_cloud_registration(mcp.tool(annotations={"openWorldHint": True, "destructiveHint": True}))
@_guard
async def revoke_collab_invite(invite_id: str) -> Any:
    """Revoke a workflow share-link invite.

    Args:
        invite_id: The invite id (from list_collab_invites).
    """
    return await _cloud_client().delete("/api/collab/invites", params={"id": invite_id})


@_cloud_registration(mcp.tool(annotations={"openWorldHint": True, "idempotentHint": False}))
@_guard
async def invite_team_member(email: str) -> Any:
    """Invite someone to the team by email (sends a Clerk organization invite).

    Args:
        email: Email address to invite.
    """
    return await _cloud_client().post("/api/team/invite", json={"email": email})


# ---------------------------------------------------------------------------
# Local desktop app (optional — requires the BioNodulo desktop backend)
# ---------------------------------------------------------------------------


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
@_guard
async def desktop_status() -> Any:
    """Check whether a local BioNodulo desktop app is running and reachable.

    Returns the backend's URL and how it was found: environment
    (BIONODULO_DESKTOP_URL), discovery (the running desktop app announced it)
    or development (the default of a backend started by hand).
    """
    client, found_by = await _found_desktop()
    if await client.ping():
        return {"ok": True, "url": client.base_url, "found_by": found_by, "status": "reachable"}
    return {
        "ok": False,
        "error": (
            f"No BioNodulo desktop app reachable at {client.base_url} (found by {found_by}). "
            "Start BioNodulo Desktop, or run `python main.py --dev --port 8765`, or set BIONODULO_DESKTOP_URL."
        ),
    }


_NODE_PAGE_MAX = 200


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
@_guard
async def desktop_list_node_types(search: str | None = None, limit: int = 50, offset: int = 0) -> Any:
    """List node types of the desktop app's catalogue, one page at a time.

    Returns {total, offset, limit, nodes: [{node_type, display_name, category}]};
    read one node's inputs and outputs with desktop_get_node_info.

    Args:
        search: Optional case-insensitive filter on the node type and display name.
        limit: Nodes per page, 1 to 200.
        offset: Nodes to skip, from the previous page's offset + limit.
    """
    if not 1 <= limit <= _NODE_PAGE_MAX:
        return {"ok": False, "error": f"limit must be between 1 and {_NODE_PAGE_MAX}"}
    if offset < 0:
        return {"ok": False, "error": "offset must not be negative"}
    info = await (await _desktop_client()).get("/api/object_info")
    if not isinstance(info, dict):
        return {"ok": False, "error": "The desktop app returned an invalid node catalogue."}
    needle = (search or "").strip().lower()
    nodes = []
    for node_type, meta in info.items():
        meta = meta if isinstance(meta, dict) else {}
        display_name = meta.get("display_name") or node_type
        if needle and needle not in node_type.lower() and needle not in str(display_name).lower():
            continue
        nodes.append({"node_type": node_type, "display_name": display_name, "category": meta.get("category")})
    return {"total": len(nodes), "offset": offset, "limit": limit, "nodes": nodes[offset:offset + limit]}


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
@_guard
async def desktop_get_node_info(node_type: str) -> Any:
    """Get full metadata for one node type (inputs, outputs, parameters).

    Args:
        node_type: Node class name, e.g. 'AlphaFoldDBNode' or 'AIDataExtractionNode'.
    """
    return await (await _desktop_client()).get(f"/api/object_info/{node_type}")


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
@_guard
async def desktop_list_templates() -> Any:
    """List the desktop app's built-in workflow templates."""
    return await (await _desktop_client()).get("/api/workflow_templates")


@mcp.tool(annotations={"openWorldHint": False, "idempotentHint": True})
@_guard
async def desktop_validate_workflow(workflow: dict[str, Any]) -> Any:
    """Validate a workflow definition locally (structure + environment readiness).

    A field that reads *** in a workflow from get_workflow counts as filled in.
    preflight.cloud_missing_files of the answer names the files a cloud run
    would not find unless they are uploaded with it.

    Args:
        workflow: Workflow JSON document ({nodes: [...], edges: [...], ...}).
    """
    return await (await _desktop_client()).post(
        "/api/workflow/validate", json={"workflow": with_words_for_masks(workflow)})


@mcp.tool(annotations={"openWorldHint": False, "idempotentHint": False})
@_guard
async def desktop_submit_run(
    workflow: dict[str, Any],
    name: str = "mcp-run",
    dry_run: bool = False,
    no_cache: bool = False,
    parameters: dict[str, Any] | None = None,
) -> Any:
    """Submit a workflow to the local desktop execution engine.

    Returns {run_id, status: "queued"} — poll with desktop_get_run. A workflow
    or a run parameter with *** where a password, key or address belongs is
    refused, except in a dry run.

    Args:
        workflow: Workflow JSON document ({nodes: [...], edges: [...], ...}).
        name: Human-readable run name (prefix of the generated run_id).
        dry_run: If true, only preview the execution plan without running.
        no_cache: If true, bypass the result cache.
        parameters: Workflow parameter overrides.
    """
    # The app checks the values of the steps, not the parameters of the run: it would run with the asterisks.
    masked = [f"'{name}'" for name, value in (parameters or {}).items() if is_only_a_mask(value, name)]
    if masked and not dry_run:
        return {"ok": False, "error": (
            f"Nothing was started: the run parameter {_some_of(masked)} holds *** where a credential belongs. "
            "*** is what you read in place of a value the person typed. Ask the person for the value, "
            "or to start the run in the app."
        )}
    body: dict[str, Any] = {
        "workflow": with_words_for_masks(workflow) if dry_run else workflow,
        "name": name,
        "dry_run": dry_run,
        "no_cache": no_cache,
    }
    if parameters:
        body["parameters"] = parameters
    return await (await _desktop_client()).post("/api/runs", json=body)


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
@_guard
async def desktop_get_run(run_id: str) -> Any:
    """Get a local run's status and result.

    Statuses: pending | running | completed | failed | cancelled | interrupted.
    The run's workflow is named (workflow_id, workflow_name) and counted
    (node_count), not returned: its node parameters can hold keys and passwords.
    Passwords, tokens and keys in the run's parameters and texts read ***.

    Args:
        run_id: The local run id (from desktop_submit_run).
    """
    run = await (await _desktop_client()).get(f"/api/runs/{run_id}", params=_FOR_A_PROGRAM)
    if isinstance(run, dict) and "workflow" in run:
        workflow = run.pop("workflow")
        nodes = workflow.get("nodes") if isinstance(workflow, dict) else None
        run["node_count"] = len(nodes) if isinstance(nodes, (list, dict)) else 0
    return mask_run(run)


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
@_guard
async def desktop_get_run_logs(run_id: str, offset: int = 0, limit: int = 200) -> Any:
    """Get per-node stdout/stderr logs for a local run.

    Passwords, tokens and keys in the logs read ***. A line longer than about
    65,000 characters is cut and ends in "[... N more characters]".

    Args:
        run_id: The local run id.
        offset: Log offset for pagination.
        limit: Maximum number of log entries.
    """
    return mask_run(await (await _desktop_client()).get(
        f"/api/runs/{run_id}/logs", params={"offset": offset, "limit": limit, **_FOR_A_PROGRAM}
    ))


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
@_guard
async def desktop_get_queue() -> Any:
    """Get the local run queue state ({pending, running})."""
    return mask_run(await (await _desktop_client()).get("/api/queue", params=_FOR_A_PROGRAM))


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
@_guard
async def desktop_get_history() -> Any:
    """Get the local run history (finished runs)."""
    return mask_run(await (await _desktop_client()).get("/api/history", params=_FOR_A_PROGRAM))


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
@_guard
async def desktop_get_system_stats() -> Any:
    """Get host system stats from the desktop app (CPU, memory, GPU, tools)."""
    return await (await _desktop_client()).get("/api/system_stats")


# ---------------------------------------------------------------------------
# Resources
# ---------------------------------------------------------------------------


@_cloud_registration(mcp.resource("bionodulo://account"))
async def account_resource() -> str:
    """Current BioNodulo account snapshot (user + team)."""
    try:
        data = await _cloud_client().get("/api/me")
    except (ApiError, AuthError) as exc:
        data = {"error": str(exc)}
    return json.dumps(data, indent=2)


@_cloud_registration(mcp.resource("bionodulo://credits"))
async def credits_resource() -> str:
    """Current team credit balance and plan."""
    try:
        data = await _cloud_client().get("/api/billing/credits")
    except (ApiError, AuthError) as exc:
        data = {"error": str(exc)}
    return json.dumps(data, indent=2)


@_cloud_registration(mcp.resource("bionodulo://runs"))
async def runs_resource() -> str:
    """Recent cloud workflow runs (up to 50), without their logs and inputs (see get_run_status)."""
    try:
        data = await _cloud_client().get("/api/runs", params={"view": "summary"})
    except (ApiError, AuthError) as exc:
        data = {"error": str(exc)}
    return json.dumps(data, indent=2)


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------


@_cloud_registration(mcp.prompt)
def run_status_report(run_id: str) -> str:
    """Summarize the status, events and outputs of a cloud run."""
    return (
        f"Use get_run_status, get_run_events and get_run_outputs for run "
        f"'{run_id}', then summarize: overall status, timeline, credits used, "
        "any errors, and the outputs produced."
    )


@_cloud_registration(mcp.prompt)
def troubleshoot_failed_run(run_id: str) -> str:
    """Diagnose why a run failed and suggest fixes."""
    return (
        f"Investigate failed run '{run_id}': call get_run_status for the error "
        "message, get_run_events for the failing node/step, and (if this was a "
        "local run) desktop_get_run_logs for stdout/stderr. Explain the root "
        "cause and suggest a concrete fix or a retry strategy."
    )


@_cloud_registration(mcp.prompt)
def plan_cloud_run(workflow_id: str) -> str:
    """Prepare and cost-check a cloud run before submitting it."""
    return (
        f"Help me run workflow '{workflow_id}' in the cloud: fetch it with "
        "get_workflow, check my balance with get_credit_balance, estimate the "
        "cost for a suitable resource profile with estimate_run_cost, then "
        "confirm the parameters with me before calling submit_run."
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    import argparse
    import io
    import sys

    # On Windows a pipe takes the code page of the system, and the paths that
    # "install" prints hold the person's name: a letter the code page has no
    # code for is escaped, instead of ending the registration half-way.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")

    parser = argparse.ArgumentParser(
        prog="bionodulo-mcp",
        description="BioNodulo MCP server (stdio for local clients, HTTP for remote).",
    )
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="Run the MCP server (default)")
    serve.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="stdio for Claude/Codex desktop clients; http for remote connectors",
    )
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8787)
    serve.add_argument("--path", default="/mcp")

    install = sub.add_parser(
        "install", help="Register this server with Claude Code/Desktop and Codex"
    )
    install.add_argument(
        "--client",
        choices=["claude-code", "claude-desktop", "codex", "all"],
        default="all",
    )
    install.add_argument("--mode", choices=["remote", "personal"], default="remote")
    install.add_argument("--url", default="https://bionodulo.com/api/mcp")
    install.add_argument("--clerk-secret-key", default=None,
                         help="Personal cloud mode only; prefer CLERK_SECRET_KEY environment")
    install.add_argument(
        "--user-email",
        default=None,
        help="BioNodulo account email (used to mint Clerk session tokens)",
    )

    args = parser.parse_args()

    if args.command == "install":
        from .install import install_clients

        install_clients(
            client=args.client,
            clerk_secret_key=args.clerk_secret_key or (os.environ.get("CLERK_SECRET_KEY") if args.mode == "personal" else None),
            user_email=args.user_email or (os.environ.get("BIONODULO_USER_EMAIL") if args.mode == "personal" else None),
            mode=args.mode,
            url=args.url,
        )
        return

    transport = getattr(args, "transport", "stdio")
    if transport == "http":
        if args.host not in {"127.0.0.1", "::1", "localhost"}:
            parser.error("Personal HTTP transport is restricted to loopback. Use the hosted OAuth endpoint for remote clients.")
        if not os.environ.get("BIONODULO_MCP_TOKEN"):
            parser.error("Personal HTTP transport requires BIONODULO_MCP_TOKEN.")
        mcp.run(
            transport="streamable-http",
            host=args.host,
            port=args.port,
            path=args.path,
        )
    else:
        mcp.run()


if __name__ == "__main__":
    main()
