"""Serves the files a run made to the editor: a plot, a report, a table."""
from __future__ import annotations

import asyncio
import codecs
import mimetypes
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

from bionodulo.api.app_state import AppState
from bionodulo.api.deps import State
from bionodulo.core.paths import is_sensitive_workspace_path, resolve_inside

router = APIRouter()

# A page a step wrote must not run with the engine's rights: on the engine's
# own origin its scripts could read files, start runs and change settings.
# "sandbox" without allow-same-origin gives it an origin of its own, "null",
# which CORS shows no answer and OriginGuard refuses; never add that token, it
# hands the rights back. The rest is what a report in its own window needs:
# its scripts, its search and filter forms, alert and print, links that open a
# web site (which leaves the sandbox, or it would lose its own cookies and
# storage) and saving a table or a picture.
SANDBOX_POLICY = (
    "sandbox allow-scripts allow-forms allow-modals allow-popups allow-popups-to-escape-sandbox allow-downloads"
)

# Types that a browser shows by itself. Any other file is sent as plain text
# when it is text: a browser takes a .tsv or a .fasta by its own type for a
# download, and in a sandboxed frame it then shows an empty page.
_SHOWN_BY_ITS_TYPE = frozenset(
    {"text/html", "application/xhtml+xml", "application/xml", "text/xml", "application/pdf", "application/json"}
)
_SNIFFED_BYTES = 8192

# A picture up to this size is read before its length is told. A run writes its
# workflow into its PNG files when it ends, the moment the editor asks for them:
# the length of the file before does not fit the one after, and the browser
# throws such a picture away.
_READ_WHOLE_BYTES = 32 * 1024 * 1024
# Waits between the attempts to open one, in seconds.
_OPEN_WAITS = (0.02, 0.05, 0.1)


def _is_text(path: Path) -> bool:
    """Whether the first bytes of the file are UTF-8 text."""
    with path.open("rb") as handle:
        head = handle.read(_SNIFFED_BYTES)
    if b"\x00" in head:
        return False
    try:
        # A read that stops inside a character is still text.
        codecs.getincrementaldecoder("utf-8")().decode(head, final=len(head) < _SNIFFED_BYTES)
    except UnicodeDecodeError:
        return False
    return True


def _media_type(path: Path) -> str:
    guessed, encoding = mimetypes.guess_type(str(path))
    if encoding is None and guessed and (guessed.startswith("image/") or guessed in _SHOWN_BY_ITS_TYPE):
        return guessed
    if _is_text(path):
        return "text/plain"
    return guessed if guessed and encoding is None else "application/octet-stream"


def _whole_picture(path: Path) -> bytes | None:
    """The picture as it was at one moment, or None when it is too large to hold."""
    for wait in (*_OPEN_WAITS, None):
        try:
            with path.open("rb") as handle:
                content = handle.read(_READ_WHOLE_BYTES + 1)
            return content if len(content) <= _READ_WHOLE_BYTES else None
        except PermissionError:
            # Windows refuses in the moment in which another file takes its place.
            if wait is None:
                raise
            time.sleep(wait)
    return None


def _preview_root(state: AppState) -> Path | None:
    """The directory a preview file MUST live under (audit M3).

    Previews are produced by workflow runs and live beneath the project root
    (runs/outputs/workspace). Containing served files to this root prevents the
    unbounded arbitrary-file-read that existed when `path` flowed straight into
    FileResponse (e.g. ``?path=/proc/self/environ`` leaked the process env).
    """
    settings = getattr(state.state, "settings", None)
    root = getattr(settings, "project_root", None)
    return Path(root).resolve() if root else None


def _contain(path: str, root: Path) -> Path | None:
    """The real place of `path`, only if it lands within `root`.

    Preview paths are stored ABSOLUTE (register_preview stashes the run's output
    path), so — unlike ensure_within — an absolute path already under the root is
    valid; anything that resolves outside the root (traversal, or an unrelated
    absolute path like /etc/passwd) returns None. Symlinks are resolved first so
    a symlink inside the root can't point out of it. A picture address on any web
    page reaches this, so a place on another server is refused by its text.
    """
    try:
        return resolve_inside(path, root)
    except (OSError, ValueError):
        return None


@router.get("/previews/{run_id}/{node_id}")
async def get_preview(state: State, run_id: str, node_id: str, path: str = "") -> Any:
    """Serve a preview image/file for a specific run and node.

    Query param `path` is a path to the preview file. It is CONTAINED to the
    project root (audit M3): a path that resolves outside the root — whether
    supplied by the caller or read back from the run record — is rejected.
    """
    if not path:
        # Try to look up from run record
        queue = state.run_queue
        run = queue.get_run(run_id) if queue is not None else None
        if run and run.get("result"):
            result = run["result"]
            previews = result.get("previews", []) if isinstance(result.get("previews"), list) else []
            for p in previews:
                if p.get("node_id") == node_id:
                    path = p.get("path", "")
                    break
        if not path:
            raise HTTPException(status_code=404, detail="Preview path not found")

    # Containment: resolve `path` under the project root and reject any escape.
    root = _preview_root(state)
    if root is None:
        raise HTTPException(status_code=404, detail="Preview root unavailable")
    file_path = _contain(path, root)
    if file_path is None:
        # Traversal / absolute path outside the root → 403, no filesystem probe.
        raise HTTPException(status_code=403, detail="Preview path not permitted")
    if is_sensitive_workspace_path(file_path, state.settings, root=root):
        raise HTTPException(status_code=403, detail="Preview path not permitted")

    if file_path.is_dir():
        raise HTTPException(status_code=415, detail="This is a folder")
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Preview file not found")

    media_type = await asyncio.to_thread(_media_type, file_path)
    # nosniff keeps a browser from showing another type as a web page.
    headers = {"X-Content-Type-Options": "nosniff"}
    # A PDF is not a web page of this origin, and the PDF viewer of some
    # browsers has refused sandboxed documents.
    if media_type != "application/pdf":
        headers["Content-Security-Policy"] = SANDBOX_POLICY
    # The address ends in the id of the step: without its name a file saved from a tab is called like the step.
    answer = FileResponse(
        str(file_path), media_type=media_type, headers=headers,
        filename=file_path.name, content_disposition_type="inline",
    )
    if media_type.startswith("image/"):
        picture = await asyncio.to_thread(_whole_picture, file_path)
        if picture is not None:
            headers["Content-Disposition"] = answer.headers["content-disposition"]
            return Response(picture, media_type=media_type, headers=headers)
    return answer
