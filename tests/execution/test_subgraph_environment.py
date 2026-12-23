"""A tool inside a subgraph is installed with its workflow and runs in that workflow's environment.

One run, one environment: the plan of a workflow holds the tools of every
level inside it, and every nested level runs its tools in the environment
the run decided when it started. Nothing here solves or installs with pixi:
an environment counts as installed when its manifest and its prefixes exist,
and the command a step starts is recorded instead of started.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.environments import pixi
from bionodulo.environments.plan import (
    WorkflowEnvironmentPlan,
    _manifest_text_for_plan,
    get_environment_plan_id,
    workflow_to_environment_plan,
)
from bionodulo.environments.store import get_env_dir
from bionodulo.execution import executor as executor_module
from bionodulo.execution.engine import context as context_module
from bionodulo.execution.executor import WorkflowExecutor
from scripts.audit_template_environment_locks import audit_template_environment_locks

PIXI = Path("/opt/pixi")
TEMPLATES = Path(__file__).resolve().parents[2] / "templates"

# The command each step started, by node id (the ids are unique across levels here).
STARTED: dict[str, list[str]] = {}


class _Tool:
    """A step that starts its program through its context, as a tool node does."""

    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("ANY",)
    REQUIRED_CONDA_PACKAGES: list[str] = []
    PROGRAM = ""

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        await context.run_command([self.PROGRAM, "--version"])
        return {"outputs": {"out": context.node_id}}


class Bwa(_Tool):
    REQUIRED_CONDA_PACKAGES = ["bwa"]
    PROGRAM = "bwa"


class Samtools(_Tool):
    REQUIRED_CONDA_PACKAGES = ["samtools"]
    PROGRAM = "samtools"


class Manta(_Tool):
    REQUIRED_CONDA_PACKAGES = ["manta"]
    ENVIRONMENT = {"type": "pixi", "name": "manta"}
    PROGRAM = "configManta.py"


class Unnameable(_Tool):
    REQUIRED_CONDA_PACKAGES = ["samtools"]
    ENVIRONMENT = {"type": "pixi", "name": "Not A Name"}
    PROGRAM = "samtools"


class Plain(_Tool):
    """A step that starts a program it declares no package for."""

    PROGRAM = "echo"


class InProcess(_Tool):
    """A step that declares a package but works in the app's own Python: it starts no command."""

    REQUIRED_CONDA_PACKAGES = ["numpy"]
    ran: list[str] = []

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        await asyncio.sleep(0)
        InProcess.ran.append(context.scoped_id)
        return {"outputs": {"out": context.node_id}}


class Takes:
    """A step that records the values it is called with."""

    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("ANY",)
    called_with: dict[str, dict[str, Any]] = {}

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {"seed": ("ANY", {})}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, seed: Any = None, **_: Any) -> dict[str, Any]:
        await asyncio.sleep(0)
        Takes.called_with[context.scoped_id] = {"value": value, "seed": seed}
        return {"outputs": {"out": value}}


class ReadsFile:
    """A step that reads the file it is given."""

    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("ANY",)
    read: list[Any] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"file": ("FILE", {})}, "hidden": {}}

    async def run(self, context: Any, file: Any = None, **_: Any) -> dict[str, Any]:
        await asyncio.sleep(0)
        ReadsFile.read.append(file)
        return {"outputs": {"out": file}}


class _Registry:
    classes: dict[str, type] = {
        "bwa": Bwa,
        "samtools": Samtools,
        "manta": Manta,
        "unnameable": Unnameable,
        "plain": Plain,
        "in_process": InProcess,
        "takes": Takes,
        "reads_file": ReadsFile,
    }

    def get(self, node_type: str) -> type | None:
        return self.classes.get(node_type)


