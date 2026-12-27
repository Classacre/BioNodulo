"""What is left of a shared session after its host stopped it: nothing for its guests.

The host's own computer keeps the rooms, the roles and the versions. A guest
behind the tunnel holds a sign-in for 24 hours, and the tunnel runs until the
app is closed, so what a guest may reach has to end with the session itself.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pycrdt
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from bionodulo.api.app_state import app_state_from_app
from bionodulo.collab.models import CollabStore, WorkflowShare
from bionodulo.collab.permissions import PermissionChecker
from bionodulo.workflow import versions

WF = "wf-1"
VERSIONS = f"/api/collab/workflows/{WF}/versions"
SNAPSHOT = f"/api/collab/workflows/{WF}/snapshot"
# The room's answer to a request for its state (sync message, step 2).
SYNC_ANSWER = b"\x00\x01"
TUNNEL_HOST = "quiet-river.trycloudflare.com"
TUNNEL = {"cf-connecting-ip": "203.0.113.7", "Host": TUNNEL_HOST}
THIS_COMPUTER = {"Host": "127.0.0.1:8000"}
NOW = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)


class _LiveTunnel:
    """Stands in for the running cloudflared the app started."""

    returncode: int | None = None

    def terminate(self) -> None:
        self.returncode = 0

    def kill(self) -> None:
        self.returncode = -9

    async def wait(self) -> int:
        return self.returncode or 0


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    import bionodulo.collab.auth as auth
    import bionodulo.collab.doc_store as doc_store
    import server

    for name in (
        "BIONODULO_EDITOR_MODE", "BIONODULO_PROXY_SECRET", "BIONODULO_PUBLIC_URL",
        "BIONODULO_ALLOWED_HOSTS", "BIONODULO_COLLAB_OPEN_ROOMS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-a-session-that-ended-32b")
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)
    monkeypatch.setattr(doc_store, "_YSTORE_DB_PATH", None)
    monkeypatch.setattr(doc_store, "_LEGACY_DB_PATH", None)
    app = server.create_app()
    with TestClient(app) as test_client:
        app.state.settings_manager.set("bionodulo.collab.enabled", True)
        app.state.collab_tunnel_process = _LiveTunnel()
        app.state.collab_tunnel_provider = "cloudflare"
        app.state.collab_public_url = app.state.collab_tunnel_url = f"https://{TUNNEL_HOST}"
        yield test_client


class Person:
    """Somebody signed in at the app: directly, or as a guest who came by a link through the tunnel."""

    def __init__(self, client: TestClient, name: str, invite: str | None = None) -> None:
        through = TUNNEL if invite else {}
        body = {"name": name, **({"invite_token": invite} if invite else {})}
        signed_in = client.post("/api/auth/token", headers=through, json=body)
        assert signed_in.status_code == 200, signed_in.text
        self.client = client
        self.id: str = signed_in.json()["user_id"]
        self.token: str = signed_in.json()["token"]
        self.through = through
        self.headers = {**through, "Authorization": f"Bearer {self.token}"}

    def call(self, method: str, url: str, body: Any = None) -> Any:
        return self.client.request(method, url, headers=self.headers, json=body)

    def link(self, role: str = "editor", workflow_id: str = WF) -> str:
        room = self.call("POST", "/api/collab/rooms", {"workflow_id": workflow_id, "role": role})
        assert room.status_code == 200, room.text
        return str(room.json()["invite_token"])

    def join(self, invite: str | None = None, workflow_id: str = WF) -> Any:
        return self.call("POST", "/api/collab/rooms/join", {"workflow_id": workflow_id, "invite_token": invite})

    def share(self, person: Person, role: str) -> None:
        shared = self.call("POST", "/api/collab/share", {"workflow_id": WF, "user_id": person.id, "role": role})
        assert shared.status_code == 200, shared.text

    def stop(self, *workflow_ids: str) -> Any:
        return self.call("POST", "/api/collab/rooms/end", {"workflow_ids": list(workflow_ids or (WF,))}).json()

    def socket(self, session_id: str = "") -> Any:
        """The room's socket. An editor names one session id for the life of its page, also when it connects again."""
        url = f"/ws/collab/{WF}?token={self.token}&client=y-websocket&session_id={session_id}"
        return self.client.websocket_connect(url, headers=self.through)

    def socket_closes_with(self) -> int | None:
        """The close code the room's socket answers with; None when it serves the room."""
        try:
            with self.socket() as ws:
                ws.receive_bytes()
        except WebSocketDisconnect as closed:
            return closed.code
        return None


