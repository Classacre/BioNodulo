"""Runtime collaboration REST routes.

These endpoints handle live-room permissions, presence, and CRDT snapshots.
Versions and the audit log live in :mod:`bionodulo.api.collab_routes`.
"""

from __future__ import annotations

import asyncio
import os
import re
import secrets
import shutil
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, HTTPException, Request

from bionodulo.api.app_state import app_state
from bionodulo.api.auth_dependencies import read_auth_payload, require_auth_payload
from bionodulo.api.collab_dependencies import (
    begin_new_session,
    ensure_open_room_access,
    open_collab_rooms_enabled,
    require_workflow_role,
)
from bionodulo.api.gates import is_tunnel_request, opened_on_this_computer
from bionodulo.api.schemas import (
    CollabTunnelResponse,
    CreateCollabRoomRequest,
    CreateCollabRoomResponse,
    EndCollabRoomsRequest,
    JoinCollabRoomRequest,
    JoinCollabRoomResponse,
    ShareWorkflowRequest,
    ShareWorkflowResponse,
)
from bionodulo.collab.auth import COLLAB_GUEST_SCOPE
from bionodulo.execution.line_reader import CHUNK_SIZE, LineSplitter

collab_runtime_router = APIRouter()
_WORKFLOW_ID_RE = re.compile(r"^[a-zA-Z0-9._:-]{1,160}$")
_PUBLIC_URL_RE = re.compile(r"^https?://", re.IGNORECASE)
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "testserver"}
_TUNNEL_URL_RE = re.compile(r"https://[a-zA-Z0-9.-]+\.trycloudflare\.com")
# How long cloudflared has to print the tunnel's address on each of its streams.
_TUNNEL_URL_WAIT_SECONDS = 20


def _validate_workflow_id(workflow_id: str) -> str:
    if not _WORKFLOW_ID_RE.fullmatch(workflow_id):
        raise HTTPException(status_code=400, detail="Invalid workflow ID")
    return workflow_id


def _temporary_invites(request: Request) -> dict[str, dict[str, Any]]:
    invites = getattr(request.app.state, "collab_temporary_invites", None)
    if invites is None:
        invites = {}
        request.app.state.collab_temporary_invites = invites
    return invites


def _invites_of(request: Request, workflow_id: str) -> list[str]:
    """The invite tokens that let somebody into a room now."""
    return [token for token, invite in _temporary_invites(request).items() if invite.get("workflow_id") == workflow_id]


def _revoked_invitees(request: Request) -> set[tuple[str, str]]:
    """``(workflow_id, user_id)`` pairs the host revoked, refused on invite join.

    Kept in memory next to the invites: a restart drops every invite token, so
    after one a revoked guest has nothing left to replay.
    """
    revoked = getattr(request.app.state, "collab_revoked_invitees", None)
    if revoked is None:
        revoked = set()
        request.app.state.collab_revoked_invitees = revoked
    return revoked


def _standing_roles(request: Request) -> dict[tuple[str, str], str]:
    """The most a link may give a person, by ``(workflow_id, user_id)``.

    Somebody the host lowered, or let in again after a removal, holds the role
    the host gave them until the host gives another one: an invite link does
    not raise it, also not a link of a later session. Everybody else gets the
    role of the link. Kept in memory for as long as :func:`_revoked_invitees`.
    """
    standing = getattr(request.app.state, "collab_standing_roles", None)
    if standing is None:
        standing = {}
        request.app.state.collab_standing_roles = standing
    return standing


def _refuse_through_tunnel(request: Request, detail: str) -> None:
    """Keep host-only collaboration actions off the quick tunnel guests use."""
    if is_tunnel_request(request):
        raise HTTPException(status_code=403, detail=detail)


def _role_rank(role: str | None) -> int:
    return {"viewer": 0, "commenter": 1, "editor": 2, "owner": 3}.get(role or "", -1)


