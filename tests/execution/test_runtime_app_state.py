"""The request models of the run routes and what the app state owns."""

from __future__ import annotations

from types import SimpleNamespace

from bionodulo.api.app_state import AppState
from bionodulo.api.schemas import RunCreateRequest


def test_execution_request_schemas_accept_frontend_gap_fields() -> None:
    run_request = RunCreateRequest(
        workflow={"nodes": [], "edges": []},
        force_nodes=["qc"],
        target_nodes=["report"],
        parameters={"sample_id": "S1"},
    )

    assert run_request.force_nodes == ["qc"]
    assert run_request.target_nodes == ["report"]
    assert run_request.parameters == {"sample_id": "S1"}


def test_dependency_installer_is_app_scoped() -> None:
    state_one = AppState(SimpleNamespace())
    state_two = AppState(SimpleNamespace())

    assert state_one.dependency_installer is state_one.dependency_installer
    assert state_one.dependency_installer is not state_two.dependency_installer
