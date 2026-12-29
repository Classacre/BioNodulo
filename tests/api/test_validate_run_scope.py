"""Run selected: what is checked is what will run.

A run with target nodes executes the targets and every node they read from
(bionodulo.execution.engine.plan.upstream_closure). POST /api/workflow/validate with the
same target nodes checks that part, so a node outside it that is not ready
(an input nothing feeds) does not refuse the run; POST /api/runs already
plans and checks that part only.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient


def _workflow() -> dict[str, Any]:
    """One complete chain (String -> Debug) and one node whose required file nothing feeds."""
    return {
        "name": "part ready",
        "nodes": [
            {"id": "str", "type": "string_primitive", "params": {"value": "hello"}},
            {"id": "dbg", "type": "debug", "params": {}},
            {"id": "show", "type": "text_preview", "params": {}},
        ],
        "edges": [{"source_node": "str", "source_output": "value", "target_node": "dbg", "target_input": "value"}],
    }


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    with TestClient(create_app()) as http:
        yield http


def test_the_whole_workflow_is_refused_for_the_node_that_is_not_ready(client: TestClient) -> None:
    report = client.post("/api/workflow/validate", json={"workflow": _workflow()}).json()

    assert report["valid"] is False
    assert any("'show'" in error and "'file'" in error for error in report["errors"]), report["errors"]


def test_a_selection_is_checked_with_what_it_reads_from_only(client: TestClient) -> None:
    report = client.post("/api/workflow/validate", json={"workflow": _workflow(), "target_nodes": ["dbg"]}).json()

    assert report["valid"] is True, report["errors"]
    assert report["errors"] == []
    assert report["sorted_node_order"] == ["str", "dbg"]


def test_a_selection_that_reads_from_a_node_that_is_not_ready_is_refused(client: TestClient) -> None:
    workflow = _workflow()
    workflow["edges"].append(
        {"source_node": "show", "source_output": "text", "target_node": "dbg", "target_input": "label"}
    )
    report = client.post("/api/workflow/validate", json={"workflow": workflow, "target_nodes": ["dbg"]}).json()

    assert report["valid"] is False
    assert any("'show'" in error for error in report["errors"]), report["errors"]


def test_the_node_that_is_not_ready_is_refused_when_it_is_selected(client: TestClient) -> None:
    report = client.post("/api/workflow/validate", json={"workflow": _workflow(), "target_nodes": ["show"]}).json()

    assert report["valid"] is False
    assert any("'show'" in error for error in report["errors"]), report["errors"]


def test_a_target_the_workflow_does_not_have_is_named_as_the_run_would(client: TestClient) -> None:
    report = client.post("/api/workflow/validate", json={"workflow": _workflow(), "target_nodes": ["gone"]}).json()

    assert report["valid"] is False
    assert report["errors"] == ["Unknown target node(s): gone"]


def test_a_node_id_the_engine_refuses_refuses_a_selection_too(client: TestClient) -> None:
    workflow = _workflow()
    workflow["nodes"][2]["id"] = "../escape"
    report = client.post("/api/workflow/validate", json={"workflow": workflow, "target_nodes": ["dbg"]}).json()

    assert report["valid"] is False
    assert any("../escape" in error for error in report["errors"]), report["errors"]


def test_the_run_of_the_selection_is_planned_without_the_node_that_is_not_ready(client: TestClient) -> None:
    preview = client.post(
        "/api/runs",
        json={"name": "part ready", "dry_run": True, "workflow": _workflow(), "target_nodes": ["dbg"]},
    ).json()

    assert preview["status"] == "dry_run", preview
    assert preview["execution_order"] == ["str", "dbg"]