def _normalize_base_url(value: str | None) -> str | None:
    if not value:
        return None
    candidate = value.strip().rstrip("/")
    if not candidate or not _PUBLIC_URL_RE.match(candidate):
        return None
    return candidate


def _is_local_host(host_header: str | None) -> bool:
    if not host_header:
        return True
    host = host_header.split(",", 1)[0].strip()
    if host.startswith("[") and "]" in host:
        hostname = host[1 : host.index("]")]
    else:
        hostname = host.rsplit(":", 1)[0]
    return hostname.lower() in _LOCAL_HOSTS


def _owned_tunnel_url(request: Request) -> str | None:
    """Address cloudflared reported for the quick tunnel this app is running."""
    process = getattr(request.app.state, "collab_tunnel_process", None)
    if process is None or process.returncode is not None:
        return None
    return _normalize_base_url(getattr(request.app.state, "collab_tunnel_url", None))


def _public_base_from_request(request: Request) -> str | None:
    configured = _normalize_base_url(os.environ.get("BIONODULO_PUBLIC_URL"))
    if configured:
        return configured

    # Requests through the quick tunnel carry forwarded headers the guest chose,
    # so while the app owns a tunnel only cloudflared's own address counts.
    tunnel_url = _owned_tunnel_url(request)
    if tunnel_url:
        return tunnel_url

    forwarded_host = request.headers.get("x-forwarded-host")
    host = forwarded_host or request.headers.get("host")
    if _is_local_host(host):
        return None

    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",", 1)[0].strip()
    prefix = request.headers.get("x-forwarded-prefix", "").strip().rstrip("/")
    return _normalize_base_url(f"{proto}://{host}{prefix}")


def _recorded_public_url(request: Request) -> str | None:
    """The public URL recorded by an earlier start, unless that quick tunnel has exited.

    A quick tunnel's address dies with its cloudflared process and the next
    tunnel gets a new one, so links built from the recorded address would lead
    nowhere and the host would never be offered a fresh tunnel.
    """
    state = request.app.state
    if getattr(state, "collab_tunnel_provider", None) == "cloudflare" and _owned_tunnel_url(request) is None:
        process = getattr(state, "collab_tunnel_process", None)
        if process is not None and process.returncode is None:
            # Still starting: cloudflared has not reported its address yet. The
            # provider must survive, or this tunnel's death would go unnoticed.
            return None
        state.collab_public_url = None
        state.collab_tunnel_provider = None
        return None
    return getattr(state, "collab_public_url", None)


def _local_tunnel_target(request: Request) -> str:
    configured = _normalize_base_url(os.environ.get("BIONODULO_TUNNEL_TARGET"))
    if configured:
        return configured
    port = os.environ.get("BIONODULO_PORT") or str(request.url.port or 8000)
    return f"http://127.0.0.1:{port}"


def _resolve_cloudflared() -> str | None:
    env = os.environ.get("BIONODULO_CLOUDFLARED", "").strip()
    if env and os.path.isfile(env) and os.access(env, os.X_OK):
        return env
    return shutil.which("cloudflared")


def _tunnel_start_lock(request: Request) -> asyncio.Lock:
    lock = getattr(request.app.state, "collab_tunnel_start_lock", None)
    if lock is None:
        lock = asyncio.Lock()
        request.app.state.collab_tunnel_start_lock = lock
    return lock


async def _tunnel_url_on(stream: asyncio.StreamReader | None, process: Any) -> str | None:
    """The quick tunnel's address once cloudflared prints it on *stream*; None if it exits or takes too long."""
    if stream is None:
        return None
    loop = asyncio.get_running_loop()
    deadline = loop.time() + _TUNNEL_URL_WAIT_SECONDS
    # Read in chunks, not by readline(): a line over the reader's limit would
    # end the search with an error.
    lines = LineSplitter(max_line_chars=4096)
    while loop.time() < deadline:
        try:
            chunk = await asyncio.wait_for(stream.read(CHUNK_SIZE), timeout=1.0)
        except asyncio.TimeoutError:
            if process.returncode is not None:
                return None
            continue
        if not chunk:
            return None
        for line in lines.feed(chunk):
            match = _TUNNEL_URL_RE.search(line)
            if match:
                return match.group(0).rstrip("/")
    return None


