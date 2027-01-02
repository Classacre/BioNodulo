"""Checking a workflow, and turning it into and out of other workflow languages."""

from __future__ import annotations

import asyncio
import json
import logging
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from bionodulo.api.deps import State
from bionodulo.api.routes.workspace import reject_sensitive_workspace_path, safe_workspace_path
from bionodulo.api.schemas import ImportWorkflowRequest, ValidationRequest, WorkflowExportRequest
from bionodulo.contract.preflight import CloudRunValues, PreflightReport
from bionodulo.workflow.export import PIPELINE_FORMATS, export_pipeline, export_workflow
from bionodulo.workflow.validation import preflight_facts, validate_selection

logger = logging.getLogger(__name__)

router = APIRouter()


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
async def workflow_validate(state: State, body: ValidationRequest) -> dict[str, Any]:
    """Validate a workflow for structural correctness; with target nodes, the part a run of them executes.

    The website sends the parameters and uploads of a cloud run with it, for
    the list of files that run would lack and the addresses its steps cannot
    fetch.
    """
    # Readiness may fetch a lock bundle from object storage, and validation may
    # import node modules: both stay off the event loop.
    return await asyncio.to_thread(
        _validate_with_readiness, body.workflow, state.registry, body.target_nodes, body.cloud_run
    )


def _validate_with_readiness(
    workflow: dict[str, Any],
    registry: Any,
    target_nodes: list[str] | None = None,
    cloud_run: CloudRunValues | None = None,
) -> dict[str, Any]:
    run = cloud_run or CloudRunValues()
    result, scope = validate_selection(
        workflow,
        registry,
        target_nodes or (),
        parameters=run.parameters if cloud_run else None,
        uploaded=run.uploaded,
    )
    report = PreflightReport.model_validate({
        "valid": result.valid,
        "errors": result.errors,
        "warnings": result.warnings,
        "sorted_node_order": result.sorted_node_order,
        "semantics": result.semantics,
        "node_errors": result.node_errors,
        "graph_errors": result.graph_errors,
        "environment": _environment_readiness(workflow, registry),
        "preflight": preflight_facts(
            scope if scope is not None else workflow,
            registry,
            result.sorted_node_order,
            parameters=run.parameters,
            uploaded=run.uploaded,
        ),
    })
    return report.model_dump(mode="json", exclude_unset=True)


@router.post("/workflow/export")
async def workflow_export(state: State, body: WorkflowExportRequest) -> Any:
    """Export a workflow to various formats (snakemake, nextflow, cwl, galaxy, ris, bibtex, csv)."""
    try:
        if body.format in PIPELINE_FORMATS:
            files = await asyncio.to_thread(export_pipeline, body.workflow, body.format, state.registry)
            # The file to start comes first; an older editor shows and saves only that one.
            return {"format": body.format, "content": next(iter(files.values())), "files": files,
                    "filename": f"{body.name}-{body.format}.zip"}
        content = await asyncio.to_thread(export_workflow, body.workflow, body.format, state.registry)
        extensions = {"ris": ".ris", "bibtex": ".bib", "csv": ".csv", "json": ".json"}
        return {"format": body.format, "content": content, "filename": f"{body.name}{extensions[body.format]}"}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Export failed")
        raise HTTPException(status_code=500, detail=f"Export failed: {exc}") from exc


@router.post("/workflow/import")
async def workflow_import(state: State, body: ImportWorkflowRequest) -> dict[str, Any]:
    """Import a workflow from external formats (snakemake, nextflow, cwl, galaxy)."""
    source = body.source.lower()
    content = body.content

    file_path_obj = None
    if not content and body.file_path:
        settings = state.settings
        try:
            file_path_obj = safe_workspace_path(body.file_path, settings.project_root)
            reject_sensitive_workspace_path(file_path_obj, settings)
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
                except json.JSONDecodeError:
                    # The workflow.cwl of an export is YAML. The importer says it when this is another YAML file.
                    document = {}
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
                            destination.write_text(value, encoding="utf-8", newline="")
                        workflow = await asyncio.to_thread(cwl_import, bundle_root / "workflow.cwl")
                else:
                    with tempfile.TemporaryDirectory(prefix="bionodulo-cwl-import-") as temp_dir:
                        tmp_path = Path(temp_dir) / "workflow.cwl"
                        # Windows would make two line ends of the one in a file that Git wrote there.
                        tmp_path.write_text(content, encoding="utf-8", newline="")
                        workflow = await asyncio.to_thread(cwl_import, tmp_path)
        elif source == "galaxy":
            from bionodulo.converter.galaxy_converter import import_from_galaxy as galaxy_import
            workflow = await asyncio.to_thread(galaxy_import, content)
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported import format: '{source}'")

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
