"""GET /api/health names the desktop launch that started the backend, in a header and only when there is one."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bionodulo.contract.release import HealthInfo

LAUNCH_ID = "0123456789abcdef0123456789abcdef"
BODY_KEYS = {"status", "version", "commit", "catalog_digest", "contract_version"}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_LAUNCH_ID", raising=False)
    from server import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def _body_is_unchanged(response) -> None:
    body = response.json()
    HealthInfo.model_validate(body)
    assert set(body) == BODY_KEYS


def test_the_launch_id_is_echoed_in_a_header(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_LAUNCH_ID", LAUNCH_ID)
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.headers["X-BioNodulo-Launch"] == LAUNCH_ID
    _body_is_unchanged(response)
    assert LAUNCH_ID not in response.text


def test_a_backend_without_a_launch_sends_no_header(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    response = client.get("/api/health")
    assert "X-BioNodulo-Launch" not in response.headers
    _body_is_unchanged(response)

    monkeypatch.setenv("BIONODULO_LAUNCH_ID", "  ")
    response = client.get("/api/health")
    assert "X-BioNodulo-Launch" not in response.headers
    _body_is_unchanged(response)


def test_the_header_follows_the_variable_per_request(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_LAUNCH_ID", f" {LAUNCH_ID}\n")
    assert client.get("/api/health").headers["X-BioNodulo-Launch"] == LAUNCH_ID
    monkeypatch.delenv("BIONODULO_LAUNCH_ID")
    assert "X-BioNodulo-Launch" not in client.get("/api/health").headers
