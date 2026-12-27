"""Permission checker for collaborative editing rooms.

Roles live in the ``CollabStore`` shares table, cached in memory and mirrored
to a JSON file. All operations are async-safe because the data is protected
by the event-loop's single-thread semantics.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Collection
from pathlib import Path
from typing import Any

import casbin

from bionodulo.collab.models import CollabStore, WorkflowShare

logger = logging.getLogger(__name__)

# Role precedence (higher index = more privileges)
_ROLE_RANK = {"viewer": 0, "commenter": 1, "editor": 2, "owner": 3}

_CASBIN_MODEL = """
[request_definition]
r = sub, obj, act

[policy_definition]
p = sub, obj, act

[role_definition]
g = _, _, _

[policy_effect]
e = some(where (p.eft == allow))

[matchers]
m = g(r.sub, p.sub, r.obj) && (p.obj == "*" || p.obj == r.obj) && r.act == p.act
"""

_ROLE_ACTIONS = {
    "viewer": ("read",),
    "commenter": ("read", "comment"),
    "editor": ("read", "comment", "write", "execute"),
    "owner": ("read", "comment", "write", "execute", "share"),
}


class PermissionChecker:
    """Check and manage collaboration permissions for workflows.

    Roles are cached in memory and mirrored to a JSON file; the
    ``CollabStore`` SQLite backend holds the durable shares.
    """

    def __init__(
        self,
        store: CollabStore | None = None,
        fallback_file: Path | None = None,
    ) -> None:
        self._store = store or CollabStore(":memory:")
        self._fallback_file = fallback_file
        self._cache: dict[str, dict[str, str]] = {}  # workflow_id -> {user_id: role}
        self._enforcer = _build_enforcer()
        if fallback_file and fallback_file.exists():
            try:
                raw = json.loads(fallback_file.read_text(encoding="utf-8"))
                self._cache = raw.get("permissions", {})
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("Could not load permission cache: %s", exc)
        if store is not None and self._cache:
            self._drop_roles_without_share()
        for workflow_id, users in self._cache.items():
            for user_id, role in users.items():
                self._sync_role(workflow_id, user_id, role)

    # ------------------------------------------------------------------
    # Core checks
    # ------------------------------------------------------------------

    def can_read(self, workflow_id: str, user_id: str) -> bool:
        """Return True if the user has any role on the workflow."""
        return self._can(workflow_id, user_id, "read")

    def can_write(self, workflow_id: str, user_id: str) -> bool:
        """Return True if user is editor or owner."""
        return self._can(workflow_id, user_id, "write")

    def can_comment(self, workflow_id: str, user_id: str) -> bool:
        """Return True if user can add comments without editing the graph."""
        return self._can(workflow_id, user_id, "comment")

    def can_execute(self, workflow_id: str, user_id: str) -> bool:
        """Return True if user is editor or owner."""
        return self._can(workflow_id, user_id, "execute")

    def can_share(self, workflow_id: str, user_id: str) -> bool:
        """Return True if user is owner."""
        return self._can(workflow_id, user_id, "share")

    def get_role(self, workflow_id: str, user_id: str) -> str | None:
        """Resolve the user's role, falling back to cached / in-memory data."""
        # 1. In-memory cache
        cached = self._cache.get(workflow_id, {}).get(user_id)
        if cached:
            self._sync_role(workflow_id, user_id, cached)
            return cached

        # 2. SQLite store
        db_role = self._store.get_user_role(workflow_id, user_id)
        if db_role:
            # Warm cache
            self._cache.setdefault(workflow_id, {})[user_id] = db_role
            self._sync_role(workflow_id, user_id, db_role)
            return db_role

        # 3. No role. Reading a role never grants one: ownership comes only
        #    from ensure_owner (a host starting a room for a workflow nobody
        #    owns yet, or a visitor of an open room).
        return None

    def ensure_owner(self, workflow_id: str, user_id: str) -> None:
        """Ensure the user is registered as owner if no owner exists yet."""
        existing = self._store.list_shares(workflow_id)
        has_owner = any(s.role == "owner" for s in existing)
        if not has_owner:
            share = WorkflowShare(
                workflow_id=workflow_id,
                user_id=user_id,
                role="owner",
                invited_by=user_id,
                given_role="owner",
            )
            self._store.add_share(share)
            self._cache.setdefault(workflow_id, {})[user_id] = "owner"
            self._sync_role(workflow_id, user_id, "owner")
            logger.info("Auto-assigned owner for workflow %s to user %s", workflow_id, user_id)

    # ------------------------------------------------------------------
    # Mutation
    # ------------------------------------------------------------------

    def grant(
        self,
        workflow_id: str,
        user_id: str,
        role: str,
        invited_by: str = "",
        *,
        by_link: bool = False,
    ) -> WorkflowShare:
        """Grant a role to a user on a workflow.

        A role that came with a link (``by_link``) ends with the session
        (``end_link_roles``), also when the host changed it meanwhile; one given
        to a person by name stays.
        """
        if role not in _ROLE_RANK:
            raise ValueError(f"Invalid role: {role}")
        before = next((s for s in self._store.list_shares(workflow_id) if s.user_id == user_id), None)
        given = before.given_role if before is not None else None
        if not by_link and (before is None or given is not None):
            given = role
        share = WorkflowShare(
            workflow_id=workflow_id,
            user_id=user_id,
            role=role,
            invited_by=invited_by,
            given_role=given,
        )
        self._store.add_share(share)
        self._cache.setdefault(workflow_id, {})[user_id] = role
        self._sync_role(workflow_id, user_id, role)
        self._persist_cache()
        return share

    def revoke(self, workflow_id: str, user_id: str) -> bool:
        """Revoke a user's access."""
        shares = self._store.list_shares(workflow_id)
        target = next((s for s in shares if s.user_id == user_id), None)
        if target is None:
            return False
        self._store.delete_share(target.id)
        self._cache.get(workflow_id, {}).pop(user_id, None)
        self._remove_role(workflow_id, user_id)
        self._persist_cache()
        return True

    def end_link_roles(self, workflow_id: str, but: Collection[str] = ()) -> None:
        """Take back every role that came from a link, except from the people in ``but``.

        Who was given a role by name goes back to that one.
        """
        for share in self._store.list_shares(workflow_id):
            if share.user_id in but or share.role == share.given_role:
                continue
            if share.given_role is None:
                self.revoke(workflow_id, share.user_id)
            else:
                self.grant(workflow_id, share.user_id, share.given_role, share.invited_by)

    def list_users(self, workflow_id: str) -> list[dict[str, Any]]:
        """Return all users and roles for a workflow."""
        shares = self._store.list_shares(workflow_id)
        return [s.to_dict() for s in shares]

    # ------------------------------------------------------------------
    # Persistence helpers
    # ------------------------------------------------------------------

    def _drop_roles_without_share(self) -> None:
        """Make the durable share store authoritative over the fallback file.

        Every grant writes a share row, so a cached role without one is a
        revoked share: older versions deleted the row before revoking and left
        the role behind in the file.
        """
        reconciled: dict[str, dict[str, str]] = {}
        changed = False
        for workflow_id, users in self._cache.items():
            for user_id, role in users.items():
                stored = self._store.get_user_role(workflow_id, user_id)
                if stored:
                    reconciled.setdefault(workflow_id, {})[user_id] = stored
                if stored != role:
                    changed = True
        self._cache = reconciled
        if changed:
            self._persist_cache()

    def _persist_cache(self) -> None:
        if self._fallback_file is None:
            return
        try:
            self._fallback_file.parent.mkdir(parents=True, exist_ok=True)
            self._fallback_file.write_text(
                json.dumps({"permissions": self._cache}, indent=2),
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("Failed to persist permission cache: %s", exc)

    def _can(self, workflow_id: str, user_id: str, action: str) -> bool:
        role = self.get_role(workflow_id, user_id)
        if role is None:
            return False
        self._sync_role(workflow_id, user_id, role)
        return bool(self._enforcer.enforce(user_id, workflow_id, action))

    def _sync_role(self, workflow_id: str, user_id: str, role: str) -> None:
        self._remove_role(workflow_id, user_id)
        self._enforcer.add_grouping_policy(user_id, role, workflow_id)

    def _remove_role(self, workflow_id: str, user_id: str) -> None:
        for policy in list(self._enforcer.get_filtered_grouping_policy(0, user_id)):
            if len(policy) >= 3 and policy[2] == workflow_id:
                self._enforcer.remove_grouping_policy(*policy)


def _build_enforcer() -> casbin.Enforcer:
    model = casbin.Model()
    model.load_model_from_text(_CASBIN_MODEL)
    enforcer = casbin.Enforcer(model)
    for role, actions in _ROLE_ACTIONS.items():
        for action in actions:
            enforcer.add_policy(role, "*", action)
    return enforcer
