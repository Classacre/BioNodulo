"""
Workflow provenance embedding.

Embeds workflow JSON metadata into output files (PNG, JSON) and provides
extraction capabilities for provenance tracking.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import struct
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO
from uuid import uuid4

from bionodulo.core.paths import lies_in_run, own_run_file
from bionodulo.workflow.workflow_file import workflow_for_result

logger = logging.getLogger(__name__)

# The name a run writes its workflow under into a picture, and what it adds to a result's name for the file beside it.
_PNG_KEYWORD = b"BioNodulo\x00"
SIDECAR_ENDING = ".bionodulo.json"
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Waits between the attempts to replace a file, in seconds.
_REPLACE_WAITS = (0.1, 0.2, 0.4)


def embed_workflow_in_outputs(
    workflow: dict[str, Any],
    artifact_paths: list[dict[str, Any]] | list[str],
    custom_metadata: dict[str, Any] | None = None,
    *,
    run_dir: str | Path,
    registry: Any = None,
) -> list[str]:
    """Embed workflow provenance into the output files of one run.

    Only a file whose real place, links followed, lies in *run_dir* is
    changed, and it is replaced as a whole (see
    :func:`~bionodulo.core.paths.own_run_file`). Any other path is one a step
    only handed on, a person's file or a result of another run: it stays as
    it is, with nothing new beside it.

    Supports embedding into:
    - PNG files (via a custom tEXt chunk)
    - Other files (via a sibling ``.bionodulo.json`` sidecar)

    Scientific CSV/TSV and JSON artifacts must retain their bytes and schema.
    Appending HTML comments or wrapping JSON arrays corrupts downstream inputs.

    Args:
        workflow: The workflow dict to embed.
        artifact_paths: List of artifact dicts (with ``path`` key) or
            plain file path strings.
        custom_metadata: Additional metadata to include alongside workflow.
        run_dir: The folder of the run; for the inner run of a subgraph, the
            folder of the subgraph's step.
        registry: The node registry of the run, which knows the defaults that
            are no credentials (see
            :func:`~bionodulo.workflow.workflow_file.workflow_for_result`).

    Returns:
        List of file paths that were successfully embedded.
    """
    provenance_payload = _build_provenance_payload(workflow, custom_metadata, registry)
    embedded: list[str] = []

    for artifact in artifact_paths:
        path_str = artifact["path"] if isinstance(artifact, dict) else artifact
        path = Path(path_str)
        place = own_run_file(path, run_dir)
        if place is None:
            continue

        try:
            if path.suffix.lower() == ".png":
                _embed_in_png(place, provenance_payload)
            else:
                # Beside the name the step returned, where extract_workflow
                # looks; that name may be a link in a folder that is not the run's.
                named = path if lies_in_run(path.parent, run_dir) else place
                sidecar = named.with_name(named.name + SIDECAR_ENDING)
                _replace_file(sidecar, json.dumps(provenance_payload, indent=2).encode("utf-8"))
        except (OSError, ValueError, KeyError) as exc:
            logger.info("No workflow written for %s: %s", path, exc)
            continue
        embedded.append(str(path))

    return embedded


def extract_workflow(
    file_path: str | Path,
) -> dict[str, Any] | None:
    """Extract embedded workflow provenance from a file.

    Args:
        file_path: Path to the file to inspect.

    Returns:
        The embedded provenance dict, or *None* if no provenance was found.
    """
    path = Path(file_path)
    if not path.is_file():
        return None

    ext = path.suffix.lower()
    try:
        sidecar = path.with_name(path.name + SIDECAR_ENDING)
        if sidecar.is_file():
            return json.loads(sidecar.read_text(encoding="utf-8"))
        if ext == ".png":
            return _extract_from_png(path)
        elif ext == ".json":
            return _extract_from_json(path)
        elif ext in (".txt", ".log", ".csv", ".tsv", ".html", ".xml", ".md"):
            return _extract_from_text(path)
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        pass

    return None


def _embed_in_png(path: Path, payload: dict[str, Any]) -> None:
    """Embed provenance into a PNG file by adding a tEXt chunk."""
    data = path.read_bytes()
    provenance_text = json.dumps(payload, ensure_ascii=True)
    text_data = _PNG_KEYWORD + provenance_text.encode("utf-8")
    chunk = _png_chunk(b"tEXt", text_data)
    ihdr_end = _find_ihdr_end(data)
    if ihdr_end == 0:
        raise ValueError("Invalid PNG: IHDR chunk not found")
    new_data = data[:ihdr_end] + chunk + data[ihdr_end:]
    _replace_file(path, new_data)


def _replace_file(path: Path, data: bytes) -> None:
    """Put a new file with *data* in the place of *path*, or leave *path* as it is and raise OSError.

    Never writes into the old file, which may be known elsewhere under a
    second name. A read-only file is refused, as writing into it would be.
    """
    replaces = path.exists()
    if replaces and not os.access(path, os.W_OK):
        raise PermissionError(f"{path} is read-only")
    # A short name: one made from the file's own could pass the path limit of Windows.
    part = path.with_name(f".{uuid4().hex[:8]}.part")
    try:
        with open(part, "xb") as handle:
            handle.write(data)
        if replaces:
            shutil.copymode(path, part)
        for wait in _REPLACE_WAITS:
            try:
                os.replace(part, path)
                return
            except PermissionError:
                # Windows refuses while somebody reads the file, such as the editor showing the picture.
                time.sleep(wait)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def _extract_from_png(path: Path) -> dict[str, Any] | None:
    """Extract provenance from a PNG tEXt chunk."""
    data = path.read_bytes()
    pos = 8  # Skip PNG signature
    while pos < len(data):
        if pos + 8 > len(data):
            break
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        chunk_data = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if chunk_type == b"tEXt":
            text = chunk_data.decode("utf-8", errors="replace")
            if "BioNodulo\x00" in text:
                json_part = text.split("\x00", 1)[1]
                return json.loads(json_part)
    return None


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """Build a PNG chunk with type and data (includes length + CRC)."""
    import zlib
    chunk = chunk_type + data
    crc = zlib.crc32(chunk) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk + struct.pack(">I", crc)


def embedded_workflow_span(picture: BinaryIO, size: int) -> tuple[int, int]:
    """Where the workflows that runs wrote into an open file of *size* bytes stand: start and end, or (0, 0).

    They are the chunks directly behind the IHDR chunk of a PNG, where
    :func:`_embed_in_png` puts them. Without these bytes the file is the
    picture the step made. Only the heads of the chunks are read; a file that
    is no PNG, or a PNG that is cut there, holds none. Moves the file position.
    """
    picture.seek(0)
    if picture.read(len(_PNG_SIGNATURE)) != _PNG_SIGNATURE:
        return 0, 0
    head = picture.read(8)
    if head[4:] != b"IHDR":
        return 0, 0
    start = end = len(_PNG_SIGNATURE) + 12 + struct.unpack(">I", head[:4])[0]
    while end < size:
        picture.seek(end)
        head = picture.read(8 + len(_PNG_KEYWORD))
        if head[4:] != b"tEXt" + _PNG_KEYWORD:
            break
        after = end + 12 + struct.unpack(">I", head[:4])[0]
        if after > size:
            break
        end = after
    return (start, end) if end > start else (0, 0)


def _find_ihdr_end(data: bytes) -> int:
    """Find the byte position right after the IHDR chunk in a PNG."""
    if data[:8] != _PNG_SIGNATURE:
        return 0
    pos = 8
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        pos += 12 + length
        if chunk_type == b"IHDR":
            return pos
    return 0


def _embed_in_json(path: Path, payload: dict[str, Any]) -> None:
    """Embed provenance into a JSON file via a ``_provenance`` top-level key."""
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, dict):
        data["_provenance"] = payload
    else:
        data = {"_value": data, "_provenance": payload}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=True)


def _extract_from_json(path: Path) -> dict[str, Any] | None:
    """Extract provenance from a JSON ``_provenance`` key."""
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, dict) and "_provenance" in data:
        return data["_provenance"]
    return None


def _embed_in_text(path: Path, payload: dict[str, Any]) -> None:
    """Embed provenance as a trailing comment block in a text file."""
    provenance_text = json.dumps(payload, ensure_ascii=True)
    comment_block = (
        "\n\n<!-- BioNodulo Provenance START -->\n"
        + provenance_text
        + "\n<!-- BioNodulo Provenance END -->\n"
    )
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(comment_block)


def _extract_from_text(path: Path) -> dict[str, Any] | None:
    """Extract provenance from a trailing comment block in a text file."""
    content = path.read_text(encoding="utf-8")
    start_marker = "<!-- BioNodulo Provenance START -->"
    end_marker = "<!-- BioNodulo Provenance END -->"
    start_idx = content.rfind(start_marker)
    end_idx = content.rfind(end_marker)
    if start_idx >= 0 and end_idx > start_idx:
        json_text = content[start_idx + len(start_marker) : end_idx].strip()
        return json.loads(json_text)
    return None


def _build_provenance_payload(
    workflow: dict[str, Any],
    custom_metadata: dict[str, Any] | None,
    registry: Any = None,
) -> dict[str, Any]:
    """Build the provenance payload dict."""
    from bionodulo import __version__
    from bionodulo.core.credentials import redact_tree

    payload = {
        "workflow": workflow_for_result(workflow, registry),
        "embedded_at": datetime.now(timezone.utc).isoformat(),
        "bionodulo_version": __version__,
    }
    if custom_metadata:
        payload["metadata"] = redact_tree(custom_metadata)
    return payload
