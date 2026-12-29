"""An R Script step names the R packages its script loads, and the workflow's environment gets them.

Several tools run in an environment of their own, and ``library()`` does not
look there. A step without named packages is planned, keyed and run exactly as
before the field existed.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.api.routes.workflow import _validate_with_readiness
from bionodulo.environments.constants import conda_packages_for_r
from bionodulo.environments.plan import (
    _manifest_text_for_plan,
    get_environment_plan_id,
    node_environment_identity,
    workflow_to_environment_plan,
)
from bionodulo.execution.cache import CacheStore
from bionodulo.execution.engine.inputs import resolve_inputs, with_defaults
from bionodulo.execution.engine.node_policy import node_cache_key
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.manager.resolver import resolve_workflow
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.validation import validate_for_run, validate_selection

# What a stored workflow with an R Script step had before the step had the field.
KEY_WITHOUT_PACKAGES = "4813bf9ed1004b03b16631a8739a2670032b699fe05b27a1bc27c5020b1864b9"
ENVIRONMENT_WITHOUT_PACKAGES = "0542ef0d972810cc"


def _script(**params: Any) -> dict[str, Any]:
    return {"id": "script", "type": "r_script", "params": {"script": "analysis.R", "args": "--fast", **params}}


def _workflow(*nodes: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": list(nodes), "edges": []}


@pytest.mark.parametrize(
    ("typed", "packages"),
    [
        ("ampvis2", ("r-ampvis2",)),
        ("DESeq2, data.table", ("bioconductor-deseq2", "r-data.table")),
        ("  org.Hs.eg.db;BioNet\nqqman ", ("bioconductor-org.hs.eg.db", "bioconductor-bionet", "r-qqman")),
        ("r-ggplot2 bioconductor-Biobase", ("r-ggplot2", "bioconductor-biobase")),
        ("ggplot2, r-ggplot2", ("r-ggplot2",)),
        ("stats, parallel, grid", ()),
        (" , ", ()),
        ("", ()),
    ],
)
def test_the_names_a_person_types_become_the_packages_of_the_channels(typed: str, packages: tuple[str, ...]) -> None:
    assert conda_packages_for_r(typed) == packages


@pytest.mark.parametrize(
    "typed", ['"ampvis2"', "ggplot2==3.5", "../lib", "{{packages}}", 'x" = "1', "[feature]", "1stpackage", "trailing.", "r-"]
)
def test_a_text_that_names_no_r_package_is_refused_everywhere(
    typed: str, builtin_registry: NodeRegistry, tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="is not the name of an R package"):
        conda_packages_for_r(typed)

    workflow = _workflow(_script(r_packages=typed))
    with pytest.raises(ValueError, match="Node 'script': r_packages: .* is not the name of an R package"):
        workflow_to_environment_plan(workflow, builtin_registry)
    # The editor asks for this while the person is still typing.
    report = resolve_workflow(workflow, builtin_registry, tmp_path)
    assert not report.installable
    assert len(report.errors) == 1 and "r_packages" in report.errors[0]
    refused = builtin_registry.get("r_script").VALIDATE_INPUTS({"script": "analysis.R", "r_packages": typed})
    assert str(refused).startswith("Input 'r_packages': ")


def _in_a_subgraph(*nodes: dict[str, Any]) -> dict[str, Any]:
    return _workflow({"id": "group", "type": "subgraph", "params": {"workflow": _workflow(*nodes)}})


@pytest.mark.parametrize("flags", [{}, {"ui": {"muted": True}}])
def test_the_check_before_a_cloud_run_refuses_a_wrong_name_at_every_level(
    flags: dict[str, Any], builtin_registry: NodeRegistry
) -> None:
    """The website starts a machine for every workflow this check calls valid; a muted step is planned like any other."""
    step = {**_script(r_packages="ggplot2==3.5"), **flags}
    message = "Node 'script': r_packages: 'ggplot2==3.5' is not the name of an R package"

    report = _validate_with_readiness(_workflow(step), builtin_registry)
    assert report["valid"] is False
    assert report["errors"] == [message]
    assert report["node_errors"] == {
        "script": [{"code": "invalid_node_values", "message": message, "input": "r_packages"}]
    }

    # In the form that names the nodes by key, the message names the step too.
    step_without_id = {name: value for name, value in step.items() if name != "id"}
    keyed = _validate_with_readiness({"nodes": {"script": step_without_id}, "edges": []}, builtin_registry)
    assert keyed["errors"] == [message]

    nested = _validate_with_readiness(_in_a_subgraph(step), builtin_registry)
    assert nested["valid"] is False
    assert nested["errors"] == [f"Subgraph 'group': {message}"]
    assert [error["code"] for error in nested["node_errors"]["group"]] == ["invalid_node_values"]


@pytest.mark.parametrize("params", [{}, {"r_packages": ""}, {"r_packages": None}, {"r_packages": "ampvis2, DESeq2"}])
def test_the_check_before_a_cloud_run_accepts_an_empty_list_and_real_names(
    params: dict[str, Any], builtin_registry: NodeRegistry
) -> None:
    for workflow in (_workflow(_script(**params)), _in_a_subgraph(_script(**params))):
        report = _validate_with_readiness(workflow, builtin_registry)
        assert (report["valid"], report["errors"]) == (True, [])


def test_every_bioconductor_package_of_the_library_is_known_by_its_r_name(builtin_registry: NodeRegistry) -> None:
    used = {
        str(package).lower()
        for node_class in builtin_registry.all().values()
        for package in getattr(node_class, "REQUIRED_CONDA_PACKAGES", None) or ()
        if str(package).lower().startswith("bioconductor-")
    }
    assert len(used) > 20
    assert {package: conda_packages_for_r(package.removeprefix("bioconductor-")) for package in used} == {
        package: (package,) for package in used
    }


def test_the_named_packages_join_the_environment_the_script_runs_in(builtin_registry: NodeRegistry) -> None:
    ampvis2 = {"id": "load", "type": "ampvis2_load", "params": {}}
    without = workflow_to_environment_plan(_workflow(ampvis2, _script()), builtin_registry)
    assert without.default_packages == ("r-base",)

    step = _script(r_packages="ampvis2, DESeq2")
    inner = {"id": "group", "type": "subgraph", "params": {"workflow": _workflow(step)}}
    for workflow in (_workflow(ampvis2, step), _workflow(ampvis2, inner)):
        plan = workflow_to_environment_plan(workflow, builtin_registry)
        assert plan.default_packages == ("bioconductor-deseq2", "r-ampvis2", "r-base")
        # The other step keeps the environment and the release it was written for.
        assert plan.named_environments == without.named_environments
        manifest = _manifest_text_for_plan(plan)
        assert 'bioconductor-deseq2 = "1.50.2"' in manifest and 'r-ampvis2 = "*"' in manifest

    identity = node_environment_identity(step, builtin_registry)
    assert identity is not None and identity["name"] == "default"
    assert set(identity["packages"]) == {"bioconductor-deseq2", "r-ampvis2", "r-base"}


def test_a_package_another_steps_environment_pins_is_free_beside_the_shared_r(builtin_registry: NodeRegistry) -> None:
    """These versions belong to steps with an older R and install beside no other."""
    plan = workflow_to_environment_plan(
        _workflow(_script(r_packages="Matrix, SingleCellExperiment, org.Hs.eg.db")), builtin_registry
    )
    manifest = _manifest_text_for_plan(plan)
    for package in ("r-matrix", "bioconductor-singlecellexperiment", '"bioconductor-org.hs.eg.db"'):
        assert f'{package} = "*"' in manifest


@pytest.mark.parametrize("params", [{}, {"r_packages": ""}, {"r_packages": "  "}, {"r_packages": None}])
def test_a_script_without_named_packages_keeps_its_key_and_environment(
    params: dict[str, Any], builtin_registry: NodeRegistry, tmp_path: Path
) -> None:
    node, node_class = _script(**params), builtin_registry.get("r_script")
    executor: Any = SimpleNamespace(cache=CacheStore(tmp_path / "cache"), settings=None, workspace_dir=tmp_path)

    def key(step: dict[str, Any]) -> str | None:
        return node_cache_key(
            executor,
            node_type="r_script",
            node_class=node_class,
            params=with_defaults(step, {}, node_class),
            inputs={},
            upstream_keys={},
        )

    try:
        assert key(node) == KEY_WITHOUT_PACKAGES
        assert key(_script(r_packages="ampvis2")) != KEY_WITHOUT_PACKAGES
    finally:
        executor.cache.close()
    plan = workflow_to_environment_plan(_workflow(node), builtin_registry)
    assert get_environment_plan_id(plan) == ENVIRONMENT_WITHOUT_PACKAGES
    assert node_environment_identity(node, builtin_registry) == {"name": "default", "packages": {"r-base": "4.5.3"}}


@pytest.mark.asyncio
async def test_a_wrong_name_stops_the_run_before_its_first_step(builtin_registry: NodeRegistry, tmp_path: Path) -> None:
    started: list[str] = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=builtin_registry)
    result = await executor.execute(
        "run", _workflow(_script(r_packages="ggplot2==3.5")), emit=lambda event, _data: started.append(event)
    )
    assert result["status"] == "failed"
    assert "Node 'script': r_packages: 'ggplot2==3.5' is not the name of an R package" in result["error"]
    assert "node_start" not in started


# Where a workflow file can hold the names, and the ones the run hands the step.
@pytest.mark.parametrize(
    ("held", "packages"),
    [
        ({"inputs": {"r_packages": "ampvis2"}}, {"r-ampvis2"}),
        ({"inputs": {"r_packages": {"value": "ampvis2"}}}, {"r-ampvis2"}),
        ({"inputs": {"r_packages": "ampvis2"}, "params": {"r_packages": "DESeq2"}}, {"r-ampvis2"}),
        ({"inputs": {"args": "--fast"}, "params": {"r_packages": "DESeq2"}}, {"bioconductor-deseq2"}),
        ({"params": {"r_packages": "DESeq2"}, "widgets": {"r_packages": "ampvis2"}}, {"bioconductor-deseq2"}),
        ({"widgets": {"r_packages": "ampvis2"}}, {"r-ampvis2"}),
        # The type an importer writes for an input that a link feeds.
        ({"inputs": {"r_packages": {"type": "STRING"}}}, set()),
    ],
)
def test_the_names_are_read_where_the_run_reads_them(
    held: dict[str, Any], packages: set[str], builtin_registry: NodeRegistry
) -> None:
    node = {"id": "script", "type": "r_script", **held}
    runs = with_defaults(node, resolve_inputs(builtin_registry, "script", node, {}, {}), None)

    plan = workflow_to_environment_plan(_workflow(node), builtin_registry)

    assert set(plan.default_packages) == packages | {"r-base"}
    if packages:
        assert set(conda_packages_for_r(runs["r_packages"])) == packages


@pytest.mark.parametrize("level", [_workflow, _in_a_subgraph])
def test_a_run_of_other_steps_is_refused_for_a_wrong_name_the_environment_is_planned_with(
    level: Any, builtin_registry: NodeRegistry
) -> None:
    other = {"id": "text", "type": "string_primitive", "params": {"value": "x"}}
    wrong = {"id": "script", "type": "r_script", "inputs": {"script": "a.R", "r_packages": "ggplot2==3.5"}}
    around = level(wrong)
    workflow = {"nodes": [other, *around["nodes"]], "edges": []}
    message = "Node 'script': r_packages: 'ggplot2==3.5' is not the name of an R package"
    [host] = [str(node["id"]) for node in around["nodes"]]
    said = message if host == "script" else f"Subgraph 'group': {message}"
    with pytest.raises(ValueError, match="is not the name of an R package"):
        workflow_to_environment_plan(workflow, builtin_registry)

    result, _part = validate_selection(workflow, builtin_registry, ["text"])
    refusal = validate_for_run(workflow, builtin_registry, check_semantics=None, options={"target_nodes": ["text"]})

    assert result.errors == [said]
    assert [error["code"] for error in result.node_errors[host]] == ["invalid_node_values"]
    assert refusal is not None and refusal.reasons() == [said]
    # A selection that holds the step names it once.
    both, _part = validate_selection(workflow, builtin_registry, ["text", host])
    assert both.errors == [said]
