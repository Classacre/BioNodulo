"""The role a host gives a guest during a shared session holds against the invite link.

The link says what everybody gets who opens it. Somebody the host lowered, or
let in again after a removal, keeps the role the host gave them, whichever link
of the workflow they open, until the host gives them another one. Who is in the
room when their role changes is connected again, a person who is removed is not.
"""

from __future__ import annotations

from typing import Any

import pycrdt
import pytest
from fastapi.testclient import TestClient

from bionodulo.api.app_state import app_state_from_app
from tests.collab.test_a_session_that_ended import (
    SNAPSHOT,
    SYNC_ANSWER,
    WF,
    Person,
    _close_code,
    _guest,
    _roles,
    _workflow,
)
from tests.collab.test_a_session_that_ended import client as client  # the fixture

ROLE_CHANGED = 4411
REMOVED = 4403


def _edit(node_id: str) -> bytes:
    """What an editor sends when a node was added."""
    doc = pycrdt.Doc()
    doc.get("nodes", type=pycrdt.Map)[node_id] = {"id": node_id}
    return pycrdt.create_update_message(doc.get_update())


def _state(ws: Any) -> pycrdt.Doc:
    """The room as this socket is served it. The room answers in order, so it has read what was sent before."""
    ws.send_bytes(pycrdt.create_sync_message(pycrdt.Doc()))
    while (message := ws.receive_bytes())[:2] != SYNC_ANSWER:
        pass
    doc = pycrdt.Doc()
    pycrdt.handle_sync_message(message[1:], doc)
    return doc


def _may_write(person: Person, node_id: str) -> tuple[bool, bool]:
    """Whether the room takes what this person writes: through the socket, and through the snapshot route."""
    with person.socket() as ws:
        ws.send_bytes(_edit(node_id))
        by_socket = node_id in _state(ws).get("nodes", type=pycrdt.Map)
    return by_socket, person.call("POST", SNAPSHOT, _workflow("typed")).status_code == 200


def _remove(host: Person, guest: Person) -> None:
    shares = host.call("GET", f"/api/collab/shares/{WF}").json()["shares"]
    share = next(item for item in shares if item["user_id"] == guest.id)
    assert host.call("DELETE", f"/api/collab/share/{share['id']}").json() == {"status": "revoked"}


def test_an_editor_made_viewer_is_a_viewer_when_the_old_link_is_opened_again(client: TestClient) -> None:
    host = Person(client, "Host")
    link = host.link()
    alice, bob = _guest(client, "Alice", link), _guest(client, "Bob", link)
    assert _may_write(alice, "before") == (True, True)
    host.share(alice, "viewer")

    assert alice.join(link).json()["role"] == "viewer"
    # Nor does another link of the same session.
    assert alice.join(host.link()).json()["role"] == "viewer"
    assert _roles(client)[alice.id] == "viewer"
    assert _may_write(alice, "after") == (False, False)
    # It is about this person: who else has the link gets what the link gives.
    assert bob.join(link).json()["role"] == "editor"
    assert _guest(client, "Carol", link).join().json()["role"] == "editor"
    # And about this workflow.
    assert alice.join(host.link(workflow_id="wf-2"), "wf-2").json()["role"] == "editor"


def test_the_role_stands_after_stop_and_a_new_link_until_the_host_gives_another(client: TestClient) -> None:
    host = Person(client, "Host")
    alice = _guest(client, "Alice", host.link())
    host.share(alice, "viewer")
    host.stop()
    assert alice.join().status_code == 403

    link = host.link()
    assert alice.join(link).json()["role"] == "viewer"
    assert _may_write(alice, "after") == (False, False)

    host.share(alice, "editor")
    assert alice.join(link).json()["role"] == "editor"
    assert _may_write(alice, "again") == (True, True)
    host.stop()
    assert alice.join(host.link()).json()["role"] == "editor"


