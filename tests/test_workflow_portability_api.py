"""API round trips and safe CWL bundle import."""

from __future__ import annotations

import json
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from bionodulo.converter.roundtrip import stamp_workflow_bundle
from bionodulo.workflow.export import PIPELINE_FORMATS


def _older_bundle() -> tuple[dict, dict[str, str]]:
    """A workflow, and the files in which an older BioNodulo exported it as CWL."""
    workflow = {
        "id": "portable-transform", "name": "Portable transform", "description": "Keep this annotation",
        "nodes": [{"id": "extract", "type": "extract_columns", "position": [42, 64],
                   "params": {"table": "", "columns": "sample,status", "delimiter": "tsv"}},
                  {"id": "note", "type": "note", "position": [500, 64],
                   "params": {"text": "Do not lose this"}}],
        "edges": [],
    }
    tool = {"class": "CommandLineTool", "baseCommand": ["python"], "inputs": {}, "outputs": {}}
    main = {"class": "Workflow", "cwlVersion": "v1.2", "steps": {"extract": {"run": "tools/extract.cwl", "in": {}, "out": []}}}
    return workflow, stamp_workflow_bundle({"tools/extract.cwl": json.dumps(tool), "workflow.cwl": json.dumps(main)}, workflow)


def test_api_opens_an_older_cwl_bundle_and_rejects_path_traversal_and_a_changed_tool() -> None:
    from server import create_app

    workflow, files = _older_bundle()
    with TestClient(create_app()) as client:
        imported = client.post("/api/workflow/import", json={"source": "cwl", "content": json.dumps(files)})
        assert imported.status_code == 200, imported.text
        assert imported.json()["workflow"] == workflow

        traversal = {**files, "tools/../../escape.cwl": "{}"}
        response = client.post("/api/workflow/import", json={
            "source": "cwl", "content": json.dumps(traversal),
        })
        assert response.status_code == 400
        assert "Unsafe" in response.json()["detail"]

        files["tools/extract.cwl"] = files["tools/extract.cwl"] + "\n"
        changed = client.post("/api/workflow/import", json={
            "source": "cwl", "content": json.dumps(files),
        })
        assert changed.status_code == 400
        assert "changed" in changed.json()["detail"]


@pytest.mark.parametrize("fmt", PIPELINE_FORMATS)
def test_api_opens_the_main_file_of_an_export_and_refuses_a_changed_one(fmt: str) -> None:
    from server import create_app

    workflow, _files = _older_bundle()
    workflow["nodes"][0]["params"]["table"] = "data/Größe 1.tsv"
    with TestClient(create_app()) as client:
        exported = client.post("/api/workflow/export", json={"workflow": workflow, "format": fmt, "name": "qc"})
        assert exported.status_code == 200, exported.text
        content = exported.json()["content"]
        imported = client.post("/api/workflow/import", json={"source": fmt, "content": content})
        assert imported.status_code == 200, imported.text
        # A file gets its place beside the pipeline, and a workflow file a list of groups for older builds.
        workflow["nodes"][0]["params"]["table"] = "data/Größe_1.tsv"
        assert imported.json()["workflow"] == {**workflow, "groups": []} and imported.json()["warnings"] == []
        # Git gives a file the line ends of Windows there.
        as_on_windows = client.post("/api/workflow/import", json={"source": fmt, "content": content.replace("\n", "\r\n")})
        assert as_on_windows.status_code == 200, as_on_windows.text
        assert as_on_windows.json()["workflow"] == imported.json()["workflow"]

        changed = client.post("/api/workflow/import", json={"source": fmt, "content": content.replace("extract", "other", 1)})
        assert changed.status_code == 400 and "changed" in changed.json()["detail"]


def test_api_refuses_to_export_what_is_no_workflow_with_a_reason() -> None:
    from server import create_app

    deep: object = "x"
    for _ in range(600):
        deep = [deep]
    step = {"id": "a", "type": "samtools_flagstat", "params": {"bam": "data/a.bam"}}
    with TestClient(create_app()) as client:
        for workflow in (
            {"nodes": 5}, {"nodes": [{**step, "params": ["x"]}], "edges": []}, {"nodes": [{**step, "inputs": "x"}], "edges": []},
            {"nodes": [step], "edges": [], "metadata": deep},
        ):
            response = client.post("/api/workflow/export", json={"workflow": workflow, "format": "snakemake", "name": "x"})
            assert response.status_code == 400, response.text[:300]
            assert " step" in response.json()["detail"] or "nested too deep" in response.json()["detail"]


