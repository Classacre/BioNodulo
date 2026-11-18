"""Startup and response-caching behaviour of the local server.

Covers: the node catalogue keeps each node's declared input order,
/api/system_stats never sleeps on the event loop, /api/host_status reuses a
cached diagnosis, the hashed frontend assets are served as immutable, and
an API path no route serves answers 404 whatever the method.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_object_info_serves_inputs_in_declared_order(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # The editor lays out widgets and ports in object_info key order, and the
    # catalogue is served from the prebuilt node_metadata.json: an entry whose
    # keys were sorted there would reorder that node.
    import server

    monkeypatch.setattr(server, "__file__", str(tmp_path / "server.py"))
    app = server.create_app()
    registry = app.state.node_registry
    node_ids = json.loads((_REPO_ROOT / "bionodulo/nodes/node_index.json").read_text(encoding="utf-8"))

    with TestClient(app) as client:
        served = client.get("/api/object_info").json()

    mismatched = []
    for node_id in sorted(node_ids):
        node_class = registry.get(node_id)
        assert node_class is not None, node_id
        declared = node_class.INPUT_TYPES()
        for section in ("required", "optional"):
            keys = list(served[node_id]["input"].get(section, {}))
            if keys != [key for key in declared.get(section, {}) if key in keys]:
                mismatched.append(f"{node_id}.{section}")
    assert mismatched == []


def test_system_stats_reads_cpu_without_a_sampling_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.api import system_stats as stats

    intervals: list[Any] = []

    def fake_cpu_percent(interval: Any = "unset", **kwargs: Any) -> float:
        intervals.append(interval)
        return 12.5

    monkeypatch.setattr(stats.psutil, "cpu_percent", fake_cpu_percent)
    monkeypatch.setattr(stats, "_get_gpu_info", lambda: [])
    app = FastAPI()
    app.include_router(stats.router, prefix="/api")

    with TestClient(app) as client:
        response = client.get("/api/system_stats")

    assert response.status_code == 200
    body = response.json()
    assert body["system"]["cpu_percent"] == 12.5
    assert set(body) == {"system", "devices"}
    assert intervals == [None]


def test_app_startup_primes_the_cpu_usage_window(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import server
    from bionodulo.api import system_stats as stats

    intervals: list[Any] = []

    def fake_cpu_percent(interval: Any = "unset", **kwargs: Any) -> float:
        intervals.append(interval)
        return 0.0

    monkeypatch.setattr(stats.psutil, "cpu_percent", fake_cpu_percent)
    monkeypatch.setattr(server, "__file__", str(tmp_path / "server.py"))

    with TestClient(server.create_app()):
        assert intervals == [None]


@pytest.fixture
def host_status_client(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, list[int]]:
    from bionodulo.api.routes import router
    from bionodulo.core.events import EventHub
    from bionodulo.manager import diagnostics

    computations: list[int] = []

    def fake_compute() -> dict[str, Any]:
        computations.append(1)
        return {"ready": True, "checks": {}, "missing_required": [], "missing_optional": [], "message": "ok"}

    monkeypatch.setattr(diagnostics, "_compute_host_diagnostics", fake_compute)
    monkeypatch.setattr(diagnostics, "_HOST_DIAGNOSTICS_CACHE", None)
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.state.event_hub = EventHub()
    return TestClient(app), computations


def test_host_status_runs_the_diagnosis_once_within_the_ttl(host_status_client) -> None:
    client, computations = host_status_client

    first = client.get("/api/host_status")
    second = client.get("/api/host_status")

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert len(computations) == 1


def test_host_status_refresh_recomputes(host_status_client) -> None:
    client, computations = host_status_client

    client.get("/api/host_status")
    client.get("/api/host_status?refresh=true")
    client.get("/api/host_status")

    assert len(computations) == 2


def test_host_status_cache_expires(host_status_client, monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.manager import diagnostics

    client, computations = host_status_client
    now = 1000.0
    # Replace the module's clock only; freezing time.monotonic process-wide
    # would also freeze the test client's event loop.
    monkeypatch.setattr(diagnostics, "time", SimpleNamespace(monotonic=lambda: now, time=time.time))

    client.get("/api/host_status")
    now = 1059.0
    client.get("/api/host_status")
    now = 1061.0
    client.get("/api/host_status")

    assert len(computations) == 2


def test_host_status_cache_is_not_mutated_through_a_returned_payload(host_status_client) -> None:
    from bionodulo.manager import diagnostics

    client, _computations = host_status_client
    client.get("/api/host_status")

    diagnostics.host_diagnostics()["ready"] = False

    assert diagnostics.host_diagnostics()["ready"] is True


@pytest.mark.parametrize("already_installed", [False, True])
def test_install_pixi_invalidates_the_cached_host_status(
    host_status_client, monkeypatch: pytest.MonkeyPatch, already_installed: bool
) -> None:
    from bionodulo.manager import runtime_installer

    client, computations = host_status_client
    monkeypatch.setattr(runtime_installer, "is_pixi_installed", lambda: already_installed)
    monkeypatch.setattr(runtime_installer, "install_managed_pixi", lambda emit=None: True)

    client.get("/api/host_status")
    response = client.post("/api/host_status/install-pixi")
    client.get("/api/host_status")

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert len(computations) == 2


def test_failed_pixi_install_keeps_the_cached_host_status(
    host_status_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bionodulo.manager import runtime_installer

    client, computations = host_status_client
    monkeypatch.setattr(runtime_installer, "is_pixi_installed", lambda: False)
    monkeypatch.setattr(runtime_installer, "install_managed_pixi", lambda emit=None: False)

    client.get("/api/host_status")
    assert client.post("/api/host_status/install-pixi").json()["success"] is False
    client.get("/api/host_status")

    assert len(computations) == 1


@pytest.fixture
def built_frontend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import server

    dist = tmp_path / "web" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><script src=\"./assets/index-abc123.js\"></script>")
    (dist / "assets" / "index-abc123.js").write_text("console.log('app');")
    monkeypatch.setattr(server, "__file__", str(tmp_path / "server.py"))
    return dist


def test_hashed_assets_are_served_as_immutable(built_frontend: Path) -> None:
    import server

    with TestClient(server.create_app()) as client:
        response = client.get("/assets/index-abc123.js")
        revalidated = client.get(
            "/assets/index-abc123.js", headers={"If-None-Match": response.headers["etag"]}
        )
        missing = client.get("/assets/index-missing.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert revalidated.status_code == 304
    assert revalidated.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert missing.status_code == 404
    assert "immutable" not in missing.headers.get("cache-control", "")


def test_index_html_is_always_revalidated(built_frontend: Path) -> None:
    import server

    with TestClient(server.create_app()) as client:
        root = client.get("/")
        deep_link = client.get("/shared/some-id")

    for response in (root, deep_link):
        assert response.status_code == 200
        assert "index-abc123.js" in response.text
        assert response.headers["cache-control"] == "no-cache"


def test_api_paths_without_a_route_answer_404_for_every_method(built_frontend: Path) -> None:
    import server

    with TestClient(server.create_app()) as client:
        for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"):
            for path in ("/api/no-such-route", "/api/hpc/submit", "/ws/no-such-socket"):
                response = client.request(method, path)
                assert response.status_code == 404, (method, path, response.status_code)
        validated = client.post("/api/workflow/validate", json={"workflow": {"nodes": [], "edges": []}})
        posted_page = client.post("/shared/some-id")
        page_head = client.head("/shared/some-id")

    # Real routes keep answering, and the editor shell is still only read.
    assert validated.status_code == 200
    assert posted_page.status_code == 405
    assert posted_page.headers["allow"] == "GET, HEAD"
    assert page_head.status_code == 200
