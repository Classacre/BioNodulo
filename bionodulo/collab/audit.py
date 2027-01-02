"""The audit log: who did what to a workflow, and when.

It stands in one SQLite file of the workspace. The routes of a shared session
write and read it (``bionodulo.api.collab_routes``), and so does the editor for
the workflows it keeps on this computer (``bionodulo.api.routes.audit``). What
an edit changed is told by the names of steps and settings, never by a value:
one can be a password.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import sqlite3
import uuid
import asyncio
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

# So many entries of one person about one workflow stay, the newest. Counted
# for each person apart: nobody in a session pushes the host's own out.
KEPT = 2000

# ``user_id`` of what others in a session did, as this computer's editor saw it
# arrive: that it was not its own person is all it knows.
OTHERS = "others"

# ``user_id`` of a run that a trigger started: no person pressed anything.
TRIGGER = "trigger"

# ---------------------------------------------------------------------------
# Audit entry dataclass
# ---------------------------------------------------------------------------


@dataclass
class AuditEntry:
    """A single audit log entry.

    Attributes:
        id: Unique entry UUID.
        workflow_id: The workflow the action occurred on.
        user_id: The user who performed the action (from JWT sub); empty for
                the person at this computer, outside a room, OTHERS and TRIGGER.
        user_name: Human-readable display name.
        action: create, update, version_save, version_restore, version_delete, run_submit.
        target_type: Kind of target — workflow or run.
        target_id: Specific target identifier.
        payload: ``changes`` (what an edit changed), ``assistant`` (an AI did
                it) and ``app`` (its name), ``notes`` (what else there is to know
                of it, as the website's log has them), ``session`` (the shared
                session it belongs to, which is all that its guests see), and
                what the room says of a version.
        performed_at: ISO-8601 timestamp.
    """

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    workflow_id: str = ""
    user_id: str = ""
    user_name: str = ""
    action: str = ""
    target_type: str = ""
    target_id: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    performed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "workflow_id": self.workflow_id,
            "user_id": self.user_id,
            "user_name": self.user_name,
            "action": self.action,
            "target_type": self.target_type,
            "target_id": self.target_id,
            "payload": self.payload,
            "performed_at": self.performed_at,
        }


# ---------------------------------------------------------------------------
# SQL schema
# ---------------------------------------------------------------------------

_AUDIT_SQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    user_name TEXT,
    action TEXT NOT NULL,
    target_type TEXT,
    target_id TEXT,
    payload TEXT,  -- JSON string
    performed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_audit_workflow ON audit_log(workflow_id);
CREATE INDEX IF NOT EXISTS idx_audit_user ON audit_log(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log(action);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_log(performed_at);
"""


# ---------------------------------------------------------------------------
# AuditLogger
# ---------------------------------------------------------------------------


class AuditLogger:
    """Writes and reads the log. ``log``, ``query`` and ``export_csv`` do it in a thread, for the async routes."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._ensure_table()

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _ensure_table(self) -> None:
        """Create the audit_log table and indexes if they do not exist."""
        conn = sqlite3.connect(self.db_path)
        try:
            conn.executescript(_AUDIT_SQL_SCHEMA)
            conn.commit()
        finally:
            conn.close()

    def _conn(self) -> sqlite3.Connection:
        """Open a new SQLite connection."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    # ------------------------------------------------------------------
    # Writing
    # ------------------------------------------------------------------

    def write(self, entry: AuditEntry) -> None:
        """Add an entry. One that cannot be written is told in the server's log and disturbs nobody."""
        try:
            with closing(self._conn()) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO audit_log
                    (id, workflow_id, user_id, user_name, action, target_type, target_id, payload, performed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry.id,
                        entry.workflow_id,
                        entry.user_id,
                        entry.user_name,
                        entry.action,
                        entry.target_type,
                        entry.target_id,
                        json.dumps(entry.payload),
                        entry.performed_at,
                    ),
                )
                conn.execute(
                    """
                    DELETE FROM audit_log WHERE workflow_id = ? AND user_id = ? AND performed_at < (
                        SELECT performed_at FROM audit_log WHERE workflow_id = ? AND user_id = ?
                        ORDER BY performed_at DESC LIMIT 1 OFFSET ?
                    )
                    """,
                    (entry.workflow_id, entry.user_id, entry.workflow_id, entry.user_id, KEPT - 1),
                )
        except sqlite3.Error as exc:
            logger.error("Audit log insert failed: %s", exc)

    async def log(
        self,
        workflow_id: str,
        user_id: str,
        user_name: str = "",
        action: str = "",
        target_type: str | None = None,
        target_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """Add an entry about something that happened now."""
        await asyncio.to_thread(self.write, AuditEntry(
            workflow_id=workflow_id,
            user_id=user_id,
            user_name=user_name,
            action=action,
            target_type=target_type or "",
            target_id=target_id or "",
            payload=payload or {},
        ))

    def delete_of(self, workflow_id: str) -> None:
        """Forget a workflow."""
        with closing(self._conn()) as conn, conn:
            conn.execute("DELETE FROM audit_log WHERE workflow_id = ?", (workflow_id,))

    # ------------------------------------------------------------------
    # Reading
    # ------------------------------------------------------------------

    def read(
        self,
        workflow_id: str,
        user_id: str | None = None,
        action: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        before: str | None = None,
        assistant: bool = False,
        of_session: str | None = None,
        limit: int = -1,
    ) -> list[AuditEntry]:
        """The entries about a workflow, newest first.

        ``to_date`` takes the entry of that very moment along, ``before`` does
        not. ``assistant`` leaves only what an AI did, ``of_session`` only what
        belongs to that shared session.
        """
        conditions = ["workflow_id = ?"]
        params: list[Any] = [workflow_id]
        for condition, value in (
            ("user_id = ?", user_id),
            ("action = ?", action),
            ("performed_at >= ?", from_date),
            ("performed_at <= ?", to_date),
            ("performed_at < ?", before),
        ):
            if value:
                conditions.append(condition)
                params.append(value)
        if assistant:
            conditions.append("json_extract(payload, '$.assistant')")
        if of_session is not None:
            conditions.append("json_extract(payload, '$.session') = ?")
            params.append(of_session)
        with closing(self._conn()) as conn:
            rows = conn.execute(
                f"SELECT * FROM audit_log WHERE {' AND '.join(conditions)} ORDER BY performed_at DESC, rowid DESC LIMIT ?",
                [*params, limit],
            ).fetchall()
        return [AuditEntry(**{**dict(row), "payload": json.loads(row["payload"] or "{}")}) for row in rows]

    async def query(self, workflow_id: str, **filters: Any) -> list[AuditEntry]:
        """What ``read`` answers."""
        return await asyncio.to_thread(self.read, workflow_id, **filters)

    async def export_csv(self, workflow_id: str, *, of_session: str | None = None) -> str:
        """The entries about a workflow as CSV, for a guest whose app is older: the editor makes its own."""
        columns = [
            "id", "workflow_id", "user_id", "user_name", "action", "target_type", "target_id", "payload", "performed_at",
        ]
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(columns)
        for entry in await self.query(workflow_id, of_session=of_session):
            row = {**entry.to_dict(), "payload": json.dumps(entry.payload)}
            writer.writerow([row[column] for column in columns])
        return buf.getvalue()
