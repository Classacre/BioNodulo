"""Version history and audit log of a local collaboration room, through the API."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient



@pytest.fixture
def workflow_id() -> str:
    # Rooms live in a process-wide cache, so each test gets a room of its own.
    return f"wf-history-{uuid4().hex}"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    import bionodulo.collab.auth as auth
    import server

    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_PROXY_SECRET", "BIONODULO_COLLAB_OPEN_ROOMS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-collab-versions-audit-32b")
    monkeypatch.setattr(auth, "_JWT_SECRET_CACHE", None)
    with TestClient(server.create_app()) as test_client:
        yield test_client


def _bearer(client: TestClient, name: str) -> dict[str, str]:
    token = client.post("/api/auth/token", json={"name": name}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _publish(client: TestClient, owner: dict[str, str], workflow_id: str, node_ids: list[str]) -> None:
    workflow: dict[str, Any] = {"name": "History", "nodes": [{"id": node_id} for node_id in node_ids], "edges": []}
    response = client.post(f"/api/collab/workflows/{workflow_id}/snapshot", headers=owner, json={"workflow": workflow})
    assert response.status_code == 200, response.text


def _save(client: TestClient, owner: dict[str, str], workflow_id: str, name: str) -> str:
    response = client.post(f"/api/collab/workflows/{workflow_id}/versions", headers=owner, json={"name": name})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def test_versions_are_saved_compared_restored_and_deleted_and_every_step_is_audited(client: TestClient, workflow_id: str) -> None:
    owner = _bearer(client, "Owner")
    assert client.post("/api/collab/rooms", headers=owner, json={"workflow_id": workflow_id}).status_code == 200

    _publish(client, owner, workflow_id, ["a"])
    first = _save(client, owner, workflow_id, "one")
    _publish(client, owner, workflow_id, ["a", "b"])
    second = _save(client, owner, workflow_id, "two")

    listed = client.get(f"/api/collab/workflows/{workflow_id}/versions", headers=owner).json()
    assert listed["count"] == 2
    assert {version["name"] for version in listed["versions"]} == {"one", "two"}

    diff = client.get(f"/api/collab/versions/{first}/diff/{second}", headers=owner).json()
    assert diff["nodes"]["added"] == ["b"]
    assert diff["nodes"]["removed"] == []

    restored = client.post(f"/api/collab/versions/{first}/restore", headers=owner).json()
    assert restored["name"] == "one"
    assert set(restored["snapshot"]["nodes"]) == {"a"}

    assert client.delete(f"/api/collab/versions/{second}", headers=owner).status_code == 204
    assert client.get(f"/api/collab/workflows/{workflow_id}/versions", headers=owner).json()["count"] == 1

    audit = client.get(f"/api/collab/workflows/{workflow_id}/audit", headers=owner).json()
    assert {entry["action"] for entry in audit["entries"]} >= {"version_save", "version_restore", "version_delete"}
    exported = client.get(f"/api/collab/workflows/{workflow_id}/audit/export", headers=owner)
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/csv")
    assert "version_restore" in exported.text


def test_history_and_audit_need_a_role_on_the_workflow(client: TestClient, workflow_id: str) -> None:
    owner = _bearer(client, "Owner")
    stranger = _bearer(client, "Stranger")
    assert client.post("/api/collab/rooms", headers=owner, json={"workflow_id": workflow_id}).status_code == 200
    _publish(client, owner, workflow_id, ["a"])
    version = _save(client, owner, workflow_id, "one")

    assert client.get(f"/api/collab/workflows/{workflow_id}/versions").status_code == 401
    for method, path in [
        ("GET", f"/api/collab/workflows/{workflow_id}/versions"),
        ("POST", f"/api/collab/workflows/{workflow_id}/versions"),
        ("POST", f"/api/collab/versions/{version}/restore"),
        ("DELETE", f"/api/collab/versions/{version}"),
        ("GET", f"/api/collab/workflows/{workflow_id}/audit"),
        ("GET", f"/api/collab/workflows/{workflow_id}/audit/export"),
    ]:
        response = client.request(method, path, headers=stranger, json={} if method == "POST" else None)
        assert response.status_code == 403, (method, path, response.status_code)
    assert client.get(f"/api/collab/workflows/{workflow_id}/versions", headers=owner).json()["count"] == 1
