"""Build the packaged bio.tools catalog from a verified snapshot, and check it.

Operator tooling: ``python -m bionodulo.nodes.generate_registry generate`` builds,
``python -m scripts.verify_registry_toolbox`` checks. The app only reads the
result, through ``bionodulo.nodes.registry_catalog``.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sqlite3
import tempfile
import zlib
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import quote

from bionodulo.nodes.generation.discovery import _verified_records, discover_record
from bionodulo.nodes.registry_catalog import (
    EXECUTION_BLOCKER,
    RegistryCatalog,
    RegistryCatalogError,
    canonical_bytes,
    generated_node_id,
)


def _terms(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return sorted({str(item["term"]) for item in value if isinstance(item, dict) and item.get("term")})


def generate_definition(record: dict[str, Any], snapshot_sha256: str) -> dict[str, Any]:
    """Retain all annotations without inventing ports, commands, or dependencies."""
    discovery = discover_record(record)
    accession = record["biotoolsID"]
    operations = sorted({
        term for function in record.get("function", []) if isinstance(function, dict)
        for term in _terms(function.get("operation", []))
    })
    return {
        "node_id": generated_node_id(accession), "accession": accession,
        "name": str(record.get("name") or accession), "description": str(record.get("description") or ""),
        "tool_types": sorted(str(item) for item in record.get("toolType", []) if isinstance(item, str)),
        "topics": _terms(record.get("topic", [])), "operations": operations,
        "execution_status": "definition_only", "blockers": [EXECUTION_BLOCKER],
        "reference_url": "https://bio.tools/" + quote(accession, safe=""),
        "source_snapshot_sha256": snapshot_sha256,
        "source_record_sha256": hashlib.sha256(canonical_bytes(record)).hexdigest(),
        "source_candidates": discovery["source_candidates"], "gap_states": discovery["gap_states"],
        "source_record": record,
    }


def generate_catalog(snapshot: Path, manifest_path: Path, destination: Path) -> dict[str, Any]:
    """Publish only after the complete input digest, denominator and IDs verify."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise RegistryCatalogError("snapshot manifest must be an object")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".registry-catalog-", suffix=".sqlite", dir=destination.parent)
    os.close(fd)
    staging = Path(name)
    try:
        with closing(sqlite3.connect(staging)) as db:
            db.executescript("""
                CREATE TABLE catalog_metadata (value TEXT NOT NULL);
                CREATE TABLE definitions (
                    node_id TEXT PRIMARY KEY, accession TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL, search_text TEXT NOT NULL, definition BLOB NOT NULL
                );
                CREATE INDEX definitions_name ON definitions(name, node_id);
            """)
            count = 0
            for record in _verified_records(snapshot, manifest):
                definition = generate_definition(record, manifest["sha256"])
                searchable = " ".join([
                    definition["accession"], definition["name"], definition["description"],
                    *definition["tool_types"], *definition["topics"], *definition["operations"],
                ]).casefold()
                db.execute("INSERT INTO definitions VALUES (?, ?, ?, ?, ?)", (
                    definition["node_id"], definition["accession"].casefold(),
                    definition["name"].casefold(), searchable, zlib.compress(canonical_bytes(definition), level=9),
                ))
                count += 1
            # Hash in stable ID order, independent of registry pagination order.
            digest = hashlib.sha256()
            for (blob,) in db.execute("SELECT definition FROM definitions ORDER BY node_id"):
                digest.update(zlib.decompress(blob) + b"\n")
            metadata = {
                "schema_version": 1, "records": count, "sha256": manifest["sha256"],
                "updated_at": manifest.get("completed_at"), "source": manifest.get("source"),
                "license": manifest.get("license", "CC-BY-4.0"), "attribution": "bio.tools contributors",
                "definition_digest": digest.hexdigest(), "execution_status": "definition_only",
                "scope": "All records in the verified snapshot; no execution or scientific validation inferred.",
            }
            db.execute("INSERT INTO catalog_metadata VALUES (?)", (canonical_bytes(metadata).decode(),))
            db.commit()
        if destination.suffix == ".gz":
            # Deterministic compressed distribution; readers expand it once for indexed reads.
            packed = staging.with_suffix(".gz")
            try:
                with staging.open("rb") as source, packed.open("wb") as target:
                    with gzip.GzipFile(fileobj=target, mode="wb", filename="", mtime=0) as compressor:
                        while chunk := source.read(1024 * 1024):
                            compressor.write(chunk)
                os.replace(packed, destination)
            finally:
                packed.unlink(missing_ok=True)
        else:
            os.replace(staging, destination)
        return metadata
    finally:
        staging.unlink(missing_ok=True)


def verify_catalog(reader: RegistryCatalog) -> dict[str, Any]:
    """Exhaustively check every definition against its source record, and the totals."""

    def run(db: sqlite3.Connection) -> dict[str, Any]:
        metadata = reader.metadata_of(db)
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RegistryCatalogError("Catalog SQLite integrity check failed")
        count = 0
        digest = hashlib.sha256()
        for node_id, accession, blob in db.execute(
            "SELECT node_id, accession, definition FROM definitions ORDER BY node_id"
        ):
            value = reader.decode(blob)
            if value["node_id"] != node_id or value["accession"].casefold() != accession:
                raise RegistryCatalogError("Catalog row identity mismatch")
            if generate_definition(value["source_record"], metadata["sha256"]) != value:
                raise RegistryCatalogError("Catalog definition differs from source-derived projection")
            digest.update(canonical_bytes(value) + b"\n")
            count += 1
        if count != metadata["records"] or digest.hexdigest() != metadata["definition_digest"]:
            raise RegistryCatalogError("Catalog count or definition digest mismatch")
        return {**metadata, "verified_definitions": count, "executable_definitions": 0}

    return reader.read(run)
