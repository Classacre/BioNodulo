"""The audit log of the workflows kept on this computer: what is written, what is read, and by whom."""

from __future__ import annotations

import json
import sqlite3
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from bionodulo.ai.tools import ALLOW_CODE_TOOLS_SETTING
from bionodulo.collab import audit

TUNNEL = "https://quiet-river.trycloudflare.com"
URL = "/api/workflow_audit"
CHANGES: dict[str, Any] = {
    "added": [{"id": "qc", "type": "fastqc", "title": "Before trimming"}], "removed": [],
    "changed": [{"id": "align", "type": "bwa_mem", "params": ["threads"], "state": True}],
    "linksAdded": 1, "linksRemoved": 0, "moved": 2, "renamed": True,
}


@pytest.fixture
def workflow_id() -> str:
    # Rooms live in a process-wide cache, so each test gets a room of its own.
    return f"wf-audit-{uuid4().hex}"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    import bionodulo.collab.auth as auth
    import server

    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_PROXY_SECRET", "BIONODULO_COLLAB_OPEN_ROOMS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-the-workflow-audit-32b")
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)
    with TestClient(server.create_app()) as test_client:
        yield test_client


def _add(client: TestClient, workflow_id: str, action: str = "update", headers: dict[str, str] | None = None, **more: Any) -> None:
    response = client.post(URL, headers=headers, json={"workflow_id": workflow_id, "action": action, **more})
    assert response.status_code == 204, response.text


def _list(client: TestClient, workflow_id: str, headers: dict[str, str] | None = None, **query: Any) -> dict[str, Any]:
    response = client.get(URL, headers=headers, params={"workflow_id": workflow_id, **query})
    assert response.status_code == 200, response.text
    answer: dict[str, Any] = response.json()
    return answer


