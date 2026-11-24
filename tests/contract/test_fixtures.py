"""Every fixture is a valid example of its model, and real documents and answers fit the models."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bionodulo.contract._export import collect
from bionodulo.contract.preflight import PreflightReport
from bionodulo.contract.workflow import Workflow

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "contract" / "fixtures"
MODELS = {model.__name__: model for model in collect().models}
TEMPLATES = sorted((REPO_ROOT / "templates").glob("*.json"))


def test_every_model_has_one_fixture() -> None:
    assert sorted(path.stem for path in FIXTURES.glob("*.json")) == sorted(MODELS)


@pytest.mark.parametrize("name", sorted(MODELS))
def test_fixture_validates_against_its_model(name: str) -> None:
    document = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    MODELS[name].model_validate(document)


def test_a_closed_model_refuses_a_field_it_does_not_name() -> None:
    document = json.loads((FIXTURES / "ProgressUpdate.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        MODELS["ProgressUpdate"].model_validate({**document, "progress": 50})


@pytest.mark.parametrize("path", TEMPLATES, ids=[path.stem for path in TEMPLATES])
def test_every_shipped_template_is_a_contract_workflow(path: Path) -> None:
    Workflow.model_validate(json.loads(path.read_text(encoding="utf-8")))


def test_the_validate_answer_is_a_preflight_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    from server import create_app

    workflow = json.loads((REPO_ROOT / "templates" / "fastq_qc_pipeline.json").read_text(encoding="utf-8"))
    with TestClient(create_app()) as client:
        response = client.post("/api/workflow/validate", json={"workflow": workflow})
    assert response.status_code == 200, response.text
    report = PreflightReport.model_validate(response.json())
    assert report.sorted_node_order
