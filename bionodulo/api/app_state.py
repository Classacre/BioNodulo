"""Shared FastAPI app-state dependency helpers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import Request

from bionodulo.core.workspace import resolve_workspace_root

# The collaboration stores pull in sqlalchemy, casbin and pycrdt. They are
# imported where they are first built, so the shared editor, which never
# builds them, never loads them.
if TYPE_CHECKING:
    from bionodulo.collab.audit import AuditLogger
    from bionodulo.collab.models import CollabStore
    from bionodulo.collab.permissions import PermissionChecker
    from bionodulo.collab.presence import PresenceManager
    from bionodulo.collab.rate_limiter import RateLimiter
    from bionodulo.collab.templates import TemplateManager
    from bionodulo.manager.installer import DependencyInstaller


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
    def settings(self) -> Any:
        return self.state.settings

    @property
    def settings_manager(self) -> Any:
        return self.state.settings_manager

    @property
    def cloud_settings(self) -> Any:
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
    def template_manager(self) -> TemplateManager:
        manager = getattr(self.state, "template_manager", None)
        if manager is None:
            from bionodulo.collab.templates import TemplateManager

            db_path = self.workspace_root / "collab.db"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            manager = TemplateManager(str(db_path))
            self.state.template_manager = manager
        return manager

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
    def dependency_installer(self) -> DependencyInstaller:
        installer = getattr(self.state, "dependency_installer", None)
        if installer is None:
            from bionodulo.manager.installer import DependencyInstaller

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
