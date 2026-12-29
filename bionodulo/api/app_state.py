"""Typed access to what ``create_app`` keeps on ``app.state``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException, Request

from bionodulo.core.workspace import resolve_workspace_root

# The collaboration stores pull in sqlalchemy, casbin and pycrdt. They are
# imported where they are first built, so the shared editor, which never
# builds them, never loads them.
if TYPE_CHECKING:
    from bionodulo.api.services.cloud_transfer import CloudTransferService
    from bionodulo.collab.audit import AuditLogger
    from bionodulo.collab.models import CollabStore
    from bionodulo.collab.permissions import PermissionChecker
    from bionodulo.collab.presence import PresenceManager
    from bionodulo.collab.rate_limiter import RateLimiter
    from bionodulo.core.config import CloudSettings, Settings, SettingsManager
    from bionodulo.core.events import EventHub
    from bionodulo.environments.provision import DependencyInstaller
    from bionodulo.execution.queue import RunQueue
    from bionodulo.nodes.registry import NodeRegistry


@dataclass(frozen=True)
class AppState:
    """Typed view over the mutable FastAPI ``app.state`` namespace."""

    state: Any

    @property
    def workspace_root(self) -> Path:
        # A running app owns its startup workspace. Re-reading process-wide
        # environment here could send lazy collaboration stores to a different
        # root than its executor/settings (or another app in the same process).
        settings = getattr(self.state, "settings", None)
        if settings is not None:
            return Path(settings.project_root).resolve()
        return resolve_workspace_root()

    @property
    def registry(self) -> NodeRegistry:
        return self.state.node_registry

    @property
    def settings(self) -> Settings:
        return self.state.settings

    @property
    def settings_manager(self) -> SettingsManager:
        return self.state.settings_manager

    @property
    def event_hub(self) -> EventHub:
        return self.state.event_hub

    @property
    def run_queue(self) -> RunQueue | None:
        """The run queue; None in the shared editor, which executes nothing."""
        return getattr(self.state, "run_queue", None)

    def require_run_queue(self) -> RunQueue:
        """The run queue, or the 503 a backend without one answers every run request with."""
        queue = self.run_queue
        if queue is None:
            # Shared-editor mode: this backend does not execute workflows. Runs are
            # submitted to the cloud Batch runner from the client instead.
            raise HTTPException(
                status_code=503,
                detail="This editor does not run workflows; runs execute in the cloud.",
            )
        return queue

    @property
    def cloud_settings(self) -> CloudSettings:
        """Deployment mode and public sign-in configuration (CloudSettings).

        Created in ``create_app``; falls back to an empty CloudSettings for
        contexts (tests) that build app state without it.
        """
        cs = getattr(self.state, "cloud_settings", None)
        if cs is None:
            from bionodulo.core.config import CloudSettings

            cs = CloudSettings()
            self.state.cloud_settings = cs
        return cs

    @property
    def collab_store(self) -> CollabStore:
        store = getattr(self.state, "collab_store", None)
        if store is None:
            from bionodulo.collab.models import CollabStore

            db_path = self.workspace_root / "collab.db"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            store = CollabStore(str(db_path))
            self.state.collab_store = store
        return store

    @property
    def permission_checker(self) -> PermissionChecker:
        checker = getattr(self.state, "permission_checker", None)
        if checker is None:
            from bionodulo.collab.permissions import PermissionChecker

            checker = PermissionChecker(
                store=self.collab_store,
                fallback_file=self.workspace_root / "permissions.json",
            )
            self.state.permission_checker = checker
        return checker

    @property
    def audit_logger(self) -> AuditLogger:
        audit = getattr(self.state, "audit_logger", None)
        if audit is None:
            from bionodulo.collab.audit import AuditLogger

            db_path = self.workspace_root / "audit.db"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            audit = AuditLogger(str(db_path))
            self.state.audit_logger = audit
        return audit

    @property
    def rate_limiter(self) -> RateLimiter:
        limiter = getattr(self.state, "rate_limiter", None)
        if limiter is None:
            from bionodulo.collab.rate_limiter import RateLimiter

            limiter = RateLimiter()
            self.state.rate_limiter = limiter
        return limiter

    @property
    def presence_manager(self) -> PresenceManager:
        manager = getattr(self.state, "presence_manager", None)
        if manager is None:
            from bionodulo.collab.presence import PresenceManager

            manager = PresenceManager()
            self.state.presence_manager = manager
        return manager

    @property
    def cloud_transfers(self) -> CloudTransferService:
        """Transfers between the workspace and cloud storage, made on first use."""
        transfers = getattr(self.state, "cloud_transfers", None)
        if transfers is None:
            from bionodulo.api.services.cloud_transfer import CloudTransferService

            transfers = CloudTransferService()
            self.state.cloud_transfers = transfers
        return transfers

    @property
    def dependency_installer(self) -> DependencyInstaller:
        installer = getattr(self.state, "dependency_installer", None)
        if installer is None:
            from bionodulo.environments.provision import DependencyInstaller

            installer = DependencyInstaller()
            self.state.dependency_installer = installer
        return installer


def app_state(request: Request) -> AppState:
    """Return a typed app-state accessor for dependency injection."""
    return AppState(request.app.state)


def app_state_from_app(app: Any) -> AppState:
    """Return a typed app-state accessor from a FastAPI app object."""
    return AppState(app.state)


def setting_literal(request: Request, key: str, default: Any = None) -> Any:
    """Read frontend-style literal dotted settings keys."""
    try:
        settings = app_state(request).settings_manager.get_all()
    except Exception:
        settings = {}
    return settings.get(key, default)
