"""GET /api/health says which release the backend runs, in the contract's HealthInfo shape."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bionodulo import __version__
from bionodulo.contract.release import CONTRACT_VERSION, HealthInfo

LOCK = Path(__file__).resolve().parents[2] / "bionodulo" / "nodes" / "generated" / "catalog.lock.json"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    from server import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def test_health_reports_the_release(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    commit = "fd934616a3c2e1b0d9f8e7c6b5a4f3e2d1c0b9a8"
    monkeypatch.setenv("BIONODULO_APP_COMMIT", f" {commit}\n")
    body = client.get("/api/health").json()
    HealthInfo.model_validate(body)
    assert body == {
        "status": "ok",
        "version": __version__,
        "commit": commit,
        "catalog_digest": json.loads(LOCK.read_text(encoding="utf-8"))["catalog_digest"],
        "contract_version": CONTRACT_VERSION,
    }


def test_health_without_a_recorded_commit_says_null(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BIONODULO_APP_COMMIT", raising=False)
    assert client.get("/api/health").json()["commit"] is None
    monkeypatch.setenv("BIONODULO_APP_COMMIT", "  ")
    assert client.get("/api/health").json()["commit"] is None


def test_shared_editor_health_needs_no_proxy_secret(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_PROXY_SECRET", "editor-test-secret")
    from server import create_app

    with TestClient(create_app()) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
