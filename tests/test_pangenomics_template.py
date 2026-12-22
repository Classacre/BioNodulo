from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from bionodulo.manager.example_data import EXAMPLE_DATA_MANIFEST
from bionodulo.nodes.builtin.input_family.fasta import InputFASTANode
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.validation import validate_workflow


ROOT = Path(__file__).resolve().parents[1]


def test_pggb_environment_resolves_the_portable_wfa_build_and_invalidates_unsafe_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.environments.constants import PACKAGE_BUILD_CONSTRAINTS
    from bionodulo.environments.lockfiles import materialize_committed_environment
    from bionodulo.environments.plan import (
        _manifest_text_for_plan,
        get_environment_plan_id,
        workflow_to_environment_plan,
    )

    workflow = _load_template("pangenomics_graph_pipeline.json")
    plan = workflow_to_environment_plan(workflow, NodeRegistry.create_isolated())
    environment_id = get_environment_plan_id(plan)
    assert environment_id != "5f56c77e87adf0dc"
    bundle = ROOT / "bionodulo/environments/locks" / environment_id
    manifest_text = (bundle / "pixi.toml").read_text(encoding="utf-8")
    assert manifest_text == _manifest_text_for_plan(plan)
    manifest = tomllib.loads(manifest_text)
    assert manifest["workspace"]["platforms"] == ["linux-64"]
    assert manifest["dependencies"]["wfa2-lib"] == {"version": "==2.3.5", "build": "h9948957_3"}
    lock = yaml.safe_load((bundle / "pixi.lock").read_text(encoding="utf-8"))
    package_url = "https://conda.anaconda.org/bioconda/linux-64/wfa2-lib-2.3.5-h9948957_3.tar.bz2"
    selected = [package["conda"] for package in lock["environments"]["default"]["packages"]["linux-64"]]
    assert [url for url in selected if "/wfa2-lib-" in url] == [package_url]
    package = next(package for package in lock["packages"] if package["conda"] == package_url)
    # Independently downloaded official package, verified by SHA and disassembly:
    # _3 has no AVX512; 2.3.6 _0 and 2.3.5 _2 cannot run on the tested Milan CPU.
    assert package["sha256"] == "7f72dd792fb72d80b0b0c49d397b5cb50431c672c88b5a9b3e67fbdda005a60a"
    assert materialize_committed_environment(tmp_path / "portable", plan) == hashlib.sha256((bundle / "pixi.lock").read_bytes()).hexdigest()
    assert (tmp_path / "portable/pixi.lock").read_bytes() == (bundle / "pixi.lock").read_bytes()
    monkeypatch.setitem(PACKAGE_BUILD_CONSTRAINTS, "wfa2-lib", "h4ac6f70_2")
    assert get_environment_plan_id(plan) != environment_id
    assert materialize_committed_environment(tmp_path / "unsafe", plan) is None


def _load_template(name: str) -> dict[str, Any]:
    return json.loads((ROOT / "templates" / name).read_text(encoding="utf-8"))


def _node_types(workflow: dict[str, Any]) -> dict[str, str]:
    return {str(node["id"]): str(node["type"]) for node in workflow["nodes"]}


