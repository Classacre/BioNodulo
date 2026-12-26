"""A version a person's own step names is the one its environment holds, or the plan says why not."""
from __future__ import annotations

import asyncio
import hashlib
import itertools
import json
import tomllib
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.environments import pixi
from bionodulo.environments.constants import ENVIRONMENT_PACKAGE_VERSIONS, PACKAGE_MIN_VERSIONS
from bionodulo.environments.custom_steps import _allows, _compare, agreed_version, packages_a_step_names
from bionodulo.environments.plan import (
    WorkflowEnvironmentPlan,
    _manifest_text_for_plan,
    get_environment_plan_id,
    node_environment_identity,
    workflow_to_environment_plan,
)
from bionodulo.environments.provision import provision
from bionodulo.environments.store import get_env_dir
from bionodulo.execution.engine.env_prefix import resolve_workflow_env, result_cache_key
from bionodulo.manager.resolver import resolve_workflow
from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.registry import NodeRegistry

SHARED_SAMTOOLS = PACKAGE_MIN_VERSIONS["samtools"].removeprefix("==")


async def _run(self: Any, **kwargs: Any) -> dict[str, Any]:
    return {"outputs": {}}


def custom(name: str, base: type = BaseNode, **fields: Any) -> type[BaseNode]:
    return type(name, (base,), {
        "NODE_ID": name.lower(), "DISPLAY_NAME": name, "__module__": "my_steps", "run": _run, **fields,
    })


@pytest.fixture
def registry() -> Iterator[NodeRegistry]:
    yield NodeRegistry.create_isolated()