def _bearer(client: TestClient, name: str) -> dict[str, str]:
    token = client.post("/api/auth/token", json={"name": name}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_an_entry_says_who_did_what_in_the_shape_of_the_website(client: TestClient, workflow_id: str) -> None:
    _add(client, workflow_id, changes=CHANGES, person="Mika")
    _add(client, workflow_id, changes=CHANGES, person="Mika", assistant=True)
    _add(client, workflow_id, changes=CHANGES, person="Mika", by_others=True)
    _add(client, workflow_id, "version_save")
    _add(client, "another", changes=CHANGES)

    answer = _list(client, workflow_id)
    assert answer["next"] is None
    entries = answer["entries"]
    assert set(entries[0]) == {"id", "at", "action", "person", "mine", "app", "assistant", "changes", "runId", "notes"}
    assert [(e["action"], e["person"], e["mine"], e["assistant"], e["app"]) for e in entries] == [
        ("version_save", None, True, False, None),
        # Somebody else in the session, whoever this computer belongs to.
        ("update", None, False, False, None),
        ("update", "Mika", True, True, None),
        ("update", "Mika", True, False, None),
    ]
    assert [e["changes"] for e in entries] == [None, CHANGES, CHANGES, CHANGES]
    assert [e["assistant"] for e in _list(client, workflow_id, assistant=True)["entries"]] == [True]


def test_older_entries_come_page_by_page(client: TestClient, workflow_id: str) -> None:
    for step in range(5):
        _add(client, workflow_id, changes={**CHANGES, "moved": step})
    seen, before = [], None
    for _ in range(3):
        page = _list(client, workflow_id, limit=2, **({"before": before} if before else {}))
        seen.append([entry["changes"]["moved"] for entry in page["entries"]])
        before = page["next"]
    assert (seen, before) == ([[4, 3], [2, 1], [0]], None)
    # A page that ends with the last entry is the last.
    assert _list(client, workflow_id, limit=5)["next"] is None


@pytest.mark.parametrize("changes", [
    {**CHANGES, "changed": [{"id": "db", "type": "database", "params": ["password"], "values": ["hunter2"]}]},
    {**CHANGES, "note": "hunter2"},
    {**CHANGES, "added": CHANGES["added"] * 41},
    {**CHANGES, "added": [{"id": "a", "type": "x", "title": "t" * 81}]},
    {**CHANGES, "moved": -1},
])
def test_what_could_hold_a_value_or_has_no_end_is_refused(client: TestClient, workflow_id: str, changes: dict[str, Any]) -> None:
    response = client.post(URL, json={"workflow_id": workflow_id, "action": "update", "changes": changes})
    assert response.status_code == 422
    assert _list(client, workflow_id)["entries"] == []


def test_the_newest_of_each_person_stay(client: TestClient, workflow_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audit, "KEPT", 3)
    _add(client, workflow_id, person="Mika", changes={**CHANGES, "moved": 100})
    _add(client, "another", changes=CHANGES)
    # Others in a session push out their own only.
    for step in range(5):
        _add(client, workflow_id, by_others=True, changes={**CHANGES, "moved": step})
    assert [entry["changes"]["moved"] for entry in _list(client, workflow_id)["entries"]] == [4, 3, 2, 100]
    assert len(_list(client, "another")["entries"]) == 1


def test_a_workflow_that_is_removed_is_forgotten(client: TestClient) -> None:
    strange = "my reads/2026 & more?#%"
    _add(client, strange)
    _add(client, "kept")
    assert client.delete(URL, params={"workflow_id": strange}).status_code == 204
    assert _list(client, strange)["entries"] == []
    assert len(_list(client, "kept")["entries"]) == 1


def test_a_workflow_that_is_opened_again_is_not_created_again(client: TestClient, workflow_id: str) -> None:
    _add(client, workflow_id, "create", changes=CHANGES)
    _add(client, workflow_id, changes=CHANGES)
    # The editor takes it for a new one: opened from an earlier run, or from a file, after its tab was closed.
    _add(client, workflow_id, "create", changes=CHANGES)
    _add(client, "another", "create", changes=CHANGES)
    assert [entry["action"] for entry in _list(client, workflow_id)["entries"]] == ["update", "create"]
    assert [entry["action"] for entry in _list(client, "another")["entries"]] == ["create"]
    # Once it is removed for good it can begin anew.
    assert client.delete(URL, params={"workflow_id": workflow_id}).status_code == 204
    _add(client, workflow_id, "create", changes=CHANGES)
    assert [entry["action"] for entry in _list(client, workflow_id)["entries"]] == ["create"]


def test_a_run_that_starts_is_in_the_log(client: TestClient, workflow_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    async def submit(**_run: Any) -> None:
        return None

    monkeypatch.setattr(client.app.state.run_queue, "submit", submit)  # type: ignore[attr-defined]
    workflow = {"id": workflow_id, "nodes": [], "edges": []}
    first = client.post("/api/runs", json={"workflow": workflow}).json()["run_id"]
    second = client.post("/api/runs", json={"workflow": workflow}, headers={"User-Agent": "Mozilla/5.0 BioNodulo-MCP"}).json()["run_id"]
    # A preview starts nothing, and a workflow without an id has no log.
    client.post("/api/runs", json={"workflow": workflow, "dry_run": True})
    client.post("/api/runs", json={"workflow": {"nodes": [], "edges": []}})
    assert [(e["action"], e["runId"], e["assistant"], e["app"], e["changes"]) for e in _list(client, workflow_id)["entries"]] == [
        ("run_submit", second, True, "AI app", None), ("run_submit", first, False, None, None)]

    # A log that cannot be written or opened does not take the run back.
    logger = client.app.state.audit_logger  # type: ignore[attr-defined]

    def broken(*_args: Any) -> Any:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(logger, "_conn", broken)
    assert client.post("/api/runs", json={"workflow": workflow}).status_code == 200
    monkeypatch.setattr(logger, "write", broken)
    assert client.post("/api/runs", json={"workflow": workflow}).status_code == 200


@pytest.fixture
def started(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """The app with a real queue that takes runs and works none of them."""
    async def no_worker() -> None:
        return None

    monkeypatch.setattr(client.app.state.run_queue, "_ensure_worker", no_worker)  # type: ignore[attr-defined]
    return client


def test_a_run_that_is_repeated_is_in_the_log(started: TestClient, workflow_id: str) -> None:
    first = started.post("/api/runs", json={"workflow": {"id": workflow_id, "nodes": [], "edges": []}}).json()["run_id"]
    again = started.post(f"/api/runs/{first}/retry").json()["run_id"]
    by_program = started.post(f"/api/runs/{first}/retry", headers={"User-Agent": "BioNodulo-MCP"}).json()["run_id"]
    assert [(e["action"], e["runId"], e["mine"], e["assistant"], e["app"]) for e in _list(started, workflow_id)["entries"]] == [
        ("run_submit", by_program, True, True, "AI app"), ("run_submit", again, True, False, None), ("run_submit", first, True, False, None)]


def test_a_run_the_assistant_starts_is_marked_as_its(
    started: TestClient, workflow_id: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    queue = started.app.state.run_queue  # type: ignore[attr-defined]

    def queued() -> list[str]:
        return [run["run_id"] for run in queue.queue_state()["pending"]]

    calls = [lambda: ("run_workflow", {}), lambda: ("retry_run", {"run_id": queued()[0]})]

    async def model(**_request: Any) -> SimpleNamespace:
        name, arguments = calls.pop(0)() if calls else ("", {})
        call = SimpleNamespace(id=name, type="function", function=SimpleNamespace(name=name, arguments=json.dumps(arguments)))
        message = SimpleNamespace(content="" if name else "Both are in the queue.", tool_calls=[call] if name else [])
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=model))
    settings = {"bionodulo.llm.provider": "custom", ALLOW_CODE_TOOLS_SETTING: True}
    assert started.post("/api/settings", json={"settings": settings}).status_code == 200
    workflow = {"id": workflow_id, "name": "Mine", "nodes": [], "edges": []}
    answer = started.post("/api/ai/chat/stream", json={"message": "Run it, and once more", "workflow": workflow})
    runs = queued()
    assert len(runs) == 2, answer.text
    assert [(e["action"], e["runId"], e["app"]) for e in _list(started, workflow_id, assistant=True)["entries"]] == [
        ("run_submit", runs[1], None), ("run_submit", runs[0], None)]


def test_a_run_a_trigger_starts_names_nobody(started: TestClient, workflow_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.nodes.builtin.workflow_enhancement import WorkflowTriggerNode

    due = {"trigger_file": "", "workflow": {"id": workflow_id, "nodes": [], "edges": []}, "next_due_at": "2027-01-01T00:00:00Z"}
    monkeypatch.setattr(WorkflowTriggerNode, "due_schedule_triggers", lambda *_args, **_kw: [due])
    monkeypatch.setattr(WorkflowTriggerNode, "is_confirmed", lambda *_args: True)
    answer = started.post("/api/workflow_triggers/evaluate", json={"submit_runs": True}).json()
    assert answer["submitted_run_count"] == 1, answer
    (entry,) = _list(started, workflow_id)["entries"]
    assert (entry["runId"], entry["person"], entry["mine"], entry["assistant"], entry["trigger"]) == (
        answer["submitted_runs"][0]["run_id"], None, False, False, True)


def test_what_else_there_is_to_know_comes_back_as_notes(client: TestClient, workflow_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    async def submit(**_run: Any) -> None:
        return None

    monkeypatch.setattr(client.app.state.run_queue, "submit", submit)  # type: ignore[attr-defined]
    _add(client, workflow_id, "create", changes=CHANGES)
    _add(client, workflow_id, changes=CHANGES, notes=["others", "converted"])
    # A mark a newer editor may send is passed over: the run starts.
    run = {"workflow": {"id": workflow_id, "nodes": [], "edges": []}, "audit": {"sheet": True, "later": True}}
    assert client.post("/api/runs", json=run).status_code == 200
    assert [(e["action"], e["notes"]) for e in _list(client, workflow_id)["entries"]] == [
        ("run_submit", ["sheet"]), ("update", ["others", "converted"]), ("create", [])]
    assert client.post(URL, json={"workflow_id": workflow_id, "action": "update", "notes": ["hunter2"]}).status_code == 422


def test_a_guest_reads_what_belongs_to_the_session_and_nothing_from_before(client: TestClient, workflow_id: str) -> None:
    before = {**CHANGES, "added": [{"id": "x", "type": "note", "title": "Patient 14, taken out before sharing"}]}
    _add(client, workflow_id, person="Host", changes=before)
    host, guest = _bearer(client, "Host"), _bearer(client, "Guest")
    assert client.post("/api/settings", json={"settings": {"bionodulo.collab.enabled": True}}).status_code == 200
    invite = client.post("/api/collab/rooms", headers=host, json={"workflow_id": workflow_id}).json()["invite_token"]
    joined = client.post("/api/collab/rooms/join", headers=guest, json={"workflow_id": workflow_id, "invite_token": invite})
    assert joined.status_code == 200, joined.text
    _add(client, workflow_id, headers=host, person="Host", changes=CHANGES)
    _add(client, workflow_id, headers=host, by_others=True, changes=CHANGES)
    room = f"/api/collab/workflows/{workflow_id}"
    assert client.post(f"{room}/versions", headers=guest, json={"name": "Mine"}).status_code == 201

    seen = client.get(f"{room}/audit", headers=guest)
    assert [(e["action"], e["user_name"]) for e in seen.json()["entries"]] == [
        ("version_save", "Guest"), ("update", ""), ("update", "Host")]
    exported = client.get(f"{room}/audit/export", headers=guest)
    assert "Patient 14" not in seen.text + exported.text
    # The host has the whole log, here and in the room; what a guest did is not the host's.
    listed = _list(client, workflow_id, headers=host)["entries"]
    assert [(e["action"], e["person"], e["mine"]) for e in listed] == [
        ("version_save", "Guest", False), ("update", None, False), ("update", "Host", True), ("update", "Host", True)]
    assert len(client.get(f"{room}/audit", headers=host).json()["entries"]) == 4

    # The next session starts with an empty log.
    client.post("/api/collab/rooms/end", headers=host, json={"workflow_ids": [workflow_id]})
    invite = client.post("/api/collab/rooms", headers=host, json={"workflow_id": workflow_id}).json()["invite_token"]
    client.post("/api/collab/rooms/join", headers=guest, json={"workflow_id": workflow_id, "invite_token": invite})
    assert client.get(f"{room}/audit", headers=guest).json()["entries"] == []


REQUESTS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", f"{URL}?workflow_id=wf", None), ("POST", URL, {"workflow_id": "wf", "action": "update"}), ("DELETE", f"{URL}?workflow_id=wf", None),
]


def test_these_routes_ask_for_the_host_while_a_session_is_open(client: TestClient) -> None:
    owner = _bearer(client, "Owner")
    assert client.post("/api/settings", json={"settings": {"bionodulo.collab.enabled": True}}).status_code == 200
    for method, url, body in REQUESTS:
        assert client.request(method, url, json=body).status_code == 401, (method, url)
    assert client.get(REQUESTS[0][1], headers=owner).status_code == 200


class _LiveTunnel:
    """Stands in for the running cloudflared the app started."""

    returncode: int | None = None

    def terminate(self) -> None:
        self.returncode = 0

    async def wait(self) -> int:
        return 0


def test_a_guest_of_the_tunnel_reaches_none_of_them(client: TestClient) -> None:
    _add(client, "wf")
    state = client.app.state  # type: ignore[attr-defined]
    state.collab_tunnel_process = _LiveTunnel()
    state.collab_tunnel_provider = "cloudflare"
    state.collab_tunnel_url = TUNNEL
    guest = {"cf-connecting-ip": "203.0.113.7", "host": TUNNEL.removeprefix("https://")}
    for method, url, body in REQUESTS:
        assert client.request(method, url, headers=guest, json=body).status_code == 403, (method, url)
    assert len(_list(client, "wf")["entries"]) == 1


def test_the_shared_editor_answers_none_of_them(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import server

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_PROXY_SECRET", "audit-secret")
    with TestClient(server.create_app()) as shared:
        for method, url, body in REQUESTS:
            response = shared.request(method, url, headers={"X-Bionodulo-Session": "audit-secret"}, json=body)
            assert response.status_code in (403, 404), (method, url)
    assert not (tmp_path / "audit.db").exists()
