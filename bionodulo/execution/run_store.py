"""SQLite-backed persistence for queued/running/finished runs.

The :class:`RunQueue` keeps its working state in memory for speed, but that
state is lost on restart or crash, orphaning in-flight runs and dropping the
pending queue. ``RunStore`` mirrors every run-state transition to disk so the
queue can be reconciled on startup: pending runs are restored and runs left
``running`` by a dead process are marked interrupted.

Stored runs and their event logs are the user's run history. Nothing deletes
them except an explicit user action (deleting a run, clearing the history) or
the opt-in retention setting, which calls :meth:`RunStore.prune`; the first
prune that removes anything leaves a backup copy of the database next to it.

The store is deliberately small and synchronous — payloads are tiny JSON blobs
and writes happen on state transitions, not in hot loops. A single connection is
guarded by a threading lock so it is safe to call from the asyncio worker and
from request handlers on the same loop.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Collection

from bionodulo.execution.events import SCOPE_OUTER

# Statuses considered terminal — anything else found at startup was in flight
# when the previous process died.
TERMINAL_STATUSES = {"completed", "failed", "cancelled", "interrupted"}

# Durable run-event log retention: at most this many events are kept per run.
# Events from inside a step (a pass of a loop, a try/catch branch, a subgraph)
# make room before the run's own, so a kept list may have gaps in its numbers.
RUN_EVENT_RETENTION = 1000

_TERMINAL_PLACEHOLDERS = ",".join("?" for _ in TERMINAL_STATUSES)
_TERMINAL = tuple(TERMINAL_STATUSES)
_NEWEST_FIRST = "ORDER BY COALESCE(created_at, 0) DESC, run_id DESC"
# Finished runs are kept and loaded by when they finished, the order the
# in-memory history holds them in: a long run started before shorter ones
# stays as long as it is among the newest to finish.
_LATEST_FINISHED_FIRST = "ORDER BY COALESCE(finished_at, created_at, 0) DESC, run_id DESC"


class RunStore:
    """Persist run records to a SQLite database."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # Next sequence number per run, so appending an event needs no read.
        self._next_seq: dict[str, int] = {}
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        # Safe with WAL: a power cut can lose the last transactions, never
        # corrupt the database.
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS runs (
                run_id      TEXT PRIMARY KEY,
                status      TEXT NOT NULL,
                workflow    TEXT NOT NULL,
                options     TEXT NOT NULL,
                metadata    TEXT NOT NULL,
                force       INTEGER NOT NULL DEFAULT 0,
                force_nodes TEXT NOT NULL DEFAULT '[]',
                result      TEXT,
                created_at  REAL,
                started_at  REAL,
                finished_at REAL,
                updated_at  REAL NOT NULL
            )
            """
        )
        # Idempotent so an existing runs.db upgrades in place on first open.
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS run_events (
                run_id  TEXT NOT NULL,
                seq     INTEGER NOT NULL,
                ts      REAL NOT NULL,
                type    TEXT NOT NULL,
                payload TEXT NOT NULL,
                PRIMARY KEY (run_id, seq)
            )
            """
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_run_events_run_seq ON run_events (run_id, seq)"
        )
        self._conn.commit()

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def append_event(self, run_id: str, event_type: str, payload: Any) -> int:
        """Append one durable run event; returns its per-run sequence number.

        Events are numbered per run, one by one from 1. At most
        ``RUN_EVENT_RETENTION`` of them are kept, so a chatty run cannot grow
        the database without bound: the oldest event from inside a step goes
        first, and the oldest of the run's own only when there is none. What a
        long loop writes so never replaces how its run began. Where the run's
        own events fill the list, an event from inside a step is removed again
        before anybody can read it.
        """
        key = str(run_id)
        with self._lock:
            seq = self._next_seq.get(key)
            if seq is None:
                row = self._conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) FROM run_events WHERE run_id = ?", (key,)
                ).fetchone()
                seq = int(row[0]) + 1
            self._conn.execute(
                "INSERT INTO run_events (run_id, seq, ts, type, payload) VALUES (?, ?, ?, ?, ?)",
                (key, seq, time.time(), str(event_type), _dumps(payload or {})),
            )
            if seq > RUN_EVENT_RETENTION:
                self._make_room_locked(key)
            self._conn.commit()
            self._next_seq[key] = seq + 1
            return seq

    def _make_room_locked(self, run_id: str) -> None:
        """Delete events of a run until ``RUN_EVENT_RETENTION`` are left (see :meth:`append_event`).

        An event that names no scope, or whose payload is not JSON, counts as
        the run's own.
        """
        row = self._conn.execute("SELECT COUNT(*) FROM run_events WHERE run_id = ?", (run_id,)).fetchone()
        for _ in range(int(row[0]) - RUN_EVENT_RETENTION):
            self._conn.execute(
                """
                DELETE FROM run_events WHERE run_id = :run_id AND seq = COALESCE(
                    (SELECT seq FROM run_events
                     WHERE run_id = :run_id
                       AND CASE WHEN json_valid(payload) THEN json_extract(payload, '$.scope') END <> :own
                     ORDER BY seq LIMIT 1),
                    (SELECT MIN(seq) FROM run_events WHERE run_id = :run_id)
                )
                """,
                {"run_id": run_id, "own": SCOPE_OUTER},
            )

    def upsert(self, record: dict[str, Any]) -> None:
        """Insert or update a run record. ``record`` mirrors ``RunRequest``."""
        payload = (
            str(record["run_id"]),
            str(record.get("status", "pending")),
            _dumps(record.get("workflow", {})),
            _dumps(record.get("options", {})),
            _dumps(record.get("metadata", {})),
            1 if record.get("force") else 0,
            _dumps(sorted(record.get("force_nodes", []) or [])),
            _dumps(record.get("result")) if record.get("result") is not None else None,
            record.get("created_at"),
            record.get("started_at"),
            record.get("finished_at"),
            time.time(),
        )
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO runs (run_id, status, workflow, options, metadata,
                                  force, force_nodes, result, created_at,
                                  started_at, finished_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status=excluded.status,
                    workflow=excluded.workflow,
                    options=excluded.options,
                    metadata=excluded.metadata,
                    force=excluded.force,
                    force_nodes=excluded.force_nodes,
                    result=excluded.result,
                    created_at=excluded.created_at,
                    started_at=excluded.started_at,
                    finished_at=excluded.finished_at,
                    updated_at=excluded.updated_at
                """,
                payload,
            )
            self._conn.commit()

    def delete(self, run_id: str) -> None:
        """Delete one run and its event log."""
        with self._lock:
            self._delete_runs_locked([str(run_id)])
            self._conn.commit()

    def clear_terminal(self, executing: Collection[str] = ()) -> int:
        """Delete all finished runs and their event logs. Returns the number removed.

        A run in *executing* is kept: see :meth:`prune`.
        """
        with self._lock:
            run_ids = self._terminal_ids_locked(keep=0, executing=executing)
            self._delete_runs_locked(run_ids)
            self._conn.commit()
            return len(run_ids)

    def prune(self, keep: int, executing: Collection[str] = ()) -> int:
        """Delete the finished runs beyond the *keep* that finished last, with their events.

        *executing* names the runs that still execute. A run that is cancelled
        while it executes is stored as cancelled at once and goes on until its
        tool stops; it is neither deleted nor counted among the *keep* until
        it has ended.

        Before the first prune that deletes anything, the database is copied to
        ``runs.db.pre-prune-<YYYYMMDD>.bak`` beside it (once: no copy is made
        while such a file exists). Returns the number of runs deleted.
        """
        with self._lock:
            run_ids = self._terminal_ids_locked(keep=max(0, int(keep)), executing=executing)
            if not run_ids:
                return 0
            self._backup_before_first_prune_locked()
            self._delete_runs_locked(run_ids)
            self._conn.commit()
            return len(run_ids)

    def mark_orphans_interrupted(self) -> list[str]:
        """Mark non-terminal runs as interrupted (called once at startup).

        Returns the list of affected run_ids — these were in flight when the
        previous process exited.
        """
        now = time.time()
        with self._lock:
            rows = self._conn.execute(
                f"SELECT run_id FROM runs WHERE status NOT IN ({_TERMINAL_PLACEHOLDERS})",
                _TERMINAL,
            ).fetchall()
            orphan_ids = [row["run_id"] for row in rows]
            if orphan_ids:
                self._conn.execute(
                    f"UPDATE runs SET status='interrupted', finished_at=?, updated_at=? "
                    f"WHERE status NOT IN ({_TERMINAL_PLACEHOLDERS})",
                    (now, now, *_TERMINAL),
                )
                self._conn.commit()
        return orphan_ids

    def _terminal_ids_locked(self, keep: int, executing: Collection[str] = ()) -> list[str]:
        skip = sorted({str(run_id) for run_id in executing})
        still_executing = f"AND run_id NOT IN ({','.join('?' for _ in skip)}) " if skip else ""
        rows = self._conn.execute(
            f"SELECT run_id FROM runs WHERE status IN ({_TERMINAL_PLACEHOLDERS}) {still_executing}"
            f"{_LATEST_FINISHED_FIRST} LIMIT -1 OFFSET ?",
            (*_TERMINAL, *skip, keep),
        ).fetchall()
        return [row["run_id"] for row in rows]

    def _delete_runs_locked(self, run_ids: list[str]) -> None:
        for start in range(0, len(run_ids), 500):
            chunk = run_ids[start : start + 500]
            placeholders = ",".join("?" for _ in chunk)
            self._conn.execute(f"DELETE FROM run_events WHERE run_id IN ({placeholders})", chunk)
            self._conn.execute(f"DELETE FROM runs WHERE run_id IN ({placeholders})", chunk)
        for run_id in run_ids:
            self._next_seq.pop(run_id, None)

    def _backup_before_first_prune_locked(self) -> None:
        if any(self.db_path.parent.glob(f"{self.db_path.name}.pre-prune-*.bak")):
            return
        stamp = datetime.now().strftime("%Y%m%d")
        target = self.db_path.with_name(f"{self.db_path.name}.pre-prune-{stamp}.bak")
        # Written under another name and renamed once complete: a copy cut
        # short (a hard quit) must not count as the backup ever after. A
        # partial copy and its journal from such a quit are removed first,
        # or SQLite would roll that journal into the new copy.
        partial = self.db_path.with_name(f"{self.db_path.name}.pre-prune.partial")
        for leftover in (partial, *(partial.with_name(partial.name + end) for end in ("-journal", "-wal", "-shm"))):
            leftover.unlink(missing_ok=True)
        # The online backup API copies committed WAL content too, which a
        # plain file copy of runs.db would miss.
        copy = sqlite3.connect(str(partial))
        try:
            self._conn.backup(copy)
        finally:
            copy.close()
        os.replace(partial, target)

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def load_for_recovery(self, limit: int) -> list[dict[str, Any]]:
        """The *limit* finished runs that finished last, then every unfinished run.

        Startup needs all pending and running rows (they are re-enqueued or
        marked interrupted) but only as many finished runs as the in-memory
        history holds; older ones stay on disk and are read on demand. The
        finished runs come in the order they finished, which is the order the
        history holds them in and the order :meth:`prune` keeps them by, so
        the history after a restart is the set retention keeps. Unfinished
        runs follow, oldest first: one that becomes interrupted now is the
        latest to finish.
        """
        with self._lock:
            unfinished = self._conn.execute(
                f"SELECT * FROM runs WHERE status NOT IN ({_TERMINAL_PLACEHOLDERS}) "
                "ORDER BY COALESCE(created_at, 0), run_id",
                _TERMINAL,
            ).fetchall()
            finished = self._conn.execute(
                f"SELECT * FROM runs WHERE status IN ({_TERMINAL_PLACEHOLDERS}) {_LATEST_FINISHED_FIRST} LIMIT ?",
                (*_TERMINAL, max(0, int(limit))),
            ).fetchall()
        return [_row_to_record(row) for row in [*reversed(finished), *unfinished]]

    def get(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM runs WHERE run_id = ?", (str(run_id),)
            ).fetchone()
        return _row_to_record(row) if row is not None else None

    def status(self, run_id: str) -> str | None:
        """A stored run's status, or None when the store does not hold it."""
        with self._lock:
            row = self._conn.execute(
                "SELECT status FROM runs WHERE run_id = ?", (str(run_id),)
            ).fetchone()
        return str(row["status"]) if row is not None else None

    def list_summaries(
        self, statuses: list[str] | None, limit: int, offset: int
    ) -> tuple[list[dict[str, Any]], bool]:
        """One page of run summaries, newest first, and whether more follow.

        A summary carries no workflow body and no result, so a page reads
        only a few fields of each row.
        """
        where = ""
        params: list[Any] = []
        if statuses:
            where = f"WHERE status IN ({','.join('?' for _ in statuses)})"
            params.extend(statuses)
        params.extend([max(1, int(limit)) + 1, max(0, int(offset))])
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT run_id, status, created_at, started_at, finished_at,
                       CASE WHEN json_valid(workflow) THEN json_extract(workflow, '$.id') END AS workflow_id,
                       CASE WHEN json_valid(metadata) THEN json_extract(metadata, '$.name') END AS name,
                       CASE WHEN json_valid(metadata)
                            THEN json_extract(metadata, '$.client_session_id') END AS client_session_id
                FROM runs {where} {_NEWEST_FIRST} LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()
        has_more = len(rows) > max(1, int(limit))
        return [_row_to_summary(row) for row in rows[: max(1, int(limit))]], has_more

    def get_events(self, run_id: str, limit: int = RUN_EVENT_RETENTION) -> list[dict[str, Any]]:
        """Return the most recent of a run's kept events, ordered by ascending ``seq``."""
        limit = max(1, min(int(limit), RUN_EVENT_RETENTION))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM run_events WHERE run_id = ? ORDER BY seq DESC LIMIT ?",
                (str(run_id), limit),
            ).fetchall()
        return [_row_to_event(row) for row in reversed(rows)]

    def event_count(self, run_id: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM run_events WHERE run_id = ?", (str(run_id),)
            ).fetchone()
        return int(row[0])

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def _dumps(value: Any) -> str:
    try:
        return json.dumps(value, default=str)
    except (TypeError, ValueError):
        return json.dumps(str(value))


def _loads(value: Any, fallback: Any) -> Any:
    if value is None:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return fallback


def _row_to_record(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "run_id": row["run_id"],
        "status": row["status"],
        "workflow": _loads(row["workflow"], {}),
        "options": _loads(row["options"], {}),
        "metadata": _loads(row["metadata"], {}),
        "force": bool(row["force"]),
        "force_nodes": _loads(row["force_nodes"], []),
        "result": _loads(row["result"], None),
        "created_at": row["created_at"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
    }


def _text_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _row_to_summary(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "run_id": row["run_id"],
        "status": row["status"],
        "workflow_id": _text_or_none(row["workflow_id"]),
        "workflow_name": _text_or_none(row["name"]) or "Untitled",
        "created_at": row["created_at"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "client_session_id": _text_or_none(row["client_session_id"]),
    }


def _row_to_event(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "run_id": row["run_id"],
        "seq": int(row["seq"]),
        "ts": row["ts"],
        "type": row["type"],
        "payload": _loads(row["payload"], {}),
    }