class _RecordingCache:
    """A cache without results that notes under which keys one was looked for."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def find(self, key: str, *, trust_times: bool) -> tuple[None, None]:
        self.asked.append(key)
        return None, None


def plan_of(registry: NodeRegistry, *kinds: str | type[BaseNode]) -> WorkflowEnvironmentPlan:
    nodes = []
    for kind in kinds:
        if not isinstance(kind, str):
            registry.register(kind)
            kind = kind.NODE_ID
        nodes.append({"id": f"{kind}-1", "type": kind, "params": {}})
    return workflow_to_environment_plan({"nodes": nodes, "edges": []}, registry)


def dependencies(plan: WorkflowEnvironmentPlan, environment: str = "default") -> dict[str, Any]:
    manifest = tomllib.loads(_manifest_text_for_plan(plan))
    table = manifest if environment == "default" else manifest["feature"][environment]
    return dict(table["dependencies"])


@pytest.mark.parametrize("fields", [
    {"REQUIRED_CONDA_PACKAGES": ["my-tool==1.3"]},
    {"REQUIRED_CONDA_PACKAGES": "my-tool==1.3"},
    {"REQUIRED_CONDA_PACKAGES": ["my-tool 1.3"]},
    {"REQUIRED_CONDA_PACKAGES": ["bioconda::My-Tool == 1.3"]},
    {"REQUIRED_CONDA_PACKAGES": ["my-tool"], "PACKAGE_CONSTRAINTS": ["my-tool==1.3"]},
    {"REQUIRED_CONDA_PACKAGES": ["my-tool"], "PACKAGE_CONSTRAINT": "in the wrapper; my-tool==1.3"},
    {"REQUIRED_EXECUTABLES": ["my-tool"], "BIOCONDA_CONSTRAINT": "my-tool==1.3"},
    {"REQUIRED_CONDA_PACKAGES": ["my-tool"], "CONDA_PACKAGE_CONSTRAINTS": {"my-tool": "1.3"}},
    {"CONDA_PACKAGE_CONSTRAINTS": {"my-tool": "==1.3"}},
    {"REQUIRED_CONDA_PACKAGES": ["my-tool"], "ENVIRONMENT": {"package_constraints": {"my-tool": "1.3"}}},
])
def test_an_exact_version_no_table_knows_is_kept(registry: NodeRegistry, fields: dict[str, Any]) -> None:
    plan = plan_of(registry, custom("Mine", **fields))
    assert dependencies(plan) == {"my-tool": "==1.3"}
    assert get_environment_plan_id(plan) != get_environment_plan_id(WorkflowEnvironmentPlan(("my-tool",)))


def test_a_version_of_a_helper_does_not_take_the_place_of_the_program(registry: NodeRegistry) -> None:
    plan = plan_of(registry, custom("Mine", REQUIRED_EXECUTABLES=["my-tool"], PACKAGE_CONSTRAINT="python==3.11.9"))
    assert dependencies(plan) == {"my-tool": "*", "python": "==3.11.9"}


@pytest.mark.parametrize(("written", "kept"), [
    ("my-tool=1.3", "1.3.*"), ("my-tool==1.3.*", "1.3.*"), ("my-tool>=1.3,<2", "<2,>=1.3"), ("my-tool", "*"),
])
def test_other_ways_to_name_a_version(registry: NodeRegistry, written: str, kept: str) -> None:
    assert dependencies(plan_of(registry, custom("Mine", REQUIRED_CONDA_PACKAGES=[written]))) == {"my-tool": kept}


@pytest.mark.parametrize("entry", ["my tool", 'x" = "*', "my-tool==", "my-tool=1.3=build_0", "https://x.test/a", "dask[all]"])
def test_an_entry_that_is_no_package_is_refused_by_name(
    registry: NodeRegistry, tmp_path: Path, entry: str,
) -> None:
    mine = custom("Mine", REQUIRED_CONDA_PACKAGES=[entry], REQUIRED_EXECUTABLES=["my-tool"])
    with pytest.raises(ValueError, match="Custom step 'mine': REQUIRED_CONDA_PACKAGES: "):
        plan_of(registry, mine)
    report = resolve_workflow({"nodes": [{"id": "a", "type": "mine"}], "edges": []}, registry, tmp_path)
    assert not report.execution_ready
    assert not report.installable
    assert repr(entry) in " ".join(report.errors)


def test_a_named_version_replaces_the_shared_one_where_no_other_step_needs_it(registry: NodeRegistry) -> None:
    plan = plan_of(registry, custom("Mine", REQUIRED_CONDA_PACKAGES=["samtools==1.20", "macs2==2.2.7.1"]), "bcftools_view")
    found = dependencies(plan)
    # The exact build of the tables belongs to their version of macs2.
    assert (found["samtools"], found["macs2"]) == ("==1.20", "==2.2.7.1")
    assert found["bcftools"] == PACKAGE_MIN_VERSIONS["bcftools"]


def test_a_version_that_differs_from_a_builtin_step_is_refused_with_both_steps(
    registry: NodeRegistry, tmp_path: Path,
) -> None:
    mine = custom("Mine", REQUIRED_CONDA_PACKAGES=["samtools==1.20"])
    for kinds in ((mine, "samtools_sort"), ("samtools_sort", "mine")):
        with pytest.raises(ValueError, match="names samtools 1.20") as refusal:
            plan_of(registry, *kinds)
        text = str(refusal.value)
        assert "Step 'Mine' (mine-1) names" in text
        assert "step 'Samtools Sort' (samtools_sort-1) needs" in text
        assert SHARED_SAMTOOLS in text
        assert len(text) <= 250
    nodes = [{"id": "a", "type": "mine"}, {"id": "b", "type": "samtools_sort"}]
    report = resolve_workflow({"nodes": nodes, "edges": []}, registry, tmp_path)
    assert "names samtools 1.20" in report.summary
    assert not report.execution_ready


def test_two_own_steps_with_two_versions_are_refused(registry: NodeRegistry) -> None:
    one = custom("One", REQUIRED_CONDA_PACKAGES=["my-tool==1.3"])
    two = custom("Two", REQUIRED_CONDA_PACKAGES=["my-tool==1.4"])
    with pytest.raises(ValueError, match=r"'One' \(one-1\) names my-tool 1.3, but step 'Two' \(two-1\) needs my-tool 1.4"):
        plan_of(registry, one, two)


def test_an_environment_of_its_own_ends_the_conflict(registry: NodeRegistry) -> None:
    mine = custom("Mine", REQUIRED_CONDA_PACKAGES=["samtools==1.20"], ENVIRONMENT={"type": "pixi", "name": "my-tools"})
    plan = plan_of(registry, mine, "samtools_sort")
    assert dependencies(plan)["samtools"] == PACKAGE_MIN_VERSIONS["samtools"]
    assert dependencies(plan, "my-tools") == {"samtools": "==1.20"}


def test_a_version_equal_to_the_shared_one_leaves_the_builtin_environment_alone(registry: NodeRegistry) -> None:
    builtin = plan_of(registry, "samtools_sort", "bcftools_view")
    mine = custom("Mine", REQUIRED_CONDA_PACKAGES=[f"samtools=={SHARED_SAMTOOLS}", "bcftools>=1.10"])
    assert get_environment_plan_id(plan_of(registry, "samtools_sort", "bcftools_view", mine)) == get_environment_plan_id(builtin)


def test_a_named_version_does_not_move_the_identity_of_a_builtin_step(registry: NodeRegistry) -> None:
    node = {"id": "b", "type": "bcftools_view"}
    before = node_environment_identity(node, registry)
    versions = plan_of(registry, custom("Mine", REQUIRED_CONDA_PACKAGES=["bcftools==1.20"])).named_versions
    assert node_environment_identity(node, registry, versions) == before
    assert node_environment_identity({"id": "a", "type": "mine"}, registry, versions) == {
        "name": "default", "packages": {"bcftools": "==1.20"},
    }


@pytest.mark.parametrize("isolation", ["auto", "always"])
@pytest.mark.parametrize("installed", [True, False])
@pytest.mark.parametrize("entry", ["samtools", "samtools>=1.10"])
def test_a_result_is_stored_under_the_version_another_own_step_brought(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str, installed: bool, isolation: str,
) -> None:
    """Loose runs with 1.20 beside Exact and with the app's release alone: two results, two keys."""
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: Path("/opt/pixi"))
    cache = _RecordingCache()
    executor: Any = SimpleNamespace(
        settings=SimpleNamespace(execution=SimpleNamespace(env_isolation=isolation)),
        registry=registry, workspace_dir=tmp_path, cache=cache,
    )
    loose = custom("Loose", REQUIRED_CONDA_PACKAGES=[entry])
    exact = custom("Exact", REQUIRED_CONDA_PACKAGES=["samtools==1.20"])

    def keys_beside(*kinds: str | type[BaseNode]) -> tuple[dict[str, str], dict[str, Any]]:
        """The key a result of the environment has for each step, and the packages of the manifest."""
        plan = plan_of(registry, *kinds)
        nodes = [{"id": f"{kind}-1", "type": kind, "params": {}}
                 for kind in (kind if isinstance(kind, str) else kind.NODE_ID for kind in kinds)]
        if installed:
            env_dir = get_env_dir(get_environment_plan_id(plan), tmp_path)
            for name in plan.environment_names:
                (env_dir / ".pixi" / "envs" / name / "bin").mkdir(parents=True, exist_ok=True)
            (env_dir / "pixi.toml").write_text(_manifest_text_for_plan(plan), encoding="utf-8")
        workflow_env = resolve_workflow_env(executor, {"nodes": nodes, "edges": []})
        assert workflow_env.ready is installed
        keys = {}
        for node in nodes:
            cache.asked.clear()
            asyncio.run(result_cache_key(executor, node, "plain", workflow_env))
            keys[node["type"]] = cache.asked[0]
        return keys, dependencies(plan)

    def key_of(version: str) -> str:
        identity = {"name": "default", "packages": {"samtools": version}}
        return hashlib.sha256(json.dumps(["plain", identity], sort_keys=True).encode("utf-8")).hexdigest()

    alone, manifest_alone = keys_beside(loose, "bcftools_view")
    beside, manifest_beside = keys_beside(loose, exact, "bcftools_view")
    assert (manifest_alone["samtools"], manifest_beside["samtools"]) == (PACKAGE_MIN_VERSIONS["samtools"], "==1.20")
    assert alone["loose"] == key_of(manifest_alone["samtools"])
    assert beside["loose"] == beside["exact"] == key_of(manifest_beside["samtools"])
    assert alone["loose"] != beside["loose"]
    assert alone["bcftools_view"] == beside["bcftools_view"]


