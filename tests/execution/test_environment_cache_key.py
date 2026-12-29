"""A stored result says whether the step's tool came from the workflow's environment.

With isolation ``auto`` and nothing installed a step runs whatever tool the
computer has. Its result must not be replayed once the workflow's own tools
are installed, and never under isolation ``always``. A result made in the
environment stays good while the step's own packages and pins stay the same,
also while another tool of the workflow is not installed yet.

Nothing here solves or installs with pixi: an environment counts as installed
when its manifest and its prefixes exist, and the command a step starts is
recorded instead of started. No run is forced.
"""

from __future__ import annotations

import inspect
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.environments import pixi
from bionodulo.environments import plan as plan_module
from bionodulo.environments.plan import (
    _manifest_text_for_plan,
    get_environment_plan_id,
    node_environment_identity,
    node_packages,
    workflow_to_environment_plan,
)
from bionodulo.environments.store import get_env_dir
from bionodulo.execution.engine import context as context_module
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.command_node import CommandNode

PIXI = Path("/opt/pixi")
ENVIRONMENT = "environment"
PATH = "system PATH"

# The key a samtools step without inputs had before the environment became part of it.
# Results people made with their computer's own tools are stored under it.
PLAIN_KEY = "7ecee88bda8da642657964ff73bce56a7d0eb7a2894b6f84c7a060c371fc8324"

# Which step started its tool, and from where, in order.
STARTED: list[tuple[str, str]] = []
RAN: list[str] = []


class _Tool:
    """A step that starts its program through its context and returns the file it wrote."""

    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("ANY",)
    REQUIRED_CONDA_PACKAGES: list[str] = []
    PROGRAM = ""

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"data": ("ANY", {})}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        await context.run_command([self.PROGRAM, "--version"])
        out = Path(context.node_dir) / "out.txt"
        out.write_text(self.PROGRAM, encoding="utf-8")
        return {"outputs": {"out": str(out)}}


class Samtools(_Tool):
    REQUIRED_CONDA_PACKAGES = ["samtools"]
    PROGRAM = "samtools"


class Bwa(_Tool):
    REQUIRED_CONDA_PACKAGES = ["bwa"]
    PROGRAM = "bwa"


class Manta(_Tool):
    REQUIRED_CONDA_PACKAGES = ["manta"]
    ENVIRONMENT = {"type": "pixi", "name": "manta"}
    PROGRAM = "configManta.py"


class Vsearch(_Tool):
    """A step whose node names no version: the environment installs whatever the day offers."""

    REQUIRED_CONDA_PACKAGES = ["vsearch"]
    PROGRAM = "vsearch"


class VsearchPinned(Vsearch):
    """The same tool, named at the release the node was written for."""

    PACKAGE_CONSTRAINT = "vsearch==2.8.3"


class Declarative(_Tool):
    """A declarative CWL step: it brings its own verified runtime."""

    REQUIRED_CONDA_PACKAGES = ["samtools"]
    ENVIRONMENT = {"type": "declarative_cwl"}
    PROGRAM = "samtools"


class _InProcess(_Tool):
    """A step that works in the app's own Python."""

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        RAN.append(context.node_id)
        return {"outputs": {"out": context.node_id}}


class Plain(_InProcess):
    """A step that needs no package."""


class AsksModel(_InProcess):
    REQUIRED_CONDA_PACKAGES = ["litellm"]


class AsksModelWithNumpy(_InProcess):
    REQUIRED_CONDA_PACKAGES = ["numpy", "litellm"]


class _Registry:
    classes: dict[str, type] = {
        "samtools": Samtools,
        "bwa": Bwa,
        "manta": Manta,
        "vsearch": Vsearch,
        "vsearch_pinned": VsearchPinned,
        "declarative": Declarative,
        "plain": Plain,
        "asks_model": AsksModel,
        "asks_model_numpy": AsksModelWithNumpy,
    }

    def get(self, node_type: str) -> type | None:
        return self.classes.get(node_type)


@pytest.fixture(autouse=True)
def _record_started_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    STARTED.clear()
    RAN.clear()
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: PIXI)

    async def started(*, cmd: list[str], node_id: str, **_: Any) -> dict[str, Any]:
        STARTED.append((node_id, ENVIRONMENT if cmd[0] == str(PIXI) else PATH))
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(context_module, "run_subprocess", started)


def _step(node_id: str, node_type: str) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "params": {}}


def _subgraph(node_id: str, *nodes: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": "subgraph",
        "params": {"workflow": {"nodes": list(nodes), "edges": []}, "input_ports": [], "output_ports": []},
    }


