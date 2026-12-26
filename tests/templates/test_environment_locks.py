"""Every shipped template that needs packages has a committed environment lock,
and the audit that CI runs says so or says why not."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from bionodulo.environments.lockfiles import materialize_committed_environment
from bionodulo.environments.plan import (
    WorkflowEnvironmentPlan,
    generate_environment_manifest,
    get_environment_plan_id,
    workflow_to_environment_plan,
)
from bionodulo.nodes.registry import NodeRegistry
from scripts.audit_template_environment_locks import (
    audit_template_environment_locks,
    format_report,
    gate_problems,
    main,
)
from tests.support.templates import load_template, template_paths

LOCKS_DIR = Path(__file__).resolve().parents[2] / "bionodulo" / "environments" / "locks"
# Templates whose nodes install nothing.
NEEDS_NO_PACKAGES = {"protein_structure_database_workflow"}
VARIANT_TEMPLATES = ("variant_calling_pipeline", "wgs_variant_pipeline")

SAMTOOLS = WorkflowEnvironmentPlan(default_packages=("samtools",))


class StubNode:
    REQUIRED_CONDA_PACKAGES = ["samtools"]
    REQUIRED_EXECUTABLES: list[str] = []
    REQUIRED_R_PACKAGES: list[str] = []


class StubRegistry:
    @staticmethod
    def get(node_type: str) -> type[StubNode] | None:
        return StubNode if node_type == "tool" else None


def _write_template(path: Path, node_type: str) -> None:
    path.write_text(
        json.dumps({"nodes": [{"id": "node", "type": node_type}], "edges": []}),
        encoding="utf-8",
    )


def _write_minimal_lock(path: Path, environment_names: tuple[str, ...] = ("default",)) -> None:
    lines = [
        "version: 7",
        "platforms:",
        "- name: linux-64",
        "environments:",
    ]
    for name in environment_names:
        lines.extend(
            (
                f"  {name}:",
                "    packages:",
                "      linux-64:",
                f"      - conda: https://example.invalid/linux-64/{name}-1.0-0.conda",
            )
        )
    lines.extend(
        (
            "packages:",
            "- conda: https://example.invalid/linux-64/package-1.0-0.conda",
            "  sha256: " + "a" * 64,
            "",
        )
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def test_audit_reports_missing_bundle_with_stable_actionable_inventory(tmp_path: Path) -> None:
    templates = tmp_path / "templates"
    locks = tmp_path / "locks"
    templates.mkdir()
    locks.mkdir()
    _write_template(templates / "z_template.json", "tool")
    _write_template(templates / "a_template.json", "tool")

    report = audit_template_environment_locks(templates, locks, StubRegistry())
    environment_id = get_environment_plan_id(SAMTOOLS)

    assert report.ok is False
    assert [record.template for record in report.records] == ["a_template.json", "z_template.json"]
    assert {record.status for record in report.records} == {"missing"}
    assert {record.environment_id for record in report.records} == {environment_id}
    assert {record.packages for record in report.records} == {("samtools",)}
    assert format_report(report).splitlines() == [
        "official template environment locks: FAIL",
        f"MISSING a_template.json environment={environment_id} packages=[samtools] "
        f"expected=[{environment_id}/pixi.toml,{environment_id}/pixi.lock] "
        "detail=expected pixi.toml and pixi.lock",
        f"MISSING z_template.json environment={environment_id} packages=[samtools] "
        f"expected=[{environment_id}/pixi.toml,{environment_id}/pixi.lock] "
        "detail=expected pixi.toml and pixi.lock",
        "summary: templates=2 base=0 locked=0 missing=2 invalid=0",
        "Generate and review the listed bundles in bionodulo/environments/locks; "
        "this audit does not run pixi lock or install packages.",
    ]


def test_audit_accepts_an_exact_linux_64_bundle_without_running_pixi(tmp_path: Path) -> None:
    templates = tmp_path / "templates"
    locks = tmp_path / "locks"
    templates.mkdir()
    locks.mkdir()
    _write_template(templates / "tool.json", "tool")
    environment_id = get_environment_plan_id(SAMTOOLS)
    bundle = locks / environment_id
    generate_environment_manifest(bundle, SAMTOOLS)
    _write_minimal_lock(bundle / "pixi.lock")

    report = audit_template_environment_locks(templates, locks, StubRegistry())

    assert report.ok is True
    assert report.records[0].status == "locked"
    assert format_report(report).splitlines() == [
        "official template environment locks: PASS",
        "summary: templates=1 base=0 locked=1 missing=0 invalid=0",
    ]


def test_audit_rejects_unknown_nodes_and_incomplete_or_stale_bundles(tmp_path: Path) -> None:
    templates = tmp_path / "templates"
    locks = tmp_path / "locks"
    templates.mkdir()
    locks.mkdir()
    _write_template(templates / "unknown.json", "unknown")
    _write_template(templates / "tool.json", "tool")
    environment_id = get_environment_plan_id(SAMTOOLS)
    bundle = locks / environment_id
    bundle.mkdir()
    (bundle / "pixi.toml").write_text("stale\n", encoding="utf-8")

    report = audit_template_environment_locks(templates, locks, StubRegistry())
    by_template: dict[str, Any] = {record.template: record for record in report.records}

    assert by_template["unknown.json"].status == "invalid"
    assert by_template["unknown.json"].detail == "unknown node types: unknown"
    assert by_template["tool.json"].status == "invalid"
    assert by_template["tool.json"].detail == "incomplete bundle; missing pixi.lock"

    _write_minimal_lock(bundle / "pixi.lock")
    report = audit_template_environment_locks(templates, locks, StubRegistry())
    by_template = {record.template: record for record in report.records}
    assert by_template["tool.json"].detail == "pixi.toml does not match the current package constraints"


def test_audit_requires_every_named_environment_in_the_same_lock(tmp_path: Path) -> None:
    class MantaNode:
        REQUIRED_CONDA_PACKAGES = ["manta"]
        REQUIRED_EXECUTABLES: list[str] = []
        REQUIRED_R_PACKAGES: list[str] = []
        ENVIRONMENT = {"type": "pixi", "name": "manta"}

    class MultiRegistry:
        @staticmethod
        def get(node_type: str) -> type | None:
            return {"tool": StubNode, "manta": MantaNode}.get(node_type)

    templates = tmp_path / "templates"
    locks = tmp_path / "locks"
    templates.mkdir()
    locks.mkdir()
    workflow = {
        "nodes": [
            {"id": "tool", "type": "tool"},
            {"id": "manta", "type": "manta"},
        ],
        "edges": [],
    }
    (templates / "variant.json").write_text(json.dumps(workflow), encoding="utf-8")
    plan = workflow_to_environment_plan(workflow, MultiRegistry())
    bundle = locks / get_environment_plan_id(plan)
    generate_environment_manifest(bundle, plan)
    _write_minimal_lock(bundle / "pixi.lock")

    report = audit_template_environment_locks(templates, locks, MultiRegistry())
    assert report.records[0].status == "invalid"
    assert report.records[0].detail == "pixi.lock has no valid linux-64 environments: default, manta"

    _write_minimal_lock(bundle / "pixi.lock", ("default", "manta"))
    report = audit_template_environment_locks(templates, locks, MultiRegistry())
    assert report.ok is True
    assert report.records[0].environment_names == ("default", "manta")


def test_a_known_failure_is_accepted_only_while_it_still_fails(tmp_path: Path, capsys: Any) -> None:
    templates = tmp_path / "templates"
    locks = tmp_path / "locks"
    templates.mkdir()
    locks.mkdir()
    _write_template(templates / "known.json", "unknown")
    _write_template(templates / "base.json", "note")
    arguments = ["--templates-dir", str(templates), "--locks-dir", str(locks)]

    assert main(arguments) == 1
    assert main([*arguments, "--known-failure", "known.json"]) == 0
    assert "only the known failures remain (known.json)" in capsys.readouterr().err

    _write_template(templates / "regressed.json", "unknown")
    assert main([*arguments, "--known-failure", "known.json"]) == 1
    assert "gate: regressed.json has no usable environment lock" in capsys.readouterr().err

    (templates / "regressed.json").unlink()
    _write_template(templates / "known.json", "note")
    assert main([*arguments, "--known-failure", "known.json"]) == 1
    assert "known.json is listed as a known failure but passes" in capsys.readouterr().err


def test_the_gate_has_the_same_verdict_as_the_report_without_known_failures(tmp_path: Path) -> None:
    templates = tmp_path / "templates"
    templates.mkdir()
    assert gate_problems(audit_template_environment_locks(templates, tmp_path, StubRegistry())) == [
        "no JSON workflow templates were found"
    ]
    _write_template(templates / "unknown.json", "unknown")
    report = audit_template_environment_locks(templates, tmp_path, StubRegistry())
    assert report.ok is False
    assert gate_problems(report) == ["unknown.json has no usable environment lock"]


def test_the_audit_reads_a_template_at_every_level_as_its_environment_plan_does(tmp_path: Path) -> None:
    class BwaNode:
        REQUIRED_CONDA_PACKAGES = ["bwa"]
        REQUIRED_EXECUTABLES: list[str] = []
        REQUIRED_R_PACKAGES: list[str] = []

    class NestedRegistry:
        @staticmethod
        def get(node_type: str) -> type | None:
            return {"tool": StubNode, "bwa": BwaNode}.get(node_type)

    def subgraph(*nodes: dict[str, Any]) -> dict[str, Any]:
        return {"id": "sg", "type": "subgraph", "params": {"workflow": {"nodes": list(nodes), "edges": []}}}

    templates = tmp_path / "templates"
    locks = tmp_path / "locks"
    templates.mkdir()
    locks.mkdir()
    nested = {
        "nodes": [
            {"id": "frame", "type": "group"},
            {"id": "why", "type": "note"},
            {"id": "index", "type": "bwa"},
            subgraph({"id": "frame", "type": "group"}, {"id": "sort", "type": "tool"}),
        ],
        "edges": [],
    }
    (templates / "nested.json").write_text(json.dumps(nested), encoding="utf-8")
    unknown_inside = {"nodes": [subgraph({"id": "x", "type": "not_installed"})], "edges": []}
    (templates / "unknown_inside.json").write_text(json.dumps(unknown_inside), encoding="utf-8")

    by_template = {
        record.template: record
        for record in audit_template_environment_locks(templates, locks, NestedRegistry()).records
    }

    plan = WorkflowEnvironmentPlan(default_packages=("bwa", "samtools"))
    assert by_template["nested.json"].status == "missing"
    assert by_template["nested.json"].packages == ("bwa", "samtools")
    assert by_template["nested.json"].environment_id == get_environment_plan_id(plan)
    assert by_template["unknown_inside.json"].status == "invalid"
    assert by_template["unknown_inside.json"].detail == "unknown node types: not_installed"

    generate_environment_manifest(locks / get_environment_plan_id(plan), plan)
    _write_minimal_lock(locks / get_environment_plan_id(plan) / "pixi.lock")
    nested_record = audit_template_environment_locks(templates, locks, NestedRegistry()).records[0]
    assert (nested_record.template, nested_record.status) == ("nested.json", "locked")


def test_the_committed_locks_cover_the_shipped_templates(builtin_registry: NodeRegistry) -> None:
    report = audit_template_environment_locks(registry=builtin_registry)

    assert gate_problems(report) == [], format_report(report)


@pytest.mark.parametrize("name", [path.stem for path in template_paths()])
def test_a_template_installs_exactly_the_committed_lock(
    name: str, tmp_path: Path, builtin_registry: NodeRegistry
) -> None:
    plan = workflow_to_environment_plan(load_template(name), builtin_registry)
    if name in NEEDS_NO_PACKAGES:
        assert not plan.all_packages, plan.all_packages
        return
    committed = LOCKS_DIR / get_environment_plan_id(plan) / "pixi.lock"

    digest = materialize_committed_environment(tmp_path, plan)

    assert digest == hashlib.sha256(committed.read_bytes()).hexdigest()
    assert (tmp_path / "pixi.lock").read_bytes() == committed.read_bytes()


def test_the_variant_calling_environment_is_the_one_that_was_locked(builtin_registry: NodeRegistry) -> None:
    plan = workflow_to_environment_plan(load_template("variant_calling_pipeline"), builtin_registry)

    # One pinned id, so that a change of what a template installs is noticed even
    # when a matching lock was committed with it. Solve the new lock with
    # scripts/solve_env_lock.py, review it, then update the id here.
    assert get_environment_plan_id(plan) == "4997531d441c35bf"


@pytest.mark.parametrize("name", VARIANT_TEMPLATES)
def test_variant_templates_keep_manta_and_its_python_2_in_their_own_environment(
    name: str, builtin_registry: NodeRegistry
) -> None:
    plan = workflow_to_environment_plan(load_template(name), builtin_registry)

    assert plan.environment_names == ("default", "manta")
    assert plan.packages_for("manta") == ("manta",)
    assert "manta" not in plan.default_packages
    assert {"bcftools", "htslib", "samtools"} <= set(plan.default_packages)

    lock = yaml.safe_load((LOCKS_DIR / get_environment_plan_id(plan) / "pixi.lock").read_text(encoding="utf-8"))
    urls = {
        environment: {
            item["conda"] for item in lock["environments"][environment]["packages"]["linux-64"] if "conda" in item
        }
        for environment in plan.environment_names
    }
    assert any("/python-2.7." in url for url in urls["manta"])
    assert any("/manta-" in url for url in urls["manta"])
    assert not any("/manta-" in url for url in urls["default"])
    assert not any("/samtools-" in url or "/bcftools-" in url for url in urls["manta"])


def test_quast_has_setuptools_beside_it_in_every_template_lock(builtin_registry: NodeRegistry) -> None:
    """QUAST imports distutils when it starts. Python has not had that module since 3.12, setuptools has it,
    and the solver does not know that QUAST needs it."""
    bundles = {
        get_environment_plan_id(workflow_to_environment_plan(load_template(path.stem), builtin_registry))
        for path in template_paths()
        if path.stem not in NEEDS_NO_PACKAGES
    }
    with_quast: set[tuple[str, str]] = set()
    for bundle in sorted(bundles):
        text = (LOCKS_DIR / bundle / "pixi.lock").read_text(encoding="utf-8")
        if "/quast-" not in text:
            continue
        for name, environment in yaml.safe_load(text)["environments"].items():
            for platform, packages in environment["packages"].items():
                files = [item["conda"].rsplit("/", 1)[-1] for item in packages if "conda" in item]
                if any(file.startswith("quast-") for file in files):
                    with_quast.add((bundle, platform))
                    assert any(file.startswith("setuptools-") for file in files), (bundle, name, platform)

    assembly = get_environment_plan_id(
        workflow_to_environment_plan(load_template("assembly_pipeline"), builtin_registry)
    )
    assert {(assembly, "linux-64"), (assembly, "osx-64")} <= with_quast
