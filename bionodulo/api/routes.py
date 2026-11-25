"""Core REST endpoints for workflows, runs, the queue, and the workspace."""

from __future__ import annotations

import asyncio
import sqlite3
import json
import logging
import os
import re
import shutil
import stat as stat_module
import tarfile
import tempfile
import uuid
import time
from dataclasses import replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, BinaryIO

from fastapi import APIRouter, HTTPException, Request, UploadFile, File, Form, Query
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response

from bionodulo import __version__
from bionodulo.api.app_state import app_state, setting_literal
from bionodulo.api.gates import is_tunnel_request
from bionodulo.api.system_stats import router as system_stats_router
from bionodulo.api.previews import router as previews_router
from bionodulo.api.rate_limits import limiter
from bionodulo.api.schemas import (
    DependencyTreeRequest,
    ImportWorkflowRequest,
    ManagerDiagnoseRequest,
    PauseRequestResolveRequest,
    QueueReorderRequest,
    RunCreateRequest,
    ValidationRequest,
    WorkflowExportRequest,
    WorkflowTriggerEvaluateRequest,
)
from bionodulo.contract.release import CONTRACT_VERSION, HealthInfo
from bionodulo.core.config import Settings
from bionodulo.core.credentials import redact_tree
from bionodulo.core.events import EventHub
from bionodulo.core.paths import (
    ensure_within,
    is_sensitive_workspace_path,
    run_id_stem,
    safe_child,
    safe_run_dir,
    sensitive_path_check,
)
from bionodulo.execution.checkpoints import CheckpointManifest
from bionodulo.execution.events import (
    INSTALL_LOG,
    NODE_START,
    NODE_TERMINAL_EVENTS,
    QUEUE_FINISH,
    QUEUE_START,
    RUN_SUBMITTED,
)
from bionodulo.execution.queue import RunQueue, RunStatus, node_failure_reason
from bionodulo.execution.run_store import RUN_EVENT_RETENTION
from bionodulo.workflow.export import export_workflow
from bionodulo.workflow.trigger_runner import WorkflowTriggerRunner
from bionodulo.environments.store import (
    delete_env_dir,
    duplicate_env_dir,
    get_env_dir,
    list_all_envs,
    set_env_meta,
)
from bionodulo.manager.diagnostics import host_diagnostics, invalidate_host_diagnostics
from bionodulo.nodes.builtin.workflow_enhancement import PauseResumeNode
from bionodulo.manager.resolver import _resolve_workflow_async
from bionodulo.workflow.graph import edge_source, edge_target, upstream_nodes
from bionodulo.workflow.ui_nodes import is_ui_only
from bionodulo.workflow.validation import ValidationResult, node_id_errors, validate_workflow

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
logger = logging.getLogger(__name__)


def _track_background_task(task: asyncio.Task[Any], label: str) -> None:
    """Log unhandled exceptions from fire-and-forget asyncio tasks."""

    def _on_done(done: asyncio.Task[Any]) -> None:
        try:
            done.result()
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("%s failed", label)

    task.add_done_callback(_on_done)


def _derive_category(name: str, description: str, tools: list[str]) -> str:
    text = (name + " " + description).lower()
    tool_text = " ".join(tools).lower()
    combined = text + " " + tool_text
    if any(k in combined for k in ("single cell", "cell ranger", "cellranger", "10x")):
        return "Single Cell"
    if any(k in combined for k in ("rna-seq", "rnaseq", "expression", "deseq2", "salmon", "kallisto", "featurecounts", "stringtie")):
        return "RNA-Seq"
    if any(k in combined for k in ("variant", "vcf", "gatk", "freebayes", "bcftools", "haplotypecaller")):
        return "Variant"
    if any(k in combined for k in ("metagenom", "microbial", "kraken", "metaphlan", "bracken", "humann")):
        return "Metagenomics"
    if any(k in combined for k in ("assembly", "spades", "megahit", "quast")):
        return "Assembly"
    if any(k in combined for k in ("phylo", "tree", "iq-tree", "mafft")):
        return "Phylogenetics"
    if any(k in combined for k in ("chip", "atac", "macs2")):
        return "ChIP-Seq"
    if any(k in combined for k in ("fastq", "qc", "fastqc", "multiqc", "fastp", "trimmomatic")):
        return "QC"
    if any(k in combined for k in ("visualization", "ggplot", "plot", "heatmap", "image_preview", "r_plot", "r_pheatmap")):
        return "Visualization"
    if any(k in combined for k in ("biopython", "blast", "sequence", "seqio", "translate", "biostrings")):
        return "Sequence"
    if any(k in combined for k in ("wgs", "whole genome")):
        return "WGS"
    if any(k in combined for k in ("align", "bwa", "bowtie", "minimap", "star", "hisat")):
        return "Alignment"
    return "Other"


def _derive_tags(name: str, description: str, tools: list[str]) -> list[str]:
    text = (name + " " + description).lower()
    tags: set[str] = set()
    keywords = [
        (["qc", "fastq", "quality", "fastqc", "multiqc"], "qc"),
        (["rna", "expression", "deseq2", "salmon", "kallisto"], "rna"),
        (["variant", "vcf", "snp", "gatk", "freebayes"], "variant"),
        (["assembly", "genome", "spades", "megahit"], "assembly"),
        (["phylo", "tree", "alignment", "mafft", "iqtree"], "phylo"),
        (["chip", "epigenetics", "peak", "macs2"], "chip"),
        (["meta", "taxonomy", "microbiome", "kraken", "metaphlan"], "meta"),
        (["sc", "10x", "single cell", "cell ranger", "cellranger"], "sc"),
        (["visualization", "plot", "ggplot", "heatmap", "image"], "viz"),
        (["sequence", "blast", "biopython", "seqio", "translate"], "sequence"),
        (["r", "ggplot2", "pheatmap", "deseq2"], "r"),
        (["wgs", "whole genome"], "wgs"),
        (["align", "bwa", "bowtie", "minimap", "star"], "align"),
    ]
    for group, tag in keywords:
        for kw in group:
            if kw in text:
                tags.add(tag)
                break
    for tool in tools:
        tags.add(tool.lower())
    return sorted(tags)


router = APIRouter()
router.include_router(system_stats_router)
router.include_router(previews_router)


_CATALOG_LOCK = Path(__file__).resolve().parents[1] / "nodes" / "generated" / "catalog.lock.json"


@lru_cache(maxsize=1)
def _catalog_digest() -> str | None:
    """The digest the shipped catalogue lock records, read once; null when the lock is missing or unreadable."""
    try:
        digest = json.loads(_CATALOG_LOCK.read_text(encoding="utf-8")).get("catalog_digest")
    except (OSError, ValueError, AttributeError):
        return None
    return digest if isinstance(digest, str) else None