async def _discard_output(process: Any) -> None:
    """Read cloudflared's output until it exits, so it never blocks writing its log to a full pipe."""

    async def drain(stream: asyncio.StreamReader | None) -> None:
        if stream is not None:
            while await stream.read(CHUNK_SIZE):
                pass

    await asyncio.gather(drain(process.stdout), drain(process.stderr))


def _stop_discarding_output(state: Any) -> None:
    """Stop reading the output of the app's previous cloudflared, which has exited or is being stopped."""
    reader = getattr(state, "collab_tunnel_output", None)
    if reader is not None:
        reader.cancel()
        state.collab_tunnel_output = None


async def _start_cloudflare_tunnel(request: Request) -> str | None:
    # Two hosts' tabs asking at once must share one cloudflared: the second
    # waits here and then finds the first one's tunnel.
    async with _tunnel_start_lock(request):
        existing_url = _owned_tunnel_url(request)
        if existing_url:
            return existing_url

        cloudflared = _resolve_cloudflared()
        if not cloudflared:
            return None

        target = _local_tunnel_target(request)
        process = await asyncio.create_subprocess_exec(
            cloudflared,
            "tunnel",
            "--url",
            target,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        state = request.app.state
        _stop_discarding_output(state)
        state.collab_tunnel_process = process
        state.collab_tunnel_provider = "cloudflare"
        # The address of an earlier tunnel died with its process; the gates
        # must not keep trusting it while this one starts.
        state.collab_tunnel_url = None

        public_url = await _tunnel_url_on(process.stderr, process) or await _tunnel_url_on(process.stdout, process)
        if not public_url:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=3)
            except asyncio.TimeoutError:
                process.kill()
            state.collab_tunnel_process = None
            return None

        state.collab_tunnel_output = asyncio.create_task(_discard_output(process))
        state.collab_public_url = public_url
        # Routes may later replace collab_public_url with a URL derived from request
        # headers; the request gates trust only the address cloudflared reported.
        state.collab_tunnel_url = public_url
        return public_url


def _same_origin_public_url(public_url: str | None) -> str | None:
    normalized = _normalize_base_url(public_url)
    if not normalized:
        return None
    parsed = urlsplit(normalized)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))