@pytest.fixture(autouse=True)
def _record_started_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    STARTED.clear()
    InProcess.ran = []
    Takes.called_with = {}
    ReadsFile.read = []
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: PIXI)

    async def started(*, cmd: list[str], node_id: str, **_: Any) -> dict[str, Any]:
        STARTED[node_id] = list(cmd)
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(context_module, "run_subprocess", started)


def _subgraph(node_id: str, *nodes: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": "subgraph",
        "params": {"workflow": {"nodes": list(nodes), "edges": []}, "input_ports": [], "output_ports": []},
    }


def _workflow(*nodes: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": list(nodes), "edges": []}


# bwa on the top level, samtools one level down, manta two levels down.
NESTED = _workflow(
    {"id": "index", "type": "bwa"},
    _subgraph(
        "sg",
        {"id": "sort", "type": "samtools"},
        _subgraph("deeper", {"id": "sv", "type": "manta"}),
    ),
)


def _settings(isolation: str) -> SimpleNamespace:
    return SimpleNamespace(
        execution=SimpleNamespace(max_workers=1, content_hashing="off", env_isolation=isolation),
        api_secrets={},
    )


def _executor(workspace: Path, isolation: str = "auto") -> WorkflowExecutor:
    return WorkflowExecutor(
        workspace_dir=workspace, cache_dir=workspace / "cache", registry=_Registry(), settings=_settings(isolation)
    )


def _install(workspace: Path, plan: WorkflowEnvironmentPlan) -> Path:
    """Lay out an installed environment for *plan* and return its manifest."""
    env_dir = get_env_dir(get_environment_plan_id(plan), workspace)
    for name in plan.environment_names:
        (env_dir / ".pixi" / "envs" / name / "bin").mkdir(parents=True)
    manifest = env_dir / "pixi.toml"
    manifest.write_text(_manifest_text_for_plan(plan), encoding="utf-8")
    return manifest


def _prefix(manifest: Path, *environment: str) -> list[str]:
    return [str(PIXI), "run", "--locked", "--manifest-path", str(manifest), *environment, "--"]


def _refusal(env_id: str) -> str:
    return (
        f"Environment isolation is set to always, but this workflow's environment {env_id} is not installed: "
        "the step's tool is not started from the system PATH. Install the workflow's tools and run it again."
    )


def test_the_plan_of_a_workflow_holds_the_tools_of_its_subgraphs_at_every_depth() -> None:
    plan = workflow_to_environment_plan(NESTED, _Registry())

    assert plan == WorkflowEnvironmentPlan(
        default_packages=("bwa", "samtools"),
        named_environments=(("manta", ("manta",)),),
    )


def test_a_subgraph_level_adds_nothing_the_editor_only_draws() -> None:
    drawn = _workflow(
        {"id": "index", "type": "bwa"},
        _subgraph("sg", {"id": "frame", "type": "group"}, {"id": "why", "type": "note"}),
        _subgraph("empty"),
    )

    assert workflow_to_environment_plan(drawn, _Registry()) == WorkflowEnvironmentPlan(default_packages=("bwa",))


def test_a_package_on_two_levels_joins_the_environment_once_with_its_one_pin() -> None:
    # Versions are pinned per package name, never per node or level, so two
    # levels cannot ask for two versions of one package.
    twice = _workflow({"id": "sort", "type": "samtools"}, _subgraph("sg", {"id": "sort", "type": "samtools"}))
    plan = workflow_to_environment_plan(twice, _Registry())

    assert plan == WorkflowEnvironmentPlan(default_packages=("samtools",))
    assert get_environment_plan_id(plan) == get_environment_plan_id(
        workflow_to_environment_plan(_workflow({"id": "sort", "type": "samtools"}), _Registry())
    )
    assert [line for line in _manifest_text_for_plan(plan).splitlines() if line.startswith("samtools")] == [
        'samtools = "==1.23.1"'
    ]


def test_an_unreadable_environment_declaration_inside_a_subgraph_fails_the_plan() -> None:
    declared_inside = _workflow({"id": "index", "type": "bwa"}, _subgraph("sg", {"id": "sv", "type": "unnameable"}))

    with pytest.raises(ValueError, match="invalid named Pixi environment: 'Not A Name'"):
        workflow_to_environment_plan(declared_inside, _Registry())


@pytest.mark.asyncio
async def test_an_unreadable_environment_declaration_inside_a_subgraph_stops_the_run_before_any_step(
    tmp_path: Path,
) -> None:
    declared_inside = _workflow({"id": "index", "type": "bwa"}, _subgraph("sg", {"id": "sv", "type": "unnameable"}))

    result = await _executor(tmp_path).execute("unreadable", declared_inside, force=True)

    assert result["status"] == "failed"
    assert "Invalid environment declaration: invalid named Pixi environment" in result["error"]
    assert STARTED == {}


def test_a_workflow_without_subgraphs_keeps_its_environment_id() -> None:
    # The id of the samtools-only set names a committed lock bundle.
    assert get_environment_plan_id(
        workflow_to_environment_plan(_workflow({"id": "sort", "type": "samtools"}), _Registry())
    ) == "a8aef18369bd202f"


def test_every_shipped_template_without_a_subgraph_still_names_its_committed_lock() -> None:
    # The committed bundles were made from the plans these templates had
    # before subgraphs were walked: a changed id would find no bundle.
    without_subgraph = {
        path.name
        for path in TEMPLATES.glob("*.json")
        if not any(node.get("type") == "subgraph" for node in json.loads(path.read_text(encoding="utf-8"))["nodes"])
    }
    records = {record.template: record for record in audit_template_environment_locks().records}

    assert without_subgraph
    unlocked = {
        name: (records[name].status, records[name].environment_id)
        for name in without_subgraph
        if records[name].status not in {"locked", "base"}
    }
    assert unlocked == {}


@pytest.mark.asyncio
async def test_a_tool_inside_a_subgraph_starts_in_the_environment_of_the_run(tmp_path: Path) -> None:
    manifest = _install(tmp_path, workflow_to_environment_plan(NESTED, _Registry()))

    result = await _executor(tmp_path).execute("nested", NESTED, force=True)

    assert result["status"] == "completed", result
    assert STARTED == {
        "index": [*_prefix(manifest), "bwa", "--version"],
        "sort": [*_prefix(manifest), "samtools", "--version"],
        "sv": [*_prefix(manifest, "-e", "manta"), "configManta.py", "--version"],
    }


@pytest.mark.asyncio
async def test_the_environment_is_decided_once_per_run_whatever_the_depth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    decided: list[dict[str, Any]] = []
    resolve = executor_module.resolve_workflow_env

    def counting(executor: Any, workflow: dict[str, Any]) -> Any:
        decided.append(workflow)
        return resolve(executor, workflow)

    monkeypatch.setattr(executor_module, "resolve_workflow_env", counting)
    _install(tmp_path, workflow_to_environment_plan(NESTED, _Registry()))

    result = await _executor(tmp_path).execute("once", NESTED, force=True)

    assert result["status"] == "completed", result
    assert decided == [NESTED]


@pytest.mark.asyncio
async def test_the_dry_run_plans_inner_tools_in_the_environment_of_the_run(tmp_path: Path) -> None:
    manifest = _install(tmp_path, workflow_to_environment_plan(NESTED, _Registry()))

    preview = await _executor(tmp_path).dry_run("preview", NESTED, force=True)

    prefixes = {entry["node_id"]: entry["env_prefix"] for entry in preview["nodes"] if "env_prefix" in entry}
    assert prefixes["index"] == _prefix(manifest)
    assert prefixes["sg/sort"] == _prefix(manifest)
    assert prefixes["sg/deeper/sv"] == _prefix(manifest, "-e", "manta")


@pytest.mark.asyncio
async def test_without_an_installed_environment_auto_isolation_runs_inner_tools_from_the_system_path(
    tmp_path: Path,
) -> None:
    result = await _executor(tmp_path, "auto").execute("not-installed", NESTED, force=True)

    assert result["status"] == "completed", result
    assert STARTED == {
        "index": ["bwa", "--version"],
        "sort": ["samtools", "--version"],
        "sv": ["configManta.py", "--version"],
    }


@pytest.mark.asyncio
async def test_always_isolation_refuses_to_start_an_inner_tool_without_the_environment(tmp_path: Path) -> None:
    inner_tool = _workflow({"id": "label", "type": "plain"}, _subgraph("sg", {"id": "sort", "type": "samtools"}))
    env_id = get_environment_plan_id(workflow_to_environment_plan(inner_tool, _Registry()))
    events: list[tuple[str, dict[str, Any]]] = []

    result = await _executor(tmp_path, "always").execute(
        "always", inner_tool, force=True, emit=lambda event, data: events.append((event, data))
    )

    assert result["status"] == "failed"
    # A program the workflow declares no package for is not the environment's to provide.
    assert STARTED == {"label": ["echo", "--version"]}
    errors = [data["error"] for event, data in events if event == "node_error" and data.get("scoped_id") == "sg/sort"]
    assert errors == [f"Execution failed for sort: {_refusal(env_id)}"]
    assert result["metadata"]["failed_nodes"] == ["sg"]


@pytest.mark.asyncio
async def test_always_isolation_refuses_a_top_level_tool_as_well(tmp_path: Path) -> None:
    workflow = _workflow({"id": "sort", "type": "samtools"})
    env_id = get_environment_plan_id(workflow_to_environment_plan(workflow, _Registry()))

    result = await _executor(tmp_path, "always").execute("always-top", workflow)

    assert result["status"] == "failed"
    assert STARTED == {}
    assert result["node_results"]["sort"]["error"] == f"Execution failed for sort: {_refusal(env_id)}"


@pytest.mark.asyncio
async def test_always_isolation_lets_a_step_that_starts_no_command_run_without_the_environment(
    tmp_path: Path,
) -> None:
    workflow = _workflow(_subgraph("sg", {"id": "score", "type": "in_process"}))

    result = await _executor(tmp_path, "always").execute("always-in-process", workflow, force=True)

    assert result["status"] == "completed", result
    assert InProcess.ran == ["sg/score"]


@pytest.mark.asyncio
async def test_the_dry_run_says_which_steps_always_isolation_stops_without_the_environment(tmp_path: Path) -> None:
    workflow = _workflow(
        {"id": "label", "type": "plain"},
        {"id": "index", "type": "bwa"},
        _subgraph("sg", {"id": "sort", "type": "samtools"}, {"id": "score", "type": "in_process"}),
    )
    env_id = get_environment_plan_id(workflow_to_environment_plan(workflow, _Registry()))

    preview = await _executor(tmp_path, "always").dry_run("preview", workflow, force=True)

    assert preview["status"] == "dry_run", preview
    hints = {entry["node_id"]: entry.get("environment_missing") for entry in preview["nodes"]}
    stopped = f"The run stops this step if it starts a tool. {_refusal(env_id)}"
    # A step that declares no package is not the environment's to provide, and a subgraph starts nothing itself.
    assert hints == {"label": None, "index": stopped, "sg": None, "sg/sort": stopped, "sg/score": stopped}
    assert [entry["env_prefix"] for entry in preview["nodes"]] == [[], [], [], [], []]


@pytest.mark.asyncio
@pytest.mark.parametrize("isolation, installed", [("auto", False), ("always", True)])
async def test_the_dry_run_gives_no_such_hint_when_the_run_would_start_the_tools(
    tmp_path: Path, isolation: str, installed: bool
) -> None:
    if installed:
        _install(tmp_path, workflow_to_environment_plan(NESTED, _Registry()))

    preview = await _executor(tmp_path, isolation).dry_run("preview", NESTED, force=True)

    assert preview["status"] == "dry_run", preview
    assert [entry["node_id"] for entry in preview["nodes"] if "environment_missing" in entry] == []


@pytest.mark.asyncio
async def test_always_isolation_runs_inner_tools_once_the_environment_is_installed(tmp_path: Path) -> None:
    manifest = _install(tmp_path, workflow_to_environment_plan(NESTED, _Registry()))

    result = await _executor(tmp_path, "always").execute("always-installed", NESTED, force=True)

    assert result["status"] == "completed", result
    assert STARTED["sort"] == [*_prefix(manifest), "samtools", "--version"]
    assert STARTED["sv"] == [*_prefix(manifest, "-e", "manta"), "configManta.py", "--version"]


@pytest.mark.asyncio
async def test_a_step_inside_a_subgraph_is_refused_one_of_the_apps_own_files(tmp_path: Path) -> None:
    # An inner level is handed the run's environment, not a way around the
    # checks every step passes before it runs.
    (tmp_path / "collab.db").write_bytes(b"the store")
    reads = {"id": "read", "type": "reads_file", "params": {"file": str(tmp_path / "collab.db")}}
    events: list[tuple[str, dict[str, Any]]] = []

    result = await _executor(tmp_path).execute(
        "app-file",
        _workflow(_subgraph("sg", _subgraph("deeper", reads))),
        force=True,
        emit=lambda event, data: events.append((event, data)),
    )

    assert result["status"] == "failed"
    assert ReadsFile.read == []
    errors = [
        data["error"] for event, data in events if event == "node_error" and data.get("scoped_id") == "sg/deeper/read"
    ]
    assert len(errors) == 1
    assert errors[0].endswith(
        "Step input 'file' points at collab.db, a file BioNodulo keeps its own collaboration, audit or "
        "settings data in; it cannot be a workflow input. Pick another file, or copy what you need into a "
        "sub-folder first."
    )


# The outer level declares depth; the inner level declares width of its own.
WITH_PARAMETERS = {
    "parameters": [{"name": "depth", "default": 10}],
    "nodes": [
        {"id": "top", "type": "takes", "inputs": {"value": {"value": "{{depth}}"}}},
        {
            "id": "sg",
            "type": "subgraph",
            "params": {
                "workflow": {
                    "parameters": [{"name": "width", "default": 5}],
                    "nodes": [
                        {
                            "id": "in",
                            "type": "takes",
                            "inputs": {
                                "value": {"value": "{{depth}}/{{width}}"},
                                "seed": {"value": "{{subgraph_seed}}"},
                            },
                        }
                    ],
                    "edges": [],
                },
                "input_ports": [],
                "output_ports": [],
            },
        },
    ],
    "edges": [],
}


@pytest.mark.asyncio
@pytest.mark.parametrize("parameters", [{}, {"depth": 30, "width": 7}], ids=["defaults", "values given"])
async def test_the_preview_of_an_inner_step_shows_what_the_step_is_called_with(
    tmp_path: Path, parameters: dict[str, Any],
) -> None:
    # An inner level binds its own parameters and its seed only, the run and
    # the dry run alike: the values a run is started with are the outer
    # level's.
    options = {"parameters": parameters}
    executor = _executor(tmp_path, "off")

    preview = await executor.dry_run("preview", WITH_PARAMETERS, options=options)
    result = await executor.execute("run", WITH_PARAMETERS, options=options, force=True)

    assert result["status"] == "completed", result
    planned = {entry["node_id"]: entry["inputs"] for entry in preview["nodes"]}
    assert planned["sg/in"] == Takes.called_with["sg/in"]
    assert Takes.called_with["sg/in"]["value"] == "{{depth}}/5"
    assert isinstance(Takes.called_with["sg/in"]["seed"], int)
    assert planned["top"]["value"] == Takes.called_with["top"]["value"] == parameters.get("depth", 10)