@router.get("/health", response_model=HealthInfo)
async def health_check() -> HealthInfo:
    """Liveness probe, and which release this backend is: the website compares the commit with its pin."""
    return HealthInfo(
        status="ok",
        version=__version__,
        commit=os.environ.get("BIONODULO_APP_COMMIT", "").strip() or None,
        catalog_digest=_catalog_digest(),
        contract_version=CONTRACT_VERSION,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_registry(request: Request) -> Any:
    return request.app.state.node_registry


def _get_settings(request: Request) -> Settings:
    return request.app.state.settings


def _get_queue(request: Request) -> RunQueue:
    queue = app_state(request).run_queue
    if queue is None:
        # Shared-editor mode: this backend does not execute workflows. Runs are
        # submitted to the cloud Batch runner from the client instead.
        raise HTTPException(
            status_code=503,
            detail="This editor does not run workflows; runs execute in the cloud.",
        )
    return queue


def _get_event_hub(request: Request) -> EventHub:
    return request.app.state.event_hub


def _setting_bool(request: Request, key: str, default: bool = False) -> bool:
    value = setting_literal(request, key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _require_execute_permission(request: Request, workflow_id: str | None) -> dict[str, Any] | None:
    """Gate run/queue mutations when collaborative permissions are enabled.

    In local (single-user) mode collaboration is off and the whole app is
    unauthenticated by design, so this is a no-op. When collaboration is on,
    a valid token is *always* required — a missing ``workflow_id`` no longer
    silently bypasses the check — and an execute role is additionally required
    on the specific workflow when one is identified. Guest tokens issued for a
    collaboration invite never run anything, and a request through the
    collaboration tunnel cannot skip the role check by omitting the workflow id.
    """
    if not _setting_bool(request, "bionodulo.collab.enabled", False):
        return None
    # Collaboration is off unless the user turns it on, and never on in the
    # shared editor, so its auth stack loads only here.
    from bionodulo.api.auth_dependencies import require_auth_payload
    from bionodulo.api.collab_dependencies import require_workflow_role
    from bionodulo.collab.auth import COLLAB_GUEST_SCOPE

    payload = require_auth_payload(request)
    if payload.get("scope") == COLLAB_GUEST_SCOPE:
        raise HTTPException(status_code=403, detail="Collaboration guests cannot run workflows on this host")
    if workflow_id:
        user_id = payload.get("sub", "")
        require_workflow_role(request, workflow_id, user_id, "execute")
    elif is_tunnel_request(request):
        raise HTTPException(status_code=403, detail="A workflow id is required to run through a collaboration link")
    return payload


def _safe_path(path_str: str, root: Path) -> Path:
    return ensure_within(Path(path_str), root)


def _reject_sensitive_workspace_path(target: Path, settings: Settings) -> None:
    """403 for dot-paths, credential files and this install's settings/config.

    Checked before any existence test so the response does not reveal whether
    such a file is present.
    """
    if is_sensitive_workspace_path(target, settings):
        raise HTTPException(status_code=403, detail="This workspace file is not accessible")


_BUNDLED_TEMPLATE_DATA_ROOT = (REPO_ROOT / "templates" / "data").resolve()


def _safe_cloud_input_source(path_str: str, settings: Settings) -> Path:
    """Resolve a workspace input or a read-only bundled template fixture.

    Templates name their bundled inputs ``templates/data/...``, which a desktop
    install keeps next to the code under ``REPO_ROOT`` rather than in the
    workspace. Only that public fixture subtree may fall back outside the
    workspace; all other paths keep the normal workspace-containment contract,
    and sensitive workspace files are refused with 403.
    """
    workspace_target = _safe_path(path_str, settings.project_root)
    _reject_sensitive_workspace_path(workspace_target, settings)
    if workspace_target.exists():
        return workspace_target

    prefix = "templates/data/"
    if "\\" in path_str or not path_str.startswith(prefix):
        return workspace_target
    relative = path_str[len(prefix):]
    if not relative:
        return workspace_target
    return ensure_within(Path(relative), _BUNDLED_TEMPLATE_DATA_ROOT)


# Upper bounds for the (polling) log endpoint so a chatty tool can't OOM the
# server or return an unbounded JSON array.
LOG_MAX_BYTES_PER_FILE = 2 * 1024 * 1024
LOG_DEFAULT_LIMIT = 5000
LOG_MAX_LIMIT = 50000


def _safe_run_dir(settings: Settings, run_id: str) -> Path:
    """Resolve ``runs/{run_id}`` and guarantee it stays inside the runs root.

    Raises ``HTTPException(400)`` for malformed or traversal-style run ids.
    """
    try:
        return safe_run_dir(settings.project_root / "runs", run_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid run id") from exc


def _pause_requests_dir(settings: Settings) -> Path:
    return settings.project_root / "pause_requests"


def _workflow_triggers_dir(settings: Settings) -> Path:
    return settings.project_root / "workflow_triggers"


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


def _resolve_resume_checkpoint(settings: Settings, descriptor: dict[str, Any] | None) -> dict[str, Any] | None:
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
    if body.pause_file:
        candidate = (settings.project_root / body.pause_file).resolve()
    elif body.run_id and body.node_id:
        candidate = (pause_dir / f"{body.run_id}__{body.node_id}.json").resolve()
    elif body.node_id:
        candidate = (pause_dir / f"{body.node_id}.json").resolve()
    else:
        raise HTTPException(status_code=400, detail="run_id and node_id, node_id, or pause_file is required")

    try:
        candidate.relative_to(pause_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="pause request must be inside the workspace pause_requests directory") from exc
    if not candidate.exists() and body.run_id and body.node_id and not body.pause_file:
        legacy_candidate = (pause_dir / f"{body.node_id}.json").resolve()
        try:
            legacy_candidate.relative_to(pause_dir)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="pause request must be inside the workspace pause_requests directory") from exc
        if legacy_candidate.exists():
            candidate = legacy_candidate
    if not candidate.exists():
        raise HTTPException(status_code=404, detail=f"Pause request not found: {candidate.name}")
    return candidate


# ---------------------------------------------------------------------------
# Registry / Object Info
# ---------------------------------------------------------------------------

def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    """Whether an If-None-Match header names ``etag`` (weak comparison)."""
    if not if_none_match:
        return False
    opaque = etag.removeprefix("W/")
    candidates = [candidate.strip() for candidate in if_none_match.split(",")]
    return any(candidate == "*" or candidate.removeprefix("W/") == opaque for candidate in candidates)


def _accepts_gzip(accept_encoding: str | None) -> bool:
    """Whether an Accept-Encoding header allows a gzip response."""
    for element in (accept_encoding or "").split(","):
        coding, _, parameters = element.partition(";")
        if coding.strip().lower() not in ("gzip", "x-gzip", "*"):
            continue
        weight = parameters.strip().lower()
        if weight.startswith("q="):
            try:
                return float(weight[2:]) > 0
            except ValueError:
                return False
        return True
    return False


@router.get("/object_info")
async def list_object_info(request: Request) -> Response:
    """List all registered node metadata.

    The body is encoded and compressed once per change to the registry, not
    per request, and a client that still holds the current one gets a 304.
    """
    registry = _get_registry(request)
    # Answered here from the cached bytes when they are current. Only a
    # rebuild goes to a worker thread, whose pool also runs node bodies and
    # may have no thread free while long steps run.
    payload = registry.cached_object_info_payload()
    if payload is None:
        payload = await asyncio.to_thread(registry.object_info_payload)
    body, compressed, etag = payload
    headers = {"ETag": etag, "Cache-Control": "no-cache", "Vary": "Accept-Encoding"}
    if _etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    # The shared editor answers only the website's proxy, which hands the body
    # it reads to the browser together with the headers it received. Its HTTP
    # client has decompressed that body by then, so a Content-Encoding from
    # here would be wrong for the bytes the browser gets.
    if _accepts_gzip(request.headers.get("accept-encoding")) and not app_state(request).cloud_settings.editor_mode:
        headers["Content-Encoding"] = "gzip"
        body = compressed
    return Response(content=body, media_type="application/json", headers=headers)


@router.get("/object_info/{node_id}")
async def get_object_info(request: Request, node_id: str) -> dict[str, Any]:
    """Get metadata for a single registered node."""
    registry = _get_registry(request)
    from bionodulo.nodes.registry_catalog import RegistryCatalogError

    try:
        if node_id.startswith("biotools_"):
            # A bio.tools definition is read from the catalog database, which
            # may first have to be expanded: not work for the event loop.
            meta = await asyncio.to_thread(registry.object_info, node_id)
        else:
            # Any other lookup may import the node's module, at most once per
            # module. The registry imports node modules one at a time, with
            # the modules their code imports inside functions, so node bodies
            # on worker threads do not import alongside it. The lookup stays
            # on this thread because the worker pool may be busy with them.
            meta = registry.object_info(node_id)
    except (RegistryCatalogError, sqlite3.Error) as error:
        raise HTTPException(status_code=503, detail="Generated bio.tools catalog is unavailable") from error
    if not meta:
        raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found")
    return meta


@router.get("/registry/nodes")
async def list_registry_nodes(
    request: Request, q: str = Query("", max_length=256),
    offset: int = Query(0, ge=0), limit: int = Query(40, ge=1, le=100),
) -> dict[str, Any]:
    """Search all automatically generated definitions without loading their classes."""
    from bionodulo.nodes.registry_catalog import RegistryCatalog, RegistryCatalogError

    try:
        result = await asyncio.to_thread(RegistryCatalog().search, q, offset=offset, limit=limit)
    except (RegistryCatalogError, sqlite3.Error) as error:
        raise HTTPException(status_code=503, detail="Generated bio.tools catalog is unavailable") from error
    links = _accession_links(_get_registry(request))
    for entry in result["entries"]:
        entry["linked_node_ids"] = list(links.get(entry["accession"].casefold(), ()))
    return result


# The catalogue the map was built from, and the map. The registry replaces its
# catalogue dict whenever what it holds changes and never mutates it, so the
# same dict means the same registry generation.
_ACCESSION_LINKS: tuple[dict[str, Any], dict[str, tuple[str, ...]]] | None = None


def _accession_links(registry: Any) -> dict[str, tuple[str, ...]]:
    """Map each bio.tools accession (casefolded) to the sorted ids of the nodes declaring it."""
    global _ACCESSION_LINKS
    catalogue = registry.object_info()
    cached = _ACCESSION_LINKS
    if cached is not None and cached[0] is catalogue:
        return cached[1]
    links = _build_accession_links(catalogue)
    _ACCESSION_LINKS = (catalogue, links)
    return links


def _build_accession_links(catalogue: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    links: dict[str, list[str]] = {}
    for node_id, metadata in catalogue.items():
        accession = metadata.get("declarative_runtime", {}).get("biotools_accession")
        if isinstance(accession, str):
            links.setdefault(accession.casefold(), []).append(node_id)
    return {accession: tuple(sorted(ids)) for accession, ids in links.items()}


# ---------------------------------------------------------------------------
# Workflow Validation
# ---------------------------------------------------------------------------

def _environment_readiness(workflow: dict[str, Any], registry: Any) -> dict[str, Any]:
    """Report whether this workflow's Pixi environment can actually be installed.

    Cloud workers refuse to solve at run time, so a package set with neither a
    committed bundle nor a cached lock dies *after* a VM is provisioned and a
    credit is spent — which is every workflow a user edits into a new shape.
    Reporting it here lets the caller reject the run for free.

    Never raises: a readiness check must not be able to fail validation.
    ``lock_available: None`` means "could not determine".
    """
    from bionodulo.nodes.registry_catalog import registry_execution_blockers

    blockers = registry_execution_blockers(workflow, registry)
    if blockers:
        return {"id": None, "packages": [], "lock_available": False,
                "execution_ready": False, "blockers": blockers}

    from bionodulo.environments.lockfiles import environment_lock_available
    from bionodulo.environments.plan import (
        _manifest_text_for_plan,
        get_environment_plan_id,
        workflow_to_environment_plan,
    )
    from bionodulo.execution import env_lock_cache

    try:
        plan = workflow_to_environment_plan(workflow, registry)
        packages = list(plan.all_packages)
        if not packages:
            return {"id": "base", "packages": [], "lock_available": True}
        env_lock_cache.install()
        available = environment_lock_available(plan)
        readiness = {
            "id": get_environment_plan_id(plan),
            "packages": packages,
            "lock_available": available,
        }
        if not available:
            # Hand back the manifest so the caller can have it solved without
            # reimplementing plan rendering. Only on a miss — it is useless
            # otherwise and just inflates every validate response.
            readiness["manifest"] = _manifest_text_for_plan(plan)
        return readiness
    except Exception as error:  # noqa: BLE001
        logger.warning("environment readiness check failed: %s", error)
        return {"id": None, "packages": [], "lock_available": None}


@router.post("/workflow/validate")
async def workflow_validate(request: Request, body: ValidationRequest) -> dict[str, Any]:
    """Validate a workflow for structural correctness; with target nodes, the part a run of them executes."""
    # Readiness may fetch a lock bundle from object storage, and validation may
    # import node modules: both stay off the event loop.
    return await asyncio.to_thread(
        _validate_with_readiness, body.workflow, _get_registry(request), body.target_nodes
    )


def _run_scope(workflow: dict[str, Any], target_nodes: list[str]) -> dict[str, Any]:
    """The part of ``workflow`` a run of ``target_nodes`` executes: the targets and every node they read from.

    The same part the executor plans (``WorkflowExecutor._upstream_closure``).
    A target the workflow does not have refuses the run there, and here.
    """
    raw = workflow.get("nodes", [])
    if isinstance(raw, dict):
        ids = {str(key) for key in raw}
    else:
        ids = {str(node["id"]) for node in raw or [] if isinstance(node, dict) and node.get("id") is not None}
    unknown = sorted(set(target_nodes) - ids)
    if unknown:
        raise ValueError(f"Unknown target node(s): {', '.join(unknown)}")
    scope = set(target_nodes) | set(upstream_nodes(workflow, list(target_nodes)))
    nodes: Any = (
        {key: value for key, value in raw.items() if str(key) in scope}
        if isinstance(raw, dict)
        else [node for node in raw or [] if isinstance(node, dict) and str(node.get("id")) in scope]
    )
    edges = [
        edge for edge in workflow.get("edges", []) or []
        if edge_source(edge) in scope and edge_target(edge) in scope
    ]
    return {**workflow, "nodes": nodes, "edges": edges}


def _validate_with_readiness(
    workflow: dict[str, Any], registry: Any, target_nodes: list[str] | None = None
) -> dict[str, Any]:
    if not target_nodes:
        result = validate_workflow(workflow, registry)
    else:
        try:
            result = validate_workflow(_run_scope(workflow, target_nodes), registry)
        except ValueError as exc:
            result = ValidationResult(valid=False, errors=[str(exc)])
        else:
            # The engine refuses a node id that is no plain name before
            # anything runs, wherever in the workflow that node is.
            refused = [error for error in node_id_errors(workflow) if error not in result.errors]
            if refused:
                result = replace(result, valid=False, errors=[*refused, *result.errors])
    return {
        "valid": result.valid,
        "errors": result.errors,
        "warnings": result.warnings,
        "sorted_node_order": result.sorted_node_order,
        "semantics": result.semantics,
        "environment": _environment_readiness(workflow, registry),
    }


# ---------------------------------------------------------------------------
# Runs / Execution
# ---------------------------------------------------------------------------

def _generate_run_id(workflow_name: str) -> str:
    """Generate a human-readable run ID.

    Format: {sanitized_workflow_name}_{YYYYMMDD}_{HHMMSS}_{short_uuid}
    """
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    short_uuid = uuid.uuid4().hex[:6]
    return f"{run_id_stem(workflow_name)}_{ts}_{short_uuid}"


@router.post("/runs")
async def create_run(request: Request, body: RunCreateRequest) -> dict[str, Any]:
    """Submit a workflow for execution, or preview it when dry_run is true."""
    _require_execute_permission(request, body.workflow_id or body.workflow.get("id"))
    from bionodulo.nodes.registry_catalog import registry_execution_blockers

    blockers = registry_execution_blockers(body.workflow)
    if blockers:
        raise HTTPException(status_code=400, detail={
            "message": "Generated registry definitions require an executable binding before running",
            "blockers": blockers,
        })
    queue = _get_queue(request)
    settings = _get_settings(request)

    wf_name = body.workflow.get("name", body.name or "Untitled")
    run_id = _generate_run_id(str(wf_name))
    execution_options = {
        **({"target_nodes": body.target_nodes} if body.target_nodes else {}),
        **({"parameters": body.parameters} if body.parameters else {}),
    }
    executor = queue.executor
    try:
        semantics = executor.check_semantics(body.workflow, execution_options)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not semantics.ok:
        raise HTTPException(status_code=400, detail={
            "message": "Workflow violates semantic contracts",
            "semantics": semantics.to_dict(),
        })
    resume_checkpoint = _resolve_resume_checkpoint(settings, body.resume_checkpoint)
    if resume_checkpoint:
        execution_options["resume_checkpoint"] = resume_checkpoint
    if body.dry_run:
        preview = await executor.dry_run(
            run_id=run_id,
            workflow=body.workflow,
            options=execution_options,
            force=body.no_cache,
            force_nodes=set(body.force_nodes),
        )
        preview.setdefault("workflow_name", wf_name)
        preview.setdefault("name", body.name)
        return preview

    _get_event_hub(request).publish(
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

    return {"run_id": run_id, "status": "queued", "name": body.name, "workflow_name": wf_name}


# ---------------------------------------------------------------------------
# Workflow runtime artifacts
# ---------------------------------------------------------------------------

@router.get("/checkpoints/manifest")
async def get_checkpoint_manifest(request: Request) -> dict[str, Any]:
    """Return the persisted checkpoint manifest for the current workspace."""
    checkpoints = CheckpointManifest(_get_settings(request).project_root)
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
    request: Request,
    run_id: str = "",
    node_id: str = "",
    checkpoint_name: str = "",
) -> dict[str, Any]:
    """Resolve a checkpoint by run/node pair or checkpoint name."""
    checkpoints = CheckpointManifest(_get_settings(request).project_root)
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
async def list_pause_requests(request: Request) -> dict[str, Any]:
    """List persisted pause/resume review requests for the current workspace."""
    settings = _get_settings(request)
    pause_dir = _pause_requests_dir(settings)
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
async def resolve_pause_request(request: Request, body: PauseRequestResolveRequest) -> dict[str, Any]:
    """Persist an approve/reject decision for a workspace pause request."""
    settings = _get_settings(request)
    pause_file = _resolve_pause_request_path(settings, body)
    try:
        pause_request = PauseResumeNode.resolve_pause_request(
            pause_file,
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
async def list_workflow_triggers(request: Request) -> dict[str, Any]:
    """List persisted workflow trigger registrations for the current workspace."""
    settings = _get_settings(request)
    trigger_dir = _workflow_triggers_dir(settings)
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
async def evaluate_workflow_triggers(request: Request, body: WorkflowTriggerEvaluateRequest) -> dict[str, Any]:
    """Evaluate schedule and file-watch trigger registrations."""
    # Evaluating with submit_runs=True enqueues real executions, so gate it the
    # same way as POST /runs when collaboration is enabled.
    if body.submit_runs:
        _require_execute_permission(request, None)
    settings = _get_settings(request)
    trigger_dir = _workflow_triggers_dir(settings)
    errors: list[dict[str, str]] = []
    try:
        runner = WorkflowTriggerRunner(
            trigger_dir=trigger_dir,
            queue=_get_queue(request),
            run_id_factory=lambda workflow, trigger: _generate_run_id(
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


# ---------------------------------------------------------------------------
# Queue
# ---------------------------------------------------------------------------

@router.get("/queue")
async def get_queue_state(request: Request) -> dict[str, Any]:
    """Get the current queue state (pending and running jobs)."""
    return _get_queue(request).queue_state()


@router.post("/queue/clear")
async def clear_queue(request: Request) -> dict[str, Any]:
    """Clear all pending jobs from the queue."""
    _require_execute_permission(request, None)
    cleared = await _get_queue(request).clear_pending()
    return {"status": "cleared", "cleared": cleared}


@router.post("/queue/{run_id}/cancel")
async def cancel_queued_run(request: Request, run_id: str) -> dict[str, Any]:
    """Cancel a pending or running job.

    Returns 200 with ``status: "cancelled"`` for active cancels, and 200
    with ``status: "already_finished"`` when the run has already moved into
    history (so a slightly-late click from the UI is a no-op instead of an
    error toast). Only an unknown ``run_id`` is treated as 404.
    """
    _require_execute_permission(request, None)
    queue = _get_queue(request)
    if await queue.cancel(run_id):
        return {"run_id": run_id, "status": "cancelled"}
    if queue.classify(run_id) == "terminal":
        return {"run_id": run_id, "status": "already_finished"}
    raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")


@router.post("/queue/reorder")
async def reorder_pending_run(request: Request, body: QueueReorderRequest) -> dict[str, Any]:
    """Move a pending job within the queue."""
    _require_execute_permission(request, None)
    queue = _get_queue(request)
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


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------

@router.get("/history")
async def get_history(
    request: Request,
    limit: int | None = Query(None, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """Finished runs held in memory, newest first.

    Without ``limit`` and ``offset`` the whole list is returned, as it always
    was. With them the answer is one page and says whether more follow.
    """
    queue = _get_queue(request)
    history = queue.list_history(limit=limit, offset=offset)
    if limit is None and offset == 0:
        return {"history": history, "count": len(history)}
    return {
        "history": history,
        "count": len(history),
        "offset": offset,
        "limit": limit,
        "has_more": len(queue.list_history(limit=1, offset=offset + len(history))) > 0,
    }


@router.post("/history/clear")
async def clear_history(request: Request) -> dict[str, Any]:
    """Remove all completed runs from history."""
    _require_execute_permission(request, None)
    cleared = _get_queue(request).clear_history()
    return {"status": "cleared", "cleared": cleared}


@router.delete("/history/{run_id}")
async def delete_history_entry(request: Request, run_id: str) -> dict[str, Any]:
    """Remove a single completed run from history."""
    _require_execute_permission(request, None)
    if not _get_queue(request).delete_history_entry(run_id):
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not in history")
    return {"run_id": run_id, "status": "deleted"}


_RUN_STATUSES = frozenset(status.value for status in RunStatus)


@router.get("/runs")
async def list_runs(
    request: Request,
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
    runs, has_more = await _get_queue(request).list_summaries(statuses or None, limit, offset)
    return {"runs": runs, "offset": offset, "limit": limit, "has_more": has_more}


@router.get("/runs/{run_id}")
async def get_run_details(request: Request, run_id: str) -> dict[str, Any]:
    """Get details for a specific run."""
    run = _get_queue(request).get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    # Where the outputs are on this computer. A shared editor never
    # executes runs, so it has no local directory to point at.
    if not app_state(request).cloud_settings.editor_mode:
        try:
            run_dir: Path | None = safe_run_dir(_get_settings(request).project_root / "runs", run_id)
        except ValueError:
            run_dir = None
        if run_dir is not None and run_dir.is_dir():
            run = {**run, "run_dir": str(run_dir.resolve())}
    return run


@router.get("/runs/{run_id}/events")
async def get_run_events(request: Request, run_id: str, limit: int = 1000) -> dict[str, Any]:
    """Durable run-event log for a run, ordered by per-run sequence."""
    queue = _get_queue(request)
    if queue.classify(run_id) == "unknown":
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    events = queue.get_run_events(run_id, limit) or []
    return {"run_id": run_id, "events": events, "event_count": len(events)}


@router.post("/runs/{run_id}/retry")
async def retry_run(request: Request, run_id: str) -> dict[str, Any]:
    """Retry a stored pending, running, or historic run."""
    _require_execute_permission(request, None)
    queue = _get_queue(request)
    try:
        new_run_id = await queue.retry(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'")) from exc
    return {"run_id": new_run_id, "retry_of": run_id, "status": "queued"}


def _read_log_tail(log_path: Path, max_bytes: int) -> tuple[str, bool]:
    """Read at most *max_bytes* from the end of a log file.

    Returns ``(text, truncated)``. Reading only the tail bounds memory for a
    multi-gigabyte log and keeps the most recent (most useful) output.
    """
    try:
        size = log_path.stat().st_size
        with log_path.open("rb") as handle:
            if size > max_bytes:
                handle.seek(size - max_bytes)
                raw = handle.read()
                # Drop a partial first line after seeking into the middle.
                nl = raw.find(b"\n")
                if nl != -1:
                    raw = raw[nl + 1 :]
                return raw.decode("utf-8", errors="replace"), True
            return handle.read().decode("utf-8", errors="replace"), False
    except OSError:
        return "", False


_TAIL_BLOCK_BYTES = 64 * 1024


def _read_last_lines(log_path: Path, count: int, max_bytes: int) -> tuple[list[str], bool]:
    """The last *count* non-blank lines of a log, reading back only as far as they need.

    Returns ``(lines, truncated)``; *truncated* is true when the *max_bytes*
    limit, not the start of the file, ended the search before *count* lines.
    """
    found: list[str] = []
    try:
        size = log_path.stat().st_size
        with log_path.open("rb") as handle:
            start = size
            partial = b""
            while start > 0 and size - start < max_bytes and len(found) < count:
                step = min(_TAIL_BLOCK_BYTES, start, max_bytes - (size - start))
                start -= step
                handle.seek(start)
                pieces = (handle.read(step) + partial).split(b"\n")
                # The first piece may continue further back; keep it for later.
                partial = pieces[0]
                complete = pieces[1:] if start > 0 else pieces
                if start == 0:
                    partial = b""
                for piece in reversed(complete):
                    for line in reversed(piece.decode("utf-8", errors="replace").splitlines()):
                        if line.strip() and len(found) < count:
                            found.append(line)
    except OSError:
        return [], False
    truncated = len(found) < count and start > 0
    return list(reversed(found)), truncated


def _epoch_seconds(value: Any) -> float | None:
    """Read a stored time (epoch seconds or ISO-8601 text) as epoch seconds."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    return None


def _iso_utc(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _first_time(*candidates: float | None, default: float) -> float:
    return next((value for value in candidates if value is not None), default)


async def _run_record_and_events(request: Request, run_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The local queue's record of a run and its durable events (empty in editor mode)."""
    queue = app_state(request).run_queue
    if queue is None:
        return {}, []
    record: Any = None
    try:
        record = queue.get_run(run_id)
    except Exception:
        logger.warning("Could not read run record for %s", run_id, exc_info=True)
    events: Any = None
    try:
        events = await asyncio.to_thread(queue.get_run_events, run_id, RUN_EVENT_RETENTION)
    except Exception:
        logger.warning("Could not read run events for %s", run_id, exc_info=True)
    return (
        record if isinstance(record, dict) else {},
        [event for event in events or [] if isinstance(event, dict)],
    )


@router.get("/runs/{run_id}/logs")
async def get_run_logs(
    request: Request,
    run_id: str,
    offset: int = 0,
    limit: int = LOG_DEFAULT_LIMIT,
    tail: int | None = Query(None, ge=1, le=LOG_MAX_LIMIT),
    node_id: str | None = Query(None, min_length=1, max_length=256),
) -> dict[str, Any]:
    """Retrieve logs for a specific run from on-disk log files.

    Reads stdout.log and stderr.log from each node's execution directory under
    workspace/runs/{run_id}/. Per-file reads are tail-capped and the assembled
    log array is paginated via ``offset``/``limit`` so a chatty tool cannot
    exhaust server memory. ``tail`` keeps only the last lines of each output
    file (and reads no more of it); ``node_id`` returns only that node's lines.

    Every timestamp is a time the run itself left behind: the run record and
    its durable events first, then the node's own start and end in
    ``run_metadata.json``, then the modification time of the node's log
    files, its directory, ``run_metadata.json`` and the run directory. Nothing
    is stamped with the time of the request, so a run always returns the same
    log. A failed node's line carries the stored reason.
    """
    settings = _get_settings(request)
    run_dir = _safe_run_dir(settings, run_id)
    run_dir_mtime = _mtime(run_dir) if run_dir.exists() else None
    if run_dir_mtime is None:
        raise HTTPException(status_code=404, detail=f"Run directory not found: '{run_id}'")

    offset = max(0, int(offset))
    limit = max(1, min(int(limit), LOG_MAX_LIMIT))
    only_node = node_id

    truncated_files: list[str] = []
    meta_path = run_dir / "run_metadata.json"
    meta: dict[str, Any] = {}
    if meta_path.exists():
        try:
            loaded = json.loads(await asyncio.to_thread(meta_path.read_text, encoding="utf-8"))
            if isinstance(loaded, dict):
                meta = loaded
        except (json.JSONDecodeError, OSError):
            pass
    raw_nodes_meta = meta.get("nodes")
    nodes_meta: dict[str, Any] = raw_nodes_meta if isinstance(raw_nodes_meta, dict) else {}
    meta_mtime = _mtime(meta_path)
    # A value the workflow gave a step for a name only the engine sets: the
    # step's log said it was ignored, and so does the stored log.
    raw_ignored = meta.get("ignored_run_plumbing")
    ignored_values = {
        str(note["node_id"]): str(note["message"])
        for note in (raw_ignored if isinstance(raw_ignored, list) else [])
        if isinstance(note, dict) and note.get("node_id") and note.get("message")
    }

    record, events = await _run_record_and_events(request, run_id)
    node_started: dict[str, float] = {}
    node_ended: dict[str, float] = {}
    queue_started: float | None = None
    queue_finished: float | None = None
    for event in events:
        ts = _epoch_seconds(event.get("ts"))
        payload = event.get("payload")
        event_type = event.get("type")
        if ts is None or not isinstance(payload, dict):
            continue
        if event_type == QUEUE_START and queue_started is None:
            queue_started = ts
        elif event_type == QUEUE_FINISH:
            queue_finished = ts
        node_id = payload.get("node_id")
        # Nodes inside a subgraph report their inner ids, which can repeat an
        # outer id; only the outer graph's nodes have sections here.
        if not node_id or payload.get("subgraph_path"):
            continue
        if event_type == NODE_START:
            node_started.setdefault(str(node_id), ts)
        elif event_type in NODE_TERMINAL_EVENTS:
            node_ended[str(node_id)] = ts

    final_status = str(record.get("status") or meta.get("status") or "unknown")

    sections: list[tuple[float, int, list[dict[str, Any]]]] = []
    for index, (raw_node_id, node_info) in enumerate(nodes_meta.items()):
        if not isinstance(node_info, dict):
            continue
        node_id = str(raw_node_id)
        node_dir = run_dir / node_id
        error = node_info.get("error")
        # A node that failed before its directory existed (an input it could
        # not resolve) still has a reason to show.
        if not node_dir.is_dir() and not error:
            continue

        log_mtimes = [
            mtime
            for mtime in (_mtime(node_dir / "stdout.log"), _mtime(node_dir / "stderr.log"))
            if mtime is not None
        ]
        ended = _first_time(
            node_ended.get(node_id),
            _epoch_seconds(node_info.get("finished_at")),
            max(log_mtimes) if log_mtimes else None,
            _mtime(node_dir),
            meta_mtime,
            default=run_dir_mtime,
        )
        started = _first_time(
            node_started.get(node_id), _epoch_seconds(node_info.get("started_at")), default=ended
        )

        lines: list[dict[str, Any]] = []
        if only_node is not None and node_id != only_node:
            # Timed like every node, so the run's own times do not depend on
            # the filter, but its files are not read.
            sections.append((started, index, lines))
            continue
        if error:
            reason = node_failure_reason(node_id, error)
            lines.append({
                "node_id": node_id,
                "level": "error",
                "message": f"Node failed: {reason}",
                "timestamp": _iso_utc(ended),
                "stream": "event",
                "status": "failed",
                "error": reason,
            })
        else:
            node_status = str(node_info.get("status") or "unknown")
            lines.append({
                "node_id": node_id,
                "level": "info",
                "message": f"Node {node_status}",
                "timestamp": _iso_utc(ended),
                "stream": "event",
                "status": node_status,
            })
        if node_id in ignored_values:
            lines.append({
                "node_id": node_id,
                "level": "warn",
                "message": ignored_values[node_id],
                "timestamp": _iso_utc(started),
                "stream": "event",
            })

        for stream_name, level in (("stdout", "stdout"), ("stderr", "stderr")):
            log_path = node_dir / f"{stream_name}.log"
            if not log_path.exists():
                continue
            if tail is None:
                content, was_truncated = await asyncio.to_thread(_read_log_tail, log_path, LOG_MAX_BYTES_PER_FILE)
                output = [line for line in content.splitlines() if line.strip()]
            else:
                output, was_truncated = await asyncio.to_thread(
                    _read_last_lines, log_path, tail, LOG_MAX_BYTES_PER_FILE
                )
            if was_truncated:
                truncated_files.append(f"{node_id}/{stream_name}.log")
            line_time = _iso_utc(_first_time(_mtime(log_path), default=ended))
            for line in output:
                lines.append({
                    "node_id": node_id,
                    "level": level,
                    "message": line,
                    "timestamp": line_time,
                    "stream": stream_name,
                })
        sections.append((started, index, lines))
    sections.sort(key=lambda section: (section[0], section[1]))

    run_started = _first_time(
        _epoch_seconds(record.get("started_at")),
        queue_started,
        _epoch_seconds(meta.get("started_at")),
        min((section[0] for section in sections), default=None),
        meta_mtime,
        default=run_dir_mtime,
    )
    # The engine writes run_metadata.json when the run ends, so its
    # modification time is the finish time of last resort. A run without
    # one is still in progress and has no finish line yet.
    run_finished = next(
        (
            value
            for value in (
                _epoch_seconds(record.get("finished_at")),
                queue_finished,
                _epoch_seconds(meta.get("finished_at")),
                meta_mtime,
            )
            if value is not None
        ),
        None,
    )

    exec_node_count = sum(
        1 for n in nodes_meta.values() if isinstance(n, dict) and not is_ui_only(n.get("type"))
    )
    logs: list[dict[str, Any]] = [{
        "node_id": "engine",
        "level": "info",
        "message": f"Workflow started ({exec_node_count} nodes)",
        "timestamp": _iso_utc(run_started),
        "stream": "event",
    }]
    for _started, _index, lines in sections:
        logs.extend(lines)
    closing_time = _iso_utc(run_finished if run_finished is not None else run_started)
    # A bypassed node has no section of its own: say which data went through it.
    raw_bypassed = meta.get("bypassed")
    for note in raw_bypassed if isinstance(raw_bypassed, list) else []:
        if isinstance(note, dict) and note.get("message"):
            logs.append({
                "node_id": str(note.get("node_id") or "engine"),
                "level": "info",
                "message": str(note["message"]),
                "timestamp": closing_time,
                "stream": "event",
            })
    # What muted and bypassed nodes kept from running: a run that skipped its
    # main step still ends "completed", so the log has to say it.
    raw_warnings = meta.get("warnings")
    for warning in raw_warnings if isinstance(raw_warnings, list) else []:
        if isinstance(warning, dict) and warning.get("message"):
            logs.append({
                "node_id": str(warning.get("node_id") or "engine"),
                "level": "warn",
                "message": str(warning["message"]),
                "timestamp": closing_time,
                "stream": "event",
            })
    if run_finished is not None:
        logs.append({
            "node_id": "engine",
            "level": "success" if final_status == "completed" else "error" if final_status == "failed" else "info",
            "message": f"Workflow {final_status}",
            "timestamp": _iso_utc(run_finished),
            "stream": "event",
        })
    if only_node is not None:
        logs = [line for line in logs if line["node_id"] == only_node]

    total = len(logs)
    page = logs[offset : offset + limit]
    return {
        "run_id": run_id,
        "logs": page,
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": offset + limit < total,
        "truncated_files": truncated_files,
        "status": final_status,
        "started_at": _iso_utc(run_started),
        "finished_at": _iso_utc(run_finished) if run_finished is not None else None,
    }


@router.get("/runs/{run_id}/report", response_class=PlainTextResponse)
async def get_run_report(request: Request, run_id: str) -> PlainTextResponse:
    """Render the provenance HTML execution report for a finished run."""
    from bionodulo.provenance import generate_execution_report

    settings = _get_settings(request)
    run_dir = _safe_run_dir(settings, run_id)
    meta_path = run_dir / "run_metadata.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail=f"Run metadata not found: '{run_id}'")
    try:
        run_metadata = json.loads(await asyncio.to_thread(meta_path.read_text, encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Could not read run metadata for %s: %s", run_id, exc)
        raise HTTPException(status_code=500, detail="Could not read run metadata") from exc

    html_text = generate_execution_report(run_metadata, include_artifacts=True)
    return PlainTextResponse(html_text, media_type="text/html; charset=utf-8")


@router.get("/runs/{run_id}/ro-crate")
async def get_run_ro_crate(request: Request, run_id: str) -> JSONResponse:
    """Return persisted run evidence, including experimental contract records."""
    run_dir = _safe_run_dir(_get_settings(request), run_id)
    path = run_dir / "ro-crate" / "ro-crate-metadata.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="RO-Crate metadata is unavailable for this run")
    payload = json.loads(await asyncio.to_thread(path.read_text, encoding="utf-8"))
    return JSONResponse(payload, headers={"Content-Disposition": 'attachment; filename="ro-crate-metadata.json"'})


@router.get("/runs/{run_id}/manifest")
async def get_run_manifest(request: Request, run_id: str) -> JSONResponse:
    """Return the JSON provenance manifest for a finished run."""
    from bionodulo.provenance import generate_provenance_report

    settings = _get_settings(request)
    run_dir = _safe_run_dir(settings, run_id)
    meta_path = run_dir / "run_metadata.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail=f"Run metadata not found: '{run_id}'")
    try:
        run_metadata = json.loads(await asyncio.to_thread(meta_path.read_text, encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Could not read run metadata for %s: %s", run_id, exc)
        raise HTTPException(status_code=500, detail="Could not read run metadata") from exc

    workflow: dict[str, Any] = {}
    node_results: dict[str, dict[str, Any]] = {}
    artifacts = run_metadata.get("artifacts") if isinstance(run_metadata.get("artifacts"), list) else []

    queue_record = _get_queue(request).get_run(run_id)
    if queue_record is not None:
        workflow = queue_record.get("workflow") or workflow
        result = queue_record.get("result") or {}
        if isinstance(result, dict):
            artifacts = result.get("artifacts") or artifacts
            node_results = result.get("node_results") or result.get("nodes") or node_results

    manifest_json = generate_provenance_report(
        workflow=workflow,
        run_metadata=run_metadata,
        node_results=node_results,
        artifacts=artifacts,
    )
    return JSONResponse(
        content=json.loads(manifest_json),
        headers={
            "Content-Disposition": f'attachment; filename="bionodulo-manifest-{run_id}.json"',
        },
    )


@router.post("/cache/clear")
async def clear_cache(request: Request) -> dict[str, Any]:
    """Clear all cached workflow node execution results."""
    count = _get_queue(request).executor.cache.clear()
    return {"status": "cleared", "entries_deleted": count}


# ---------------------------------------------------------------------------
# Workspace
# ---------------------------------------------------------------------------

@router.get("/workspace/files")
async def list_workspace_files(request: Request, path: str = "") -> dict[str, Any]:
    """List files and directories in the workspace."""
    settings = _get_settings(request)
    try:
        target = _safe_path(path, settings.project_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not target.exists():
        raise HTTPException(status_code=404, detail=f"Path not found: \\\'{path}\\\'")

    try:
        entries = await asyncio.to_thread(_list_directory, target, settings.project_root)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=f"Permission denied: \\\'{path}\\\'") from exc

    return {
        "path": str(target.relative_to(settings.project_root)),
        "absolute": str(target),
        "entries": entries,
    }


def _is_partial_file(name: str) -> bool:
    """A download or assistant write still in progress: ``.<name>.<random>.part``."""
    return name.startswith(".") and name.endswith(".part")


def _list_directory(target: Path, root: Path) -> list[dict[str, Any]]:
    """Directories first, then files, each by case-insensitive name.

    Files still being written under a temporary name are left out; they get
    their real name, or disappear, when the write ends. So is an entry that
    cannot be inspected (a dangling link, a link loop, one removed since the
    folder was read, one this account may not look at): the rest of the
    folder is listed.
    """
    entries: list[dict[str, Any]] = []
    for entry in target.iterdir():
        if _is_partial_file(entry.name):
            continue
        try:
            info = entry.stat()
        except OSError:
            continue
        is_directory = stat_module.S_ISDIR(info.st_mode)
        entries.append({
            "name": entry.name,
            "path": str(entry.relative_to(root)),
            "type": "directory" if is_directory else "file",
            "size": info.st_size if stat_module.S_ISREG(info.st_mode) else None,
        })
    entries.sort(key=lambda item: (item["type"] != "directory", item["name"].lower()))
    return entries


@router.get("/workspace/root")
async def get_workspace_root(request: Request) -> dict[str, str]:
    """Get the current workspace root directory."""
    settings = _get_settings(request)
    return {
        "root": str(settings.project_root),
        "runs_dir": str(settings.runs_dir),
        "cache_dir": str(settings.cache_dir),
    }


@router.get("/workspace/file")
async def read_file(request: Request, path: str) -> Any:
    """Read a file from the workspace.

    Returns JSON content for .json files, plain text for others.
    """
    settings = _get_settings(request)
    try:
        target = _safe_path(path, settings.project_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _reject_sensitive_workspace_path(target, settings)

    if not target.exists():
        raise HTTPException(status_code=404, detail=f"File not found: \\\'{path}\\\'")
    if not target.is_file():
        raise HTTPException(status_code=400, detail=f"Not a file: \\\'{path}\\\'")

    # Size limit: 10MB
    if target.stat().st_size > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large (>10MB)")

    suffix = target.suffix.lower()
    try:
        content = await asyncio.to_thread(target.read_text, encoding="utf-8")
    except UnicodeDecodeError:
        return PlainTextResponse("Binary file - cannot display as text.", status_code=415)

    if suffix == ".json":
        try:
            return JSONResponse(json.loads(content))
        except json.JSONDecodeError:
            return PlainTextResponse(content)
    return PlainTextResponse(content)


@router.head("/workspace/download", include_in_schema=False)
@router.get("/workspace/download")
async def download_file(request: Request, path: str) -> FileResponse:
    """Stream a workspace file's raw bytes (any size), path-validated.

    Unlike /workspace/file (10MB, text/JSON only), this serves the raw binary so
    the browser can read a local file to send it to cloud storage.
    """
    settings = _get_settings(request)
    try:
        target = _safe_cloud_input_source(path, settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: '{path}'")
    return FileResponse(target, filename=target.name)


# --- Cloud transfer relay -----------------------------------------------------
# Browser origins can't PUT/GET directly to S3 (the bucket CORS only allows the
# bionodulo.com origins, and the local app is a loopback origin). So the local
# backend performs the S3 transfer server-side (no browser CORS) and exposes a
# tiny progress registry the frontend polls. The presigned URL is minted by the
# cloud (Clerk-authed) and passed in; we restrict it to real S3 hosts to avoid
# turning this into an SSRF primitive.
_CLOUD_TRANSFERS: dict[str, dict[str, Any]] = {}
_CLOUD_TRANSFER_CHUNK = 1024 * 1024
_CLOUD_MAX_UPLOAD_BYTES = 5 * 1024 * 1024 * 1024
_CLOUD_DIRECTORY_MAX_ENTRIES = 10_000
_CLOUD_DIRECTORY_MAX_DEPTH = 64
_CLOUD_DIRECTORY_MAX_PATH_BYTES = 1024
_CLOUD_DIRECTORY_MAX_EXCLUDED_LISTED = 50
_CLOUD_DIRECTORY_ARCHIVE_TTL = 15 * 60
_CLOUD_DIRECTORY_ARCHIVES: dict[str, dict[str, Any]] = {}


def _safe_archive_relative_path(path: Path) -> str:
    """Return one worker-safe POSIX archive member path."""
    parts = path.parts
    if (
        not parts
        or len(parts) > _CLOUD_DIRECTORY_MAX_DEPTH
        or any(
            part in {"", ".", ".."}
            or "\\" in part
            or "\x00" in part
            or len(part.encode("utf-8")) > 255
            for part in parts
        )
    ):
        raise HTTPException(status_code=400, detail="Directory contains an unsafe path")
    value = path.as_posix()
    if len(value.encode("utf-8")) > _CLOUD_DIRECTORY_MAX_PATH_BYTES:
        raise HTTPException(status_code=400, detail="Directory contains an overlong path")
    return value


def _scan_cloud_directory(target: Path, settings: Settings) -> dict[str, Any]:
    """Snapshot regular files/directories without following symbolic links.

    Hidden entries (a name starting with '.', such as .DS_Store, ._name, .git
    or .snakemake) are left out together with everything under them and are
    reported, the way workflow tools ignore hidden files. Any other entry the
    single-file gate refuses (credential and key files, this install's
    settings or config) makes the whole directory a 403 naming it.
    """
    is_sensitive = sensitive_path_check(settings)
    directories: list[tuple[str, Path, os.stat_result]] = []
    files: list[tuple[str, Path, os.stat_result]] = []
    excluded: list[str] = []
    total_bytes = 0
    pending: list[tuple[Path, Path]] = [(target, Path())]

    while pending:
        current, relative_root = pending.pop()
        try:
            with os.scandir(current) as iterator:
                entries = sorted(iterator, key=lambda entry: entry.name)
        except OSError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Could not inspect directory input: {exc}",
            ) from exc
        for entry in entries:
            relative = relative_root / entry.name
            shown = relative.as_posix()
            try:
                # Not entry.stat(): on Windows a DirEntry reports st_ino and
                # st_dev as 0, so the identity check at archive time would
                # see every entry as replaced.
                info = os.lstat(entry.path)
            except OSError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"Could not inspect directory entry: {shown}",
                ) from exc
            # Links are refused before the hidden-name exclusion, so a hidden
            # link is refused rather than skipped unseen. os.lstat reports a
            # Windows directory junction as a plain directory; only its reparse
            # tag tells it apart. Other reparse tags (OneDrive placeholders, for
            # one) are ordinary files.
            if stat_module.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == getattr(
                stat_module, "IO_REPARSE_TAG_MOUNT_POINT", -1
            ):
                raise HTTPException(
                    status_code=400,
                    detail=f"Directory inputs cannot contain symbolic links: {shown}",
                )
            if entry.name.startswith("."):
                # Not descended into: what is under a hidden directory is
                # neither inspected nor uploaded.
                excluded.append(shown)
            else:
                relative_name = _safe_archive_relative_path(relative)
                if is_sensitive(Path(entry.path)):
                    raise HTTPException(
                        status_code=403,
                        detail=f"Directory contains a protected file: {relative_name}",
                    )
                if stat_module.S_ISDIR(info.st_mode):
                    directories.append((relative_name, Path(entry.path), info))
                    pending.append((Path(entry.path), relative))
                elif stat_module.S_ISREG(info.st_mode):
                    total_bytes += info.st_size
                    if total_bytes > _CLOUD_MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail="Directory exceeds the 5 GB cloud upload limit",
                        )
                    files.append((relative_name, Path(entry.path), info))
                else:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Directory inputs may contain only regular files and directories: {relative_name}",
                    )
            # Excluded entries count too: the bound is on the work the scan does.
            if len(directories) + len(files) + len(excluded) > _CLOUD_DIRECTORY_MAX_ENTRIES:
                raise HTTPException(
                    status_code=413,
                    detail=f"Directory exceeds {_CLOUD_DIRECTORY_MAX_ENTRIES} entries",
                )

    return {
        "directories": sorted(directories, key=lambda item: item[0]),
        "files": sorted(files, key=lambda item: item[0]),
        "bytes": total_bytes,
        "entries": len(directories) + len(files),
        "excluded": sorted(excluded),
    }


def _cloud_directory_exclusions(snapshot: dict[str, Any]) -> dict[str, Any]:
    """The hidden entries a directory input leaves out: a count and a capped list."""
    excluded: list[str] = snapshot["excluded"]
    return {
        "excluded": len(excluded),
        "excluded_paths": excluded[:_CLOUD_DIRECTORY_MAX_EXCLUDED_LISTED],
    }


def _same_file_snapshot(before: os.stat_result, after: os.stat_result) -> bool:
    return (
        stat_module.S_ISREG(after.st_mode)
        and before.st_dev == after.st_dev
        and before.st_ino == after.st_ino
        and before.st_size == after.st_size
        and before.st_mtime_ns == after.st_mtime_ns
    )


def _write_cloud_directory_archive(snapshot: dict[str, Any], destination: Path) -> int:
    """Write a deterministic, link-free tar from a previously bounded snapshot."""
    try:
        with tarfile.open(destination, mode="w", format=tarfile.PAX_FORMAT) as archive:
            for relative, path, before in snapshot["directories"]:
                try:
                    after = path.lstat()
                except OSError as exc:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Directory changed while it was being staged: {relative}",
                    ) from exc
                if (
                    not stat_module.S_ISDIR(after.st_mode)
                    or before.st_dev != after.st_dev
                    or before.st_ino != after.st_ino
                ):
                    raise HTTPException(
                        status_code=409,
                        detail=f"Directory changed while it was being staged: {relative}",
                    )
                member = tarfile.TarInfo(f"{relative}/")
                member.type = tarfile.DIRTYPE
                member.mode = 0o755
                member.mtime = 0
                archive.addfile(member)

            for relative, path, before in snapshot["files"]:
                flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
                try:
                    descriptor = os.open(path, flags)
                except OSError as exc:
                    raise HTTPException(
                        status_code=409,
                        detail=f"File changed while it was being staged: {relative}",
                    ) from exc
                with os.fdopen(descriptor, "rb") as source:
                    after = os.fstat(source.fileno())
                    if not _same_file_snapshot(before, after):
                        raise HTTPException(
                            status_code=409,
                            detail=f"File changed while it was being staged: {relative}",
                        )
                    member = tarfile.TarInfo(relative)
                    member.size = after.st_size
                    member.mode = 0o644
                    member.mtime = 0
                    archive.addfile(member, source)
    except HTTPException:
        destination.unlink(missing_ok=True)
        raise
    except (OSError, tarfile.TarError) as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="Could not prepare directory upload") from exc

    size = destination.stat().st_size
    if size > _CLOUD_MAX_UPLOAD_BYTES:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=413, detail="Directory archive exceeds the 5 GB upload limit")
    return size


def _prune_cloud_directory_archives() -> None:
    cutoff = time.time() - _CLOUD_DIRECTORY_ARCHIVE_TTL
    for archive_id, record in list(_CLOUD_DIRECTORY_ARCHIVES.items()):
        if float(record.get("created_at", 0)) >= cutoff:
            continue
        _CLOUD_DIRECTORY_ARCHIVES.pop(archive_id, None)
        Path(record["path"]).unlink(missing_ok=True)


def _require_json_content_type(request: Request) -> None:
    # A page on another site can POST a form-encoded or text/plain body without
    # asking; application/json forces a CORS preflight first. These routes send
    # workspace files to a URL named in the body, so they take nothing else.
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise HTTPException(status_code=415, detail="Content-Type must be application/json")


def _validate_s3_url(url: str) -> None:
    from urllib.parse import urlparse
    p = urlparse(url)
    if p.scheme != "https":
        raise HTTPException(status_code=400, detail="Only https S3 URLs are allowed")
    host = (p.hostname or "").lower()
    # AWS S3 plus the production Cloudflare R2 S3-compatible endpoint. Keep the
    # allowlist structural and suffix-anchored so a caller cannot turn this
    # relay into a generic SSRF primitive.
    aws_s3 = host.endswith(".amazonaws.com") and (
        ".s3." in host or host.startswith("s3.") or ".s3-" in host
    )
    cloudflare_r2 = re.fullmatch(
        r"[0-9a-f]{32}\.r2\.cloudflarestorage\.com", host
    ) is not None
    ok = aws_s3 or cloudflare_r2
    if not ok:
        raise HTTPException(status_code=400, detail="URL is not an S3 endpoint")


def _sync_s3_put(
    tid: str,
    local_path: Path,
    url: str,
    content_type: str,
    *,
    remove_after: bool = False,
) -> None:
    import httpx
    info = _CLOUD_TRANSFERS[tid]
    try:
        size = local_path.stat().st_size
        info["total"] = size

        def gen() -> Any:
            with open(local_path, "rb") as fh:
                while True:
                    chunk = fh.read(_CLOUD_TRANSFER_CHUNK)
                    if not chunk:
                        break
                    info["loaded"] += len(chunk)
                    yield chunk

        with httpx.Client(timeout=None) as client:
            resp = client.put(
                url,
                content=gen(),
                headers={"Content-Type": content_type, "Content-Length": str(size)},
            )
        if resp.status_code // 100 == 2:
            info["loaded"] = size
            info["status"] = "done"
        else:
            info["status"] = "error"
            info["error"] = f"S3 responded {resp.status_code}"
    except Exception as exc:  # noqa: BLE001 - surfaced to the client via the registry
        info["status"] = "error"
        info["error"] = str(exc)
    finally:
        if remove_after:
            local_path.unlink(missing_ok=True)


def _sync_s3_get(tid: str, url: str, save_path: Path) -> None:
    import httpx
    info = _CLOUD_TRANSFERS[tid]
    temporary_path: Path | None = None
    try:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        with httpx.Client(timeout=None, follow_redirects=False) as client:
            with client.stream("GET", url) as resp:
                if resp.status_code // 100 != 2:
                    info["status"] = "error"
                    info["error"] = f"S3 responded {resp.status_code}"
                    return
                info["total"] = int(resp.headers.get("content-length") or 0)
                if info["total"] > _CLOUD_MAX_UPLOAD_BYTES:
                    raise ValueError("Cloud download exceeds the maximum file size")
                descriptor, temporary_name = tempfile.mkstemp(
                    prefix=f".{save_path.name}.", suffix=".part", dir=save_path.parent,
                )
                temporary_path = Path(temporary_name)
                with os.fdopen(descriptor, "wb") as fh:
                    for chunk in resp.iter_bytes(_CLOUD_TRANSFER_CHUNK):
                        if info["loaded"] + len(chunk) > _CLOUD_MAX_UPLOAD_BYTES:
                            raise ValueError("Cloud download exceeds the maximum file size")
                        fh.write(chunk)
                        info["loaded"] += len(chunk)
        os.replace(temporary_path, save_path)
        temporary_path = None
        info["status"] = "done"
    except Exception as exc:  # noqa: BLE001
        info["status"] = "error"
        info["error"] = str(exc)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


@router.post("/workspace/cloud-upload")
async def cloud_upload(request: Request) -> dict[str, Any]:
    """Relay a LOCAL workspace file up to S3 via a cloud-minted presigned PUT.

    The browser presigns against the cloud (Clerk-authed) and hands us the URL;
    we stream the local file's bytes to S3 server-side. Returns a transfer id the
    client polls via /workspace/cloud-transfer/{id}.
    """
    settings = _get_settings(request)
    _require_json_content_type(request)
    body = await request.json()
    path = str(body.get("path", ""))
    url = str(body.get("url", ""))
    content_type = str(body.get("content_type") or "application/octet-stream")
    expected_size = body.get("expected_size")
    if not path or not url:
        raise HTTPException(status_code=400, detail="path and url are required")
    if (
        isinstance(expected_size, bool)
        or not isinstance(expected_size, int)
        or expected_size < 0
        or expected_size > _CLOUD_MAX_UPLOAD_BYTES
    ):
        raise HTTPException(status_code=400, detail="expected_size is required and must be within the upload limit")
    _validate_s3_url(url)
    try:
        target = _safe_cloud_input_source(path, settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: '{path}'")
    actual_size = target.stat().st_size
    if actual_size != expected_size:
        raise HTTPException(status_code=409, detail="File size changed after the upload was authorized")

    tid = uuid.uuid4().hex
    _CLOUD_TRANSFERS[tid] = {
        "direction": "upload", "name": target.name, "loaded": 0,
        "total": actual_size, "status": "active", "error": None,
    }
    task = asyncio.create_task(
        asyncio.to_thread(_sync_s3_put, tid, target, url, content_type)
    )
    _track_background_task(task, f"cloud upload {tid}")
    transfer = _CLOUD_TRANSFERS[tid]
    return {
        "transfer_id": tid,
        "total": transfer["total"],
        "status": transfer["status"],
        "error": transfer["error"],
    }


@router.post("/workspace/cloud-directory-info")
async def cloud_directory_info(request: Request) -> dict[str, Any]:
    """Return bounded recursive size/count metadata for a local directory."""
    settings = _get_settings(request)
    body = await request.json()
    path = str(body.get("path", ""))
    if not path:
        raise HTTPException(status_code=400, detail="path is required")
    try:
        target = _safe_cloud_input_source(path, settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail=f"Directory not found: '{path}'")
    snapshot = await asyncio.to_thread(_scan_cloud_directory, target, settings)
    return {"bytes": snapshot["bytes"], "entries": snapshot["entries"], **_cloud_directory_exclusions(snapshot)}


@router.post("/workspace/cloud-directory-archive")
async def cloud_directory_archive(request: Request) -> dict[str, Any]:
    """Prepare one deterministic tar for a subsequent presigned directory upload."""
    _prune_cloud_directory_archives()
    settings = _get_settings(request)
    body = await request.json()
    path = str(body.get("path", ""))
    if not path:
        raise HTTPException(status_code=400, detail="path is required")
    try:
        target = _safe_cloud_input_source(path, settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail=f"Directory not found: '{path}'")
    # Scanning and writing up to 5 GB of tar happen in a worker thread.
    archive_id, snapshot = await asyncio.to_thread(_prepare_cloud_directory_archive, target, settings)
    record = _CLOUD_DIRECTORY_ARCHIVES[archive_id]
    return {
        "archive_id": archive_id,
        "size": record["size"],
        "entries": snapshot["entries"],
        "name": record["name"],
        **_cloud_directory_exclusions(snapshot),
    }


def _prepare_cloud_directory_archive(target: Path, settings: Settings) -> tuple[str, dict[str, Any]]:
    """Archive *target* and record it; returns the archive id and the scan snapshot.

    The record is made here rather than by the request handler, so an archive
    finished after its request went away still expires with the others.
    """
    snapshot = _scan_cloud_directory(target, settings)
    descriptor, temporary_name = tempfile.mkstemp(prefix="bionodulo-cloud-input-", suffix=".tar")
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    size = _write_cloud_directory_archive(snapshot, temporary_path)
    archive_id = uuid.uuid4().hex
    _CLOUD_DIRECTORY_ARCHIVES[archive_id] = {
        "path": str(temporary_path),
        "size": size,
        "entries": snapshot["entries"],
        "created_at": time.time(),
        "name": f"{target.name or 'directory'}.tar",
    }
    return archive_id, snapshot


@router.post("/workspace/cloud-directory-archive/discard")
async def discard_cloud_directory_archive(request: Request) -> dict[str, str]:
    """Discard a prepared archive when presigning or user confirmation fails."""
    _prune_cloud_directory_archives()
    body = await request.json()
    archive_id = str(body.get("archive_id", ""))
    record = _CLOUD_DIRECTORY_ARCHIVES.pop(archive_id, None)
    if record:
        Path(record["path"]).unlink(missing_ok=True)
    return {"status": "discarded"}


@router.post("/workspace/cloud-upload-directory")
async def cloud_upload_directory(request: Request) -> dict[str, Any]:
    """Upload one prepared directory tar and remove the temporary archive."""
    _prune_cloud_directory_archives()
    _require_json_content_type(request)
    body = await request.json()
    archive_id = str(body.get("archive_id", ""))
    url = str(body.get("url", ""))
    expected_size = body.get("expected_size")
    content_type = str(body.get("content_type") or "application/x-tar")
    if not archive_id or not url:
        raise HTTPException(status_code=400, detail="archive_id and url are required")
    _validate_s3_url(url)
    record = _CLOUD_DIRECTORY_ARCHIVES.get(archive_id)
    if not record:
        raise HTTPException(status_code=404, detail="Prepared directory archive was not found or expired")
    if (
        isinstance(expected_size, bool)
        or not isinstance(expected_size, int)
        or expected_size != record["size"]
    ):
        raise HTTPException(status_code=409, detail="Directory archive size does not match its authorization")
    archive_path = Path(record["path"])
    if not archive_path.is_file() or archive_path.stat().st_size != expected_size:
        _CLOUD_DIRECTORY_ARCHIVES.pop(archive_id, None)
        archive_path.unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail="Prepared directory archive changed before upload")

    _CLOUD_DIRECTORY_ARCHIVES.pop(archive_id, None)
    tid = uuid.uuid4().hex
    _CLOUD_TRANSFERS[tid] = {
        "direction": "upload",
        "name": record["name"],
        "loaded": 0,
        "total": expected_size,
        "status": "active",
        "error": None,
    }
    upload = asyncio.to_thread(
        _sync_s3_put,
        tid,
        archive_path,
        url,
        content_type,
        remove_after=True,
    )
    task = asyncio.create_task(upload)
    _track_background_task(task, f"cloud directory upload {tid}")
    transfer = _CLOUD_TRANSFERS[tid]
    return {
        "transfer_id": tid,
        "total": transfer["total"],
        "status": transfer["status"],
        "error": transfer["error"],
    }


@router.post("/workspace/cloud-download")
async def cloud_download(request: Request) -> dict[str, Any]:
    """Relay a cloud file down to the local workspace via a presigned GET.

    Saves under workspace/cloud-downloads/. Returns a transfer id + the relative
    save path.
    """
    settings = _get_settings(request)
    body = await request.json()
    url = str(body.get("url", ""))
    raw_name = str(body.get("name") or "download")
    if not url:
        raise HTTPException(status_code=400, detail="url is required")
    _validate_s3_url(url)
    # Sanitize the name so it cannot escape the downloads dir.
    name = os.path.basename(raw_name).replace("..", "_").strip() or "download"
    downloads_root = (settings.project_root / "cloud-downloads").resolve()
    save_path = (downloads_root / name).resolve()
    # Resolve links and require the file to remain inside cloud-downloads.
    if (downloads_root.parent != settings.project_root.resolve()
            or save_path.parent != downloads_root):
        raise HTTPException(status_code=400, detail="Invalid save path")

    tid = uuid.uuid4().hex
    _CLOUD_TRANSFERS[tid] = {
        "direction": "download", "name": name, "loaded": 0,
        "total": 0, "status": "active", "error": None,
    }
    asyncio.create_task(asyncio.to_thread(_sync_s3_get, tid, url, save_path))
    return {"transfer_id": tid, "save_path": f"cloud-downloads/{name}"}


@router.get("/workspace/cloud-transfer/{tid}")
async def cloud_transfer_status(tid: str) -> dict[str, Any]:
    """Poll a cloud transfer's progress (loaded/total/status)."""
    info = _CLOUD_TRANSFERS.get(tid)
    if not info:
        raise HTTPException(status_code=404, detail="Unknown transfer")
    return dict(info)


# --- Desktop OAuth 2.0 loopback sign-in (Authorization Code + PKCE) -----------
# The locally-run app can't embed Clerk (domain-locked), so it authenticates via
# a standard OAuth 2.0 Authorization Code + PKCE flow against Clerk's OAuth
# provider (RFC 8252 native-app pattern). The app opens the system browser to
# Clerk's /oauth/authorize; after sign-in + consent Clerk redirects to THIS
# loopback callback with ?code=&state=. The app polls /api/desktop/session to
# pick up the code, then exchanges it (with its PKCE verifier) through
# /api/desktop/token — the local backend proxies the token request to Clerk so
# the browser never needs cross-origin access to the token endpoint. Refresh
# grants flow through the same proxy. Codes live in memory, short-lived.
_DESKTOP_AUTH: dict[str, dict[str, Any]] = {}
_DESKTOP_AUTH_TTL = 300  # seconds


def _prune_desktop_auth() -> None:
    now = time.time()
    for st in [s for s, e in _DESKTOP_AUTH.items() if now - e["ts"] > _DESKTOP_AUTH_TTL]:
        _DESKTOP_AUTH.pop(st, None)


def _validate_clerk_url(url: str) -> None:
    """Only allow proxying to a Clerk-hosted token endpoint (SSRF guard)."""
    from urllib.parse import urlparse
    p = urlparse(url)
    host = (p.hostname or "").lower()
    ok = p.scheme == "https" and (
        host == "clerk.bionodulo.com"
        or host.endswith(".clerk.accounts.dev")
        or host.endswith(".clerk.com")
    )
    if not ok:
        raise HTTPException(status_code=400, detail="URL is not a Clerk endpoint")


@router.get("/desktop/callback")
async def desktop_auth_callback(
    code: str = "", state: str = "", error: str = "", error_description: str = ""
) -> HTMLResponse:
    """OAuth loopback redirect target. Stashes the authorization code by state,
    then shows a close-me page."""
    _prune_desktop_auth()
    if state and (code or error):
        _DESKTOP_AUTH[state] = {
            "code": code or None, "error": error or None,
            "error_description": error_description or None, "ts": time.time(),
        }
    ok = bool(state and code and not error)
    heading = "Signed in to BioNodulo" if ok else "Sign-in was not completed"
    body = (
        "<!doctype html><html><head><meta charset='utf-8'><title>BioNodulo</title></head>"
        "<body style='font-family:system-ui,sans-serif;text-align:center;padding:48px;color:#334155'>"
        f"<h2 style='color:#0f172a'>{heading}</h2>"
        "<p>You can close this tab and return to the app.</p>"
        "<script>setTimeout(function(){window.close();},1200);</script>"
        "</body></html>"
    )
    return HTMLResponse(body, status_code=200 if ok else 400)


@router.get("/desktop/session")
async def desktop_auth_session(state: str) -> dict[str, Any]:
    """The app polls this with its state to retrieve the captured auth code (once)."""
    _prune_desktop_auth()
    entry = _DESKTOP_AUTH.pop(state, None)
    if not entry or time.time() - entry["ts"] > _DESKTOP_AUTH_TTL:
        return {"code": None, "error": None}
    return {"code": entry.get("code"), "error": entry.get("error"), "error_description": entry.get("error_description")}


@router.post("/desktop/token")
async def desktop_auth_token(request: Request) -> Any:
    """Proxy an OAuth token request (authorization_code or refresh_token) to
    Clerk's token endpoint, so the browser doesn't need cross-origin access. The
    body carries the standard OAuth params; we forward them form-encoded."""
    import httpx
    body = await request.json()
    token_url = str(body.get("token_url", ""))
    grant_type = str(body.get("grant_type", ""))
    client_id = str(body.get("client_id", ""))
    if not token_url or not client_id or grant_type not in ("authorization_code", "refresh_token"):
        raise HTTPException(status_code=400, detail="token_url, client_id and a valid grant_type are required")
    _validate_clerk_url(token_url)

    form: dict[str, str] = {"grant_type": grant_type, "client_id": client_id}
    if grant_type == "authorization_code":
        for k in ("code", "redirect_uri", "code_verifier"):
            v = body.get(k)
            if not v:
                raise HTTPException(status_code=400, detail=f"{k} is required")
            form[k] = str(v)
    else:  # refresh_token
        rt = body.get("refresh_token")
        if not rt:
            raise HTTPException(status_code=400, detail="refresh_token is required")
        form["refresh_token"] = str(rt)

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            token_url, data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    try:
        payload = resp.json()
    except Exception:
        payload = {"error": "invalid_response"}
    return JSONResponse(payload, status_code=resp.status_code)


def _save_upload(source: BinaryIO, destination: Path) -> None:
    with open(destination, 'wb') as fh:
        shutil.copyfileobj(source, fh, 1024 * 1024)


@router.post("/workspace/upload")
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    subdir: str = Form("uploads"),
) -> dict[str, Any]:
    """Accept a multipart file upload and store it under workspace/{subdir}/.

    Used by features like media paste on the canvas: the browser hands over a
    pasted image / audio blob and we drop it inside the user's workspace so
    a workflow node can reference it by path.
    """
    settings = _get_settings(request)
    safe_subdir = subdir.strip().strip('/').replace('..', '_') or 'uploads'
    # Resolve and contain the target so a crafted subdir can never land a file
    # inside custom_nodes_dir (an uploaded .py there becomes loadable code at
    # the next start) or otherwise escape the workspace.
    try:
        target_dir = ensure_within(Path(safe_subdir), settings.project_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid upload subdir") from exc
    custom_nodes_root = settings.custom_nodes_dir.resolve()
    if target_dir == custom_nodes_root or custom_nodes_root in target_dir.parents:
        raise HTTPException(status_code=403, detail="Uploads into custom_nodes are not allowed")
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not create upload dir: {exc}") from exc

    raw_name = file.filename or 'pasted'
    # Strip any directory components and reserve a stable, unique filename.
    base = Path(raw_name).name or 'pasted'
    stem = Path(base).stem or 'pasted'
    suffix = Path(base).suffix
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    short = uuid.uuid4().hex[:6]
    safe_name = ''.join(c if c.isalnum() or c in '._-' else '_' for c in stem)[:60]
    final_name = f"{stamp}_{short}_{safe_name}{suffix}"
    out_path = target_dir / final_name

    try:
        # The parsed upload is already in a local spooled file; copying it out
        # is plain disk work, done in a worker thread.
        await asyncio.to_thread(_save_upload, file.file, out_path)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not write upload: {exc}") from exc

    rel = out_path.relative_to(settings.project_root)
    return {
        'status': 'ok',
        'path': str(rel).replace('\\', '/'),
        'absolute_path': str(out_path),
        'size': out_path.stat().st_size,
        'content_type': file.content_type or 'application/octet-stream',
        'original_name': raw_name,
    }


# ---------------------------------------------------------------------------
# Manager
# ---------------------------------------------------------------------------

@router.get("/host_status")
async def api_host_status(refresh: bool = False) -> dict[str, Any]:
    """Return host-level prerequisite diagnostics.

    Checks for python3, pixi, node/npm, and Rscript.
    Pixi can be auto-installed; everything else must be
    present on the host PATH. The result is cached for a minute;
    ``refresh=true`` recomputes it (the Issues panel rechecks after an install).
    """
    return await asyncio.to_thread(host_diagnostics, refresh=refresh)


@router.post("/host_status/install-pixi")
async def api_install_pixi(request: Request) -> dict[str, Any]:
    """Trigger automatic installation of pixi.

    Downloads and installs pixi to the managed location
    (~/.pixi by default).
    Emits progress events via the WebSocket event hub so the
    frontend can stream logs in real-time.
    """
    from bionodulo.environments.pixi import (
        install_managed_pixi,
        is_pixi_installed,
    )

    if is_pixi_installed():
        # A cached diagnosis may predate a pixi installed outside the app.
        invalidate_host_diagnostics()
        return {"success": True, "message": "pixi is already installed", "already_installed": True}

    event_hub = _get_event_hub(request)

    def emit(level: str, data: dict[str, Any]) -> None:
        # Called on the installer's worker thread; the hub hands it to the loop.
        payload = {**data, "level": level, "timestamp": datetime.now().isoformat()}
        event_hub.publish(INSTALL_LOG, payload, source="pixi-installer")

    success = await asyncio.to_thread(install_managed_pixi, emit=emit)
    if success:
        invalidate_host_diagnostics()
        return {"success": True, "message": "pixi installed successfully", "already_installed": False}
    return {"success": False, "message": "pixi installation failed. Check server logs for details.", "already_installed": False}


@router.post("/manager/diagnose")
async def manager_diagnose(
    request: Request, body: ManagerDiagnoseRequest
) -> dict[str, Any]:
    """Diagnose a workflow (find missing tools, type mismatches)."""
    registry = _get_registry(request)
    settings = _get_settings(request)
    result = validate_workflow(body.workflow, registry)
    report = await _resolve_workflow_async(
        body.workflow, registry, settings.project_root,
        env_isolation=settings.execution.env_isolation,
    )

    return {
        "valid": result.valid,
        "errors": result.errors,
        "warnings": result.warnings,
        "missing_nodes": [n.node_type for n in report.missing_nodes],
        "missing_tools": [e.name for e in report.missing_executables],
        "missing_packages": [p.name for p in report.missing_packages],
        "compatibility_issues": [],
        "resolution": report.to_dict(),
    }


@router.get("/manager/status/{job_id}")
async def manager_job_status(request: Request, job_id: str) -> dict[str, Any]:
    """Get the status of an async install job."""
    installer = app_state(request).dependency_installer
    job = installer.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return job.progress.to_dict()

# ---------------------------------------------------------------------------
# Environment Manager (manifest-based per-workflow environments)
# ---------------------------------------------------------------------------

@router.post("/manager/resolve")
@limiter.limit("120/minute")
async def manager_resolve(
    request: Request, body: DependencyTreeRequest
) -> dict[str, Any]:
    """Resolve dependencies for a workflow.

    Returns required packages, environment status, and any missing nodes.
    """
    from bionodulo.manager.resolver import _resolve_workflow_async

    registry = _get_registry(request)
    settings = _get_settings(request)
    report = await _resolve_workflow_async(
        body.workflow, registry, settings.project_root,
        env_isolation=settings.execution.env_isolation,
    )
    return report.to_dict()


@router.post("/manager/ensure-workflow-env")
async def manager_ensure_workflow_env(
    request: Request, body: DependencyTreeRequest
) -> dict[str, Any]:
    """Generate manifest, lock, and install a workflow's environment.

    Starts a background job and returns immediately with a job_id.
    Poll GET /manager/status/{job_id} for progress.
    """
    registry = _get_registry(request)
    settings = _get_settings(request)
    event_hub = _get_event_hub(request)

    def emit(event_type: str, data: dict[str, Any]) -> None:
        payload = {**data, "level": data.get("level", "info"), "timestamp": datetime.now().isoformat()}
        event_hub.publish(event_type, payload, source="dependency-installer")

    installer = app_state(request).dependency_installer
    job_id = await installer.install_workflow_env(
        body.workflow,
        registry,
        settings.project_root,
        emit=emit,
    )
    return {"job_id": job_id, "status": "started"}


@router.get("/manager/environments")
async def list_environments(request: Request) -> dict[str, Any]:
    """List all workflow environments."""
    settings = _get_settings(request)
    envs = await asyncio.to_thread(list_all_envs, settings.project_root)
    return {"environments": envs, "count": len(envs)}


# Environment ids are always 16 lowercase hex characters (a manifest hash or a
# uuid4 prefix for duplicates); anything else cannot name an environment.
_ENV_ID_RE = re.compile(r"[0-9a-f]{16}")


def _env_dir_or_404(settings: Settings, env_id: str) -> Path:
    """Return an existing environment directory, or 404 for any other id."""
    not_found = f"Environment '{env_id}' not found"
    if not _ENV_ID_RE.fullmatch(env_id):
        raise HTTPException(status_code=404, detail=not_found)
    try:
        env_dir = get_env_dir(env_id, settings.project_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=not_found) from exc
    if not env_dir.exists():
        raise HTTPException(status_code=404, detail=not_found)
    return env_dir


@router.post("/manager/environments/{env_id}/rename")
async def rename_environment(env_id: str, request: Request, body: dict[str, Any]) -> dict[str, Any]:
    """Rename an environment (display name only — ID cannot change)."""
    env_dir = _env_dir_or_404(_get_settings(request), env_id)
    new_name = body.get("name", "").strip()
    if not new_name:
        raise HTTPException(status_code=400, detail="Name is required")
    await asyncio.to_thread(set_env_meta, env_dir, name=new_name)
    return {"success": True, "id": env_id, "name": new_name}


@router.post("/manager/environments/{env_id}/duplicate")
async def duplicate_environment(env_id: str, request: Request) -> dict[str, Any]:
    """Duplicate an environment."""
    settings = _get_settings(request)
    env_dir = _env_dir_or_404(settings, env_id)
    success, message, new_id = await asyncio.to_thread(duplicate_env_dir, env_dir, settings.project_root)
    if not success:
        raise HTTPException(status_code=500, detail=message)
    return {"success": True, "message": message, "new_id": new_id}


@router.delete("/manager/environments/{env_id}")
async def delete_environment(env_id: str, request: Request) -> dict[str, Any]:
    """Remove an environment directory."""
    env_dir = _env_dir_or_404(_get_settings(request), env_id)
    success, message = await asyncio.to_thread(delete_env_dir, env_dir)
    if not success:
        raise HTTPException(status_code=500, detail=message)
    return {"success": True, "message": message}


# ---------------------------------------------------------------------------
# Workflow Templates
# ---------------------------------------------------------------------------

# Cache for the workflow-templates listing, keyed by templates directory.
# Invalidated when the directory fingerprint (entry count, max mtime) changes.
_workflow_templates_cache: dict[Path, tuple[tuple[int, float], dict[str, Any]]] = {}


def _workflow_templates_fingerprint(templates_dir: Path) -> tuple[int, float] | None:
    """Return ``(entry_count, max_mtime)`` for *templates_dir*, or None if missing."""
    if not templates_dir.exists():
        return None
    entries = list(templates_dir.iterdir())
    max_mtime = 0.0
    for entry in entries:
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        if mtime > max_mtime:
            max_mtime = mtime
    return len(entries), max_mtime


def _scan_workflow_templates(templates_dir: Path) -> dict[str, Any]:
    """Read and summarize every template JSON in *templates_dir* (blocking)."""
    templates: list[dict[str, Any]] = []

    for entry in sorted(templates_dir.iterdir()):
        if entry.suffix.lower() == ".json":
            try:
                data = json.loads(entry.read_text(encoding="utf-8"))
                nodes = data.get("nodes", []) or []
                if isinstance(nodes, dict):
                    nodes = list(nodes.values())

                name = data.get("name", entry.stem.replace("_", " ").title())
                description = data.get("description", "")

                # Use explicit metadata if provided, otherwise auto-derive
                tools = data.get("tools")
                if tools is None:
                    tools = sorted({n.get("type", "") for n in nodes if n.get("type") and not is_ui_only(n.get("type"))})

                category = data.get("category")
                if category is None:
                    category = _derive_category(name, description, tools)

                tags = data.get("tags")
                if tags is None:
                    tags = _derive_tags(name, description, tools)

                preview_steps = [
                    (node.get("ui") or {}).get("title") or str(node.get("type", "")).replace("_", " ")
                    for node in nodes
                    if node.get("type") and not is_ui_only(node.get("type"))
                ][:5]

                thumbnail_path = entry.with_suffix(".png")
                thumbnail_url = f"/api/workflow_templates/{entry.name}/thumbnail.png" if thumbnail_path.exists() else None

                templates.append({
                    "id": entry.stem,
                    "name": name,
                    "filename": entry.name,
                    "description": description,
                    "node_count": sum(1 for n in nodes if not is_ui_only(n.get("type"))),
                    "tools": tools,
                    "category": category,
                    "tags": tags,
                    "preview_steps": preview_steps,
                    "thumbnail_url": thumbnail_url,
                })
            except (json.JSONDecodeError, OSError):
                templates.append({
                    "id": entry.stem,
                    "name": entry.stem.replace("_", " ").title(),
                    "filename": entry.name,
                    "description": "",
                    "node_count": 0,
                    "tools": [],
                    "category": "Other",
                    "tags": [],
                })

    return {"templates": templates, "count": len(templates)}


@router.get("/workflow_templates")
async def list_workflow_templates(request: Request) -> dict[str, Any]:
    """List available workflow templates."""
    templates_dir = REPO_ROOT / "templates"
    fingerprint = await asyncio.to_thread(_workflow_templates_fingerprint, templates_dir)
    if fingerprint is None:
        return {"templates": [], "count": 0}

    cached = _workflow_templates_cache.get(templates_dir)
    if cached is None or cached[0] != fingerprint:
        payload = await asyncio.to_thread(_scan_workflow_templates, templates_dir)
        cached = (fingerprint, payload)
        _workflow_templates_cache[templates_dir] = cached
    return cached[1]


def _workflow_template_path(filename: str) -> Path:
    """Resolve a bundled template JSON by file name; 400 for anything else."""
    try:
        target = safe_child(REPO_ROOT / "templates", filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid template name") from exc
    if target.suffix.lower() != ".json":
        raise HTTPException(status_code=400, detail="Invalid template name")
    return target


@router.get("/workflow_templates/{filename}")
async def get_workflow_template(request: Request, filename: str) -> dict[str, Any]:
    """Return a specific workflow template JSON."""
    target = _workflow_template_path(filename)

    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Template not found")

    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"Invalid template JSON: {exc}")

    return data


@router.get("/workflow_templates/{filename}/thumbnail.png")
async def get_workflow_template_thumbnail(request: Request, filename: str) -> FileResponse:
    """Return the PNG thumbnail for a template (workflow JSON is embedded in tEXt)."""
    json_path = _workflow_template_path(filename)
    if not json_path.exists() or not json_path.is_file():
        raise HTTPException(status_code=404, detail="Template not found")
    thumbnail = json_path.with_suffix(".png")
    if not thumbnail.exists():
        raise HTTPException(status_code=404, detail="Thumbnail not generated; run scripts/relayout_templates.py")
    return FileResponse(
        path=thumbnail,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=300"},
    )


# ---------------------------------------------------------------------------
# Workflow Export
# ---------------------------------------------------------------------------

@router.post("/workflow/export")
async def workflow_export(request: Request, body: WorkflowExportRequest) -> Any:
    """Export a workflow to various formats (snakemake, nextflow, cwl, galaxy, ris, bibtex, csv)."""
    try:
        content = await asyncio.to_thread(
            export_workflow,
            workflow=body.workflow,
            fmt=body.format,
            name=body.name,
            registry=_get_registry(request),
        )
        extensions = {
            "snakemake": ".smk", "nextflow": ".nf", "cwl": ".cwl-bundle.json",
            "galaxy": ".ga", "ris": ".ris", "bibtex": ".bib",
            "csv": ".csv", "json": ".json",
        }
        return {"format": body.format, "content": content,
                "filename": f"{body.name}{extensions.get(body.format, '.' + body.format)}"}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Export failed")
        raise HTTPException(status_code=500, detail=f"Export failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Workflow Import
# ---------------------------------------------------------------------------

@router.post("/workflow/import")
async def workflow_import(request: Request, body: ImportWorkflowRequest) -> dict[str, Any]:
    """Import a workflow from external formats (snakemake, nextflow, cwl, galaxy)."""
    source = body.source.lower()
    content = body.content

    file_path_obj = None
    if not content and body.file_path:
        settings = _get_settings(request)
        try:
            file_path_obj = _safe_path(body.file_path, settings.project_root)
            _reject_sensitive_workspace_path(file_path_obj, settings)
            if source == "cwl":
                content = None
            else:
                content = await asyncio.to_thread(file_path_obj.read_text, encoding="utf-8")
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not content and not file_path_obj:
        raise HTTPException(status_code=400, detail="No content or file_path provided")

    # Try to delegate to converter module
    try:
        if source == "snakemake":
            from bionodulo.converter.snakemake_converter import import_from_snakemake as snakemake_import
            workflow = await asyncio.to_thread(snakemake_import, content)
        elif source == "nextflow":
            from bionodulo.converter.nextflow_converter import import_from_nextflow as nextflow_import
            workflow = await asyncio.to_thread(nextflow_import, content)
        elif source == "cwl":
            from bionodulo.converter.cwl_converter import import_from_cwl as cwl_import
            if file_path_obj:
                workflow = await asyncio.to_thread(cwl_import, file_path_obj)
            else:
                try:
                    document = json.loads(content)
                except json.JSONDecodeError as exc:
                    raise ValueError("CWL content must be a JSON workflow or exported file bundle") from exc
                if not isinstance(document, dict):
                    raise ValueError("CWL content must be a JSON object")
                if "workflow.cwl" in document:
                    allowed_files = {"workflow.cwl", "bionodulo-roundtrip.json"}
                    for name, value in document.items():
                        if not isinstance(name, str) or not isinstance(value, str):
                            raise ValueError("CWL bundle requires text content keyed by relative file paths")
                        path = Path(name)
                        if (name not in allowed_files and not (name.startswith("tools/") and len(path.parts) == 2)) or path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
                            raise ValueError(f"Unsafe or unsupported CWL bundle path: {name}")
                    with tempfile.TemporaryDirectory(prefix="bionodulo-cwl-import-") as temp_dir:
                        bundle_root = Path(temp_dir)
                        for name, value in document.items():
                            destination = bundle_root / name
                            destination.parent.mkdir(parents=True, exist_ok=True)
                            destination.write_text(value, encoding="utf-8")
                        workflow = await asyncio.to_thread(cwl_import, bundle_root / "workflow.cwl")
                else:
                    with tempfile.TemporaryDirectory(prefix="bionodulo-cwl-import-") as temp_dir:
                        tmp_path = Path(temp_dir) / "workflow.cwl"
                        tmp_path.write_text(content, encoding="utf-8")
                        workflow = await asyncio.to_thread(cwl_import, tmp_path)
        elif source == "galaxy":
            from bionodulo.converter.galaxy_converter import import_from_galaxy as galaxy_import
            workflow = await asyncio.to_thread(galaxy_import, content)
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported import format: \\'{source}\\'")

        structural = any(
            isinstance(node, dict) and node.get("meta", {}).get("import_status") == "structural_only"
            for node in workflow.get("nodes", [])
        )
        warnings = ([
            "Imported external workflow as a structural draft. Review and map each tool and input before running; commands and parameters were not converted into executable BioNodulo nodes."
        ] if structural else [])
        return {"workflow": workflow, "source": source, "imported": True, "warnings": warnings}
    except ImportError as exc:
        logger.warning("Converter module not available: %s", exc)
        raise HTTPException(
            status_code=500,
            detail=(
                f"Converter for {source} is unavailable. "
                "Install converter dependencies before importing this format."
            ),
        ) from exc
    except HTTPException:
        raise
    except (ValueError, FileNotFoundError, TypeError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Import failed: {exc}") from exc
