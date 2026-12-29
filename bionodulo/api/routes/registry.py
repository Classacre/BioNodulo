"""The node catalogue: every node's metadata, one node's, and the search over generated bio.tools definitions."""

from __future__ import annotations

import asyncio
import sqlite3
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from bionodulo.api.deps import State

router = APIRouter()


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
async def list_object_info(request: Request, state: State) -> Response:
    """List all registered node metadata.

    The body is encoded and compressed once per change to the registry, not
    per request, and a client that still holds the current one gets a 304.
    """
    registry = state.registry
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
    if _accepts_gzip(request.headers.get("accept-encoding")) and not state.cloud_settings.editor_mode:
        headers["Content-Encoding"] = "gzip"
        body = compressed
    return Response(content=body, media_type="application/json", headers=headers)


@router.get("/object_info/{node_id}")
async def get_object_info(state: State, node_id: str) -> dict[str, Any]:
    """Get metadata for a single registered node."""
    registry = state.registry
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
    state: State, q: str = Query("", max_length=256),
    offset: int = Query(0, ge=0), limit: int = Query(40, ge=1, le=100),
) -> dict[str, Any]:
    """Search all automatically generated definitions without loading their classes."""
    from bionodulo.nodes.registry_catalog import RegistryCatalog, RegistryCatalogError

    try:
        result = await asyncio.to_thread(RegistryCatalog().search, q, offset=offset, limit=limit)
    except (RegistryCatalogError, sqlite3.Error) as error:
        raise HTTPException(status_code=503, detail="Generated bio.tools catalog is unavailable") from error
    links = _accession_links(state.registry)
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
