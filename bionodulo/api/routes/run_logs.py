"""What a run left on disk: its log, its HTML report, its provenance manifest and its RO-Crate."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, PlainTextResponse

from bionodulo.api.app_state import AppState
from bionodulo.api.deps import State
from bionodulo.api.program_readers import Reader, log_page_for_a_program
from bionodulo.api.routes.previews import SANDBOX_POLICY
from bionodulo.core.config import Settings
from bionodulo.core.paths import plain_name_problem, safe_run_dir
from bionodulo.execution.events import NODE_RETRY, NODE_START, NODE_TERMINAL_EVENTS, QUEUE_FINISH, QUEUE_START
from bionodulo.execution.queue import node_failure_reason
from bionodulo.execution.run_store import RUN_EVENT_RETENTION
from bionodulo.workflow.ui_nodes import is_ui_only

logger = logging.getLogger(__name__)

router = APIRouter()

# Upper bounds for the (polling) log endpoint so a chatty tool can't OOM the
# server or return an unbounded JSON array.
LOG_MAX_BYTES_PER_FILE = 2 * 1024 * 1024
LOG_DEFAULT_LIMIT = 5000
LOG_MAX_LIMIT = 50000


def _safe_run_dir(settings: Settings, run_id: str) -> Path:
    """Resolve ``runs/{run_id}`` and guarantee it stays inside the runs root.

    Raises ``HTTPException(400)`` for malformed or traversal-style run ids.
    """
    try:
        return safe_run_dir(settings.project_root / "runs", run_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid run id") from exc


async def _load_run_metadata(settings: Settings, run_id: str) -> Any:
    """The ``run_metadata.json`` a finished run left: 404 when there is none, 500 when it cannot be read."""
    meta_path = _safe_run_dir(settings, run_id) / "run_metadata.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail=f"Run metadata not found: '{run_id}'")
    try:
        return json.loads(await asyncio.to_thread(meta_path.read_text, encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Could not read run metadata for %s: %s", run_id, exc)
        raise HTTPException(status_code=500, detail="Could not read run metadata") from exc


def _read_log_tail(log_path: Path, max_bytes: int) -> tuple[str, bool]:
    """Read at most *max_bytes* from the end of a log file.

    Returns ``(text, truncated)``. Reading only the tail bounds memory for a
    multi-gigabyte log and keeps the most recent (most useful) output.
    """
    try:
        size = log_path.stat().st_size
        with log_path.open("rb") as handle:
            if size > max_bytes:
                handle.seek(size - max_bytes)
                raw = handle.read()
                # Drop a partial first line after seeking into the middle.
                nl = raw.find(b"\n")
                if nl != -1:
                    raw = raw[nl + 1 :]
                return raw.decode("utf-8", errors="replace"), True
            return handle.read().decode("utf-8", errors="replace"), False
    except OSError:
        return "", False


_TAIL_BLOCK_BYTES = 64 * 1024


def _read_last_lines(log_path: Path, count: int, max_bytes: int) -> tuple[list[str], bool]:
    """The last *count* non-blank lines of a log, reading back only as far as they need.

    Returns ``(lines, truncated)``; *truncated* is true when the *max_bytes*
    limit, not the start of the file, ended the search before *count* lines.
    """
    found: list[str] = []
    try:
        size = log_path.stat().st_size
        with log_path.open("rb") as handle:
            start = size
            partial = b""
            while start > 0 and size - start < max_bytes and len(found) < count:
                step = min(_TAIL_BLOCK_BYTES, start, max_bytes - (size - start))
                start -= step
                handle.seek(start)
                pieces = (handle.read(step) + partial).split(b"\n")
                # The first piece may continue further back; keep it for later.
                partial = pieces[0]
                complete = pieces[1:] if start > 0 else pieces
                if start == 0:
                    partial = b""
                for piece in reversed(complete):
                    for line in reversed(piece.decode("utf-8", errors="replace").splitlines()):
                        if line.strip() and len(found) < count:
                            found.append(line)
    except OSError:
        return [], False
    truncated = len(found) < count and start > 0
    return list(reversed(found)), truncated


def _epoch_seconds(value: Any) -> float | None:
    """Read a stored time (epoch seconds or ISO-8601 text) as epoch seconds."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    return None