def test_api_foreign_cwl_bundle_validates_shapes_and_sources() -> None:
    from server import create_app

    workflow = {
        "class": "Workflow", "cwlVersion": "v1.2",
        "inputs": {"data": "File"},
        "outputs": {"result": {"type": "File", "outputSource": "convert/out"}},
        "steps": {"convert": {"run": "tools/convert.cwl", "in": {"data": "data"}, "out": ["out"]}},
    }
    tool = {"class": "CommandLineTool", "baseCommand": ["cat"],
            "inputs": {"data": "File"}, "outputs": {"out": {"type": "File"}}}

    def bundle(wf: object, tl: object) -> dict[str, str]:
        return {"workflow.cwl": json.dumps(wf), "tools/convert.cwl": json.dumps(tl)}

    with TestClient(create_app()) as client:
        valid = client.post("/api/workflow/import", json={
            "source": "cwl", "content": json.dumps(bundle(workflow, tool)),
        })
        assert valid.status_code == 200, valid.text
        assert valid.json()["workflow"]["nodes"][0]["type"] == "generic_command"
        assert "structural draft" in valid.json()["warnings"][0]

        cases: list[tuple[str, object, object]] = [("Workflow object", [], tool)]
        for label, change in [
            ("named workflow steps", lambda wf: wf.update(steps=[])),
            ("inputs must be a named object", lambda wf: wf["steps"]["convert"].update({"in": []})),
            ("requires one string source", lambda wf: wf["steps"]["convert"].update({"in": {"data": [7]}})),
            ("unknown source", lambda wf: wf["steps"]["convert"].update({"in": {"data": "missing/out"}})),
            ("unknown tool output", lambda wf: wf["steps"]["convert"].update(out=["missing"])),
            ("unknown source", lambda wf: wf["outputs"]["result"].update(outputSource="convert/missing")),
        ]:
            altered = deepcopy(workflow)
            change(altered)
            cases.append((label, altered, tool))
        cases.extend([
            ("tool must be an object", workflow, []),
            ("tool outputs must be a named object", workflow, {**tool, "outputs": []}),
        ])
        for expected, wf, tl in cases:
            response = client.post("/api/workflow/import", json={
                "source": "cwl", "content": json.dumps(bundle(wf, tl)),
            })
            assert response.status_code == 400, (expected, response.text)
            assert expected.lower() in response.json()["detail"].lower()


def test_api_import_unsupported_format_and_yaml_are_client_errors() -> None:
    from server import create_app

    with TestClient(create_app()) as client:
        unknown = client.post("/api/workflow/import", json={"source": "wdl", "content": "workflow X {}"})
        assert unknown.status_code == 400
        yaml = client.post("/api/workflow/import", json={
            "source": "cwl", "content": "class: Workflow\ncwlVersion: v1.2\nsteps: {}\n",
        })
        assert yaml.status_code == 400
        assert "JSON" in yaml.json()["detail"]


def test_api_foreign_shell_is_a_warned_structural_draft() -> None:
    from server import create_app

    with TestClient(create_app()) as client:
        imported = client.post("/api/workflow/import", json={
            "source": "snakemake",
            "content": ('rule qc:\n    input:\n        "sample.fastq"\n    output:\n'
                        '        "qc.html"\n    shell:\n        "fastqc sample.fastq"\n'
                        'rule summary:\n    input:\n        "qc.html"\n    output:\n'
                        '        "summary.html"\n    shell:\n        "multiqc qc.html"\n'),
        })
    assert imported.status_code == 200, imported.text
    assert "structural draft" in imported.json()["warnings"][0]
    workflow = imported.json()["workflow"]
    assert all(node["type"] == "generic_command" for node in workflow["nodes"])
    assert all("position" in node and "params" in node and "node_info" in node for node in workflow["nodes"])
    assert workflow["edges"] == [{
        "id": "edge_qc_summary",
        "from": {"node": "node_qc", "output": "output_0"},
        "to": {"node": "node_summary", "input": "input_0"},
    }]
    assert workflow["version"] == "2.0" and workflow["app"] == "bionodulo"
    assert workflow["groups"] == [] and workflow["outputs"] == {}
