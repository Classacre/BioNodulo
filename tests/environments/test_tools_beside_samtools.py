"""A tool that cannot be installed beside samtools and bcftools stands in an environment of its own.

Those two are in the common environment of nearly every workflow, so a step
whose tool the solver refuses beside them could only ever run alone. No
network: ``scripts/check_node_environments.py --write-names`` asked the solver
and recorded its answers.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from bionodulo.environments.constants import PACKAGE_MIN_VERSIONS
from bionodulo.environments.plan import _bare_version, node_environment_identity, workflow_to_environment_plan
from bionodulo.environments.tool_versions import (
    TOOL_ENVIRONMENT_VERSIONS,
    TOOLS_APART_FROM_QUAST,
    TOOLS_APART_FROM_SAMTOOLS,
)
from bionodulo.execution.engine.env_prefix import WorkflowEnv, env_prefix_for_node, tool_bin_dirs_for_node
from bionodulo.nodes.registry import NodeRegistry
from scripts import check_node_environments as check

RECORD = Path(__file__).resolve().parents[1] / "fixtures" / "tools_beside_samtools.json"
ASK_AGAIN = "Run scripts/check_node_environments.py --write-names: it asks the solver."


@pytest.fixture(scope="module")
def record() -> dict[str, Any]:
    return json.loads(RECORD.read_text(encoding="utf-8"))


@pytest.fixture
def tool_sets(builtin_registry: NodeRegistry) -> list[check.ToolSet]:
    return check.tool_sets(builtin_registry)


def _workflow(*node_ids: str) -> dict[str, Any]:
    return {
        "nodes": [{"id": f"n{index}", "type": node_id, "params": {}} for index, node_id in enumerate(node_ids)],
        "edges": [],
    }


def test_the_solver_was_asked_with_the_samtools_and_bcftools_of_today(record: dict[str, Any]) -> None:
    """Another release of either can refuse tools this one accepts."""
    assert record["beside"] == check.spelled(check.COMMON_TOOLS), ASK_AGAIN


def test_every_tool_of_the_common_environment_stands_beside_samtools_and_bcftools(
    record: dict[str, Any], tool_sets: list[check.ToolSet],
) -> None:
    common = [tools for tools in tool_sets if not tools.apart]
    refused = {tools.nodes: check.spelled(tools.packages) for tools in common
               if check.spelled(tools.packages) in record["refused"]}
    assert not refused, (
        f"the solver refuses these beside samtools and bcftools: {refused}. "
        "Give the tool a line in TOOLS_APART_FROM_SAMTOOLS (bionodulo/environments/tool_versions.py)."
    )
    unknown = {tools.nodes: check.spelled(tools.packages) for tools in common
               if check.spelled(tools.packages) not in record["accepted"]}
    assert not unknown, f"nobody asked the solver about these beside samtools and bcftools: {unknown}. {ASK_AGAIN}"


def test_no_tool_stands_apart_without_the_solver_having_refused_it(
    record: dict[str, Any], tool_sets: list[check.ToolSet],
) -> None:
    needless = {tools.nodes: check.spelled(tools.packages) for tools in tool_sets
                if tools.apart and check.spelled(tools.packages) not in record["refused"]}
    assert not needless, f"these could stand in the common environment, or nobody asked: {needless}. {ASK_AGAIN}"


def test_every_environment_of_the_list_holds_a_node(builtin_registry: NodeRegistry) -> None:
    used = {
        identity["name"]
        for node_id, node in builtin_registry.all().items()
        if not node.DEPRECATED and (identity := node_environment_identity({"type": node_id}, builtin_registry))
    }
    assert set(TOOLS_APART_FROM_SAMTOOLS) <= used


def test_a_tool_that_stands_apart_keeps_the_version_the_app_shares() -> None:
    """The solver was asked about that version, and the step computes what it computed before."""
    for environment, versions in {**TOOLS_APART_FROM_SAMTOOLS, **TOOLS_APART_FROM_QUAST}.items():
        # The environment may pin a helper on top, never another release of the tool.
        assert versions.items() <= TOOL_ENVIRONMENT_VERSIONS[environment].items()
        for package, version in versions.items():
            assert _bare_version(version) == _bare_version(PACKAGE_MIN_VERSIONS[package]), (environment, package)


@pytest.mark.parametrize("node_ids, default, named", [
    (("bcftools_view", "vep"), "bcftools", {"ensembl-vep": ("ensembl-vep",)}),
    (("samtools_view", "prokka"), "samtools", {"prokka": ("prokka",)}),
])
def test_an_ordinary_workflow_keeps_the_two_apart(
    node_ids: tuple[str, ...], default: str, named: dict[str, tuple[str, ...]], builtin_registry: NodeRegistry,
) -> None:
    plan = workflow_to_environment_plan(_workflow(*node_ids), builtin_registry)
    assert default in plan.default_packages
    assert dict(plan.named_environments) == named
    assert not set(named) & set(plan.default_packages)


def test_blast_search_fits_into_a_workflow_with_quast(builtin_registry: NodeRegistry) -> None:
    """QUAST 5.3.0 needs BLAST 2.16 and BLAST Search needs 2.17.0, so the solver refuses them side by side."""
    plan = workflow_to_environment_plan(_workflow("quast", "bp_blast", "bp_seq_stats", "samtools_view"), builtin_registry)
    assert plan.default_packages == ("biopython", "quast", "samtools", "setuptools")
    assert dict(plan.named_environments) == {"blast": ("biopython", "blast")}
    assert node_environment_identity({"type": "bp_blast"}, builtin_registry) == {
        "name": "blast",
        "packages": {"biopython": PACKAGE_MIN_VERSIONS["biopython"], "blast": "==2.17.0"},
    }


def test_a_step_that_stands_apart_starts_there_and_the_common_steps_still_find_its_programs(
    builtin_registry: NodeRegistry,
) -> None:
    folder = "/envs/abc/.pixi/envs/ensembl-vep/bin"
    workflow_env = WorkflowEnv(ready=True, manifest_path=Path("/envs/abc/pixi.toml"), tool_bin_dirs=(folder,))
    assert env_prefix_for_node(builtin_registry, {"type": "vep"}, workflow_env)[-3:] == ["-e", "ensembl-vep", "--"]
    assert tool_bin_dirs_for_node(builtin_registry, {"type": "vep"}, workflow_env) == ()
    assert tool_bin_dirs_for_node(builtin_registry, {"type": "bcftools_view"}, workflow_env) == (folder,)


# The script that asks the solver.


def test_the_check_asks_about_every_tool_beside_samtools_and_bcftools(
    builtin_registry: NodeRegistry, tool_sets: list[check.ToolSet],
) -> None:
    beside = check.manifests_beside_common_tools(builtin_registry)
    assert beside.items() <= {
        manifest: [name for name in names if name.endswith("beside samtools and bcftools")]
        for manifest, names in check.manifests_to_solve(builtin_registry).items()
    }.items()
    asked = {name.split(" ")[0] for names in beside.values() for name in names}
    apart = {node_id for tools in tool_sets if tools.apart for node_id in tools.nodes}
    assert {"bwa_mem", "samtools_view"} <= asked
    assert {"vep", "prokka", "minigraph_cactus"} <= apart
    assert not asked & apart
    for tools in tool_sets:
        assert {*tools.packages, "samtools", "bcftools"} == check.packages_of_manifest(tools.manifest)


def test_the_record_holds_what_the_solver_said_and_no_more(tmp_path: Path) -> None:
    good = check.ToolSet(("bwa", "samtools"), ("a",), apart=False)
    bad = check.ToolSet(("prokka",), ("b",), apart=True)
    silent = check.ToolSet(("star",), ("c",), apart=False)
    answers = {
        good.manifest: check.Answer(True),
        bad.manifest: check.Answer(False, "versions exclude each other"),
        silent.manifest: check.Answer(None, "no network"),
    }
    path = tmp_path / "record.json"
    check.write_tool_sets(path, [good, bad, silent], answers, date(2026, 1, 2))
    assert b"\r" not in path.read_bytes()
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["accepted"] == [f"bwa {PACKAGE_MIN_VERSIONS['bwa']}, samtools {PACKAGE_MIN_VERSIONS['samtools']}"]
    assert document["refused"] == [f"prokka {PACKAGE_MIN_VERSIONS['prokka']}"]
    assert document["checked"] == "2026-01-02"
