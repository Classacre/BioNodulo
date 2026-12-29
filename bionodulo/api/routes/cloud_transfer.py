"""The browser's relay to cloud storage: uploading workspace files and folders, downloading into the workspace, reading one to show it."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from bionodulo.api.deps import State
from bionodulo.api.routes.workspace import cloud_input_source
from bionodulo.api.services import cloud_transfer as service

router = APIRouter()


def _require_json_content_type(request: Request) -> None:
    # A page on another site can POST a form-encoded or text/plain body without
    # asking; application/json forces a CORS preflight first. These routes send
    # workspace files to a URL named in the body, so they take nothing else.
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise HTTPException(status_code=415, detail="Content-Type must be application/json")


def _transfer_answer(transfer: dict[str, Any]) -> dict[str, Any]:
    return {
        "transfer_id": transfer["transfer_id"],
        "total": transfer["total"],
        "status": transfer["status"],
        "error": transfer["error"],
    }


@router.post("/workspace/cloud-upload")
async def cloud_upload(request: Request, state: State) -> dict[str, Any]:
    """Relay a LOCAL workspace file up to S3 via a cloud-minted presigned PUT.

    The browser presigns against the cloud (Clerk-authed) and hands us the URL;
    we stream the local file's bytes to S3 server-side. Returns a transfer id the
    client polls via /workspace/cloud-transfer/{id}.
    """
    settings = state.settings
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
        or expected_size > service.CLOUD_MAX_UPLOAD_BYTES
    ):
        raise HTTPException(status_code=400, detail="expected_size is required and must be within the upload limit")
    service.validate_s3_url(url)
    try:
        target = cloud_input_source(path, settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: '{path}'")
    actual_size = target.stat().st_size
    if actual_size != expected_size:
        raise HTTPException(status_code=409, detail="File size changed after the upload was authorized")

    transfer = state.cloud_transfers.start_upload(target.name, actual_size, target, url, content_type)
    return _transfer_answer(transfer)


@router.post("/workspace/cloud-directory-info")
async def cloud_directory_info(request: Request, state: State) -> dict[str, Any]:
    """Return bounded recursive size/count metadata for a local directory."""
    settings = state.settings
    body = await request.json()
    path = str(body.get("path", ""))
    if not path:
        raise HTTPException(status_code=400, detail="path is required")
    try:
        target = cloud_input_source(path, settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail=f"Directory not found: '{path}'")
    snapshot = await asyncio.to_thread(service.scan_cloud_directory, target, settings)
    return {"bytes": snapshot["bytes"], "entries": snapshot["entries"], **service.cloud_directory_exclusions(snapshot)}


@router.post("/workspace/cloud-directory-archive")
async def cloud_directory_archive(request: Request, state: State) -> dict[str, Any]:
    """Prepare one deterministic tar for a subsequent presigned directory upload."""
    transfers = state.cloud_transfers
    transfers.prune()
    settings = state.settings
    body = await request.json()
    path = str(body.get("path", ""))
    if not path:
        raise HTTPException(status_code=400, detail="path is required")
    try:
        target = cloud_input_source(path, settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail=f"Directory not found: '{path}'")
    # Scanning and writing up to 5 GB of tar happen in a worker thread.
    archive_id, record, snapshot = await asyncio.to_thread(transfers.prepare_archive, target, settings)
    return {
        "archive_id": archive_id,
        "size": record["size"],
        "entries": snapshot["entries"],
        "name": record["name"],
        **service.cloud_directory_exclusions(snapshot),
    }


@router.post("/workspace/cloud-directory-archive/discard")
async def discard_cloud_directory_archive(request: Request, state: State) -> dict[str, str]:
    """Discard a prepared archive when presigning or user confirmation fails."""
    transfers = state.cloud_transfers
    transfers.prune()
    body = await request.json()
    transfers.discard_archive(str(body.get("archive_id", "")))
    return {"status": "discarded"}


@router.post("/workspace/cloud-upload-directory")
async def cloud_upload_directory(request: Request, state: State) -> dict[str, Any]:
    """Upload one prepared directory tar and remove the temporary archive."""
    transfers = state.cloud_transfers
    transfers.prune()
    _require_json_content_type(request)
    body = await request.json()
    archive_id = str(body.get("archive_id", ""))
    url = str(body.get("url", ""))
    expected_size = body.get("expected_size")
    content_type = str(body.get("content_type") or "application/x-tar")
    if not archive_id or not url:
        raise HTTPException(status_code=400, detail="archive_id and url are required")
    service.validate_s3_url(url)
    record = transfers.archive(archive_id)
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
        transfers.discard_archive(archive_id)
        raise HTTPException(status_code=409, detail="Prepared directory archive changed before upload")

    transfers.take_archive(archive_id)
    transfer = transfers.start_upload(
        record["name"], expected_size, archive_path, url, content_type, remove_after=True,
    )
    return _transfer_answer(transfer)


@router.post("/workspace/cloud-download")
async def cloud_download(request: Request, state: State) -> dict[str, Any]:
    """Relay a cloud file down to the local workspace via a presigned GET.

    Saves under workspace/cloud-downloads/, in the ``folder`` below it when the
    request names one, and never over another file. Returns a
    transfer id and the relative path chosen now; the transfer's own record
    (``save_path``) has the final one, which differs when a file of that name
    came there while the download ran.
    """
    settings = state.settings
    body = await request.json()
    url = str(body.get("url", ""))
    raw_name = str(body.get("name") or "download")
    if not url:
        raise HTTPException(status_code=400, detail="url is required")
    service.validate_s3_url(url)
    # One path segment, so it cannot leave the downloads folder.
    name = service.download_file_name(raw_name)
    downloads_root = (settings.project_root / "cloud-downloads").resolve()
    # A link in the folder's place would lead out of the workspace. A link in
    # the file's place is a name that is taken: it is neither followed nor replaced.
    if downloads_root.parent != settings.project_root.resolve():
        raise HTTPException(status_code=400, detail="Invalid save path")
    raw_folder = str(body.get("folder") or "").strip()
    directory = service.download_folder(downloads_root, raw_folder) if raw_folder else downloads_root

    transfer = state.cloud_transfers.start_download(name, url, directory / name, downloads_root=downloads_root)
    return {"transfer_id": transfer["transfer_id"], "save_path": transfer["save_path"]}


@router.post("/workspace/cloud-read")
async def cloud_read(request: Request) -> Response:
    """The start of a cloud file, to show it; nothing is kept on this computer.

    The storage lets a page of the local app put a file but not read one, so
    the backend reads it from the presigned GET that the list of files gave.
    The answer is a 206 with the size of the whole when the file goes on.
    """
    _require_json_content_type(request)
    body = await request.json()
    url = str(body.get("url", "")) if isinstance(body, dict) else ""
    if not url:
        raise HTTPException(status_code=400, detail="url is required")
    service.validate_s3_url(url)
    data, total = await asyncio.to_thread(service.read_cloud_start, url)
    # Whatever the file is, it is no page of this origin.
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
    if total > len(data):
        headers["Content-Range"] = f"bytes 0-{len(data) - 1}/{total}"
    return Response(
        data, status_code=206 if total > len(data) else 200, media_type="application/octet-stream", headers=headers,
    )


@router.get("/workspace/cloud-transfer/{tid}")
async def cloud_transfer_status(state: State, tid: str) -> dict[str, Any]:
    """Poll a cloud transfer's progress (loaded/total/status)."""
    info = state.cloud_transfers.transfer(tid)
    if not info:
        raise HTTPException(status_code=404, detail="Unknown transfer")
    return info