def test_a_role_between_the_two_stands_as_well(client: TestClient) -> None:
    host = Person(client, "Host")
    link = host.link()
    alice = _guest(client, "Alice", link)
    host.share(alice, "viewer")
    host.share(alice, "commenter")
    assert alice.join(link).json()["role"] == "commenter"


def test_somebody_let_in_again_after_a_removal_has_the_role_the_host_gave(client: TestClient) -> None:
    host = Person(client, "Host")
    link = host.link()
    alice = _guest(client, "Alice", link)
    _remove(host, alice)
    assert alice.join(link).status_code == 403
    host.share(alice, "viewer")
    assert alice.join(link).json()["role"] == "viewer"


def test_a_lower_link_does_not_lift_what_the_host_said(client: TestClient) -> None:
    host = Person(client, "Host")
    alice = _guest(client, "Alice", host.link())
    host.share(alice, "commenter")
    assert alice.join(host.link("viewer")).json()["role"] == "commenter"
    host.stop()
    assert alice.join(host.link("viewer")).json()["role"] == "viewer"
    assert alice.join(host.link()).json()["role"] == "commenter"


def test_who_was_not_lowered_gets_the_role_of_the_link(client: TestClient) -> None:
    host = Person(client, "Host")
    viewers, editors = host.link("viewer"), host.link()
    # Came by a viewer link, and has an editor link now.
    dan = _guest(client, "Dan", viewers)
    assert dan.join().json()["role"] == "viewer"
    assert dan.join(editors).json()["role"] == "editor"
    # Was given a role by name before coming by a link, or the one they had already.
    erin = Person(client, "Erin")
    host.share(erin, "viewer")
    assert erin.join(editors).json()["role"] == "editor"
    finn = _guest(client, "Finn", viewers)
    host.share(finn, "viewer")
    assert finn.join(editors).json()["role"] == "editor"


@pytest.mark.parametrize(("first", "then"), [("editor", "viewer"), ("viewer", "editor")])
def test_a_change_of_role_has_the_person_connect_again(client: TestClient, first: str, then: str) -> None:
    host = Person(client, "Host")
    link = host.link(first)
    alice, bob = _guest(client, "Alice", link), _guest(client, "Bob", link)
    with alice.socket("page") as ws, bob.socket() as other:
        _state(ws)
        host.share(alice, then)
        assert _close_code(ws) == ROLE_CHANGED
        _state(other)
        assert alice.socket_closes_with() is None
    assert _may_write(alice, "with-the-new-role") == (then == "editor", then == "editor")


def test_an_editor_link_has_a_viewer_in_the_room_connect_again(client: TestClient) -> None:
    host = Person(client, "Host")
    viewers, editors = host.link("viewer"), host.link()
    alice = _guest(client, "Alice", viewers)
    with alice.socket() as ws:
        _state(ws)
        # The same link again changes nothing, and closes nothing.
        assert alice.join(viewers).json()["role"] == "viewer"
        _state(ws)
        assert alice.join(editors).json()["role"] == "editor"
        assert _close_code(ws) == ROLE_CHANGED
    assert _may_write(alice, "raised") == (True, True)


def test_an_editor_link_opened_by_a_lowered_guest_in_the_room_closes_nothing(client: TestClient) -> None:
    host = Person(client, "Host")
    link = host.link()
    alice = _guest(client, "Alice", link)
    host.share(alice, "viewer")
    with alice.socket() as ws:
        assert alice.join(link).json()["role"] == "viewer"
        _state(ws)


def test_a_removed_person_is_told_so_and_stays_out(client: TestClient) -> None:
    host = Person(client, "Host")
    link = host.link()
    alice = _guest(client, "Alice", link)
    with alice.socket() as ws:
        _state(ws)
        _remove(host, alice)
        assert _close_code(ws) == REMOVED
    assert alice.socket_closes_with() == REMOVED
    assert app_state_from_app(client.app).presence_manager.users(WF) == []
