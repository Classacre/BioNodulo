"""POST /api/workflow/validate tells the website which files a cloud run would lack, before a machine starts."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

READS = {"id": "reads", "type": "input_file", "params": {"file": "{{sample}}"}}
OTHER = {"id": "other", "type": "input_file", "params": {"file": "data/other.txt"}}
WORKFLOW = {
    "nodes": [{"id": "sub", "type": "subgraph", "params": {"workflow": {"nodes": [OTHER], "edges": []}}}, READS],
    "edges": [],
    "parameters": [{"name": "sample", "type": "STRING", "default": "data/default.txt"}],
}


@pytest.fixture()
def http(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    with TestClient(create_app()) as client:
        yield client


def _missing(http: TestClient, **body: Any) -> list[tuple[str, str]]:
    response = http.post("/api/workflow/validate", json={"workflow": WORKFLOW, **body})
    assert response.status_code == 200, response.text
    return [(entry["node"], entry["path"]) for entry in response.json()["preflight"]["cloud_missing_files"]]


def test_without_a_run_nothing_is_uploaded_and_the_parameters_have_their_own_values(http: TestClient) -> None:
    assert _missing(http) == [("sub/other", "data/other.txt"), ("reads", "data/default.txt")]


def test_with_a_run_its_parameters_and_uploads_count(http: TestClient) -> None:
    run = {"parameters": {"sample": "data/run.txt"}, "uploaded": ["data/other.txt"]}

    assert _missing(http, cloud_run=run) == [("reads", "data/run.txt")]
    assert _missing(http, cloud_run={**run, "uploaded": ["data/other.txt", "data/run.txt"]}) == []


def test_an_entry_says_where_the_file_is_named(http: TestClient) -> None:
    response = http.post("/api/workflow/validate", json={"workflow": WORKFLOW})

    assert response.json()["preflight"]["cloud_missing_files"][0] == {
        "node": "sub/other", "titles": ["subgraph", "Input File"], "input": "file",
        "path": "data/other.txt", "kind": "file", "whole_value": True,
    }


def test_with_target_nodes_only_the_part_that_runs_is_looked_at(http: TestClient) -> None:
    assert _missing(http, target_nodes=["reads"]) == [("reads", "data/default.txt")]


def test_a_broken_workflow_still_answers_its_errors(http: TestClient) -> None:
    broken = {**WORKFLOW, "nodes": [*WORKFLOW["nodes"], {"id": "odd", "type": "no_such_type"}]}

    report = http.post("/api/workflow/validate", json={"workflow": broken, "cloud_run": {"uploaded": ["x"]}}).json()

    assert report["valid"] is False
    assert report["node_errors"]["odd"][0]["code"] == "unregistered_type"
    assert [entry["node"] for entry in report["preflight"]["cloud_missing_files"]] == ["sub/other", "reads"]