@pytest.mark.parametrize("entry", ["vsearch==2.8.3", "vsearch=2.8.3"])
def test_a_version_behind_the_name_joins_the_environment_that_holds_it(registry: NodeRegistry, entry: str) -> None:
    pinned = ENVIRONMENT_PACKAGE_VERSIONS["vsearch"]["vsearch"]
    assert pinned == "==2.8.3"
    plan = plan_of(registry, custom("Mine", REQUIRED_CONDA_PACKAGES=[entry]))
    assert plan.named_versions == ()
    assert dependencies(plan, "vsearch")["vsearch"] == pinned


def test_a_step_built_on_a_builtin_one_keeps_what_the_app_decided_for_it(registry: NodeRegistry) -> None:
    """Several builtin steps name the release their wrapper used and run with the shared one."""
    parent = custom("Parent", __module__="bionodulo.nodes.builtin.x", REQUIRED_CONDA_PACKAGES=["samtools"],
                    PACKAGE_CONSTRAINTS=["samtools==1.9"])
    plan = plan_of(registry, custom("Mine", parent), "samtools_sort")
    assert dependencies(plan) == {"samtools": PACKAGE_MIN_VERSIONS["samtools"]}
    own = custom("Own", parent, PACKAGE_CONSTRAINTS=["samtools==1.20"])
    assert dependencies(plan_of(registry, own)) == {"samtools": "==1.20"}


