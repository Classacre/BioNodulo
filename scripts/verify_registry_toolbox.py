"""Prove source-to-node coverage of the registry catalog, without claiming executable coverage.

Two checks of the same claim:

    python -m scripts.verify_registry_toolbox --snapshot <dir>/registry.jsonl \
        --manifest <dir>/manifest.json --report coverage.json
    python -m scripts.verify_registry_toolbox --api http://127.0.0.1:8000 --report api-coverage.json

The first compares every source record with its definition in the catalog file.
The second enumerates every definition through a running local app and checks
that a sample of them cannot be run.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

import httpx

from bionodulo.nodes.generation.biotools_build import verify_catalog
from bionodulo.nodes.generation.discovery import _verified_records
from bionodulo.nodes.node_info import node_info
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.nodes.registry_catalog import (
    DEFAULT_CATALOG,
    RegistryCatalog,
    RegistryCatalogError,
    RegistryExecutionUnavailable,
    bind_registry_definition,
    generated_node_id,
    registry_execution_blockers,
)


def _require(condition: object, message: str) -> None:
    """An acceptance check that ``python -O`` cannot strip."""
    if not condition:
        raise RegistryCatalogError(message)


async def verify(catalog: Path, snapshot: Path, manifest_path: Path) -> dict:
    started = perf_counter()
    reader = RegistryCatalog(catalog)
    metadata = verify_catalog(reader)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    _require(metadata["sha256"] == manifest["sha256"], "Catalog and source snapshot digests differ")
    os.environ["BIONODULO_REGISTRY_CATALOG"] = str(catalog)
    seen = set()
    source_verified = 0
    refused = 0
    # One class at a time in this isolated verification process. The app lazily
    # creates only requested classes; don't retain 34k temporary verification classes.
    for record in _verified_records(snapshot, manifest):
        node_id = generated_node_id(record["biotoolsID"])
        definition = reader.get(node_id)
        _require(definition is not None, "A source record has no generated definition")
        _require(definition["source_record"] == record and node_id not in seen,
                 "Source record mismatch or duplicate generated node")
        seen.add(node_id)
        source_verified += 1
        node_class = bind_registry_definition(definition)
        info = node_info(node_class)
        workflow = {"nodes": [{"id": "generated", "type": node_id, "node_info": info}], "edges": []}
        _require(json.loads(json.dumps(workflow)) == workflow, "Node metadata does not round-trip through JSON")
        _require(registry_execution_blockers(workflow, None), "Definition-only node passed execution admission")
        try:
            await node_class().run()
        except RegistryExecutionUnavailable:
            refused += 1
        else:
            raise RegistryCatalogError("Definition-only node executed")
    _require(source_verified == manifest["records"] and refused == source_verified, "Coverage denominator mismatch")
    registry = NodeRegistry.create_isolated()
    # Deterministic sampling exercises the actual lazy lookup in addition to the
    # exhaustive metadata/serialization/refusal adapter checks above.
    lazy_ids = sorted(seen)[::1000]
    for node_id in lazy_ids:
        _require(registry.object_info(node_id)["registry_origin"]["execution_status"] == "definition_only",
                 "Lazy registry metadata mismatch")
    return {
        **metadata, "source_records_verified": source_verified, "source_accessions_missing": 0,
        "source_accessions_duplicated": 0, "metadata_round_trips": source_verified,
        "direct_execution_refusals": refused, "lazy_lookup_samples": len(lazy_ids),
        "catalog_file_sha256": hashlib.sha256(catalog.read_bytes()).hexdigest(),
        "catalog_bytes": catalog.stat().st_size, "elapsed_seconds": round(perf_counter() - started, 3),
        "claim": "100% definition generation for this snapshot; no new executable or biological validation claim.",
    }


def probe_api(client: httpx.Client) -> dict:
    """Enumerate every generated definition through a running app and sample the refusals."""
    started = perf_counter()
    seen: set[str] = set()
    samples = []
    offset = 0
    pages = 0
    first = client.get("/api/registry/nodes", params={"limit": 100}).raise_for_status().json()
    total, snapshot = first["total"], first["snapshot"]["sha256"]
    while offset < total:
        page = first if offset == 0 else client.get("/api/registry/nodes", params={
            "offset": offset, "limit": 100,
        }).raise_for_status().json()
        _require(page["total"] == page["matched_count"] == total, "The record count changed between pages")
        _require(page["snapshot"]["sha256"] == snapshot, "The snapshot changed between pages")
        _require(len(page["entries"]) == min(100, total - offset), f"Short page at offset {offset}")
        for entry in page["entries"]:
            node_id = entry["node_id"]
            _require(node_id == generated_node_id(entry["accession"]) and node_id not in seen,
                     f"Wrong or repeated node id for {entry['accession']}")
            _require(entry["execution_status"] == "definition_only" and not entry["runnable_node_ids"],
                     f"{entry['accession']} is offered as runnable")
            if len(seen) % 1000 == 0:
                info = client.get(f"/api/object_info/{node_id}").raise_for_status().json()
                _require(info["registry_origin"]["source_snapshot_sha256"] == snapshot,
                         f"{entry['accession']} comes from another snapshot")
                workflow = {"nodes": [{"id": "probe", "type": node_id, "node_info": info}], "edges": []}
                readiness = client.post("/api/workflow/validate", json={"workflow": workflow}).raise_for_status()
                _require(readiness.json()["environment"]["execution_ready"] is False,
                         f"{entry['accession']} is reported ready to run")
                refused = client.post("/api/runs", json={"workflow": workflow})
                _require(refused.status_code == 400 and refused.json()["detail"]["blockers"],
                         f"A run of {entry['accession']} was not refused")
                samples.append({"accession": entry["accession"], "node_id": node_id,
                                "metadata_status": 200, "execution_ready": False, "run_admission_status": 400})
            seen.add(node_id)
        offset += 100
        pages += 1
    _require(len(seen) == total, "Not every record was enumerated")
    _require(client.get("/api/registry/nodes", params={"offset": total}).json()["entries"] == [],
             "A page past the end has entries")
    return {"schema_version": 1, "snapshot_sha256": snapshot, "api_records": len(seen),
            "api_pages": pages, "duplicate_ids": 0, "samples": samples,
            "elapsed_seconds": round(perf_counter() - started, 3),
            "scope": "Every catalog entry exposed by API; deterministic metadata/readiness/refusal samples, "
                     "no tool execution."}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--api", metavar="BASE_URL", help="Probe a running local app instead of the catalog file")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.api:
        if args.snapshot or args.manifest:
            parser.error("--api checks a running app; --snapshot and --manifest do not apply")
        if urlsplit(args.api).hostname not in {"127.0.0.1", "localhost", "::1"}:
            parser.error("This no-execution acceptance probe targets a local test app only")
        with httpx.Client(base_url=args.api, timeout=60) as client:
            report = probe_api(client)
    else:
        if not args.snapshot or not args.manifest:
            parser.error("--snapshot and --manifest are required unless --api is given")
        report = asyncio.run(verify(args.catalog, args.snapshot, args.manifest))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_bytes(json.dumps(report, indent=2, ensure_ascii=False).encode() + b"\n")
    print(json.dumps({key: value for key, value in report.items() if key != "samples"}, indent=2))


if __name__ == "__main__":
    main()