def _workflow(*nodes: dict[str, Any], edges: tuple[tuple[str, str], ...] = ()) -> dict[str, Any]:
    return {
        "nodes": list(nodes),
        "edges": [
            {"from": {"node": source, "output": "out"}, "to": {"node": target, "input": "data"}}
            for source, target in edges
        ],
    }


def _top(step: dict[str, Any]) -> dict[str, Any]:
    return step


def _inside(step: dict[str, Any]) -> dict[str, Any]:
    return _subgraph("sg", step)


def _deeper(step: dict[str, Any]) -> dict[str, Any]:
    return _subgraph("sg", _subgraph("deeper", step))


at_every_level = pytest.mark.parametrize("placed", [_top, _inside, _deeper], ids=["top", "subgraph", "nested"])


def _executor(workspace: Path, isolation: str = "auto") -> WorkflowExecutor:
    settings = SimpleNamespace(
        execution=SimpleNamespace(max_workers=1, content_hashing="fast", env_isolation=isolation), api_secrets={}
    )
    return WorkflowExecutor(
        workspace_dir=workspace, cache_dir=workspace / "cache", registry=_Registry(), settings=settings
    )


def _install(workspace: Path, workflow: dict[str, Any]) -> Path:
    """Lay out an installed environment for *workflow* and return its folder."""
    plan = workflow_to_environment_plan(workflow, _Registry())
    env_dir = get_env_dir(get_environment_plan_id(plan), workspace)
    for name in plan.environment_names:
        (env_dir / ".pixi" / "envs" / name / "bin").mkdir(parents=True)
    (env_dir / "pixi.toml").write_text(_manifest_text_for_plan(plan), encoding="utf-8")
    return env_dir