def _guest(client: TestClient, name: str, invite: str) -> Person:
    guest = Person(client, name, invite)
    joined = guest.join(invite)
    assert joined.status_code == 200, joined.text
    return guest


def _workflow(password: str) -> dict[str, Any]:
    step = {"id": "a", "type": "x", "position": [0, 0], "params": {"password": password}}
    return {"workflow": {"name": "W", "nodes": [step], "edges": []}}


def _close_code(ws: Any) -> int:
    """The code an open socket is closed with. It asks for the room's state first, so one that is served answers and fails here."""
    ws.send_bytes(pycrdt.create_sync_message(pycrdt.Doc()))
    with pytest.raises(WebSocketDisconnect) as closed:
        while (message := ws.receive_bytes())[:2] != SYNC_ANSWER:
            pass
        pytest.fail(f"The socket is still served: {message[:20]!r}")
    return closed.value.code


def _roles(client: TestClient) -> dict[str, str]:
    store = app_state_from_app(client.app).collab_store
    return {share.user_id: share.role for share in store.list_shares(WF)}


# --- Who gets in again ------------------------------------------------------


def test_a_former_guest_gets_in_again_only_with_a_link_of_the_next_session(client: TestClient) -> None:
    host = Person(client, "Host")
    first = host.link()
    host.call("POST", SNAPSHOT, _workflow("of the first session"))
    alice = _guest(client, "Alice", first)
    version = alice.call("POST", VERSIONS, {"name": "Alice's"}).json()["id"]
    assert host.stop() == {"ended": [WF]}

    def is_out() -> None:
        assert alice.join(first).status_code == 403
        assert alice.join().status_code == 403
        assert alice.socket_closes_with() == 4403
        requests = [
            ("GET", SNAPSHOT, None), ("POST", SNAPSHOT, _workflow("written by alice")),
            ("GET", VERSIONS, None), ("POST", VERSIONS, {"name": "One more"}),
            ("GET", f"/api/collab/versions/{version}", None), ("DELETE", f"/api/collab/versions/{version}", None),
            ("GET", f"/api/collab/shares/{WF}", None), ("GET", f"/api/collab/workflows/{WF}/audit", None),
        ]
        for method, url, body in requests:
            assert alice.call(method, url, body).status_code == 403, (method, url)
        assert alice.call("GET", "/api/collab/presence").json()["users"] == []

    is_out()
    # Nor while the host is in a session with somebody else.
    host.call("POST", SNAPSHOT, _workflow("of the second session"))
    second = host.link()
    bob = _guest(client, "Bob", second)
    with bob.socket() as ws:
        ws.receive_bytes()
        is_out()
    assert "of the second session" in bob.call("GET", SNAPSHOT).text
    # With the new link she is a guest like any other.
    assert alice.join(second).json()["role"] == "editor"


