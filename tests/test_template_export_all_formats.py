"""Every shipped template exports to every format, or is refused with a reason a person can act on.

A template stores only each node's type and parameters, as a saved or
imported workflow does; the converters take the ports from the catalogue. A
refusal names the steps by the names the canvas shows, never an edge id.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.export import export_workflow
from bionodulo.workflow.ui_nodes import is_ui_only

TEMPLATES = sorted((Path(__file__).resolve().parents[1] / "templates").glob("*.json"))
FORMATS = ("snakemake", "nextflow", "cwl", "galaxy", "json", "ris", "bibtex", "csv")


@pytest.fixture(scope="module")
def registry() -> NodeRegistry:
    return NodeRegistry.create_isolated()


def test_every_shipped_template_is_checked() -> None:
    assert len(TEMPLATES) >= 20
    assert any(path.name == "fastq_qc_pipeline.json" for path in TEMPLATES)


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("path", TEMPLATES, ids=lambda path: path.stem)
def test_a_template_exports_or_is_refused_by_step_name(path: Path, fmt: str, registry: NodeRegistry) -> None:
    workflow = json.loads(path.read_text(encoding="utf-8"))
    try:
        content = export_workflow(workflow, fmt, name=path.stem, registry=registry)
    except ValueError as refusal:
        message = str(refusal)
        for edge in workflow.get("edges", []):
            assert f"'{edge.get('id')}'" not in message, message
        assert not message.startswith("Edge "), message
        steps = [node for node in workflow["nodes"] if not is_ui_only(node.get("type"))]
        names = {node.get("ui", {}).get("title") or registry.object_info().get(node["type"], {}).get("display_name")
                 for node in steps}
        assert any(f"'{name}'" in message for name in names if name), message
        assert "export the workflow as JSON" in message or "connect" in message, message
    else:
        # A workflow whose tools cite nothing has no references: the dialog says so.
        assert isinstance(content, str) and (content or fmt in {"ris", "bibtex", "csv"})


def test_the_fastq_qc_template_is_refused_for_snakemake_naming_the_steps_it_cannot_carry(registry: NodeRegistry) -> None:
    workflow = json.loads((TEMPLATES[0].parent / "fastq_qc_pipeline.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError) as refused:
        export_workflow(workflow, "snakemake", registry=registry)
    message = str(refused.value)
    assert message.startswith("Cannot export to Snakemake: unsupported node type for 'Input FASTQ' (input_fastq), 'fastp Trim' (fastp)")
    assert "references an unknown output port" not in message
    # FastQC and MultiQC are steps it can carry: they are not named.
    assert "'FastQC'" not in message and "'MultiQC'" not in message


def test_a_workflow_that_stores_no_ports_exports_with_those_of_the_catalogue(registry: NodeRegistry) -> None:
    # As a template or a saved workflow stores it: type and parameters, no node_info, no outputs.
    workflow = {
        "id": "qc", "name": "QC",
        "nodes": [
            {"id": "qc", "type": "fastqc", "position": [0, 0], "params": {"threads": 2}, "ui": {"title": "FastQC"}},
            {"id": "summary", "type": "multiqc", "position": [300, 0], "params": {}, "ui": {"title": "MultiQC"}},
        ],
        "edges": [{"id": "e1", "from": {"node": "qc", "output": "report_dir"}, "to": {"node": "summary", "input": "reports"}}],
    }
    for fmt in ("snakemake", "nextflow", "galaxy"):
        assert export_workflow(json.loads(json.dumps(workflow)), fmt, registry=registry)
    # The source kept in the file for a round trip is the workflow as it was given.
    snakefile = export_workflow(json.loads(json.dumps(workflow)), "snakemake", registry=registry)
    assert "node_info" not in snakefile
