"""GET /registry/nodes links search hits to nodes with a map built once per catalogue."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bionodulo.api import routes
from bionodulo.api.routes import registry as registry_routes
from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.nodes.generation.biotools_build import generate_catalog


def _reference_contract(accession: str) -> SimpleNamespace:
    """Just enough of a CWL reference contract for node_info to name its bio.tools accession."""
    return SimpleNamespace(
        cwl_invocation=None,
        cwl_oci=None,
        contract_digest=lambda: "sha256:" + "0" * 64,
        cwl_reference=SimpleNamespace(
            source_uri=f"https://example.org/{accession}.cwl",
            biotools_accession=accession,
            biotools_uri=f"https://bio.tools/{accession}",
            engine_version="1.0",
            unfulfilled_hints=(),
        ),
    )


class _TrimmerNode(BaseNode):
    NODE_ID = "test_registry_cache_trimmer"
    VERSION = "1.0.0"
    CONTRACT_SPEC = _reference_contract("Trimmer")

    async def run(self, **_: Any) -> dict[str, Any]:
        return {"outputs": {}}


class _TrimmerFastNode(_TrimmerNode):
    NODE_ID = "test_registry_cache_trimmer_fast"
    CONTRACT_SPEC = _reference_contract("TRIMMER")


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    records = [
        {"biotoolsID": "Trimmer", "name": "Trimmer", "description": "Trims reads"},
        {"biotoolsID": "Aligner", "name": "Aligner", "description": "Aligns reads"},
    ]
    content = b"".join(json.dumps(record).encode() + b"\n" for record in records)
    source = tmp_path / "source.jsonl"
    source.write_bytes(content)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "records": len(records), "sha256": hashlib.sha256(content).hexdigest(), "complete": True,
        "completed_at": "2026-09-24T00:00:00Z", "source": "https://bio.tools/api/tool/",
    }))
    catalog = tmp_path / "catalog.sqlite"
    generate_catalog(source, manifest, catalog)
    monkeypatch.setenv("BIONODULO_REGISTRY_CATALOG", str(catalog))

    builds: list[int] = []
    build = registry_routes._build_accession_links

    def _counting_build(catalogue: dict[str, Any]) -> dict[str, tuple[str, ...]]:
        builds.append(len(catalogue))
        return build(catalogue)

    monkeypatch.setattr(registry_routes, "_build_accession_links", _counting_build)
    monkeypatch.setattr(registry_routes, "_ACCESSION_LINKS", None)
    registry = NodeRegistry.create_isolated()
    registry.register(_TrimmerNode)
    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    app.state.node_registry = registry
    with TestClient(app) as test_client:
        yield SimpleNamespace(http=test_client, registry=registry, builds=builds)


def _linked(client: SimpleNamespace, query: str) -> list[str]:
    response = client.http.get("/api/registry/nodes", params={"q": query})
    assert response.status_code == 200
    (entry,) = response.json()["entries"]
    return entry["linked_node_ids"]


def test_two_searches_build_the_accession_map_once(client: SimpleNamespace) -> None:
    assert _linked(client, "Trimmer") == ["test_registry_cache_trimmer"]
    assert _linked(client, "Aligner") == []

    assert len(client.builds) == 1


def test_registering_a_node_rebuilds_the_map(client: SimpleNamespace) -> None:
    assert _linked(client, "Trimmer") == ["test_registry_cache_trimmer"]

    client.registry.register(_TrimmerFastNode, custom_node_source="custom-package")

    # Accessions match case-insensitively, and the ids come back sorted.
    assert _linked(client, "Trimmer") == ["test_registry_cache_trimmer", "test_registry_cache_trimmer_fast"]
    assert _linked(client, "Trimmer") == ["test_registry_cache_trimmer", "test_registry_cache_trimmer_fast"]
    assert len(client.builds) == 2
