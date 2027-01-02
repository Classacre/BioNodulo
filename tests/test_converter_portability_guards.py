"""Portability regressions: reject conversion that silently changes the graph."""

import json
from pathlib import Path

import pytest

from bionodulo.converter.cwl_converter import import_from_cwl
from bionodulo.converter.galaxy_converter import import_from_galaxy
from bionodulo.converter.nextflow_converter import import_from_nextflow
from bionodulo.converter.snakemake_converter import import_from_snakemake


def test_snakemake_import_skips_all_rule_and_rejects_unhandled_body() -> None:
    parsed = import_from_snakemake('rule all:\n    input:\n        "out.txt"\n'
                                   'rule make:\n    output:\n        "out.txt"\n'
                                   '    shell:\n        "touch out.txt"\n')
    assert [node["id"] for node in parsed["nodes"]] == ["node_make"]
    with pytest.raises(ValueError, match="Unsupported Snakemake rule directive"):
        import_from_snakemake('rule dynamic:\n    run:\n        print("work")\n')


def test_nextflow_import_rejects_unrepresented_processes() -> None:
    script = ('process A {\n  script:\n  """\n  touch a\n  """\n}\n'
              'workflow {\n  B()\n}\n')
    with pytest.raises(ValueError, match="one workflow call"):
        import_from_nextflow(script)


def test_cwl_import_rejects_multiple_sources_instead_of_using_first(tmp_path: Path) -> None:
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "tool.cwl").write_text(json.dumps({
        "class": "CommandLineTool", "baseCommand": ["cat"], "outputs": {},
    }), encoding="utf-8")
    workflow_path = tmp_path / "workflow.cwl"
    workflow_path.write_text(json.dumps({
        "class": "Workflow", "steps": {"cat": {
            "run": "tools/tool.cwl", "in": {"files": ["a/out", "b/out"]}, "out": [],
        }},
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="multiple sources"):
        import_from_cwl(workflow_path)


def test_galaxy_import_rejects_unrepresented_step_type() -> None:
    with pytest.raises(ValueError, match="unsupported Galaxy step type"):
        import_from_galaxy(json.dumps({
            "a_galaxy_workflow": "true", "steps": {"0": {"type": "subworkflow"}},
        }))
