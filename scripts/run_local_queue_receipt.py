#!/usr/bin/env python
"""Run a workflow through the real WorkflowExecutor and retain a run receipt.

This is a receipt-capturing harness, not a second execution framework: it builds
the same executor the server and the cloud worker use. It keeps its workspace
on disk, so the receipt survives, and records:

* retrieval/execution start and end timestamps (UTC)
* per-node start/complete/error events
* exit status of the whole run
* every produced artifact with size and SHA-256
* whether environment provisioning was required and what happened

A receipt proves a command ran in this environment. It does not prove the
output is scientifically correct; that needs a separate independent oracle.

``--provision`` installs the workflow's Pixi environment first, as the desktop
app does; without it a workflow that needs packages is recorded as not run.

Usage:
    python -m scripts.run_local_queue_receipt <template.json> --receipt-dir reports/run-receipts/<name>
    python -m scripts.run_local_queue_receipt --all --provision --receipt-dir <dir>
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import shutil
import sys
import traceback

from bionodulo.environments.pixi import get_pixi_path
from bionodulo.environments.plan import get_environment_plan_id, workflow_to_environment_plan
from bionodulo.environments.provision import platform_to_install, provision
from bionodulo.environments.store import get_env_dir
from bionodulo.execution.headless import build_executor
from bionodulo.nodes.registry import NodeRegistry
from scripts._receipt_common import sha256_file, utc_now

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


async def run(template: Path, receipt_dir: Path, *, install: bool = False) -> dict:
    workflow = json.loads(template.read_text(encoding="utf-8"))
    registry = NodeRegistry()

    events: list[dict] = []
    node_status: dict[str, str] = {}
    node_errors: dict[str, str] = {}
    order: list[str] = []

    def emit(event: str, data: dict) -> None:
        record = {"at": utc_now(), "event": event,
                  "node_id": data.get("node_id"), "data": _safe(data)}
        events.append(record)
        nid = data.get("node_id") or ""
        if event in ("node_start", "node_started"):
            if nid and nid not in order:
                order.append(nid)
            node_status[nid] = "running"
        elif event in ("node_complete", "node_completed"):
            node_status[nid] = "completed"
        elif event == "node_error":
            node_status[nid] = "failed"
            node_errors[nid] = str(data.get("error", ""))[:2000]

    workspace = receipt_dir / "workspace"
    cache_dir = receipt_dir / "cache"
    if workspace.exists():
        shutil.rmtree(workspace, ignore_errors=True)
    workspace.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    started = utc_now()
    env_plan = workflow_to_environment_plan(workflow, registry, platform_to_install())
    packages = list(env_plan.all_packages)
    env_result = {"required": bool(packages), "packages": packages, "status": "not_required"}

    result: dict | None = None
    if packages and install:
        env_dir = get_env_dir(get_environment_plan_id(env_plan), workspace)
        provisioned = await provision(env_plan, env_dir, allow_solve=True)
        env_result["status"] = "provisioned" if provisioned.ok else "provision_failed"
        if not provisioned.ok:
            env_result["reason"] = provisioned.message
            result = {"status": "env_failed", "error": provisioned.message}
    elif packages and get_pixi_path() is None:
        # This host has no pixi/conda, so a workflow needing packages cannot be
        # provisioned. Record that precisely instead of failing obscurely.
        env_result["status"] = "unprovisionable_on_this_host"
        env_result["reason"] = (
            "Workflow requires environment packages but no pixi/conda/mamba exists on this "
            "host, and the project targets linux-64/linux-aarch64 only."
        )
        result = {"status": "env_blocked", "error": env_result["reason"]}
    elif packages:
        env_result["status"] = "not_provisioned"
        env_result["reason"] = "Workflow requires environment packages; pass --provision to install them."
        result = {"status": "env_blocked", "error": env_result["reason"]}

    if result is None:
        try:
            result = await build_executor(workspace, cache_dir=cache_dir, registry=registry).execute(
                f"receipt-{template.stem}", workflow, force=True,
                options={"stop_on_error": True}, emit=emit,
            )
        except Exception as exc:  # noqa: BLE001
            result = {"status": "error", "error": f"{type(exc).__name__}: {exc}",
                      "traceback": traceback.format_exc()[-3000:]}
    completed = utc_now()

    artifacts = []
    for path in sorted(workspace.rglob("*")):
        # A provisioned environment is not an artifact of the run.
        if path.is_file() and path.relative_to(workspace).parts[0] != "envs":
            artifacts.append({
                "path": str(path.relative_to(receipt_dir)).replace("\\", "/"),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            })

    nodes = workflow.get("nodes", [])
    node_types = {n["id"]: n.get("type", "?") for n in nodes if isinstance(n, dict)}

    receipt = {
        "schema_version": 1,
        "template": template.name,
        "template_sha256": sha256_file(template),
        "executor": "bionodulo.execution.executor.WorkflowExecutor",
        "started_at_utc": started,
        "completed_at_utc": completed,
        "status": result.get("status", "unknown"),
        "error": result.get("error", ""),
        "environment": env_result,
        "node_order": order,
        "node_status": node_status,
        "node_errors": node_errors,
        "node_types": node_types,
        "artifacts": artifacts,
        "artifact_count": len(artifacts),
        "scope": (
            "Real queued execution through the ordinary executor on this host. Proves the "
            "command ran and the planned outputs exist. Does not prove scientific correctness; "
            "that requires an independent oracle recorded separately."
        ),
        "host_platform": sys.platform,
    }
    (receipt_dir / "receipt.json").write_text(
        json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with (receipt_dir / "events.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for record in events:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return receipt


def _safe(data: dict) -> dict:
    out = {}
    for key, value in data.items():
        try:
            json.dumps(value)
            out[key] = value
        except (TypeError, ValueError):
            out[key] = str(value)[:500]
    return out


async def run_all(templates: list[Path], receipt_dir: Path, *, install: bool) -> dict[str, str]:
    """A receipt per template, each in its own folder; the run status of each by file name."""
    statuses = {}
    for template in templates:
        receipt = await run(template, receipt_dir / template.stem, install=install)
        statuses[template.name] = receipt["status"]
        print(f"{receipt['status']:12s} {template.name}  {str(receipt['error'])[:200]}".rstrip(), flush=True)
    return statuses


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("template", type=Path, nargs="?",
                        help="A workflow file, or the file name of a shipped template")
    parser.add_argument("--all", action="store_true", help="Every shipped template; exits 1 unless all complete")
    parser.add_argument("--provision", action="store_true",
                        help="Install the workflow's environment with pixi before running")
    parser.add_argument("--receipt-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.all == bool(args.template):
        parser.error("give one template, or --all")
    args.receipt_dir.mkdir(parents=True, exist_ok=True)
    if args.all:
        statuses = asyncio.run(run_all(sorted(TEMPLATES.glob("*.json")), args.receipt_dir, install=args.provision))
        completed = sum(status == "completed" for status in statuses.values())
        print(f"{completed}/{len(statuses)} templates completed")
        return 0 if completed == len(statuses) else 1
    template = args.template if args.template.is_file() else TEMPLATES / args.template
    if not template.is_file():
        parser.error(f"no such template: {args.template}")
    receipt = asyncio.run(run(template, args.receipt_dir, install=args.provision))
    print(json.dumps({k: receipt[k] for k in
                      ("template", "status", "artifact_count", "environment",
                       "node_status", "error")}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