def test_the_role_is_gone_before_the_socket_closes(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    host = Person(client, "Host")
    alice = _guest(client, "Alice", host.link())
    presence = app_state_from_app(client.app).presence_manager
    roles_at_close: list[bool] = []

    class Socket:
        async def close(self, **_how: Any) -> None:
            roles_at_close.append(alice.id in _roles(client))

    presence.register(WF, {"session_id": "s", "user_id": alice.id}, socket=Socket())
    host.stop()
    assert roles_at_close == [False]


def test_a_socket_that_opens_while_the_session_ends_is_not_served(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from starlette.websockets import WebSocket

    host = Person(client, "Host")
    alice = _guest(client, "Alice", host.link())
    permissions = app_state_from_app(client.app).permission_checker
    accept = WebSocket.accept

    async def ended_meanwhile(self: WebSocket, *args: Any, **kwargs: Any) -> None:
        await accept(self, *args, **kwargs)
        permissions.end_link_roles(WF)

    monkeypatch.setattr(WebSocket, "accept", ended_meanwhile)
    assert alice.socket_closes_with() == 4403


def test_a_guest_whose_page_connected_again_is_put_out(client: TestClient) -> None:
    """The app notices that the dropped connection is gone only after the page has opened the next one."""
    host = Person(client, "Host")
    alice = _guest(client, "Alice", host.link())
    presence = app_state_from_app(client.app).presence_manager
    with ExitStack() as dropped:
        dropped.enter_context(alice.socket("page")).receive_bytes()
        with alice.socket("page") as live:
            live.receive_bytes()
            dropped.close()
            assert [user["session_id"] for user in presence.users(WF)] == ["page"]
            assert host.stop() == {"ended": [WF]}
            assert _close_code(live) == 4410
    assert presence.users(WF) == []


def test_every_socket_of_a_guest_is_closed_also_when_they_name_one_session_id(client: TestClient) -> None:
    host = Person(client, "Host")
    alice = _guest(client, "Alice", host.link())
    presence = app_state_from_app(client.app).presence_manager
    with alice.socket("page") as first, alice.socket("page") as second:
        first.receive_bytes()
        second.receive_bytes()
        assert len(presence.users(WF)) == 1
        assert host.stop() == {"ended": [WF]}
        assert (_close_code(first), _close_code(second)) == (4410, 4410)


def test_a_socket_that_takes_long_to_close_keeps_no_other_one_open(client: TestClient) -> None:
    """A connection that dropped answers the close only after seconds, or never."""
    host = Person(client, "Host")
    alice, bob = _guest(client, "Alice", host.link()), _guest(client, "Bob", host.link())
    presence = app_state_from_app(client.app).presence_manager
    other_closed = asyncio.Event()

    class Dropped:
        async def close(self, **_how: Any) -> None:
            await asyncio.wait_for(other_closed.wait(), timeout=5)
            answered.append("dropped")

    class Live:
        async def close(self, **_how: Any) -> None:
            other_closed.set()
            answered.append("live")

    answered: list[str] = []
    presence.register(WF, {"session_id": "a", "user_id": alice.id}, socket=Dropped())
    presence.register(WF, {"session_id": "b", "user_id": bob.id}, socket=Live())
    host.stop()
    assert answered == ["live", "dropped"]


def test_a_role_given_by_name_stays(client: TestClient) -> None:
    host, carol = Person(client, "Host"), Person(client, "Carol")
    invite = host.link()
    host.share(carol, "viewer")
    # The link lets her edit for as long as the session lasts.
    assert carol.join(invite).json()["role"] == "editor"
    host.stop()
    assert _roles(client) == {host.id: "owner", carol.id: "viewer"}
    assert carol.join().json()["role"] == "viewer"


def test_a_guest_whose_role_the_host_changed_is_a_guest_still(client: TestClient) -> None:
    host = Person(client, "Host")
    alice = _guest(client, "Alice", host.link())
    host.share(alice, "viewer")
    assert alice.join().json()["role"] == "viewer"
    host.stop()
    assert _roles(client) == {host.id: "owner"}
    assert alice.join().status_code == 403


def test_the_first_link_after_a_start_of_the_app_lets_nobody_from_before_in(client: TestClient) -> None:
    host = Person(client, "Host")
    gone, here = _guest(client, "Gone", host.link()), _guest(client, "Here", host.link())
    # Invites are kept in memory: the app was closed without a stop, and started again.
    client.app.state.collab_temporary_invites.clear()  # type: ignore[attr-defined]
    with here.socket() as ws:
        ws.receive_bytes()
        host.link()
        # Who is in the room at that moment is seen by the host, and stays.
        assert _roles(client) == {host.id: "owner", here.id: "editor"}
    assert gone.join().status_code == 403
    # A second link of the same session takes nobody's role.
    host.link()
    assert here.join().status_code == 200


def test_roles_of_an_older_app_count_as_from_a_link_but_the_owner(tmp_path: Path) -> None:
    path = tmp_path / "collab.db"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE workflow_shares (id VARCHAR NOT NULL PRIMARY KEY, workflow_id VARCHAR NOT NULL, user_id VARCHAR NOT NULL,"
        " role VARCHAR NOT NULL, invited_by VARCHAR, invited_at VARCHAR NOT NULL, accepted_at VARCHAR)")
    old.executemany("INSERT INTO workflow_shares VALUES (?,?,?,?,'host','2026-11-01T10:00:00+00:00',NULL)", [
        ("s1", WF, "host", "owner"), ("s2", WF, "alice", "editor")])
    old.commit()
    old.close()
    for _ in range(2):  # opened again, nothing is left to do
        store = CollabStore(path)
        assert {share.user_id: share.given_role for share in store.list_shares(WF)} == {"host": "owner", "alice": None}
        store.close()
    store = CollabStore(path)
    checker = PermissionChecker(store)
    assert checker.can_read(WF, "alice")
    checker.end_link_roles(WF)
    assert (checker.get_role(WF, "alice"), checker.get_role(WF, "host")) == (None, "owner")
    # An app from before the column goes on writing beside it.
    store.add_share(WorkflowShare(workflow_id=WF, user_id="dan", role="viewer"))
    checker.end_link_roles(WF)
    assert checker.get_role(WF, "dan") is None
    store.close()


# --- Versions ---------------------------------------------------------------


def test_a_guest_sees_the_versions_of_this_session_only(client: TestClient) -> None:
    host = Person(client, "Host")
    host.call("POST", SNAPSHOT, _workflow("taken-out-later"))
    alice = _guest(client, "Alice", host.link())
    host.call("POST", SNAPSHOT, _workflow("taken-out-later"))
    old = [
        alice.call("POST", VERSIONS, body).json()["id"]
        for body in ({"name": "Alice's"}, {"before_restore": True})
    ] + [host.call("POST", VERSIONS, {"name": "The host's"}).json()["id"]]
    assert len(alice.call("GET", VERSIONS).json()["versions"]) == 3
    host.stop()

    host.call("POST", SNAPSHOT, _workflow("none"))
    second = host.link()
    for role, name in (("viewer", "Bob"), ("editor", "Eve")):
        later = _guest(client, name, second if role == "viewer" else host.link("editor"))
        mine = host.call("POST", VERSIONS, {"name": f"For {name}"}).json()["id"]
        assert not {item["id"] for item in later.call("GET", VERSIONS).json()["versions"]} & set(old)
        assert later.call("GET", f"/api/collab/versions/{mine}").status_code == 200
        for version in old:
            path = f"/api/collab/versions/{version}"
            requests = [
                ("GET", path, None), ("PUT", path, {"name": "Theirs"}), ("POST", f"{path}/restore", {}), ("DELETE", path, None),
                ("GET", f"{path}/diff/{mine}", None), ("GET", f"/api/collab/versions/{mine}/diff/{version}", None),
            ]
            for method, url, body in requests:
                answer = later.call(method, url, body)
                assert (answer.status_code in (403, 404), "taken-out-later" in answer.text) == (True, False), (method, url)
    # The host has them all, whichever way they are asked for.
    for url in (VERSIONS, f"/api/workflow_versions?workflow_id={WF}"):
        assert set(old) <= {item["id"] for item in host.call("GET", url).json()["versions"]}
    assert "taken-out-later" in host.call("GET", f"/api/collab/versions/{old[0]}").text


def test_what_a_person_with_a_name_kept_between_two_sessions_is_in_neither(client: TestClient) -> None:
    host, carol = Person(client, "Host"), Person(client, "Carol")
    host.link()
    host.share(carol, "editor")
    host.call("POST", SNAPSHOT, _workflow("taken-out-later"))
    host.stop()
    between = carol.call("POST", VERSIONS, {"name": "Between"}).json()["id"]
    assert [item["id"] for item in carol.call("GET", VERSIONS).json()["versions"]] == [between]
    bob = _guest(client, "Bob", host.link())
    assert bob.call("GET", VERSIONS).json()["versions"] == []
    assert bob.call("GET", f"/api/collab/versions/{between}").status_code == 404


def test_a_version_of_an_older_app_is_in_no_session(client: TestClient) -> None:
    host = Person(client, "Host")
    store = app_state_from_app(client.app).collab_store
    old = versions.save_named(store, WF, {"nodes": [], "edges": []}, "From before", user_id=host.id, user_name="Host")
    bob = _guest(client, "Bob", host.link())
    assert bob.call("GET", VERSIONS).json()["versions"] == []
    assert bob.call("GET", f"/api/collab/versions/{old.id}").status_code == 404
    assert [item["id"] for item in host.call("GET", VERSIONS).json()["versions"]] == [old.id]


# --- Who may end a session --------------------------------------------------


def test_the_host_ends_a_session_that_was_opened_with_an_earlier_sign_in(client: TestClient) -> None:
    host = Person(client, "Host")
    invite = host.link()
    alice = _guest(client, "Alice", invite)
    with alice.socket() as ws:
        ws.receive_bytes()
        assert Person(client, "Host").stop() == {"ended": [WF]}
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                ws.receive_bytes()
    assert closed.value.code == 4410
    assert alice.join(invite).status_code == 403
    assert alice.join().status_code == 403


def test_the_host_ends_a_session_after_the_sign_in_has_run_out(client: TestClient) -> None:
    from bionodulo.collab.auth import create_token

    host = Person(client, "Host")
    invite = host.link()
    alice = _guest(client, "Alice", invite)
    expired = {"Authorization": f"Bearer {create_token(host.id, 'Host', expiry_hours=-1)}"}
    body = {"workflow_ids": [WF]}
    # On this computer only: under another name of the app a sign-in is asked for, and through the tunnel nobody ends it.
    assert client.post("/api/collab/rooms/end", headers=expired, json=body).status_code == 401
    assert client.post("/api/collab/rooms/end", headers=TUNNEL, json=body).status_code == 403
    assert alice.join(invite).status_code == 200
    for headers in ({}, expired):
        ended = client.post("/api/collab/rooms/end", headers={**THIS_COMPUTER, **headers}, json=body)
        assert (ended.status_code, ended.json()) == (200, {"ended": [WF]})
    assert alice.join(invite).status_code == 403


def test_a_guest_ends_nothing_also_when_not_through_the_tunnel(client: TestClient) -> None:
    host = Person(client, "Host")
    invite = host.link()
    alice = _guest(client, "Alice", invite)
    direct = {**THIS_COMPUTER, "Authorization": f"Bearer {alice.token}"}
    answer = client.post("/api/collab/rooms/end", headers=direct, json={"workflow_ids": [WF]})
    assert answer.json() == {"ended": []}
    assert alice.join(invite).status_code == 200


def test_a_guest_without_the_apps_own_tunnel_ends_no_session(client: TestClient) -> None:
    """Under an address of the operator's own a guest holds an ordinary sign-in.

    The editor of a guest of two rooms names the one joined first when it
    leaves: it knows its role in the last one only.
    """
    client.app.state.collab_tunnel_process = None  # type: ignore[attr-defined]
    host = Person(client, "Host")
    invites = {workflow_id: host.link(workflow_id=workflow_id) for workflow_id in (WF, "wf-2")}
    bob, removed = Person(client, "Bob"), Person(client, "Removed")
    for guest in (bob, removed):
        for workflow_id, invite in invites.items():
            assert guest.join(invite, workflow_id).status_code == 200
    share = next(item for item in host.call("GET", f"/api/collab/shares/{WF}").json()["shares"] if item["user_id"] == removed.id)
    assert host.call("DELETE", f"/api/collab/share/{share['id']}").json() == {"status": "revoked"}
    with bob.socket() as ws:
        for guest in (bob, removed):
            assert guest.stop(WF, "wf-2") == {"ended": []}
        for workflow_id, invite in invites.items():
            assert Person(client, "Next guest").join(invite, workflow_id).status_code == 200
        # The host's next sign-in has a new id and no role. It ends both, as before.
        assert Person(client, "Host").stop(WF, "wf-2") == {"ended": [WF, "wf-2"]}
        assert _close_code(ws) == 4410
    assert bob.join(invites[WF]).status_code == 403


def test_the_host_on_this_computer_ends_a_session_also_after_following_the_own_link(client: TestClient) -> None:
    host = Person(client, "Host")
    invite = host.link()
    again = Person(client, "Host")
    assert again.join(invite).json()["role"] == "editor"
    assert again.stop() == {"ended": []}
    again.headers = {**THIS_COMPUTER, **again.headers}
    assert again.stop() == {"ended": [WF]}


def test_the_other_window_of_the_host_is_not_told_that_the_host_ended_it(client: TestClient) -> None:
    host = Person(client, "Host")
    host.link()
    with host.socket() as ws:
        ws.receive_bytes()
        assert Person(client, "Host").stop() == {"ended": [WF]}
        assert [user["user_id"] for user in host.call("GET", "/api/collab/presence").json()["users"]] == [host.id]


# --- What somebody else took away -------------------------------------------


def _steps(*names: str) -> dict[str, Any]:
    return {"name": "Reads", "nodes": [{"id": name, "type": "note"} for name in names], "edges": []}


@pytest.fixture
def store(tmp_path: Path) -> Iterator[CollabStore]:
    opened = CollabStore(tmp_path / "collab.db")
    yield opened
    opened.close()


def _replaced(store: CollabStore, *names: str, after: float, by_others: bool) -> bool:
    kept = versions.keep_replaced(
        store, WF, _steps(*names), taken_by_others=by_others, now=NOW + timedelta(minutes=after))
    return kept is not None


def test_what_others_take_away_is_kept_before_the_ten_minutes_are_over(store: CollabStore) -> None:
    assert _replaced(store, "a", after=0, by_others=False)
    assert not _replaced(store, "a", "b", after=9, by_others=False)
    assert _replaced(store, "a", "b", after=9, by_others=True)
    # Step after step: what is lost is at most a minute of work.
    assert not _replaced(store, "a", after=9.9, by_others=True)
    assert _replaced(store, "a", after=10, by_others=True)
    documents = [versions.document_of(store.get_version(item.id).snapshot) for item in store.list_versions(WF)]
    assert [len(document["nodes"]) for document in documents] == [1, 2, 1]


def test_who_takes_steps_away_again_and_again_pushes_none_of_the_hosts_versions_out(store: CollabStore) -> None:
    for index in range(5):
        assert _replaced(store, f"own{index}", after=11 * index, by_others=False)
    for index in range(versions.AUTOMATIC_KEPT + 5):
        assert _replaced(store, f"s{index}", after=45 + index, by_others=True)
    listed = store.list_versions(WF)
    assert len([item for item in listed if item.before_others]) == versions.AUTOMATIC_KEPT
    assert len([item for item in listed if not item.before_others]) == 5


def test_the_editor_says_what_others_took_and_no_guest_sees_the_version(client: TestClient) -> None:
    host = Person(client, "Host")
    bob = _guest(client, "Bob", host.link())
    store = app_state_from_app(client.app).collab_store
    earlier = datetime.now(timezone.utc) - timedelta(minutes=5)
    versions.keep_replaced(store, WF, _steps("a"), now=earlier)
    body = {"workflow_id": WF, "definition": _steps("a", "b"), "kind": "replaced"}
    assert host.call("POST", "/api/workflow_versions", body).json()["version"] is None
    kept = host.call("POST", "/api/workflow_versions", {**body, "taken_by_others": True}).json()["version"]
    assert (kept["nodeCount"], kept["automatic"]) == (2, True)
    assert bob.call("GET", VERSIONS).json()["versions"] == []
    assert bob.call("GET", f"/api/collab/versions/{kept['id']}").status_code == 404
