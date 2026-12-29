"""Which packages a node asks for, and that the channels have them.

The names in ``tests/fixtures/conda_packages.json`` are those the solver found
when ``scripts/check_node_environments.py --write-names`` last ran: a node that
names another package fails here, without a network.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Iterator, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from bionodulo.environments.constants import (
    ENVIRONMENT_PACKAGE_VERSIONS,
    EXECUTABLE_TO_CONDA_PACKAGE,
    PACKAGE_MIN_VERSIONS,
    SYSTEM_PROGRAMS,
    conda_package_for_program,
    normalize_conda_package,
)
from bionodulo.environments.plan import (
    WorkflowEnvironmentPlan,
    _manifest_text_for_plan,
    get_environment_plan_id,
    node_environment_identity,
    node_packages,
    workflow_to_environment_plan,
)
from bionodulo.manager.resolver import resolve_workflow
from bionodulo.nodes.registry import NodeRegistry
from scripts import check_node_environments as check
from tests.support.builtin_registry import builtin_node_class

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "conda_packages.json"


class _OneNode:
    """A registry that knows one node type, ``tool``."""

    def __init__(
        self,
        *,
        programs: Sequence[str] = (),
        packages: Sequence[str] = (),
        r_packages: Sequence[str] = (),
        environment: str = "",
    ) -> None:
        self._node = type("Tool", (), {
            "REQUIRED_EXECUTABLES": list(programs),
            "REQUIRED_CONDA_PACKAGES": list(packages),
            "REQUIRED_R_PACKAGES": list(r_packages),
            "ENVIRONMENT": {"type": "pixi", "name": environment} if environment else {},
        })

    def get(self, node_type: str) -> Any:
        return self._node if node_type == "tool" else None


WORKFLOW = {"nodes": [{"id": "a", "type": "tool"}], "edges": []}


def _packages(**node: Any) -> set[str]:
    return node_packages({"type": "tool"}, _OneNode(**node))[0]


def _builtin_packages(node_id: str, registry: NodeRegistry) -> set[str]:
    return node_packages({"type": node_id}, registry)[0]


def _active_nodes(registry: NodeRegistry) -> Iterator[tuple[str, Any]]:
    return ((node_id, node) for node_id, node in sorted(registry.all().items()) if not node.DEPRECATED)


@pytest.mark.parametrize("node_id, expected", [
    ("emboss_banana", {"emboss"}),
    ("emboss_needle", {"emboss"}),
    ("raven", {"raven-assembler"}),
    ("beacon2_analyses", {"beacon2-import"}),
    # GAMMA is a Python program whose package sets no ceiling on the
    # interpreter, so its own environment asks for python as well.
    ("gamma", {"gamma", "python"}),
    # CAT pads its tables with code of the app, started by the environment's python (N1433).
    ("cat_contigs", {"cat", "python"}),
    ("chewbbaca_allelecall", {"blast", "chewbbaca", "fasttree", "unzip", "zip"}),
    ("krona_build_taxonomy", {"krona", "perl"}),
])
def test_a_program_of_a_named_package_is_no_package_itself(
    node_id: str, expected: set[str], builtin_registry: NodeRegistry,
) -> None:
    assert _builtin_packages(node_id, builtin_registry) == expected


@pytest.mark.parametrize("node_id, brings", [
    ("amrfinderplus", {"python"}),
    ("cat_bins", {"python"}),
    ("cactus_export", {"hal2vg"}),
    ("emboss_emma", {"clustalw"}),
    ("emboss_eprimer3", {"primer3"}),
    ("igv_snapshot", {"pysam", "pybigwig"}),
    ("melt_mobile_elements", {"bowtie2"}),
    ("minigraph_cactus", {"vg", "hal2vg", "gfaffix", "vcfbub", "odgi", "mash"}),
])
def test_a_node_names_the_programs_its_tool_starts_itself(
    node_id: str, brings: set[str], builtin_registry: NodeRegistry,
) -> None:
    assert brings <= _builtin_packages(node_id, builtin_registry)


def test_the_table_still_adds_a_package_beside_the_named_ones() -> None:
    assert _packages(packages=["emboss"], programs=["banana", "bgzip"]) == {"emboss", "htslib"}


def test_a_node_that_names_no_package_gets_the_one_its_program_is_called_after() -> None:
    assert _packages(programs=["vsearch", "SeqFu"]) == {"vsearch", "seqfu"}


def test_an_r_package_counts_as_a_named_package() -> None:
    assert _packages(programs=["plot_things"], r_packages=["ggplot2"]) == {"r-ggplot2", "r-base"}


@pytest.mark.parametrize("program", [
    "combine.py", "run_FragGeneScan.pl", "draw_fusions.R", "bbmap.sh", "tool.jar",
    "bin/tool", "/opt/tool/run", "C:\\tools\\run", "two words", "",
    "sh", "bash", "sed", "cut", "gzip", "gunzip", "cat", "chmod", "mktemp",
])
def test_a_script_a_path_or_a_system_program_is_never_a_package(program: str) -> None:
    assert conda_package_for_program(program) == ""
    assert _packages(programs=[program]) == set()


def test_no_system_program_stands_in_the_table() -> None:
    assert SYSTEM_PROGRAMS.isdisjoint(EXECUTABLE_TO_CONDA_PACKAGE)


def test_a_package_in_two_spellings_is_one_package() -> None:
    assert _packages(packages=["CAT", "cat"]) == {"cat"}
    assert _packages(packages=["GAMMA"]) == {"gamma"}


def test_a_node_the_registry_does_not_know_follows_the_same_rule() -> None:
    stored = {"required_executables": ["banana"], "required_conda_packages": ["emboss"]}
    assert node_packages({"type": "gone", "node_info": stored}, _OneNode())[0] == {"emboss"}
    del stored["required_conda_packages"]
    assert node_packages({"type": "gone", "node_info": stored}, _OneNode())[0] == {"banana"}


def test_the_dependency_check_names_the_same_package_for_a_program() -> None:
    programs = ["bp159-tool", "bp159-tool.py"]
    report = resolve_workflow(WORKFLOW, _OneNode(programs=programs))
    assert {item.name: item.conda_package for item in report.missing_executables} == {
        "bp159-tool": "bp159-tool",
        "bp159-tool.py": "",
    }


def test_a_package_name_with_a_dot_is_one_key_of_the_manifest() -> None:
    plan = WorkflowEnvironmentPlan(default_packages=("r-base", "r-data.table"))
    manifest = _manifest_text_for_plan(plan)
    assert '"r-data.table" = "*"' in manifest
    assert '\nr-base = "4.5.3"' in manifest
    assert set(tomllib.loads(manifest)["dependencies"]) == {"r-base", "r-data.table"}


def test_a_named_environment_has_versions_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PACKAGE_MIN_VERSIONS, "numpy", "2.4.4")
    monkeypatch.setitem(ENVIRONMENT_PACKAGE_VERSIONS, "old", {"numpy": "1.26.4"})
    plan = WorkflowEnvironmentPlan(
        default_packages=("numpy",), named_environments=(("new", ("numpy",)), ("old", ("numpy", "zlib"))),
    )
    manifest = tomllib.loads(_manifest_text_for_plan(plan))
    assert manifest["dependencies"] == {"numpy": "2.4.4"}
    assert manifest["feature"]["new"]["dependencies"] == {"numpy": "2.4.4"}
    assert manifest["feature"]["old"]["dependencies"] == {"numpy": "1.26.4", "zlib": "*"}

    registry = _OneNode(packages=["numpy"], environment="old")
    before = get_environment_plan_id(plan), node_environment_identity({"type": "tool"}, registry)
    assert before[1] == {"name": "old", "packages": {"numpy": "1.26.4"}}
    monkeypatch.setitem(ENVIRONMENT_PACKAGE_VERSIONS, "old", {"numpy": "1.26.3"})
    after = get_environment_plan_id(plan), node_environment_identity({"type": "tool"}, registry)
    assert before[0] != after[0]
    assert before[1] != after[1]


def test_the_coverage_report_gets_the_versions_its_script_reads(builtin_registry: NodeRegistry) -> None:
    identity = node_environment_identity({"type": "CoverageReport2"}, builtin_registry)
    assert identity is not None
    assert (identity["packages"]["bedtools"], identity["packages"]["samtools"]) == ("2.17.0", "0.1.18")


def test_a_package_can_come_from_one_channel() -> None:
    plan = WorkflowEnvironmentPlan(default_packages=("argparse",))
    assert tomllib.loads(_manifest_text_for_plan(plan))["dependencies"] == {
        "argparse": {"version": "*", "channel": "bioconda"},
    }


def test_every_version_of_a_named_environment_belongs_to_a_node(builtin_registry: NodeRegistry) -> None:
    asked: dict[str, set[str]] = {}
    for node_id in builtin_registry.all():
        identity = node_environment_identity({"type": node_id}, builtin_registry)
        if identity is not None:
            asked.setdefault(identity["name"], set()).update(identity["packages"])
    for name, versions in ENVIRONMENT_PACKAGE_VERSIONS.items():
        assert set(versions) <= asked.get(name, set()), name


def test_every_package_a_node_asks_for_is_one_the_solver_found(builtin_registry: NodeRegistry) -> None:
    known = set(json.loads(FIXTURE.read_text(encoding="utf-8"))["packages"])
    unknown = {
        node_id: sorted(missing)
        for node_id, _node in _active_nodes(builtin_registry)
        if (missing := _builtin_packages(node_id, builtin_registry) - known)
    }
    assert not unknown, (
        f"no channel is known to have these packages: {unknown}. Correct the name, or run "
        "scripts/check_node_environments.py --write-names if a channel has it."
    )


def test_every_package_a_node_asks_for_has_a_channel_name(builtin_registry: NodeRegistry) -> None:
    for node_id, _node in _active_nodes(builtin_registry):
        for package in _builtin_packages(node_id, builtin_registry):
            assert package == normalize_conda_package(package), (node_id, package)


@pytest.mark.parametrize("node_id", ["deepvariant", "emboss_eprimer32", "metaboanalyst_stats"])
def test_a_node_whose_tool_no_channel_has_says_so(node_id: str) -> None:
    node = builtin_node_class(node_id)
    assert node.DEPRECATED is True
    assert "No conda channel has" in node.DEPRECATION_MESSAGE


# The script that asks the solver.


def _manifest(*packages: str) -> str:
    return _manifest_text_for_plan(WorkflowEnvironmentPlan(default_packages=packages))


def test_the_check_solves_each_environment_once_for_linux(builtin_registry: NodeRegistry) -> None:
    manifests = check.manifests_of_nodes(builtin_registry)
    nodes = [node_id for ids in manifests.values() for node_id in ids]
    assert len(nodes) == len(set(nodes))
    assert set(nodes) == {
        node_id for node_id, _node in _active_nodes(builtin_registry) if _builtin_packages(node_id, builtin_registry)
    }
    assert all('platforms = ["linux-64"]' in manifest for manifest in manifests)


def test_the_check_reads_the_packages_of_named_environments_too() -> None:
    registry = _OneNode(packages=["numpy", "scipy"], environment="old")
    manifest = _manifest_text_for_plan(workflow_to_environment_plan(WORKFLOW, registry))
    assert check.packages_of_manifest(manifest) == {"numpy", "scipy"}


def test_the_check_also_asks_about_every_environment_with_all_its_nodes(
    builtin_registry: NodeRegistry,
) -> None:
    """A workflow may hold any of them, so the whole environment has to solve at once."""
    environments = check.manifests_of_named_environments(builtin_registry)
    labels = [label for labels in environments.values() for label in labels]
    assert len(labels) == len(set(labels))

    named = {
        identity["name"]
        for node_id, _node in _active_nodes(builtin_registry)
        if (identity := node_environment_identity({"type": node_id}, builtin_registry)) is not None
        and identity["name"] != "default"
    }
    assert set(labels) == {f"environment {name} with all its nodes" for name in named}

    everything = check.manifests_to_solve(builtin_registry)
    alone = check.manifests_of_nodes(builtin_registry)
    beside = check.manifests_beside_common_tools(builtin_registry)
    assert set(everything) == set(alone) | set(environments) | set(beside)
    for manifest, names in everything.items():
        assert names == alone.get(manifest, []) + environments.get(manifest, []) + beside.get(manifest, [])


def test_the_check_reads_the_exact_versions_a_manifest_asks_for() -> None:
    """A range or a wildcard says nothing about one version being in a channel."""
    plan = WorkflowEnvironmentPlan(
        default_packages=("samtools", "argparse"), named_environments=(("old", ("numpy", "zlib", "r-base")),),
    )
    assert check.exact_versions_of_manifest(_manifest_text_for_plan(plan)) == {
        "samtools": {"1.23.1"},
        "numpy": {"2.4.4"},
        "r-base": {"4.5.3"},
    }


@pytest.mark.parametrize("output, cause", [
    ("Error:   × duplicate key: `cat`\n 8 │ CAT = \"*\"", "one package written twice"),
    (
        "  ╰─▶ Cannot solve the request because of: No candidates were found for cute-\n      sv >=2.1.1.",
        "no channel has cute-sv",
    ),
    ("  ╰─▶ No candidates were found for\n      metabat2 ==2.18.23.", "no channel has metabat2"),
    (
        "scipy ==1.14.0 cannot be installed\n └─ scipy 1.14.0 would require\n"
        "   └─ numpy >=1.23.5,<2.3, for which no candidates were found.",
        "versions exclude each other",
    ),
])
def test_the_check_names_the_cause(output: str, cause: str) -> None:
    assert check.cause_of(output) == cause


def test_the_check_goes_on_where_it_stopped(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    first, second, third = _manifest("bwa"), _manifest("samtools"), _manifest("star")
    answers = {first: check.Answer(True), second: check.Answer(None, "no network"), third: check.Answer(False, "why")}
    assert check.solve_all([first, second, third], answers.__getitem__, state=state) == answers

    asked: list[str] = []

    def solve(manifest: str) -> check.Answer:
        asked.append(manifest)
        return check.Answer(True)

    again = check.solve_all([first, second, third], solve, state=state)
    assert asked == [second]
    assert again == {**answers, second: check.Answer(True)}
    assert check.read_state(state) == again


def test_the_check_fails_with_the_list_of_nodes() -> None:
    good, bad, silent = _manifest("bwa"), _manifest("samtools"), _manifest("star")
    nodes = {good: ["a"], bad: ["c", "b"], silent: ["d"]}
    answers = {good: check.Answer(True), bad: check.Answer(False, "no channel has x\nlong text"), silent: check.Answer(None)}

    lines, code = check.report(nodes, answers)
    assert code == 1
    assert lines[1:] == ["no channel has x: b, c", "no answer: d"]
    assert check.report({good: ["a"], silent: ["d"]}, answers)[1] == 2
    assert check.report({good: ["a"]}, answers)[1] == 0


def test_the_check_records_only_the_names_the_solver_found(tmp_path: Path) -> None:
    path = tmp_path / "names.json"
    answers = {
        _manifest("bwa", "r-data.table"): check.Answer(True),
        _manifest("banana"): check.Answer(False, "no channel has banana"),
    }
    check.write_names(path, answers, date(2026, 1, 2))
    assert b"\r" not in path.read_bytes()
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["packages"] == ["bwa", "r-data.table"]
    assert document["checked"] == "2026-01-02"
    # r-data.table is unpinned, so the solver's answer says nothing about a version of it.
    assert document["versions"] == {"bwa": ["0.7.19"]}