def test_the_order_of_the_steps_does_not_move_the_id(registry: NodeRegistry) -> None:
    steps = [custom(f"S{index}", REQUIRED_CONDA_PACKAGES=[entry])
             for index, entry in enumerate(["my-tool==1.3", "my-tool==1.3.0", "my-tool>=1"])]
    assert len({get_environment_plan_id(plan_of(registry, *order)) for order in itertools.permutations(steps)}) == 1


def test_a_failed_solve_names_the_step_that_brought_the_version(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fails(*args: Any, **kwargs: Any) -> tuple[bool, str]:
        return False, "No candidates were found for my-tool ==99"

    monkeypatch.setattr(pixi, "run_pixi_lock", fails)
    plan = plan_of(registry, custom("Mine", REQUIRED_CONDA_PACKAGES=["my-tool==99"]))
    result = asyncio.run(provision(plan, tmp_path / "env", allow_solve=True))
    assert not result.ok
    assert result.message.startswith("Your own steps name these versions: my-tool ==99 (step 'Mine' (mine-1))")
    assert result.message.endswith("No candidates were found for my-tool ==99")
    builtin = asyncio.run(provision(WorkflowEnvironmentPlan(("my-tool",)), tmp_path / "other", allow_solve=True))
    assert builtin.message == "No candidates were found for my-tool ==99"


@pytest.mark.parametrize(("left", "order", "right"), [
    ("1.24", 0, "1.24.0"), ("1.9", -1, "1.20"), ("1.1rc1", -1, "1.1"), ("1.0.4_beta", -1, "1.0.4"),
    ("5.59_91.0", -1, "5.59_92.0"), ("1.1dev1", -1, "1.1a1"), ("1.1.post1", 1, "1.1"), ("2024011", 1, "2023020"),
])
def test_versions_are_ordered_as_conda_orders_them(left: str, order: int, right: str) -> None:
    assert _compare(left, right) == order
    assert _compare(right, left) == -order


@pytest.mark.parametrize(("spec", "version", "allowed"), [
    ("*", "1", True), ("3.10.*", "3.10.4", True), ("3.10.*", "3.1", False), ("3.10.*", "3.100", False),
    (">=2,<3", "2.5", True), (">=2,<3", "3", False), ("!=1.2", "1.2", False), ("~=1.4.5", "1.4.9", True),
    ("~=1.4.5", "1.5", False), (">1.2", "1.2", False), ("<=1.2", "1.2", True), ("1.24", "1.24.0", True),
])
def test_what_a_specification_takes(spec: str, version: str, allowed: bool) -> None:
    assert _allows(spec, version) is allowed


@pytest.mark.parametrize(("shared", "named", "needed", "expected"), [
    (">=2.0", "==2.4", True, "==2.4"),
    ("2.3", ">=2", True, None),
    ("2.3", ">=3", False, ">=3"),
    (">=2.0", "<3", True, "<3,>=2.0"),
    (">=2.0", "<2", False, "<2"),
    ("*", ">=1", True, ">=1"),
])
def test_what_an_environment_gets(shared: str, named: str, needed: bool, expected: str | None) -> None:
    assert agreed_version("x", shared, [("mine", named)], "other" if needed else None) == expected


def test_a_bound_the_shared_version_does_not_reach_is_refused() -> None:
    with pytest.raises(ValueError, match="mine names x >=3, but step other needs x 2.3"):
        agreed_version("x", "2.3", [("mine", ">=3")], "other")


def test_a_word_is_no_version() -> None:
    mine = custom("Mine", CONDA_PACKAGE_CONSTRAINTS={"my-tool": "latest"}, PACKAGE_CONSTRAINT="the wrapper of my-tool")
    assert packages_a_step_names(mine) == ((), {})
