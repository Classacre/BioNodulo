"""Versions of the workflows this computer keeps: the states they had before.

The rule is the website's for saved cloud workflows
(``apps/web/lib/workflow-versions.ts`` there):

- the state a save replaces is kept when no version of the workflow is younger
  than ``KEEP_EVERY``; the ``AUTOMATIC_KEPT`` that were made last stay;
- a version a person saves with a name stays until it is deleted, at most
  ``NAMED_KEPT`` for a workflow;
- the state a restore replaces is always kept;
- a state from which somebody else in a shared session took steps or links away
  is kept also earlier, when no version is younger than ``KEEP_BEFORE_OTHERS``:
  the person's own Undo does not bring those back.

The editor keeps the workflows themselves (in the browser's storage) and hands
over what it is about to replace. The versions stand in the store of the
collaboration (``bionodulo.collab.models.CollabStore``), beside those that were
made in shared sessions, so a workflow has one list whichever way they came.

That list is the host's. The people of a session see what was made in that one
session (a version with a ``user_id`` and its ``session_id``) and no more: an
earlier state can hold what the host took out before sharing. Nor can they push
the host's versions out, since the ``AUTOMATIC_KEPT`` of each kind are counted
apart, and what was kept because of others is a kind of its own.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    # Loads SQLAlchemy, which only a request that needs the store should pay for.
    from bionodulo.collab.models import CollabStore, WorkflowVersion

KEEP_EVERY = timedelta(minutes=10)
KEEP_BEFORE_OTHERS = timedelta(minutes=1)
AUTOMATIC_KEPT = 50
NAMED_KEPT = 100

# Two windows of the editor can hand over a state at the same moment.
_keeping = threading.Lock()


class TooManyNamedVersions(ValueError):
    """The workflow has as many versions with a name as it may have."""


def _entries(value: Any) -> list[Any]:
    """The nodes or links of a document, or of a room that holds them by id."""
    if isinstance(value, dict):
        return list(value.values())
    return value if isinstance(value, list) else []


def document_of(snapshot: Any) -> dict[str, Any]:
    """The workflow document a version holds.

    A version made in a shared session holds the maps of its room: the nodes
    and the links by id, and the name and the parameters in ``meta``.
    """
    held = dict(snapshot) if isinstance(snapshot, dict) else {}
    meta = held.pop("meta", None)
    if isinstance(meta, dict):
        for field in ("name", "description", "parameters"):
            if field in meta:
                held.setdefault(field, meta[field])
    return {**held, "nodes": _entries(held.get("nodes")), "edges": _entries(held.get("edges"))}


def _instant(value: str | None) -> datetime | None:
    try:
        instant = datetime.fromisoformat(value or "")
    except ValueError:
        return None
    return instant if instant.tzinfo else instant.replace(tzinfo=timezone.utc)


def _keep(
    store: CollabStore, workflow_id: str, document: dict[str, Any], *,
    saved_at: str | None, user_id: str, user_name: str, name: str | None, now: datetime,
    session_id: str | None = None, before_others: bool = False,
) -> WorkflowVersion:
    from bionodulo.collab.models import WorkflowVersion

    since = _instant(saved_at)
    # One form for every version: the list is ordered by this text.
    when = min(since, now) if since else now
    return store.add_version(WorkflowVersion(
        workflow_id=workflow_id,
        user_id=user_id,
        user_name=user_name,
        snapshot=document,
        name=name,
        auto_save=name is None,
        created_at=when.astimezone(timezone.utc).isoformat(timespec="microseconds"),
        kept_at=now.isoformat(timespec="microseconds"),
        session_id=session_id,
        before_others=before_others,
    ))


def next_due(store: CollabStore, workflow_id: str, now: datetime, every: timedelta = KEEP_EVERY) -> timedelta:
    """How long until the state a save replaces is kept again; nothing when it is now."""
    last = _instant(store.last_version_kept_at(workflow_id))
    # One made in the future says that the clock was set back: it holds nothing up.
    return every - (now - last) if last and timedelta() <= now - last < every else timedelta()


def keep_replaced(
    store: CollabStore, workflow_id: str, document: dict[str, Any], *,
    saved_at: str | None = None, user_name: str = "", taken_by_others: bool = False, now: datetime | None = None,
) -> WorkflowVersion | None:
    """Keep the state a save on this computer replaces, when one is due.

    ``taken_by_others``: somebody else in a session took steps or links of it
    away. A workflow does not begin with the empty state every new one has.
    """
    with _keeping:
        now = now or datetime.now(timezone.utc)
        early = bool(next_due(store, workflow_id, now))
        if early and not (taken_by_others and not next_due(store, workflow_id, now, KEEP_BEFORE_OTHERS)):
            return None
        if not _entries(document.get("nodes")) and store.last_version_kept_at(workflow_id) is None:
            return None
        version = _keep(
            store, workflow_id, document, saved_at=saved_at, user_id="", user_name=user_name, name=None, now=now,
            before_others=early,
        )
        store.drop_unnamed_versions(workflow_id, AUTOMATIC_KEPT, like=version)
        return version


def keep_before_restore(
    store: CollabStore, workflow_id: str, document: dict[str, Any], *,
    saved_at: str | None = None, user_id: str = "", user_name: str = "", session_id: str | None = None,
    now: datetime | None = None,
) -> WorkflowVersion:
    """Keep the state a restore is about to replace, whatever the age of the last version."""
    with _keeping:
        version = _keep(
            store, workflow_id, document, saved_at=saved_at, user_id=user_id, user_name=user_name, name=None,
            session_id=session_id, now=now or datetime.now(timezone.utc),
        )
        store.drop_unnamed_versions(workflow_id, AUTOMATIC_KEPT, like=version)
        return version


def _refuse_one_name_too_many(store: CollabStore, workflow_id: str) -> None:
    if store.count_named_versions(workflow_id) >= NAMED_KEPT:
        raise TooManyNamedVersions(f"A workflow has at most {NAMED_KEPT} versions with a name. Delete one first.")


def save_named(
    store: CollabStore, workflow_id: str, document: dict[str, Any], name: str, *,
    user_id: str = "", user_name: str = "", session_id: str | None = None, now: datetime | None = None,
) -> WorkflowVersion:
    """Keep a state under a name."""
    with _keeping:
        _refuse_one_name_too_many(store, workflow_id)
        return _keep(
            store, workflow_id, document, saved_at=None, user_id=user_id, user_name=user_name, name=name,
            session_id=session_id, now=now or datetime.now(timezone.utc),
        )


def rename(store: CollabStore, version: WorkflowVersion, name: str) -> WorkflowVersion:
    """Give a version a name, or another one. One that was made by itself then stays like any with a name."""
    with _keeping:
        if version.name is None:
            _refuse_one_name_too_many(store, version.workflow_id)
        store.rename_version(version.id, name)
        version.name = name
        return version
