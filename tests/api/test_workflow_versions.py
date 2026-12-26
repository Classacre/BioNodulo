"""Versions of the workflows kept on this computer: the rule, the routes, and who reaches them."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.collab.models import CollabStore
from bionodulo.workflow import versions

WF = "wf-1"
NOW = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
TUNNEL = "https://quiet-river.trycloudflare.com"


def steps(*names: str) -> dict[str, Any]:
    return {"name": "Reads", "nodes": [{"id": name, "type": "note", "position": [0, 0]} for name in names], "edges": []}


@pytest.fixture
def store(tmp_path: Path) -> Iterator[CollabStore]:
    opened = CollabStore(tmp_path / "collab.db")
    yield opened
    opened.close()


def _held(store: CollabStore, workflow_id: str = WF) -> list[str]:
    documents = [versions.document_of(store.get_version(item.id).snapshot) for item in store.list_versions(workflow_id)]
    return ["+".join(node["id"] for node in document["nodes"]) for document in documents]


# --- The rule ---------------------------------------------------------------


def test_a_replaced_state_is_kept_at_most_every_ten_minutes(store: CollabStore) -> None:
    def replaced(name: str, minutes: float) -> bool:
        return versions.keep_replaced(store, WF, steps(name), now=NOW + timedelta(minutes=minutes)) is not None

    assert replaced("a", 0)
    assert not replaced("b", 1)
    assert not replaced("c", 9.9)
    assert replaced("d", 10)
    # Another workflow has a rule of its own.
    assert versions.keep_replaced(store, "wf-2", steps("x"), now=NOW + timedelta(minutes=11)) is not None
    assert _held(store) == ["d", "a"]


def test_a_version_with_a_name_counts_for_the_ten_minutes(store: CollabStore) -> None:
    versions.save_named(store, WF, steps("a"), "Mine", now=NOW)
    assert versions.keep_replaced(store, WF, steps("a"), now=NOW + timedelta(minutes=5)) is None
    assert versions.next_due(store, WF, NOW + timedelta(minutes=4)) == timedelta(minutes=6)


def test_a_clock_that_was_set_back_holds_nothing_up(store: CollabStore) -> None:
    versions.keep_replaced(store, WF, steps("a"), now=NOW + timedelta(days=30))
    assert versions.keep_replaced(store, WF, steps("b"), now=NOW) is not None


def test_a_workflow_does_not_begin_with_its_empty_state(store: CollabStore) -> None:
    assert versions.keep_replaced(store, WF, steps(), now=NOW) is None
    assert versions.keep_replaced(store, WF, steps("a"), now=NOW) is not None
    # Emptied later it is a state like any other.
    assert versions.keep_replaced(store, WF, steps(), now=NOW + timedelta(minutes=11)) is not None


def test_a_restore_always_keeps_the_state_before_it(store: CollabStore) -> None:
    for minute in range(3):
        versions.keep_before_restore(store, WF, steps(f"s{minute}"), now=NOW + timedelta(minutes=minute))
    assert _held(store) == ["s2", "s1", "s0"]


def test_the_newest_fifty_stay_and_every_one_with_a_name(store: CollabStore) -> None:
    first = versions.keep_replaced(store, WF, steps("first"), now=NOW - timedelta(days=9))
    assert first is not None
    versions.rename(store, first, "Kept for good")
    versions.save_named(store, WF, steps("named"), "Named", now=NOW - timedelta(days=8))
    for index in range(versions.AUTOMATIC_KEPT + 3):
        assert versions.keep_replaced(store, WF, steps(f"s{index}"), now=NOW + timedelta(minutes=11 * index)) is not None
    versions.keep_replaced(store, "wf-2", steps("other"), now=NOW)

    listed = store.list_versions(WF)
    assert len([item for item in listed if item.name is None]) == versions.AUTOMATIC_KEPT
    assert _held(store)[0] == f"s{versions.AUTOMATIC_KEPT + 2}"
    assert [(item.name, item.auto_save) for item in listed[-2:]] == [("Named", False), ("Kept for good", True)]
    assert len(store.list_versions("wf-2")) == 1


def test_a_hundred_names_at_most(store: CollabStore) -> None:
    unnamed = versions.keep_replaced(store, WF, steps("a"), now=NOW)
    assert unnamed is not None
    for index in range(versions.NAMED_KEPT):
        versions.save_named(store, WF, steps("a"), f"Version {index}", now=NOW)
    with pytest.raises(versions.TooManyNamedVersions):
        versions.save_named(store, WF, steps("a"), "One more", now=NOW)
    with pytest.raises(versions.TooManyNamedVersions):
        versions.rename(store, unnamed, "One more")
    named = next(item for item in store.list_versions(WF) if item.name)
    assert versions.rename(store, named, "Another word").name == "Another word"
    store.delete_version(named.id)
    assert versions.save_named(store, WF, steps("a"), "There is room again", now=NOW)


def test_a_version_says_when_the_workflow_was_like_that(store: CollabStore) -> None:
    before = versions.keep_replaced(store, WF, steps("a"), saved_at="2026-12-01T08:30:00.5Z", now=NOW)
    assert before is not None
    assert before.created_at == "2026-12-01T08:30:00.500000+00:00"
    # Nobody can have saved it later than now, and a text that is no time says nothing.
    for said in ("2027-01-01T00:00:00Z", "yesterday", None):
        kept = versions.keep_before_restore(store, WF, steps("b"), saved_at=said, now=NOW)
        assert kept.created_at == "2026-12-26T10:00:00.000000+00:00"
    assert store.list_versions(WF)[-1].id == before.id


# --- What was there before --------------------------------------------------


def test_the_versions_of_an_older_app_stay_and_are_listed(tmp_path: Path) -> None:
    path = tmp_path / "collab.db"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE workflow_versions (id VARCHAR NOT NULL PRIMARY KEY, workflow_id VARCHAR NOT NULL, user_id VARCHAR NOT NULL,"
        " user_name VARCHAR, snapshot BLOB NOT NULL, name VARCHAR, auto_save BOOLEAN NOT NULL, node_count INTEGER NOT NULL,"
        " edge_count INTEGER NOT NULL, created_at VARCHAR NOT NULL)")
    snapshot = (b'{"meta": {"id": "wf-1", "name": "Shared", "parameters": [{"name": "p"}]}, "nodes": {"a": {"id": "a"}},'
                b' "edges": {}, "groups": {"g": {"id": "g"}}, "comments": {}, "viewport": {"x": 0}}')
    row = ("v1", WF, "u1", "Ada", snapshot, "From the session", 0, 1, 0, "2026-11-01T10:00:00.123456+00:00")
    old.execute("INSERT INTO workflow_versions VALUES (?,?,?,?,?,?,?,?,?,?)", row)
    old.commit()
    old.close()

    for _ in range(2):  # opened again, nothing is left to do
        store = CollabStore(path)
        [listed] = store.list_versions(WF)
        assert (listed.name, listed.user_name, listed.kept_at) == ("From the session", "Ada", listed.created_at)
        document = versions.document_of(store.get_version("v1").snapshot)
        assert document["nodes"] == [{"id": "a"}]
        assert document["edges"] == []
        assert document["name"] == "Shared"
        assert document["parameters"] == [{"name": "p"}]
        assert document["groups"] == {"g": {"id": "g"}}
        store.close()
    after = sqlite3.connect(path)
    assert after.execute("SELECT id, workflow_id, user_id, user_name, snapshot, name, auto_save, node_count, edge_count, created_at"
                         " FROM workflow_versions").fetchall() == [row]
    # An app from before the column goes on writing beside it.
    after.execute("INSERT INTO workflow_versions (id, workflow_id, user_id, snapshot, auto_save, node_count, edge_count, created_at)"
                  " VALUES ('v2', 'wf-1', 'u1', '{}', 1, 0, 0, '2026-12-26T09:55:00+00:00')")
    after.commit()
    after.close()
    store = CollabStore(path)
    # Those of a session hold nothing up here: they are the session's.
    assert versions.next_due(store, WF, NOW) == timedelta()
    assert versions.keep_replaced(store, WF, steps("b"), now=NOW) is not None
    store.close()


# --- The routes -------------------------------------------------------------


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    import bionodulo.collab.auth as auth
    import server

    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_PROXY_SECRET", "BIONODULO_COLLAB_OPEN_ROOMS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-workflow-versions-32-bytes")
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)
    with TestClient(server.create_app()) as test_client:
        yield test_client


def _keep(client: TestClient, definition: dict[str, Any], kind: str = "replaced", **more: Any) -> Any:
    response = client.post("/api/workflow_versions", json={"workflow_id": WF, "definition": definition, "kind": kind, **more})
    assert response.status_code == 200, response.text
    return response.json()


def _list(client: TestClient, workflow_id: str = WF) -> list[dict[str, Any]]:
    response = client.get("/api/workflow_versions", params={"workflow_id": workflow_id})
    assert response.status_code == 200, response.text
    listed: list[dict[str, Any]] = response.json()["versions"]
    return listed


def test_versions_are_kept_listed_read_named_and_deleted(client: TestClient) -> None:
    from bionodulo.contract.cloud_api import WorkflowVersion, WorkflowVersionContent

    document = {**steps("a", "b"), "parameters": [{"name": "p", "type": "INT", "value": 3}], "comments": [{"id": "c"}]}
    first = _keep(client, document, saved_at="2026-12-01T08:00:00Z", saved_by="Ada")
    assert first["version"]["savedBy"] == "Ada"
    assert 590 < first["next_in"] <= 600
    assert _keep(client, steps("c")) == {"version": None, "next_in": pytest.approx(600, abs=10)}
    named = _keep(client, steps("c"), "named", name="  Before the review ")["version"]
    assert _keep(client, steps("d"), "before_restore")["version"]["automatic"] is True

    listed = _list(client)
    assert [(item["name"], item["automatic"], item["nodeCount"], item["savedBy"]) for item in listed] == [
        (None, True, 1, None), ("Before the review", False, 1, None), (None, True, 2, "Ada")]
    # The shape is the website's: the editor reads both lists the same way.
    for item in listed:
        WorkflowVersion.model_validate(item)
    read = client.get(f"/api/workflow_versions/{listed[-1]['id']}").json()
    assert read["definition"] == document
    WorkflowVersionContent.model_validate(read)

    renamed = client.put(f"/api/workflow_versions/{named['id']}", json={"name": "After it"})
    assert renamed.json() == {**named, "name": "After it"}
    assert client.delete(f"/api/workflow_versions/{named['id']}").status_code == 204
    assert client.delete(f"/api/workflow_versions/{named['id']}").status_code == 404
    assert client.get(f"/api/workflow_versions/{named['id']}").status_code == 404
    assert client.put(f"/api/workflow_versions/{named['id']}", json={"name": "Gone"}).status_code == 404
    assert len(_list(client)) == 2


def test_an_id_that_a_file_brought_is_found_whatever_is_in_it(client: TestClient) -> None:
    strange = "my reads/2026 & more?#%"
    body = {"workflow_id": strange, "definition": steps("a"), "kind": "replaced"}
    assert client.post("/api/workflow_versions", json=body).status_code == 200
    assert len(_list(client, strange)) == 1
    _keep(client, steps("mine"))
    assert client.delete("/api/workflow_versions", params={"workflow_id": strange}).status_code == 204
    assert _list(client, strange) == []
    assert len(_list(client)) == 1


@pytest.mark.parametrize("more", [
    {"kind": "named"}, {"kind": "named", "name": "  "}, {"kind": "named", "name": "x" * 121}, {"kind": "replaced", "name": "Mine"},
    {"kind": "sometimes"}, {"kind": "replaced", "workflow_id": ""}, {"kind": "replaced", "definition": []},
])
def test_a_request_that_says_nothing_clear_is_refused(client: TestClient, more: dict[str, Any]) -> None:
    body = {"workflow_id": WF, "definition": steps("a"), **more}
    assert client.post("/api/workflow_versions", json=body).status_code == 422
    assert _list(client) == []


def test_too_many_names_is_said(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(versions, "NAMED_KEPT", 1)
    unnamed = _keep(client, steps("a"))["version"]
    _keep(client, steps("a"), "named", name="One")
    body = {"workflow_id": WF, "definition": steps("a"), "kind": "named", "name": "Two"}
    refused = client.post("/api/workflow_versions", json=body)
    assert (refused.status_code, "at most 1" in refused.json()["detail"]) == (422, True)
    assert client.put(f"/api/workflow_versions/{unnamed['id']}", json={"name": "Two"}).status_code == 422


# --- With a session open ----------------------------------------------------


def _bearer(client: TestClient, name: str, **more: Any) -> dict[str, str]:
    token = client.post("/api/auth/token", json={"name": name, **more}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_one_list_for_the_workflow_and_its_session(client: TestClient) -> None:
    owner = _bearer(client, "Owner")
    assert client.post("/api/collab/rooms", headers=owner, json={"workflow_id": WF}).status_code == 200
    _keep(client, steps("a"), "named", name="Before the session", saved_by="Owner")
    client.post(f"/api/collab/workflows/{WF}/snapshot", headers=owner, json={"workflow": steps("a", "b")})
    url = f"/api/collab/workflows/{WF}/versions"
    shared = client.post(url, headers=owner, json={"name": "In the session"}).json()
    kept = client.post(url, headers=owner, json={"before_restore": True}).json()
    assert (kept["name"], kept["auto_save"]) == (None, True)

    assert [item["name"] for item in _list(client)] == [None, "In the session", "Before the session"]
    listed = client.get(url, headers=owner).json()["versions"]
    assert [item["name"] for item in listed] == [None, "In the session", "Before the session"]
    own = listed[-1]["id"]
    # Read, whichever way it was made, it is a workflow document.
    for version_id, nodes in ((own, 1), (shared["id"], 2)):
        for route in (f"/api/workflow_versions/{version_id}", f"/api/collab/versions/{version_id}"):
            document = client.get(route, headers=owner).json()["definition"]
            assert len(document["nodes"]) == nodes
            assert document["name"] == "Reads"
    # A guest whose app is older compares on the server, and gets the snapshot back.
    difference = client.get(f"/api/collab/versions/{own}/diff/{shared['id']}", headers=owner).json()
    assert (difference["nodes"]["added"], difference["nodes"]["common"]) == (["b"], ["a"])
    assert client.post(f"/api/collab/versions/{own}/restore", headers=owner).json()["snapshot"]["nodes"] == steps("a")["nodes"]
    renamed = client.put(f"/api/collab/versions/{shared['id']}", headers=owner, json={"name": "Another word"})
    assert renamed.json()["name"] == "Another word"


def _share(client: TestClient, owner: dict[str, str], person: dict[str, str], role: str) -> None:
    client.post("/api/collab/rooms", headers=owner, json={"workflow_id": WF})
    user_id = client.get("/api/auth/me", headers=person).json()["user_id"]
    share = {"workflow_id": WF, "user_id": user_id, "role": role}
    assert client.post("/api/collab/share", headers=owner, json=share).status_code == 200


def test_the_versions_of_the_host_are_nobody_elses(client: TestClient) -> None:
    owner, editor = _bearer(client, "Owner"), _bearer(client, "Editor")
    secret = {**steps("a"), "nodes": [{"id": "a", "type": "x", "position": [0, 0], "params": {"password": "taken-out-before-sharing"}}]}
    private = [_keep(client, secret)["version"]["id"], _keep(client, secret, "named", name="Before sharing")["version"]["id"]]
    _share(client, owner, editor, "editor")
    url = f"/api/collab/workflows/{WF}/versions"
    client.post(f"/api/collab/workflows/{WF}/snapshot", headers=owner, json={"workflow": steps("a")})
    shared = client.post(url, headers=owner, json={"name": "In the session"}).json()["id"]

    listed = client.get(url, headers=editor)
    assert [item["id"] for item in listed.json()["versions"]] == [shared]
    assert len(client.get(url, headers=owner).json()["versions"]) == 3
    for version in private:
        path = f"/api/collab/versions/{version}"
        for method, route, body in [
            ("GET", path, None), ("PUT", path, {"name": "Theirs"}), ("DELETE", path, None), ("POST", f"{path}/restore", {}),
            ("GET", f"{path}/diff/{shared}", None), ("GET", f"/api/collab/versions/{shared}/diff/{version}", None),
        ]:
            response = client.request(method, route, headers=editor, json=body)
            assert (response.status_code, "taken-out" in response.text) == (404, False), (method, route)
        assert client.get(path, headers=owner).status_code == 200

    # Nor do they go when somebody in the session restores again and again.
    for _ in range(versions.AUTOMATIC_KEPT + 5):
        assert client.post(url, headers=editor, json={"before_restore": True}).status_code == 201
    listed_here = [item["id"] for item in _list(client)]
    assert set(private) <= set(listed_here)
    assert len(listed_here) == versions.AUTOMATIC_KEPT + 3


def test_who_only_views_the_session_reads_a_version_and_changes_none(client: TestClient) -> None:
    owner, viewer, stranger = (_bearer(client, name) for name in ("Owner", "Viewer", "Stranger"))
    _share(client, owner, viewer, "viewer")
    client.post(f"/api/collab/workflows/{WF}/snapshot", headers=owner, json={"workflow": steps("a")})
    version = client.post(f"/api/collab/workflows/{WF}/versions", headers=owner, json={"name": "Mine"}).json()["id"]

    path = f"/api/collab/versions/{version}"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=stranger).status_code == 403
    assert client.get(path, headers=viewer).json()["definition"]["nodes"] == steps("a")["nodes"]
    for person in (viewer, stranger):
        assert client.put(path, headers=person, json={"name": "Theirs"}).status_code == 403
        url = f"/api/collab/workflows/{WF}/versions"
        assert client.post(url, headers=person, json={"before_restore": True}).status_code == 403
    assert [item["name"] for item in _list(client)] == ["Mine"]


def test_the_routes_of_this_computer_ask_for_the_host_while_a_session_is_open(client: TestClient) -> None:
    owner = _bearer(client, "Owner")
    version = _keep(client, steps("a"))["version"]["id"]
    assert client.post("/api/settings", json={"settings": {"bionodulo.collab.enabled": True}}).status_code == 200
    requests = [
        ("GET", f"/api/workflow_versions?workflow_id={WF}", None),
        ("POST", "/api/workflow_versions", {"workflow_id": WF, "definition": steps("b"), "kind": "before_restore"}),
        ("DELETE", f"/api/workflow_versions?workflow_id={WF}", None),
        ("GET", f"/api/workflow_versions/{version}", None),
        ("PUT", f"/api/workflow_versions/{version}", {"name": "Theirs"}),
        ("DELETE", f"/api/workflow_versions/{version}", None),
    ]
    for method, url, body in requests:
        assert client.request(method, url, json=body).status_code == 401, (method, url)
    assert client.get(requests[0][1], headers=owner).status_code == 200


class _LiveTunnel:
    """Stands in for the running cloudflared the app started."""

    returncode: int | None = None

    def terminate(self) -> None:
        self.returncode = 0

    async def wait(self) -> int:
        return 0


def test_a_guest_of_the_tunnel_reaches_none_of_them(client: TestClient) -> None:
    version = _keep(client, steps("a"))["version"]["id"]
    state = client.app.state  # type: ignore[attr-defined]
    state.collab_tunnel_process = _LiveTunnel()
    state.collab_tunnel_provider = "cloudflare"
    state.collab_tunnel_url = TUNNEL
    guest = {"cf-connecting-ip": "203.0.113.7", "host": TUNNEL.removeprefix("https://")}
    for method, url in [("GET", f"/api/workflow_versions?workflow_id={WF}"), ("GET", f"/api/workflow_versions/{version}"),
                        ("DELETE", f"/api/workflow_versions/{version}"), ("POST", "/api/workflow_versions")]:
        assert client.request(method, url, headers=guest).status_code == 403, (method, url)
    assert len(_list(client)) == 1


def test_the_shared_editor_answers_none_of_them(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import server

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_PROXY_SECRET", "versions-secret")
    with TestClient(server.create_app()) as shared:
        secret = {"X-Bionodulo-Session": "versions-secret"}
        assert shared.get("/api/health", headers=secret).status_code == 200
        response = shared.get("/api/workflow_versions", params={"workflow_id": WF}, headers=secret)
        assert response.status_code in (403, 404)
    assert not (tmp_path / "collab.db").exists()