class _Engine:
    """Runs workflows in one workspace, and checks each dry run against the run that follows it."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.runs = 0
        # What the last run said of each step, by the id that names its level.
        self.keys: dict[str, str | None] = {}
        self.status: dict[str, str] = {}

    async def run(
        self, workflow: dict[str, Any], isolation: str = "auto", *, status: str = "completed"
    ) -> list[tuple[str, str]]:
        """Run *workflow* and return the tools it started.

        The steps of the workflow read nothing from each other: a dry run
        cannot know the key of a step whose input is yet to be made.
        """
        self.runs += 1
        executor = _executor(self.workspace, isolation)
        try:
            preview = await executor.dry_run(f"plan-{self.runs}", workflow)
            assert preview["status"] == "dry_run", preview
            assert STARTED == []
            events: list[tuple[str, dict[str, Any]]] = []
            result = await executor.execute(
                f"run-{self.runs}", workflow, emit=lambda event, data: events.append((event, data))
            )
        finally:
            executor.cache.close()
        assert result["status"] == status, result
        self.status = {
            data.get("scoped_id", data["node_id"]): "cached" if event == "node_cache_hit" else "ran"
            for event, data in events
            if event in {"node_cache_hit", "node_complete"}
        }
        planned = {entry["node_id"]: entry["cache"] for entry in preview["nodes"]}
        self.keys = {node_id: cache["key"] for node_id, cache in planned.items()}
        # The dry run knew what the run would replay, and under which key.
        assert {node_id for node_id, cache in planned.items() if cache["hit"]} == {
            node_id for node_id, how in self.status.items() if how == "cached"
        }
        assert {
            data.get("scoped_id", data["node_id"]): data["cache_key"]
            for event, data in events
            if event == "node_cache_hit"
        } == {node_id: cache["key"] for node_id, cache in planned.items() if cache["hit"]}
        for node_id, stored in result["metadata"]["nodes"].items():
            assert stored["cache_key"] == planned[node_id]["key"], node_id
        started = list(STARTED)
        STARTED.clear()
        return started


@pytest.mark.asyncio
@at_every_level
async def test_a_result_of_the_computers_own_tool_is_not_replayed_after_the_install(tmp_path: Path, placed: Any) -> None:
    engine = _Engine(tmp_path)
    workflow = _workflow(placed(_step("sort", "samtools")))

    assert await engine.run(workflow) == [("sort", PATH)]
    assert await engine.run(workflow) == []
    _install(tmp_path, workflow)
    assert await engine.run(workflow) == [("sort", ENVIRONMENT)]
    assert await engine.run(workflow) == []


@pytest.mark.asyncio
@at_every_level
async def test_a_result_of_the_computers_own_tool_is_never_replayed_under_always(tmp_path: Path, placed: Any) -> None:
    engine = _Engine(tmp_path)
    workflow = _workflow(placed(_step("sort", "samtools")))
    assert await engine.run(workflow) == [("sort", PATH)]

    assert await engine.run(workflow, "always", status="failed") == []
    assert engine.status == {}


@pytest.mark.asyncio
@at_every_level
async def test_a_result_of_the_environment_outlives_its_folder(tmp_path: Path, placed: Any) -> None:
    engine = _Engine(tmp_path)
    workflow = _workflow(placed(_step("sort", "samtools")))
    env_dir = _install(tmp_path, workflow)
    assert await engine.run(workflow) == [("sort", ENVIRONMENT)]

    shutil.rmtree(env_dir)

    assert await engine.run(workflow, "always") == []
    assert await engine.run(workflow, "auto") == []


@pytest.mark.asyncio
@at_every_level
async def test_another_tool_of_the_workflow_does_not_change_a_steps_key(tmp_path: Path, placed: Any) -> None:
    engine = _Engine(tmp_path)
    alone = _workflow(placed(_step("sort", "samtools")))
    beside = _workflow(placed(_step("sort", "samtools")), _step("index", "bwa"))
    _install(tmp_path, alone)
    _install(tmp_path, beside)
    assert await engine.run(alone) == [("sort", ENVIRONMENT)]

    assert await engine.run(beside) == [("index", ENVIRONMENT)]
    assert await engine.run(alone) == []


@pytest.mark.asyncio
@at_every_level
async def test_an_added_tool_that_is_not_installed_keeps_the_finished_steps(tmp_path: Path, placed: Any) -> None:
    engine = _Engine(tmp_path)
    alone = _workflow(placed(_step("sort", "samtools")))
    beside = _workflow(placed(_step("sort", "samtools")), _step("index", "bwa"))
    _install(tmp_path, alone)
    assert await engine.run(alone) == [("sort", ENVIRONMENT)]

    # The person runs anyway: the environment of the larger workflow does not exist.
    assert await engine.run(beside) == [("index", PATH)]

    _install(tmp_path, beside)
    assert await engine.run(beside) == [("index", ENVIRONMENT)]


@pytest.mark.asyncio
@at_every_level
async def test_a_step_whose_files_are_gone_is_not_stored_as_a_result_of_the_environment(
    tmp_path: Path, placed: Any
) -> None:
    engine = _Engine(tmp_path)
    alone = _workflow(placed(_step("sort", "samtools")))
    beside = _workflow(placed(_step("sort", "samtools")), _step("index", "bwa"))
    _install(tmp_path, alone)
    assert await engine.run(alone) == [("sort", ENVIRONMENT)]
    shutil.rmtree(tmp_path / "runs")

    assert sorted(await engine.run(beside)) == [("index", PATH), ("sort", PATH)]

    _install(tmp_path, beside)
    assert sorted(await engine.run(beside)) == [("index", ENVIRONMENT), ("sort", ENVIRONMENT)]


@pytest.mark.asyncio
@pytest.mark.parametrize("node_type", ["plain", "declarative", "asks_model", "asks_model_numpy"])
async def test_a_step_the_environment_does_not_change_keeps_its_key(tmp_path: Path, node_type: str) -> None:
    engine = _Engine(tmp_path)
    # A step beside it that does need the environment, so that there is one to install.
    workflow = _workflow(_step("it", node_type), _step("index", "bwa"))
    await engine.run(workflow, "off")
    plain = engine.keys["it"]
    keys = []
    for installed, isolation in ((False, "auto"), (True, "auto"), (True, "always"), (True, "off")):
        if installed and isolation == "auto":
            _install(tmp_path, workflow)
        await engine.run(workflow, isolation)
        assert engine.status["it"] == "cached"
        keys.append(engine.keys["it"])

    assert plain is not None
    assert keys == [plain] * 4


@pytest.mark.asyncio
async def test_a_step_that_runs_from_the_system_path_keeps_the_key_it_always_had(tmp_path: Path) -> None:
    engine = _Engine(tmp_path)
    workflow = _workflow(_step("sort", "samtools"))

    for isolation in ("off", "auto"):
        await engine.run(workflow, isolation)
        assert engine.keys["sort"] == PLAIN_KEY

    # Off runs the computer's own tool whatever is installed.
    _install(tmp_path, workflow)
    await engine.run(workflow, "off")
    assert engine.keys["sort"] == PLAIN_KEY
    await engine.run(workflow, "auto")
    assert engine.keys["sort"] != PLAIN_KEY


@pytest.mark.asyncio
async def test_a_changed_pin_or_named_environment_changes_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _Engine(tmp_path)
    workflow = _workflow(_step("sort", "samtools"), _step("sv", "manta"))
    _install(tmp_path, workflow)
    await engine.run(workflow)
    before = dict(engine.keys)

    monkeypatch.setitem(plan_module.PACKAGE_MIN_VERSIONS, "samtools", "==9.9.9")
    await engine.run(workflow, "always", status="failed")
    assert engine.keys["sort"] != before["sort"]
    assert engine.keys["sv"] == before["sv"]

    monkeypatch.setattr(Manta, "ENVIRONMENT", {"type": "pixi", "name": "callers"})
    await engine.run(workflow, "always", status="failed")
    assert engine.keys["sv"] != before["sv"]


@pytest.mark.asyncio
async def test_a_result_of_a_free_version_is_not_replayed_once_the_node_names_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A result stored under "*" does not say which version made it, so it is made once more.

    That holds even where the free solve happened to pick the version the node
    names: the key records the constraint, not what was installed.
    """
    engine = _Engine(tmp_path)
    workflow = _workflow(_step("cluster", "vsearch"))
    _install(tmp_path, workflow)
    assert await engine.run(workflow) == [("cluster", ENVIRONMENT)]
    assert await engine.run(workflow) == []
    before = dict(engine.keys)

    monkeypatch.setattr(Vsearch, "PACKAGE_CONSTRAINT", "vsearch==2.8.3", raising=False)
    assert node_environment_identity({"type": "vsearch"}, _Registry()) == {
        "name": "vsearch",
        "packages": {"vsearch": "==2.8.3"},
    }
    _install(tmp_path, workflow)

    assert await engine.run(workflow) == [("cluster", ENVIRONMENT)]
    assert engine.keys["cluster"] != before["cluster"]


