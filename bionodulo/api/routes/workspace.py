"""The workspace on this computer: listing it, reading, downloading and saving its files, and uploading into it."""

from __future__ import annotations

import asyncio
import json
import shutil
import stat as stat_module
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

from bionodulo.api.deps import State
from bionodulo.api.services.workspace_write import saving_in, write_edited_file
from bionodulo.core.config import Settings
from bionodulo.core.editable_files import MAX_EDITED_BYTES
from bionodulo.core.paths import TEMPLATES_DIR, app_file_check, ensure_within, is_sensitive_workspace_path

router = APIRouter()


def safe_workspace_path(path_str: str, root: Path) -> Path:
    """*path_str* resolved inside *root*; ValueError when it would leave it."""
    return ensure_within(Path(path_str), root)


def reject_sensitive_workspace_path(target: Path, settings: Settings) -> None:
    """403 for dot-paths, credential files and the app's own settings, config and stores.

    Checked before any existence test so the response does not reveal whether
    such a file is present.
    """
    if is_sensitive_workspace_path(target, settings):
        raise HTTPException(status_code=403, detail="This workspace file is not accessible")


_BUNDLED_TEMPLATE_DATA_ROOT = (TEMPLATES_DIR / "data").resolve()


def cloud_input_source(path_str: str, settings: Settings) -> Path:
    """Resolve a workspace input or a read-only bundled template fixture.

    Templates name their bundled inputs ``templates/data/...``, which a desktop
    install keeps next to the code under ``REPO_ROOT`` rather than in the
    workspace. Only that public fixture subtree may fall back outside the
    workspace; all other paths keep the normal workspace-containment contract,
    and sensitive workspace files are refused with 403.
    """
    workspace_target = safe_workspace_path(path_str, settings.project_root)
    reject_sensitive_workspace_path(workspace_target, settings)
    if workspace_target.exists():
        return workspace_target

    prefix = "templates/data/"
    if "\\" in path_str or not path_str.startswith(prefix):
        return workspace_target
    relative = path_str[len(prefix):]
    if not relative:
        return workspace_target
    return ensure_within(Path(relative), _BUNDLED_TEMPLATE_DATA_ROOT)


@router.get("/workspace/files")
async def list_workspace_files(state: State, path: str = "") -> dict[str, Any]:
    """List files and directories in the workspace."""
    settings = state.settings
    try:
        target = safe_workspace_path(path, settings.project_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not target.exists():
        raise HTTPException(status_code=404, detail=f"Path not found: '{path}'")

    try:
        entries = await asyncio.to_thread(_list_directory, target, settings.project_root, settings)
        saving = await asyncio.to_thread(saving_in, target, settings)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=f"Permission denied: '{path}'") from exc

    return {
        "path": str(target.relative_to(settings.project_root)),
        "absolute": str(target),
        # How a file of this folder can be saved once it was edited: "here", "copy" or "no".
        "saving": saving,
        "entries": entries,
    }


def _is_partial_file(name: str) -> bool:
    """A download or assistant write still in progress: ``.<name>.<random>.part``."""
    return name.startswith(".") and name.endswith(".part")


def _list_directory(target: Path, root: Path, settings: Settings) -> list[dict[str, Any]]:
    """Directories first, then files, each by case-insensitive name.

    Files still being written under a temporary name are left out; they get
    their real name, or disappear, when the write ends. So is an entry that
    cannot be inspected (a dangling link, a link loop, one removed since the
    folder was read, one this account may not look at): the rest of the
    folder is listed. The app's own settings, config, databases and
    permissions file are left out too; a file of the same name in a
    sub-folder is the person's and is listed. Other files every reader
    refuses (dot entries, credential names) are listed as before.
    """
    hidden = app_file_check(settings)
    entries: list[dict[str, Any]] = []
    for entry in target.iterdir():
        if _is_partial_file(entry.name):
            continue
        try:
            info = entry.stat()
        except OSError:
            continue
        if hidden(entry, info):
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
async def get_workspace_root(state: State) -> dict[str, str]:
    """Get the current workspace root directory."""
    settings = state.settings
    return {
        "root": str(settings.project_root),
        "runs_dir": str(settings.runs_dir),
        "cache_dir": str(settings.cache_dir),
    }


@router.get("/workspace/file")
async def read_file(state: State, path: str) -> Any:
    """Read a file from the workspace.

    Returns JSON content for .json files, plain text for others.
    """
    settings = state.settings
    try:
        target = safe_workspace_path(path, settings.project_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    reject_sensitive_workspace_path(target, settings)

    if not target.exists():
        raise HTTPException(status_code=404, detail=f"File not found: '{path}'")
    if not target.is_file():
        raise HTTPException(status_code=400, detail=f"Not a file: '{path}'")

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


@router.put("/workspace/file")
async def write_file(
    state: State,
    path: str = Form(...),
    file: UploadFile = File(...),
    opened: UploadFile | None = File(None),
) -> dict[str, Any]:
    """Save a text file that was edited in the app, at most 5 MB.

    With ``opened``, the content the person began with, the file at ``path`` is
    replaced: 409 when it holds anything else by now, 404 when it is gone.
    Without it a new file is made, under another name where this one is taken;
    the answer says where. See ``services/workspace_write.py`` for what is refused.
    """
    # One byte more than allowed tells that there is more, and no more of it is held.
    data = await file.read(MAX_EDITED_BYTES + 1)
    before = None if opened is None else await opened.read(MAX_EDITED_BYTES + 1)
    written = await asyncio.to_thread(write_edited_file, path, data, before, state.settings)
    return {"path": written.relative_to(state.settings.project_root.resolve()).as_posix(), "size": len(data)}


@router.head("/workspace/download", include_in_schema=False)
@router.get("/workspace/download")
async def download_file(state: State, path: str) -> FileResponse:
    """Stream a workspace file's raw bytes (any size), path-validated.

    Unlike /workspace/file (10MB, text/JSON only), this serves the raw binary so
    the browser can read a local file to send it to cloud storage.
    """
    settings = state.settings
    try:
        target = cloud_input_source(path, settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: '{path}'")
    return FileResponse(target, filename=target.name)


def _save_upload(source: BinaryIO, destination: Path) -> None:
    with open(destination, 'wb') as fh:
        shutil.copyfileobj(source, fh, 1024 * 1024)


@router.post("/workspace/upload")
async def upload_file(
    state: State,
    file: UploadFile = File(...),
    subdir: str = Form("uploads"),
) -> dict[str, Any]:
    """Accept a multipart file upload and store it under workspace/{subdir}/.

    Used by features like media paste on the canvas: the browser hands over a
    pasted image / audio blob and we drop it inside the user's workspace so
    a workflow node can reference it by path.
    """
    settings = state.settings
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
