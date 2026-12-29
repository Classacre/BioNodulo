"""POST /api/runs validates before anything is queued, with the function POST /api/workflow/validate uses.

A workflow that is not valid is answered 422 with its errors by node and
nothing reaches the queue, for a run and for a dry run alike; the data
contracts are checked once per submission, by the engine, with the values the
run will use. The refusals that existed before keep their 400 answers.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.validation import preflight_facts


def _chain(**extra_nodes: dict[str, Any]) -> dict[str, Any]:
    """String -> Debug, plus any nodes given."""
    return {
        "name": "chain",
        "nodes": [
            {"id": "str", "type": "string_primitive", "params": {"value": "hello"}},
            {"id": "dbg", "type": "debug", "params": {}},
            *({"id": node_id, **node} for node_id, node in extra_nodes.items()),
        ],
        "edges": [{"id": "e1", "from": {"node": "str", "output": "value"}, "to": {"node": "dbg", "input": "value"}}],
    }


@pytest.fixture()
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_run_queue: Any) -> Iterator[SimpleNamespace]:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    with TestClient(create_app()) as client:
        executor = client.app.state.run_queue.executor
        semantic_checks: list[dict[str, Any]] = []
        check = executor.check_semantics

        def counted(workflow: dict[str, Any], options: dict[str, Any] | None = None) -> Any:
            semantic_checks.append(workflow)
            return check(workflow, options)

        monkeypatch.setattr(executor, "check_semantics", counted)
        queue = fake_run_queue(executor=executor)
        client.app.state.run_queue = queue
        yield SimpleNamespace(http=client, queue=queue, semantic_checks=semantic_checks)


def test_a_workflow_with_a_missing_required_input_is_refused_with_its_errors_by_node(app: SimpleNamespace) -> None:
    workflow = _chain(show={"type": "text_preview", "params": {}}, cmd={"type": "generic_command", "params": {}})

    response = app.http.post("/api/runs", json={"workflow": workflow, "name": "broken"})

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["node_errors"] == {
        "show": [{"code": "missing_required_input", "input": "file",
                  "message": "Node 'show' (text_preview) missing required input 'file'"}],
        "cmd": [{"code": "missing_required_value", "input": "command",
                 "message": "Node 'cmd' (generic_command) missing required input 'command'"}],
    }
    assert detail["graph_errors"] == []
    assert detail["errors"] == [entry["message"] for entries in detail["node_errors"].values() for entry in entries]
    assert app.queue.submit_calls == []
    assert app.semantic_checks == []


def test_a_node_class_named_in_the_payload_does_not_skip_the_checks(app: SimpleNamespace) -> None:
    unknown = _chain(odd={"type": "no_such_type", "params": {}, "_node_class": "x"})
    fastqc = _chain(qc={"type": "fastqc", "params": {}, "_node_class": 1})

    unknown_response = app.http.post("/api/runs", json={"workflow": unknown})
    fastqc_response = app.http.post("/api/runs", json={"workflow": fastqc})

    assert unknown_response.status_code == 422, unknown_response.text
    assert [entry["code"] for entry in unknown_response.json()["detail"]["node_errors"]["odd"]] == ["unregistered_type"]
    assert fastqc_response.status_code == 422, fastqc_response.text
    qc_errors = fastqc_response.json()["detail"]["node_errors"]["qc"]
    assert [(entry["code"], entry["input"]) for entry in qc_errors] == [("missing_required_input", "reads")]
    assert app.queue.submit_calls == []


def test_a_valid_workflow_is_queued_and_its_contracts_are_checked_once(app: SimpleNamespace) -> None:
    response = app.http.post("/api/runs", json={"workflow": _chain(), "name": "fine"})

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "queued"
    assert len(app.queue.submit_calls) == 1
    assert len(app.semantic_checks) == 1


def test_a_dry_run_is_validated_too(app: SimpleNamespace) -> None:
    broken = _chain(show={"type": "text_preview", "params": {}})

    refused = app.http.post("/api/runs", json={"workflow": broken, "name": "preview", "dry_run": True})
    previewed = app.http.post("/api/runs", json={"workflow": _chain(), "name": "preview", "dry_run": True})

    assert refused.status_code == 422
    assert previewed.status_code == 200, previewed.text
    assert previewed.json()["status"] == "dry_run"
    assert app.queue.submit_calls == []


def test_a_run_of_selected_nodes_is_validated_on_what_it_runs(app: SimpleNamespace) -> None:
    workflow = _chain(show={"type": "text_preview", "params": {}})

    selected = app.http.post("/api/runs", json={"workflow": workflow, "target_nodes": ["dbg"]})
    unknown = app.http.post("/api/runs", json={"workflow": workflow, "target_nodes": ["nowhere"]})

    assert selected.status_code == 200, selected.text
    assert unknown.status_code == 422
    assert unknown.json()["detail"]["graph_errors"] == [
        {"code": "unknown_target_node", "message": "Unknown target node(s): nowhere"}
    ]
    assert len(app.queue.submit_calls) == 1


def test_the_parameters_of_the_run_count_as_defined(app: SimpleNamespace) -> None:
    workflow = _chain()
    workflow["nodes"][0]["params"]["value"] = "{{greeting}}"

    undefined = app.http.post("/api/runs", json={"workflow": workflow})
    supplied = app.http.post("/api/runs", json={"workflow": workflow, "parameters": {"greeting": "hi"}})

    assert undefined.status_code == 422
    assert undefined.json()["detail"]["node_errors"]["str"][0]["code"] == "unknown_parameter"
    assert supplied.status_code == 200, supplied.text


def test_the_earlier_refusals_keep_their_400_answers(app: SimpleNamespace) -> None:
    unnamable = _chain()
    unnamable["nodes"][1]["id"] = "a/b"
    unnamable["edges"] = []
    blocked = _chain(definition={"type": "biotools_" + "0" * 32, "params": {}})

    by_id = app.http.post("/api/runs", json={"workflow": unnamable})
    by_registry = app.http.post("/api/runs", json={"workflow": blocked})

    assert by_id.status_code == 400
    assert by_id.json()["detail"].startswith("Node 'a/b' has an id that cannot be the name of its folder")
    assert by_registry.status_code == 400
    assert by_registry.json()["detail"]["message"] == (
        "Generated registry definitions require an executable binding before running"
    )
    assert app.queue.submit_calls == []


def test_the_validate_answer_keeps_its_keys_and_adds_errors_by_node_and_the_preflight(app: SimpleNamespace) -> None:
    workflow = _chain(note={"type": "note", "params": {"text": "x"}}, show={"type": "text_preview", "params": {}})

    report = app.http.post("/api/workflow/validate", json={"workflow": workflow}).json()
    valid = app.http.post("/api/workflow/validate", json={"workflow": _chain(note={"type": "note"})}).json()

    assert set(report) == {
        "valid", "errors", "warnings", "sorted_node_order", "semantics", "environment",
        "node_errors", "graph_errors", "preflight",
    }
    assert report["node_errors"]["show"][0]["code"] == "missing_required_input"
    assert valid["valid"] is True
    assert valid["preflight"] == {
        "execution_node_ids": ["str", "dbg"],
        "requires_gpu": False,
        "gpu_nodes": [],
        "reserved_node_types": [],
        "non_commercial_nodes": [],
        "cloud_missing_files": [],
    }


def test_the_preflight_names_the_nodes_that_need_a_gpu_by_the_engine_rule() -> None:
    registry = NodeRegistry.create_isolated()

    def basecaller(node_id: str, device: str) -> dict[str, Any]:
        return {"id": node_id, "type": "dorado_basecaller", "params": {"device": device}}

    workflow = {
        "nodes": [
            basecaller("gpu", "cuda:all"),
            basecaller("cpu", "cpu"),
            {"id": "muted", "type": "dorado_basecaller", "params": {}, "ui": {"muted": True}},
            {"id": "sub", "type": "subgraph", "params": {"workflow": {"nodes": [basecaller("inner", "cpu")], "edges": []}}},
            {"id": "def", "type": "biotools_" + "a" * 32},
        ],
        "edges": [],
    }

    facts = preflight_facts(workflow, registry, ["gpu", "cpu"])

    assert facts == {
        "execution_node_ids": ["gpu", "cpu"],
        "requires_gpu": True,
        "gpu_nodes": [
            {"id": "gpu", "type": "dorado_basecaller"},
            {"id": "sub/inner", "type": "dorado_basecaller"},
        ],
        "reserved_node_types": ["biotools_" + "a" * 32],
        "non_commercial_nodes": [],
        "cloud_missing_files": [],
    }