def _node_by_id(workflow: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(node for node in workflow["nodes"] if node["id"] == node_id)


def _output_validation(workflow: dict[str, Any], node_id: str, output: str) -> dict[str, Any]:
    node = _node_by_id(workflow, node_id)
    return node.get("ui", {}).get("validation", {}).get("outputs", {}).get(output, {})


def _has_edge(workflow: dict[str, Any], source: str, source_output: str, target: str, target_input: str) -> bool:
    return any(
        edge.get("from") == {"node": source, "output": source_output}
        and edge.get("to") == {"node": target, "input": target_input}
        for edge in workflow["edges"]
    )


def _target_input_count(workflow: dict[str, Any], target: str, target_input: str) -> int:
    return sum(edge.get("to") == {"node": target, "input": target_input} for edge in workflow["edges"])


def test_pangenomics_template_covers_pggb_odgi_qc_and_visualization() -> None:
    workflow = _load_template("pangenomics_graph_pipeline.json")
    node_types = _node_types(workflow)

    assert workflow["name"] == "Pangenomics Graph QC and Visualization"
    assert workflow["category"] == "Pangenomics"
    assert {"pangenomics", "pggb", "odgi", "graph", "visualization"}.issubset(set(workflow["tags"]))
    assert {
        "input_fasta",
        "pggb",
        "odgi_build",
        "odgi_viz",
        "odgi_stats",
        "image_preview",
    }.issubset(set(workflow["tools"]))

    assert node_types["haplotypes_001"] == "input_fasta"
    assert "validate_haplotypes_001" not in node_types
    assert node_types["pggb_001"] == "pggb"
    assert "validate_pggb_gfa_001" not in node_types
    assert node_types["odgi_build_001"] == "odgi_build"
    assert "validate_odgi_stats_001" not in node_types
    assert node_types["odgi_viz_001"] == "odgi_viz"
    assert node_types["odgi_stats_001"] == "odgi_stats"
    assert "validate_odgi_stats_json_001" not in node_types
    assert node_types["graph_image_preview_001"] == "image_preview"

    assert not _has_edge(workflow, "haplotypes_001", "reference", "validate_haplotypes_001", "input")
    assert _has_edge(workflow, "haplotypes_001", "reference", "pggb_001", "input_fasta")
    assert not _has_edge(workflow, "pggb_001", "smooth_gfa", "validate_pggb_gfa_001", "input")
    assert _has_edge(workflow, "pggb_001", "smooth_gfa", "odgi_build_001", "gfa_graph")
    assert _has_edge(workflow, "odgi_build_001", "graph_odgi", "odgi_viz_001", "gfa_graph")
    assert _has_edge(workflow, "odgi_build_001", "graph_odgi", "odgi_stats_001", "gfa_graph")
    assert not _has_edge(workflow, "odgi_build_001", "stats", "validate_odgi_stats_001", "input")
    assert not _has_edge(workflow, "odgi_stats_001", "stats_json", "validate_odgi_stats_json_001", "input")
    assert _has_edge(workflow, "odgi_viz_001", "viz_image", "graph_image_preview_001", "file")

    assert _target_input_count(workflow, "odgi_viz_001", "gfa_graph") == 1
    assert _target_input_count(workflow, "odgi_stats_001", "gfa_graph") == 1
    assert _target_input_count(workflow, "graph_image_preview_001", "file") == 1
    validation = validate_workflow(workflow, NodeRegistry.create_isolated())
    assert validation.valid, validation.errors


def test_pangenomics_template_validates_inputs_outputs_and_graph_parameters() -> None:
    workflow = _load_template("pangenomics_graph_pipeline.json")

    haplotype_validator = _output_validation(workflow, "haplotypes_001", "reference")
    pggb = _node_by_id(workflow, "pggb_001")
    gfa_validator = _output_validation(workflow, "pggb_001", "smooth_gfa")
    odgi_build = _node_by_id(workflow, "odgi_build_001")
    odgi_stats_validator = _output_validation(workflow, "odgi_build_001", "stats")
    odgi_viz = _node_by_id(workflow, "odgi_viz_001")
    odgi_stats = _node_by_id(workflow, "odgi_stats_001")

    assert _node_by_id(workflow, "haplotypes_001")["params"]["reference"] == (
        "https://raw.githubusercontent.com/pangenome/pggb/4225c6ce010553ef353c5ea13805e38c2016b503/data/HLA/DRB1-3123.fa.gz"
    )
    assert haplotype_validator["expected_format"] == "fasta"
    assert haplotype_validator["min_records"] == 12
    assert haplotype_validator["min_size_bytes"] > 0
    assert haplotype_validator["fail_on_error"] is True
    assert pggb["params"]["num_haplotypes"] == 12
    assert pggb["params"]["threads"] >= 8
    assert pggb["params"]["map_pct_id"] == 90
    assert pggb["params"]["segment_length"] == 5000
    assert pggb["params"]["min_match_length"] == 23
    assert pggb["params"]["poa_length_target"] == "700,1100"
    assert pggb["params"]["do_viz"] is False
    assert "graph_poas" not in pggb["params"]
    assert "consensus_spec" not in pggb["params"]
    assert "do_layout" not in pggb["params"]
    assert gfa_validator["expected_format"] == "text"
    assert gfa_validator["fail_on_error"] is True
    assert odgi_build["params"]["output_name"] == "pangenome_graph"
    assert odgi_build["params"]["validate"] is True
    assert odgi_stats_validator["expected_format"] == "json"
    assert odgi_stats_validator["fail_on_error"] is True
    assert odgi_viz["params"]["width"] == 1600
    assert odgi_viz["params"]["height"] == 260
    assert odgi_viz["params"]["show_paths"] is True
    assert odgi_viz["params"]["viz_mode"] == "gradient"
    assert odgi_stats["params"]["threads"] >= 4

    # Haplotypes come from PGGB's own pinned HLA-DRB1 example rather than a
    # bundled fixture. PGGB needs num_haplotypes distinct sequences each at
    # least segment_length long, so a single-contig reference — an easy wrong
    # substitution — would silently produce a meaningless graph. The pinned
    # upstream file carries 12 sequences of 11,065–15,931 bp, which is what
    # the parameters asserted above require.
    reference = _node_by_id(workflow, "haplotypes_001")["params"]["reference"]
    assert reference == (
        "https://raw.githubusercontent.com/pangenome/pggb/"
        "4225c6ce010553ef353c5ea13805e38c2016b503/data/HLA/DRB1-3123.fa.gz"
    )
    assert pggb["params"]["num_haplotypes"] == 12
    assert pggb["params"]["segment_length"] <= 11_065

    assert workflow["outputs"]["validated_haplotypes"] == "haplotypes_001"
    assert workflow["outputs"]["pggb_graph"] == "pggb_001"
    assert workflow["outputs"]["validated_graph_gfa"] == "pggb_001"
    assert workflow["outputs"]["odgi_graph"] == "odgi_build_001"
    assert workflow["outputs"]["odgi_build_stats"] == "odgi_build_001"
    assert workflow["outputs"]["odgi_stats"] == "odgi_stats_001"
    assert workflow["outputs"]["graph_visualization"] == "odgi_viz_001"


def test_pangenomics_template_is_discoverable_from_workflow_templates_api() -> None:
    from server import create_app

    with TestClient(create_app()) as client:
        list_response = client.get("/api/workflow_templates")
        template_response = client.get("/api/workflow_templates/pangenomics_graph_pipeline.json")

    assert list_response.status_code == 200
    listed = next(
        template
        for template in list_response.json()["templates"]
        if template["filename"] == "pangenomics_graph_pipeline.json"
    )
    assert listed["name"] == "Pangenomics Graph QC and Visualization"
    assert listed["category"] == "Pangenomics"
    assert listed["node_count"] >= 6
    assert "pggb" in listed["tools"]
    assert "odgi_viz" in listed["tools"]
    assert "PGGB Build" in listed["preview_steps"]

    assert template_response.status_code == 200
    assert template_response.json()["name"] == "Pangenomics Graph QC and Visualization"


@pytest.mark.asyncio
async def test_pangenomics_example_haplotypes_are_materialized_from_manifest(tmp_path: Path) -> None:
    fixture = next(
        spec for spec in EXAMPLE_DATA_MANIFEST if spec.category == "pangenomics" and spec.filename == "haplotypes.fa"
    )
    assert fixture.url == (
        "https://raw.githubusercontent.com/pangenome/pggb/"
        "e25486b9b219877eca82631a13953129386c8b09/data/HLA/DRB1-3123.fa.gz"
    )
    assert fixture.gunzip is True

    node = InputFASTANode()
    previews: list[tuple[str, str]] = []
    context = SimpleNamespace(
        workspace_dir=tmp_path,
        node_dir=tmp_path / "input_fasta",
        register_preview=lambda path, label=None: previews.append((str(path), str(label))),
    )

    result = await node.run(
        reference="examples/data/pangenomics/haplotypes.fa",
        output_dir=tmp_path / "node-output",
        context=context,
    )

    fasta_path = Path(result["outputs"]["reference"])
    assert fasta_path.exists()
    assert fasta_path.name == "haplotypes.fa"
    assert sum(line.startswith(">") for line in fasta_path.read_text(encoding="utf-8").splitlines()) == 12
    assert hashlib.sha256(fasta_path.read_bytes()).hexdigest() == (
        "ec471ac09235e0f9214eb46ebf2c0108cecdea52eca609de9e52ad51a6bf7a91"
    )