@pytest.mark.asyncio
async def test_the_same_pinned_step_in_two_workflows_shares_its_result(tmp_path: Path) -> None:
    engine = _Engine(tmp_path)
    alone = _workflow(_step("cluster", "vsearch_pinned"))
    beside = _workflow(_step("cluster", "vsearch_pinned"), _step("index", "bwa"))
    _install(tmp_path, alone)
    _install(tmp_path, beside)
    assert await engine.run(alone) == [("cluster", ENVIRONMENT)]

    assert await engine.run(beside) == [("index", ENVIRONMENT)]
    assert await engine.run(alone) == []


@pytest.mark.asyncio
async def test_a_step_behind_a_tool_step_runs_again_when_that_step_did(tmp_path: Path) -> None:
    workflow = _workflow(_step("sort", "samtools"), _step("report", "plain"), edges=(("sort", "report"),))
    executor = _executor(tmp_path)

    async def statuses(run_id: str) -> dict[str, str]:
        result = await executor.execute(run_id, workflow)
        return {node_id: node["status"] for node_id, node in result["node_results"].items()}

    assert await statuses("from-path") == {"sort": "completed", "report": "completed"}
    assert await statuses("again") == {"sort": "cached", "report": "cached"}

    _install(tmp_path, workflow)

    # Both tools wrote the same bytes: what the step behind sees is the new key of the step it reads from.
    assert await statuses("installed") == {"sort": "completed", "report": "completed"}
    assert await statuses("installed-again") == {"sort": "cached", "report": "cached"}
    assert RAN == ["report", "report"]


def test_the_identity_of_a_step_is_its_own_packages_and_pins() -> None:
    registry = _Registry()

    assert node_environment_identity({"type": "plain"}, registry) is None
    assert node_environment_identity({"type": "samtools"}, registry) == {
        "name": "default",
        "packages": {"samtools": plan_module.PACKAGE_MIN_VERSIONS["samtools"]},
    }
    named = node_environment_identity({"type": "manta"}, registry)
    assert named is not None
    assert (named["name"], list(named["packages"])) == ("manta", ["manta"])


def test_the_builtin_steps_that_declare_litellm_start_no_tool(builtin_registry: Any) -> None:
    # They are left out of the environment key because they ask a model from
    # the app's own Python. A step that declares litellm and starts a tool
    # would replay a result of the wrong tool.
    asking = {
        node_id: node_class
        for node_id, node_class in builtin_registry.all().items()
        if "litellm" in node_packages({"type": node_id}, builtin_registry)[0]
    }

    assert asking
    assert [node_id for node_id, node_class in asking.items() if issubclass(node_class, CommandNode)] == []
    starts_a_tool = {
        node_id
        for node_id, node_class in asking.items()
        for source in [inspect.getsource(sys.modules[node_class.__module__])]
        if "run_command" in source or "subprocess" in source
    }
    assert starts_a_tool == set()