def workflow_payload_to_flat_snapshot(workflow_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Normalize a workflow or snapshot payload to the flat CRDT schema."""
    snapshot = body.get("snapshot")
    if isinstance(snapshot, dict):
        meta = dict(snapshot.get("meta") or {})
        meta["id"] = workflow_id
        snapshot["meta"] = meta
        return snapshot

    workflow = body.get("workflow")
    if not isinstance(workflow, dict):
        raise HTTPException(status_code=400, detail="Expected workflow or snapshot payload")

    def keyed(items: Any) -> dict[str, Any]:
        result: dict[str, Any] = {}
        if not isinstance(items, list):
            return result
        for item in items:
            if not isinstance(item, dict):
                continue
            item_id = item.get("id")
            if item_id:
                result[str(item_id)] = item
        return result

    meta = {
        "id": workflow_id,
        "version": workflow.get("version") or "2.0",
        "name": workflow.get("name") or "Untitled",
        "description": workflow.get("description") or "",
        "lastModified": datetime.now(timezone.utc).isoformat(),
    }
    flat = {
        "meta": meta,
        "nodes": keyed(workflow.get("nodes")),
        "edges": keyed(workflow.get("edges")),
        "groups": keyed(workflow.get("groups")),
        "viewport": workflow.get("viewport")
        if isinstance(workflow.get("viewport"), dict)
        else {"x": 0, "y": 0, "scale": 1.0},
    }
    # Parameters and comments are part of the workflow a room holds. A payload
    # that does not name them says nothing about them (an editor that never
    # sent them), so neither is written and the room keeps what it has.
    parameters = workflow.get("parameters")
    if isinstance(parameters, list):
        meta["parameters"] = [
            parameter
            for parameter in parameters
            if isinstance(parameter, dict) and str(parameter.get("name") or "").strip()
        ]
    comments = workflow.get("comments")
    if isinstance(comments, list):
        # The replies of a comment are drawn from the flat list; they are not stored.
        flat["comments"] = {
            comment_id: {key: value for key, value in comment.items() if key != "replies"}
            for comment_id, comment in keyed(comments).items()
        }
    return flat


async def _close_sockets(sockets: list[Any], code: int, reason: str) -> None:
    """Close sockets all at once: one whose other end is gone takes seconds, and the rest must not wait for it."""
    await asyncio.gather(*(socket.close(code=code, reason=reason) for socket in sockets), return_exceptions=True)


# The close codes a person's socket gets when the host takes their access away,
# and when their role changed. An editor ends its session on the first and
# connects again by itself on the second, asking for the role it has now. So
# does an editor from before the second code, as on every code it does not know.
ACCESS_REMOVED_CLOSE_CODE = 4403
ROLE_CHANGED_CLOSE_CODE = 4411


async def _close_role_changed(request: Request, workflow_id: str, user_id: str) -> None:
    """Have a person who is in the room connect again: a socket keeps the rights it was opened with."""
    sockets = app_state(request).presence_manager.sockets_for_user(workflow_id, user_id)
    await _close_sockets(sockets, ROLE_CHANGED_CLOSE_CODE, "Your role in this session changed")


@collab_runtime_router.post("/collab/tunnel", response_model=CollabTunnelResponse)
async def collab_start_tunnel(request: Request) -> dict[str, Any]:
    """Start a public quick tunnel when needed and when cloudflared is installed."""
    require_auth_payload(request)
    _refuse_through_tunnel(request, "Only the host can manage the collaboration tunnel")
    public_url = _same_origin_public_url(_public_base_from_request(request) or _recorded_public_url(request))
    if public_url:
        request.app.state.collab_public_url = public_url
        if not getattr(request.app.state, "collab_tunnel_provider", None):
            request.app.state.collab_tunnel_provider = "external"
        return {
            "public_url": public_url,
            "provider": getattr(request.app.state, "collab_tunnel_provider", None),
            "status": "public",
            "message": "Public collaboration URL is available.",
        }

    public_url = _same_origin_public_url(await _start_cloudflare_tunnel(request))
    if public_url:
        return {
            "public_url": public_url,
            "provider": "cloudflare",
            "status": "public",
            "message": "Started a temporary Cloudflare Tunnel for collaboration links.",
        }

    raise HTTPException(
        status_code=503,
        detail=(
            "No public tunnel is active and cloudflared was not found on PATH. "
            "Install cloudflared or open BioNodulo through an existing public tunnel."
        ),
    )


@collab_runtime_router.post("/collab/rooms", response_model=CreateCollabRoomResponse)
async def collab_create_room(
    request: Request,
    body: CreateCollabRoomRequest,
) -> dict[str, Any]:
    """Create a temporary invite link for an explicitly started room.

    The invite token is intentionally process-local. It survives while the
    host app is running, and disappears when the server stops or restarts.
    """
    workflow_id = _validate_workflow_id(body.workflow_id)
    payload = require_auth_payload(request)
    # A guest would otherwise become owner of any workflow id nobody owns yet.
    _refuse_through_tunnel(request, "Only the host can start collaboration rooms")
    caller_id = payload["sub"]
    state = app_state(request)
    store = state.collab_store
    permissions = state.permission_checker

    shares = store.list_shares(workflow_id)
    if not any(share.role == "owner" for share in shares):
        permissions.ensure_owner(workflow_id, caller_id)
    elif not permissions.can_share(workflow_id, caller_id):
        raise HTTPException(status_code=403, detail="Only the owner can create share links")

    if not _invites_of(request, workflow_id):
        # The first link after an end, or after a start of the app, begins a
        # session. Whoever came by a link before that, and is not in the room
        # now, needs the new one.
        begin_new_session(request, workflow_id)
        permissions.end_link_roles(workflow_id, but=state.presence_manager.user_ids(workflow_id))

    token = secrets.token_urlsafe(24)
    created_at = datetime.now(timezone.utc).isoformat()
    _temporary_invites(request)[token] = {
        "workflow_id": workflow_id,
        "role": body.role,
        "created_by": caller_id,
        "created_at": created_at,
    }
    return {
        "workflow_id": workflow_id,
        "invite_token": token,
        "role": body.role,
        "created_by": caller_id,
        "created_at": created_at,
        "public_url": _same_origin_public_url(_public_base_from_request(request) or _recorded_public_url(request)),
    }


# The close code a guest's socket gets when the host ends the session.
SESSION_ENDED_CLOSE_CODE = 4410


@collab_runtime_router.post("/collab/rooms/end")
async def collab_end_rooms(
    request: Request,
    body: EndCollabRoomsRequest,
) -> dict[str, list[str]]:
    """The host ends the session of its rooms.

    Everyone else in each room is disconnected with ``SESSION_ENDED_CLOSE_CODE``
    so their editor says the session ended. The room's invite links stop
    working and the roles that came from them are taken back: who comes again
    needs a link of the next session. A role given to a person by name stays,
    and so does the room's content.

    The host's id is a new one after each sign-in, so it is not asked whose id
    opened a room. Whoever reaches the app itself, and not as a guest, may end
    it; on this computer also when their sign-in has run out. A guest is who
    has a guest's token, and where the app is reached without its own tunnel
    also who has a role in the room other than the owner's, or had one that the
    host took away. A guest ends only what is their own, and a room that is
    left alone is missing in the answer.
    """
    _refuse_through_tunnel(request, "Only the host can end collaboration rooms")
    payload = read_auth_payload(request)
    on_this_computer = opened_on_this_computer(request)
    if payload is None and not on_this_computer:
        payload = require_auth_payload(request)
    caller_id = payload["sub"] if payload else ""
    has_guest_token = payload is not None and payload.get("scope") == COLLAB_GUEST_SCOPE
    state = app_state(request)
    permissions = state.permission_checker
    invites = _temporary_invites(request)

    def is_guest_in(workflow_id: str) -> bool:
        if permissions.can_share(workflow_id, caller_id):
            return False
        if has_guest_token or on_this_computer:
            return has_guest_token
        was_put_out = (workflow_id, caller_id) in _revoked_invitees(request)
        return was_put_out or permissions.get_role(workflow_id, caller_id) is not None

    # Every id is checked before any room ends, so a bad id ends none of them.
    workflow_ids = [_validate_workflow_id(raw_id) for raw_id in body.workflow_ids]
    ended: list[str] = []
    sockets: list[Any] = []
    for workflow_id in workflow_ids:
        if is_guest_in(workflow_id):
            continue
        for token in _invites_of(request, workflow_id):
            invites.pop(token, None)
        # Before the first socket closes: nobody gets in again meanwhile.
        permissions.end_link_roles(workflow_id)
        begin_new_session(request, workflow_id)
        # The host's own windows are not told that the host ended it, whichever sign-in they hold.
        hosts = {share.user_id for share in state.collab_store.list_shares(workflow_id) if share.role == "owner"}
        sockets += state.presence_manager.sockets_except_users(workflow_id, {caller_id, *hosts})
        ended.append(workflow_id)
    await _close_sockets(sockets, SESSION_ENDED_CLOSE_CODE, "The host ended the session")
    return {"ended": ended}


@collab_runtime_router.post("/collab/rooms/join", response_model=JoinCollabRoomResponse)
async def collab_join_room(
    request: Request,
    body: JoinCollabRoomRequest,
) -> dict[str, Any]:
    """Join a room with a temporary invite token or existing membership."""
    workflow_id = _validate_workflow_id(body.workflow_id)
    payload = require_auth_payload(request)
    caller_id = payload["sub"]
    permissions = app_state(request).permission_checker
    invite_role: str | None = None

    if body.invite_token:
        invite = _temporary_invites(request).get(body.invite_token)
        if not invite or invite.get("workflow_id") != workflow_id:
            raise HTTPException(status_code=403, detail="Invalid or expired collaboration invite")
        if (workflow_id, caller_id) in _revoked_invitees(request):
            raise HTTPException(status_code=403, detail="The host removed your access to this room")
        invite_role = str(invite.get("role") or "editor")
        standing_role = _standing_roles(request).get((workflow_id, caller_id))
        if standing_role is not None and _role_rank(standing_role) < _role_rank(invite_role):
            invite_role = standing_role
        current_role = permissions.get_role(workflow_id, caller_id)
        if _role_rank(invite_role) > _role_rank(current_role):
            permissions.grant(
                workflow_id=workflow_id,
                user_id=caller_id,
                role=invite_role,
                invited_by=str(invite.get("created_by") or "share-link"),
                by_link=True,
            )
            await _close_role_changed(request, workflow_id, caller_id)

    if not permissions.can_read(workflow_id, caller_id):
        raise HTTPException(status_code=403, detail="Collaboration invite required")

    return {
        "workflow_id": workflow_id,
        "user_id": caller_id,
        "role": permissions.get_role(workflow_id, caller_id) or invite_role or "viewer",
        "joined_at": datetime.now(timezone.utc).isoformat(),
    }


@collab_runtime_router.post("/collab/share", response_model=ShareWorkflowResponse)
async def collab_share(
    request: Request,
    body: ShareWorkflowRequest,
) -> dict[str, Any]:
    """Give another user a role in a workflow, or change the one they have.

    A role below the one they had, or given after a removal, stands: no invite
    link raises it until the host gives them another one. A role given to
    somebody who had none is raised by the link they then come by.
    """
    payload = require_auth_payload(request)
    caller_id = payload["sub"]
    permissions = require_workflow_role(request, body.workflow_id, caller_id, "share")
    person = (body.workflow_id, body.user_id)
    role_before = permissions.get_role(*person)

    share = permissions.grant(
        workflow_id=body.workflow_id,
        user_id=body.user_id,
        role=body.role,
        invited_by=caller_id,
    )
    revoked, standing = _revoked_invitees(request), _standing_roles(request)
    if person in revoked or person in standing or _role_rank(body.role) < _role_rank(role_before):
        standing[person] = body.role
    revoked.discard(person)
    if body.user_id != caller_id:
        await _close_role_changed(request, *person)
    return {
        "share_id": share.id,
        "workflow_id": share.workflow_id,
        "user_id": share.user_id,
        "role": share.role,
        "invited_by": share.invited_by,
        "invited_at": share.invited_at,
    }


@collab_runtime_router.get("/collab/shares/{workflow_id}")
async def collab_list_shares(
    request: Request,
    workflow_id: str,
) -> dict[str, Any]:
    """List all shares for a given workflow."""
    payload = require_auth_payload(request)
    caller_id = payload["sub"]
    permissions = require_workflow_role(request, workflow_id, caller_id, "read")

    shares = permissions.list_users(workflow_id)
    return {"workflow_id": workflow_id, "shares": shares, "count": len(shares)}


@collab_runtime_router.get("/collab/presence")
async def collab_presence(
    request: Request,
) -> dict[str, Any]:
    """List authenticated live Yjs sessions across workflow rooms."""
    payload = require_auth_payload(request)
    caller_id = payload["sub"]
    presence_manager = app_state(request).presence_manager
    users: list[dict[str, Any]] = []

    open_rooms = open_collab_rooms_enabled(request)
    workflow_ids = {user["workflow_id"] for user in presence_manager.users()}
    for workflow_id in workflow_ids:
        if open_rooms:
            ensure_open_room_access(request, workflow_id, caller_id)
        else:
            try:
                require_workflow_role(request, workflow_id, caller_id, "read")
            except HTTPException:
                continue
        users.extend(presence_manager.users(workflow_id))

    return {"users": users, "count": len(users)}


@collab_runtime_router.get("/collab/workflows/{workflow_id}/snapshot")
async def collab_workflow_snapshot(
    request: Request,
    workflow_id: str,
) -> dict[str, Any]:
    """Return the current server-side CRDT workflow snapshot for follow/join."""
    payload = require_auth_payload(request)
    caller_id = payload["sub"]
    require_workflow_role(request, workflow_id, caller_id, "read")

    from bionodulo.collab.doc_store import extract_flat_snapshot
    from bionodulo.collab.yjs_native_handler import _get_doc

    doc = await _get_doc(workflow_id)
    snapshot = extract_flat_snapshot(doc)
    snapshot.setdefault("meta", {})["id"] = workflow_id
    return {"workflow_id": workflow_id, "snapshot": snapshot}


@collab_runtime_router.post("/collab/workflows/{workflow_id}/snapshot")
async def collab_publish_workflow_snapshot(
    request: Request,
    workflow_id: str,
    body: dict[str, Any],
) -> dict[str, Any]:
    """Replace and broadcast the server-side CRDT workflow snapshot.

    With ``only_if_empty`` in the body (what a host sends when it creates a
    link) the snapshot only fills a room that holds no workflow yet; the
    answer then says ``replaced: false`` and carries what the room holds.
    """
    payload = require_auth_payload(request)
    caller_id = payload["sub"]
    require_workflow_role(request, workflow_id, caller_id, "write")

    from bionodulo.collab.doc_store import extract_flat_snapshot
    from bionodulo.collab.yjs_native_handler import _get_doc, publish_flat_snapshot_to_room

    snapshot = workflow_payload_to_flat_snapshot(workflow_id, body)
    published = await publish_flat_snapshot_to_room(
        workflow_id, snapshot, only_if_empty=body.get("only_if_empty") is True
    )
    held = published if published is not None else extract_flat_snapshot(await _get_doc(workflow_id))
    return {
        "workflow_id": workflow_id,
        "snapshot": held,
        "replaced": published is not None,
        "nodes": len(held.get("nodes", {})),
        "edges": len(held.get("edges", {})),
        "groups": len(held.get("groups", {})),
    }


@collab_runtime_router.delete("/collab/share/{share_id}")
async def collab_revoke_share(
    request: Request,
    share_id: str,
) -> dict[str, str]:
    """Revoke a share by its share record ID."""
    # Authenticate first so unauthenticated callers learn nothing about which
    # share ids exist.
    payload = require_auth_payload(request)
    store = app_state(request).collab_store
    share = store.get_share(share_id)
    if share is None:
        raise HTTPException(status_code=404, detail="Share not found")

    permissions = app_state(request).permission_checker
    caller_id = payload["sub"]
    require_workflow_role(request, share.workflow_id, caller_id, "share")

    # revoke() deletes the share row itself and clears the cached role; deleting
    # the row first made it miss the share and leave the role cached.
    success = permissions.revoke(share.workflow_id, share.user_id)
    if success:
        # The invite link stays valid for the other guests, so remember who may
        # no longer redeem it; an explicit share lifts this again.
        _revoked_invitees(request).add((share.workflow_id, share.user_id))
        sockets = app_state(request).presence_manager.sockets_for_user(share.workflow_id, share.user_id)
        await _close_sockets(sockets, ACCESS_REMOVED_CLOSE_CODE, "The host removed your access to this room")
    return {"status": "revoked" if success else "not_found"}