def _iso_utc(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _first_time(*candidates: float | None, default: float) -> float:
    return next((value for value in candidates if value is not None), default)


def _failed_attempt(node_id: str, retry: dict[str, Any]) -> str:
    """The line for an attempt of a step that failed and was followed by another one."""
    delay = retry.get("delay_seconds")
    wait = f" {delay:g} s later" if isinstance(delay, (int, float)) and delay > 0 else ""
    # A run stored by an older version has no reason here.
    reason = f": {node_failure_reason(node_id, retry['error'])}" if retry.get("error") else ""
    return (
        f"Attempt {int(retry.get('attempt') or 2) - 1} of {retry.get('max_attempts') or '?'} failed, "
        f"tried again{wait}{reason}"
    )


async def _run_record_and_events(state: AppState, run_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The local queue's record of a run and its durable events (empty in editor mode)."""
    queue = state.run_queue
    if queue is None:
        return {}, []
    record: Any = None
    try:
        record = queue.get_run(run_id)
    except Exception:
        logger.warning("Could not read run record for %s", run_id, exc_info=True)
    events: Any = None
    try:
        events = await asyncio.to_thread(queue.get_run_events, run_id, RUN_EVENT_RETENTION)
    except Exception:
        logger.warning("Could not read run events for %s", run_id, exc_info=True)
    return (
        record if isinstance(record, dict) else {},
        [event for event in events or [] if isinstance(event, dict)],
    )


@router.get("/runs/{run_id}/logs")
async def get_run_logs(
    state: State,
    run_id: str,
    offset: int = 0,
    limit: int = LOG_DEFAULT_LIMIT,
    tail: int | None = Query(None, ge=1, le=LOG_MAX_LIMIT),
    node_id: str | None = Query(None, min_length=1, max_length=256),
    reader: Reader = "person",
) -> dict[str, Any]:
    """Retrieve logs for a specific run from on-disk log files.

    Reads stdout.log and stderr.log from each node's execution directory under
    workspace/runs/{run_id}/. Per-file reads are tail-capped and the assembled
    log array is paginated via ``offset``/``limit`` so a chatty tool cannot
    exhaust server memory. ``tail`` keeps only the last lines of each output
    file (and reads no more of it); ``node_id`` returns only that node's lines.

    Every timestamp is a time the run itself left behind: the run record and
    its durable events first, then the node's own start and end in
    ``run_metadata.json``, then the modification time of the node's log
    files, its directory, ``run_metadata.json`` and the run directory. Nothing
    is stamped with the time of the request, so a run always returns the same
    log. A failed node's line carries the stored reason.

    The engine's own lines come from ``run_metadata.json``: the checkpoint
    the run went on from or why it went on from none, ignored values,
    attempts that failed before another one (from the durable events),
    the step a loop took as its result, inputs a link left empty, bypassed
    nodes, warnings, and those
    of a subgraph's inner run (``subgraph_notes``), which are shown on the
    subgraph node and carry ``subgraph_path`` and ``inner_node_id``.

    ``reader=program`` is for an MCP program or another AI client: the lines
    are masked, and the passwords and keys this application knows read ``***``
    however the step printed them.
    """
    settings = state.settings
    run_dir = _safe_run_dir(settings, run_id)
    run_dir_mtime = _mtime(run_dir) if run_dir.exists() else None
    if run_dir_mtime is None:
        raise HTTPException(status_code=404, detail=f"Run directory not found: '{run_id}'")

    offset = max(0, int(offset))
    limit = max(1, min(int(limit), LOG_MAX_LIMIT))
    only_node = node_id

    truncated_files: list[str] = []
    meta_path = run_dir / "run_metadata.json"
    meta: dict[str, Any] = {}
    if meta_path.exists():
        try:
            loaded = json.loads(await asyncio.to_thread(meta_path.read_text, encoding="utf-8"))
            if isinstance(loaded, dict):
                meta = loaded
        except (json.JSONDecodeError, OSError):
            pass
    raw_nodes_meta = meta.get("nodes")
    nodes_meta: dict[str, Any] = raw_nodes_meta if isinstance(raw_nodes_meta, dict) else {}
    meta_mtime = _mtime(meta_path)
    # A value the workflow gave a step for a name only the engine sets: the
    # step's log said it was ignored, and so does the stored log.
    raw_ignored = meta.get("ignored_run_plumbing")
    ignored_values = {
        str(note["node_id"]): str(note["message"])
        for note in (raw_ignored if isinstance(raw_ignored, list) else [])
        if isinstance(note, dict) and note.get("node_id") and note.get("message")
    }
    # Lines a step wrote to its log when it ended: which step a loop or a
    # try/catch took as its result, why a stored result was not used, which
    # input a link left empty, and what a subgraph's inner run kept (a
    # bypassed node, a warning), on the subgraph node on the canvas.
    node_notes: dict[str, list[dict[str, Any]]] = {}
    for key, level in (("result_steps", "info"), ("made_again", "info"), ("links_without_a_value", "warn")):
        raw_notes = meta.get(key)
        for note in raw_notes if isinstance(raw_notes, list) else []:
            if isinstance(note, dict) and note.get("node_id") and note.get("message"):
                node_notes.setdefault(str(note["node_id"]), []).append({
                    "node_id": str(note["node_id"]),
                    "level": level,
                    "message": str(note["message"]),
                    "stream": "event",
                })
    raw_subgraph_notes = meta.get("subgraph_notes")
    for note in raw_subgraph_notes if isinstance(raw_subgraph_notes, list) else []:
        if not isinstance(note, dict) or not note.get("subgraph_path") or not note.get("message"):
            continue
        path = str(note["subgraph_path"])
        # A run stored before the engine named the host has the path only.
        host = str(note.get("host") or path.split(".")[0])
        node_notes.setdefault(host, []).append({
            "node_id": host,
            "level": "warn" if note.get("level") == "warn" else "info",
            "message": str(note["message"]),
            "stream": "event",
            "subgraph_path": path,
            "inner_node_id": str(note.get("node_id") or ""),
        })
    noted_nodes: set[str] = set()

    record, events = await _run_record_and_events(state, run_id)
    node_started: dict[str, float] = {}
    node_ended: dict[str, float] = {}
    queue_started: float | None = None
    queue_finished: float | None = None
    for event in events:
        ts = _epoch_seconds(event.get("ts"))
        payload = event.get("payload")
        event_type = event.get("type")
        if ts is None or not isinstance(payload, dict):
            continue
        if event_type == QUEUE_START and queue_started is None:
            queue_started = ts
        elif event_type == QUEUE_FINISH:
            queue_finished = ts
        node_id = payload.get("node_id")
        # Nodes inside a subgraph report their inner ids, which can repeat an
        # outer id; only the outer graph's nodes have sections here.
        if not node_id or payload.get("subgraph_path"):
            continue
        if event_type == NODE_START:
            node_started.setdefault(str(node_id), ts)
        elif event_type in NODE_TERMINAL_EVENTS:
            node_ended[str(node_id)] = ts
        elif event_type == NODE_RETRY:
            node_notes.setdefault(str(node_id), []).append({
                "node_id": str(node_id),
                "level": "warn",
                "message": _failed_attempt(str(node_id), payload),
                "stream": "event",
                "timestamp": _iso_utc(ts),
            })

    final_status = str(record.get("status") or meta.get("status") or "unknown")

    sections: list[tuple[float, int, list[dict[str, Any]]]] = []
    for index, (raw_node_id, node_info) in enumerate(nodes_meta.items()):
        if not isinstance(node_info, dict):
            continue
        node_id = str(raw_node_id)
        # Named by the engine when it is not the step's id: the older folder holds a stored result.
        folder = str(node_info.get("folder") or node_id)
        node_dir = run_dir / (folder if plain_name_problem(folder) is None else node_id)
        error = node_info.get("error")
        # A node that failed before its directory existed (an input it could
        # not resolve) still has a reason to show.
        if not node_dir.is_dir() and not error:
            continue

        log_mtimes = [
            mtime
            for mtime in (_mtime(node_dir / "stdout.log"), _mtime(node_dir / "stderr.log"))
            if mtime is not None
        ]
        ended = _first_time(
            node_ended.get(node_id),
            _epoch_seconds(node_info.get("finished_at")),
            max(log_mtimes) if log_mtimes else None,
            _mtime(node_dir),
            meta_mtime,
            default=run_dir_mtime,
        )
        started = _first_time(
            node_started.get(node_id), _epoch_seconds(node_info.get("started_at")), default=ended
        )

        noted_nodes.add(node_id)
        lines: list[dict[str, Any]] = []
        if only_node is not None and node_id != only_node:
            # Timed like every node, so the run's own times do not depend on
            # the filter, but its files are not read.
            sections.append((started, index, lines))
            continue
        if error:
            reason = node_failure_reason(node_id, error)
            lines.append({
                "node_id": node_id,
                "level": "error",
                "message": f"Node failed: {reason}",
                "timestamp": _iso_utc(ended),
                "stream": "event",
                "status": "failed",
                "error": reason,
            })
        else:
            node_status = str(node_info.get("status") or "unknown")
            lines.append({
                "node_id": node_id,
                "level": "info",
                "message": f"Node {node_status}",
                "timestamp": _iso_utc(ended),
                "stream": "event",
                "status": node_status,
            })
        if node_id in ignored_values:
            lines.append({
                "node_id": node_id,
                "level": "warn",
                "message": ignored_values[node_id],
                "timestamp": _iso_utc(started),
                "stream": "event",
            })
        lines.extend({"timestamp": _iso_utc(ended), **note} for note in node_notes.get(node_id, ()))

        for stream_name, level in (("stdout", "stdout"), ("stderr", "stderr")):
            log_path = node_dir / f"{stream_name}.log"
            if not log_path.exists():
                continue
            if tail is None:
                content, was_truncated = await asyncio.to_thread(_read_log_tail, log_path, LOG_MAX_BYTES_PER_FILE)
                output = [line for line in content.splitlines() if line.strip()]
            else:
                output, was_truncated = await asyncio.to_thread(
                    _read_last_lines, log_path, tail, LOG_MAX_BYTES_PER_FILE
                )
            if was_truncated:
                truncated_files.append(f"{node_id}/{stream_name}.log")
            line_time = _iso_utc(_first_time(_mtime(log_path), default=ended))
            for line in output:
                lines.append({
                    "node_id": node_id,
                    "level": level,
                    "message": line,
                    "timestamp": line_time,
                    "stream": stream_name,
                })
        sections.append((started, index, lines))
    sections.sort(key=lambda section: (section[0], section[1]))

    run_started = _first_time(
        _epoch_seconds(record.get("started_at")),
        queue_started,
        _epoch_seconds(meta.get("started_at")),
        min((section[0] for section in sections), default=None),
        meta_mtime,
        default=run_dir_mtime,
    )
    # The engine writes run_metadata.json when the run ends, so its
    # modification time is the finish time of last resort. A run without
    # one is still in progress and has no finish line yet.
    run_finished = next(
        (
            value
            for value in (
                _epoch_seconds(record.get("finished_at")),
                queue_finished,
                _epoch_seconds(meta.get("finished_at")),
                meta_mtime,
            )
            if value is not None
        ),
        None,
    )

    exec_node_count = sum(
        1 for n in nodes_meta.values() if isinstance(n, dict) and not is_ui_only(n.get("type"))
    )
    logs: list[dict[str, Any]] = [{
        "node_id": "engine",
        "level": "info",
        "message": f"Workflow started ({exec_node_count} nodes)",
        "timestamp": _iso_utc(run_started),
        "stream": "event",
    }]
    # From which checkpoint the run went on, or why it did not go on from one.
    raw_start_notes = meta.get("start_notes")
    for note in raw_start_notes if isinstance(raw_start_notes, list) else []:
        if isinstance(note, dict) and note.get("message"):
            logs.append({
                "node_id": "engine",
                "level": "warn" if note.get("level") == "warn" else "info",
                "message": str(note["message"]),
                "timestamp": _iso_utc(run_started),
                "stream": "event",
            })
    for _started, _index, lines in sections:
        logs.extend(lines)
    closing_time = _iso_utc(run_finished if run_finished is not None else run_started)
    # A bypassed node has no section of its own: say which data went through it.
    raw_bypassed = meta.get("bypassed")
    for note in raw_bypassed if isinstance(raw_bypassed, list) else []:
        if isinstance(note, dict) and note.get("message"):
            logs.append({
                "node_id": str(note.get("node_id") or "engine"),
                "level": "info",
                "message": str(note["message"]),
                "timestamp": closing_time,
                "stream": "event",
            })
    # What muted and bypassed nodes kept from running: a run that skipped its
    # main step still ends "completed", so the log has to say it.
    raw_warnings = meta.get("warnings")
    for warning in raw_warnings if isinstance(raw_warnings, list) else []:
        if isinstance(warning, dict) and warning.get("message"):
            logs.append({
                "node_id": str(warning.get("node_id") or "engine"),
                "level": "warn",
                "message": str(warning["message"]),
                "timestamp": closing_time,
                "stream": "event",
            })
    # A step without a section of its own (one inside a loop's body) keeps
    # its lines at the end of the run.
    for noted_node_id, notes in node_notes.items():
        if noted_node_id not in noted_nodes:
            logs.extend({"timestamp": closing_time, **note} for note in notes)
    if run_finished is not None:
        logs.append({
            "node_id": "engine",
            "level": "success" if final_status == "completed" else "error" if final_status == "failed" else "info",
            "message": f"Workflow {final_status}",
            "timestamp": _iso_utc(run_finished),
            "stream": "event",
        })
    if only_node is not None:
        logs = [line for line in logs if line["node_id"] == only_node]

    total = len(logs)
    page = logs[offset : offset + limit]
    if reader == "program":
        page = await log_page_for_a_program(state, run_dir, logs, offset, limit)
    return {
        "run_id": run_id,
        "logs": page,
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": offset + limit < total,
        "truncated_files": truncated_files,
        "status": final_status,
        "started_at": _iso_utc(run_started),
        "finished_at": _iso_utc(run_finished) if run_finished is not None else None,
    }


@router.get("/runs/{run_id}/report", response_class=PlainTextResponse)
async def get_run_report(state: State, run_id: str) -> PlainTextResponse:
    """Render the provenance HTML execution report for a finished run."""
    from bionodulo.provenance import generate_execution_report

    run_metadata = await _load_run_metadata(state.settings, run_id)

    html_text = generate_execution_report(run_metadata, include_artifacts=True)
    # Made from run_metadata.json, which any step of the run can write.
    return PlainTextResponse(
        html_text,
        media_type="text/html; charset=utf-8",
        headers={"Content-Security-Policy": SANDBOX_POLICY, "X-Content-Type-Options": "nosniff"},
    )


@router.get("/runs/{run_id}/ro-crate")
async def get_run_ro_crate(state: State, run_id: str) -> JSONResponse:
    """Return persisted run evidence, including experimental contract records."""
    run_dir = _safe_run_dir(state.settings, run_id)
    path = run_dir / "ro-crate" / "ro-crate-metadata.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="RO-Crate metadata is unavailable for this run")
    # Thousands of files can stand in it, so it is read in the thread as well.
    payload = await asyncio.to_thread(lambda: json.loads(path.read_text(encoding="utf-8")))
    return JSONResponse(payload, headers={"Content-Disposition": 'attachment; filename="ro-crate-metadata.json"'})


@router.get("/runs/{run_id}/manifest")
async def get_run_manifest(state: State, run_id: str) -> JSONResponse:
    """Return the JSON provenance manifest for a finished run."""
    from bionodulo.provenance import generate_provenance_report

    run_metadata = await _load_run_metadata(state.settings, run_id)

    workflow: dict[str, Any] = {}
    node_results: dict[str, dict[str, Any]] = {}
    artifacts = run_metadata.get("artifacts") if isinstance(run_metadata.get("artifacts"), list) else []

    queue_record = state.require_run_queue().get_run(run_id)
    if queue_record is not None:
        workflow = queue_record.get("workflow") or workflow
        result = queue_record.get("result") or {}
        if isinstance(result, dict):
            artifacts = result.get("artifacts") or artifacts
            node_results = result.get("node_results") or result.get("nodes") or node_results

    manifest_json = generate_provenance_report(
        workflow=workflow,
        run_metadata=run_metadata,
        node_results=node_results,
        artifacts=artifacts,
    )
    return JSONResponse(
        content=json.loads(manifest_json),
        headers={
            "Content-Disposition": f'attachment; filename="bionodulo-manifest-{run_id}.json"',
        },
    )
