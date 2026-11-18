"""SQLAlchemy-backed models for collaborative editing metadata."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Integer,
    LargeBinary,
    String,
    create_engine,
    delete,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import Index, UniqueConstraint

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dataclasses (public store contract)
# ---------------------------------------------------------------------------


@dataclass
class WorkflowShare:
    """Represents a workflow sharing invitation / permission grant."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    workflow_id: str = ""
    user_id: str = ""
    role: str = "viewer"  # owner | editor | viewer | commenter
    invited_by: str = ""
    invited_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    accepted_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "workflow_id": self.workflow_id,
            "user_id": self.user_id,
            "role": self.role,
            "invited_by": self.invited_by,
            "invited_at": self.invited_at,
            "accepted_at": self.accepted_at,
        }


@dataclass
class WorkflowVersion:
    """Represents a saved snapshot of a workflow document state."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    workflow_id: str = ""
    user_id: str = ""
    user_name: str = ""
    snapshot: dict[str, Any] | bytes = field(default_factory=dict)
    name: str | None = None
    auto_save: bool = True
    node_count: int = 0
    edge_count: int = 0
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "workflow_id": self.workflow_id,
            "user_id": self.user_id,
            "user_name": self.user_name,
            "name": self.name,
            "auto_save": self.auto_save,
            "node_count": self.node_count,
            "edge_count": self.edge_count,
            "created_at": self.created_at,
        }


# ---------------------------------------------------------------------------
# SQLAlchemy ORM rows
# ---------------------------------------------------------------------------


class Base(DeclarativeBase):
    pass


class WorkflowShareRow(Base):
    __tablename__ = "workflow_shares"
    __table_args__ = (
        CheckConstraint("role IN ('owner','editor','viewer','commenter')", name="ck_share_role"),
        UniqueConstraint("workflow_id", "user_id", name="uq_workflow_share_user"),
        Index("idx_shares_workflow", "workflow_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    workflow_id: Mapped[str] = mapped_column(String, nullable=False)
    user_id: Mapped[str] = mapped_column(String, nullable=False)
    role: Mapped[str] = mapped_column(String, nullable=False)
    invited_by: Mapped[str | None] = mapped_column(String)
    invited_at: Mapped[str] = mapped_column(String, nullable=False)
    accepted_at: Mapped[str | None] = mapped_column(String)


class WorkflowVersionRow(Base):
    __tablename__ = "workflow_versions"
    __table_args__ = (
        Index("idx_versions_workflow", "workflow_id"),
        Index("idx_versions_created", "created_at"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    workflow_id: Mapped[str] = mapped_column(String, nullable=False)
    user_id: Mapped[str] = mapped_column(String, nullable=False)
    user_name: Mapped[str | None] = mapped_column(String)
    snapshot: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    name: Mapped[str | None] = mapped_column(String)
    auto_save: Mapped[bool] = mapped_column(Boolean, default=True)
    node_count: Mapped[int] = mapped_column(Integer, default=0)
    edge_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


# ---------------------------------------------------------------------------
# SQLAlchemy-backed store
# ---------------------------------------------------------------------------


class CollabStore:
    """Store collaboration metadata through SQLAlchemy.

    SQLite is the deployment backend. The schema is created with
    ``Base.metadata.create_all`` on open; there are no migrations, so new
    columns on existing tables need an explicit upgrade step.
    """

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self.db_path = str(db_path)
        self.engine = self._create_engine(self.db_path)
        self._session_factory = sessionmaker(
            bind=self.engine,
            expire_on_commit=False,
            future=True,
        )
        Base.metadata.create_all(self.engine)

    @staticmethod
    def _create_engine(db_path: str) -> Engine:
        if db_path == ":memory:":
            return create_engine(
                "sqlite+pysqlite:///:memory:",
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
                future=True,
            )
        path = Path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return create_engine(
            f"sqlite+pysqlite:///{path.as_posix()}",
            connect_args={"check_same_thread": False},
            future=True,
        )

    def _session(self) -> Session:
        return self._session_factory()

    # ------------------------------------------------------------------
    # Workflow shares
    # ------------------------------------------------------------------

    def add_share(self, share: WorkflowShare) -> WorkflowShare:
        with self._session() as session:
            row = session.scalar(
                select(WorkflowShareRow).where(
                    WorkflowShareRow.workflow_id == share.workflow_id,
                    WorkflowShareRow.user_id == share.user_id,
                )
            )
            if row is None:
                row = WorkflowShareRow(id=share.id)
                session.add(row)
            else:
                row.id = share.id
            row.workflow_id = share.workflow_id
            row.user_id = share.user_id
            row.role = share.role
            row.invited_by = share.invited_by
            row.invited_at = share.invited_at
            row.accepted_at = share.accepted_at
            session.commit()
        return share

    def list_shares(self, workflow_id: str) -> list[WorkflowShare]:
        with self._session() as session:
            rows = session.scalars(
                select(WorkflowShareRow).where(WorkflowShareRow.workflow_id == workflow_id)
            ).all()
            return [self._row_to_share(row) for row in rows]

    def get_share(self, share_id: str) -> WorkflowShare | None:
        with self._session() as session:
            row = session.get(WorkflowShareRow, share_id)
            return self._row_to_share(row) if row else None

    def delete_share(self, share_id: str) -> bool:
        with self._session() as session:
            row = session.get(WorkflowShareRow, share_id)
            if row is None:
                return False
            session.delete(row)
            session.commit()
            return True

    def get_user_role(self, workflow_id: str, user_id: str) -> str | None:
        with self._session() as session:
            return session.scalar(
                select(WorkflowShareRow.role).where(
                    WorkflowShareRow.workflow_id == workflow_id,
                    WorkflowShareRow.user_id == user_id,
                )
            )

    # ---- Versions ----

    def add_version(self, version: WorkflowVersion) -> WorkflowVersion:
        snapshot = self._encode_snapshot(version.snapshot)
        if isinstance(version.snapshot, dict):
            version.node_count = version.node_count or len(version.snapshot.get("nodes", {}))
            version.edge_count = version.edge_count or len(version.snapshot.get("edges", {}))
        with self._session() as session:
            session.add(
                WorkflowVersionRow(
                    id=version.id,
                    workflow_id=version.workflow_id,
                    user_id=version.user_id,
                    user_name=version.user_name,
                    snapshot=snapshot,
                    name=version.name,
                    auto_save=version.auto_save,
                    node_count=version.node_count,
                    edge_count=version.edge_count,
                    created_at=version.created_at,
                )
            )
            session.commit()
        return version

    def get_version(self, version_id: str) -> WorkflowVersion | None:
        with self._session() as session:
            row = session.get(WorkflowVersionRow, version_id)
            return self._row_to_version(row) if row else None

    def list_versions(self, workflow_id: str, limit: int = 50) -> list[WorkflowVersion]:
        with self._session() as session:
            rows = session.scalars(
                select(WorkflowVersionRow)
                .where(WorkflowVersionRow.workflow_id == workflow_id)
                .order_by(WorkflowVersionRow.created_at.desc())
                .limit(limit)
            ).all()
            return [self._row_to_version(row) for row in rows]

    def delete_version(self, version_id: str) -> bool:
        with self._session() as session:
            result = session.execute(
                delete(WorkflowVersionRow).where(WorkflowVersionRow.id == version_id)
            )
            session.commit()
            return (result.rowcount or 0) > 0

    @staticmethod
    def _row_to_share(row: WorkflowShareRow) -> WorkflowShare:
        return WorkflowShare(
            id=row.id,
            workflow_id=row.workflow_id,
            user_id=row.user_id,
            role=row.role,
            invited_by=row.invited_by or "",
            invited_at=row.invited_at,
            accepted_at=row.accepted_at,
        )

    @staticmethod
    def _encode_snapshot(snapshot: dict[str, Any] | bytes) -> bytes:
        if isinstance(snapshot, bytes):
            return snapshot
        return json.dumps(snapshot).encode("utf-8")

    @staticmethod
    def _decode_snapshot(snapshot: Any) -> dict[str, Any] | bytes:
        if snapshot is None:
            return {}
        if isinstance(snapshot, memoryview):
            snapshot = snapshot.tobytes()
        if isinstance(snapshot, bytes):
            try:
                return json.loads(snapshot.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return snapshot
        if isinstance(snapshot, str):
            try:
                return json.loads(snapshot)
            except json.JSONDecodeError:
                return snapshot.encode("utf-8")
        if isinstance(snapshot, dict):
            return snapshot
        return {}

    def _row_to_version(self, row: WorkflowVersionRow) -> WorkflowVersion:
        return WorkflowVersion(
            id=row.id,
            workflow_id=row.workflow_id,
            user_id=row.user_id,
            user_name=row.user_name or "",
            snapshot=self._decode_snapshot(row.snapshot),
            name=row.name,
            auto_save=bool(row.auto_save),
            node_count=row.node_count or 0,
            edge_count=row.edge_count or 0,
            created_at=row.created_at,
        )

    def close(self) -> None:
        self.engine.dispose()
