"""A step that runs on Linux only does not take the tools of the other steps away from a Mac.

Python Code runs a person's code in bubblewrap, a sandbox that only Linux has.
On a Mac its packages are left out of the workflow's environment, the person is
told before the run that the step cannot run there, and the step refuses to
start. The code is never run without the sandbox. On Linux, on Windows and in
the cloud nothing is different.
"""

from __future__ import annotations

import asyncio
import json
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.environments import pixi, store
from bionodulo.environments.plan import (
    MAC_PLATFORMS,
    WorkflowEnvironmentPlan,
    get_environment_plan_id,
    workflow_to_environment_plan,
)
from bionodulo.environments.provision import DependencyInstaller
from bionodulo.execution.engine import context as context_module
from bionodulo.execution.errors import EnvironmentMissingError, LinuxOnlyError
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.manager.resolver import ResolutionReport, resolve_workflow
from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.builtin.python_code_family import python_code
from bionodulo.nodes.registry import NodeRegistry

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "linux_only_steps.json").read_text(encoding="utf-8"))
SENTENCE = FIXTURE["message"]
OTHER_HOSTS = ("linux-64", "linux-aarch64", "win-64")
SANDBOX = ("bubblewrap", "numpy", "pandas", "python")
REGISTRY = NodeRegistry.create_isolated()


def _node(node_id: str, node_type: str, params: dict[str, Any] | None = None, **fields: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "params": params or {}, **fields}


def _group(node_id: str, *nodes: dict[str, Any], edges: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    inner = {"nodes": list(nodes), "edges": list(edges)}
    return _node(node_id, "subgraph", {"workflow": inner, "input_ports": [], "output_ports": []})


def _workflow(*nodes: dict[str, Any], edges: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    return {"name": "Mine", "nodes": list(nodes), "edges": list(edges)}


def _edge(source: str, output: str, target: str, port: str) -> dict[str, Any]:
    return {"from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


CODE = _node("code", "python_code", {"code": "output = 1"})
STATS = _node("stats", "seqkit_stats")
LEVELS = {
    "top": (CODE, "code"),
    "group": (_group("group", CODE), "group/code"),
    "nested": (_group("group", _group("deeper", CODE)), "group/deeper/code"),
}
at_every_level = pytest.mark.parametrize("step, place", LEVELS.values(), ids=LEVELS)


def _plan(workflow: dict[str, Any], platform: str = "linux-64") -> WorkflowEnvironmentPlan:
    return workflow_to_environment_plan(workflow, REGISTRY, platform)


def _env_dir(workflow: dict[str, Any], workspace: Path, platform: str = "linux-64") -> Path:
    return store.get_env_dir(get_environment_plan_id(_plan(workflow, platform)), workspace)


class _Pixi:
    """Stands in for pixi on *host*. The solver answers for a Mac what the real one does: it has none of *missing*."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, host: str, missing: tuple[str, ...] = ("bubblewrap",)) -> None:
        self.missing = missing if host in MAC_PLATFORMS else ()
        self.solved: list[dict[str, Any]] = []
        monkeypatch.setattr(pixi, "host_conda_subdir", lambda: host)
        monkeypatch.setattr(pixi, "is_pixi_installed", lambda: True)
        monkeypatch.setattr(pixi, "run_pixi_lock", self.lock)
        monkeypatch.setattr(pixi, "run_pixi_install", self.install)

    async def lock(self, env_dir: str | Path, *, explain: Any = pixi.explain_incompatible_tools, **_: Any) -> tuple[bool, str]:
        manifest = tomllib.loads((Path(env_dir) / "pixi.toml").read_text(encoding="utf-8"))
        self.solved.append(manifest)
        asked = dict(manifest["dependencies"])
        for feature in manifest.get("feature", {}).values():
            asked.update(feature["dependencies"])
        for name, version in asked.items():
            if name in self.missing:
                line = f"╰─▶ Cannot solve the request because of: No candidates were found for {name} =={version.lstrip('=')}."
                return False, f"pixi lock failed: {explain([line])}{line}"
        (Path(env_dir) / "pixi.lock").write_text("version: 7\n", encoding="utf-8")
        return True, "Lockfile updated"

    async def install(self, env_dir: str | Path, **_: Any) -> tuple[bool, str]:
        manifest = tomllib.loads((Path(env_dir) / "pixi.toml").read_text(encoding="utf-8"))
        for name in ("default", *manifest.get("environments", {})):
            folder = Path(env_dir) / ".pixi" / "envs" / name / "bin"
            folder.mkdir(parents=True, exist_ok=True)
            for program in ("seqkit", "configManta.py"):
                (folder / program).touch()
        return True, "Environment installed"


def _install(workflow: dict[str, Any], workspace: Path) -> dict[str, Any]:
    async def job() -> dict[str, Any]:
        installer = DependencyInstaller()
        started = installer.get_job(await installer.install_workflow_env(workflow, REGISTRY, workspace))
        assert started is not None and started._task is not None
        await started._task
        return started.progress.to_dict()

    return asyncio.run(job())


def _look(workflow: dict[str, Any], workspace: Path) -> ResolutionReport:
    return resolve_workflow(workflow, REGISTRY, workspace)


def _places(report: ResolutionReport) -> list[tuple[str, str]]:
    return [(step.node_id, step.message) for step in report.linux_only_steps]


# The environment -----------------------------------------------------------------------------------------------------


@at_every_level
@pytest.mark.parametrize("platform", OTHER_HOSTS)
def test_the_environment_of_every_other_computer_holds_the_sandbox_as_before(
    step: dict[str, Any], place: str, platform: str
) -> None:
    workflow = _workflow(step, STATS)

    assert _plan(workflow, platform) == workflow_to_environment_plan(workflow, REGISTRY)
    assert _plan(workflow, platform) == WorkflowEnvironmentPlan(default_packages=(*SANDBOX, "seqkit"))


@at_every_level
@pytest.mark.parametrize("platform", MAC_PLATFORMS)
def test_a_mac_leaves_out_what_only_that_step_needs(step: dict[str, Any], place: str, platform: str) -> None:
    workflow = _workflow(step, STATS)

    assert _plan(workflow, platform) == _plan(_workflow(STATS))
    assert get_environment_plan_id(_plan(workflow, platform)) != get_environment_plan_id(_plan(workflow))


def test_a_package_that_another_step_needs_too_stays_on_a_mac() -> None:
    class Table(BaseNode):
        NODE_ID = "table"
        REQUIRED_CONDA_PACKAGES = ["python", "pandas"]

        async def run(self, **_: Any) -> tuple[Any, ...]:
            return ()

    registry = SimpleNamespace(get=lambda node_type: Table if node_type == "table" else REGISTRY.get(node_type))

    plan = workflow_to_environment_plan(_workflow(CODE, _node("table", "table")), registry, "osx-arm64")

    assert plan.default_packages == ("pandas", "python")


# Installing, and the look before and after it --------------------------------------------------------------------------


@at_every_level
@pytest.mark.parametrize("host", MAC_PLATFORMS)
def test_a_mac_installs_the_tools_of_the_other_steps(
    step: dict[str, Any], place: str, host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    solver = _Pixi(monkeypatch, host)
    workflow = _workflow(step, STATS)
    # What the release before this one left when it refused the whole workflow.
    store.remember_refusal(_env_dir(workflow, tmp_path), host, [["bubblewrap 0.11.2"]])

    before = _look(workflow, tmp_path)
    job = _install(workflow, tmp_path)
    after = _look(workflow, tmp_path)

    assert _places(before) == _places(after) == [(place, SENTENCE)]
    assert (before.installable, before.refused_tools, before.required_packages) == (True, [], ["seqkit"])
    assert "bwrap" not in [tool.name for tool in before.missing_executables]
    assert (job["status"], job["refused_tools"]) == ("completed", ())
    assert [(manifest["workspace"]["platforms"], list(manifest["dependencies"])) for manifest in solver.solved] == [
        ([host], ["seqkit"])
    ]
    # Nothing is left to install, and the workflow as a whole still cannot run here.
    assert (after.env_ready, after.rest_ready, after.installable, after.execution_ready) == (True, True, False, False)
    assert after.has_issues and SENTENCE in after.summary and place in after.summary
    assert after.to_dict()["linux_only_steps"] == [
        {"node_id": place, "node_type": "python_code", "reason": FIXTURE["reason"], "message": SENTENCE}
    ]


def test_a_tool_that_no_mac_has_still_stops_the_installation_and_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _Pixi(monkeypatch, "osx-arm64", missing=("bubblewrap", "manta"))
    workflow = _workflow(CODE, STATS, _node("sv", "manta_call"))

    job = _install(workflow, tmp_path)
    after = _look(workflow, tmp_path)

    assert (job["status"], job["refused_tools"]) == ("failed", (("manta 1.6.0",),))
    assert "bubblewrap" not in job["message"]
    assert (after.refused_tools, after.installable, after.rest_ready) == ([["manta 1.6.0"]], False, False)
    assert _places(after) == [("code", SENTENCE)]


@pytest.mark.parametrize("host", OTHER_HOSTS)
def test_every_other_computer_installs_the_sandbox_and_says_nothing(
    host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    solver = _Pixi(monkeypatch, host)
    workflow = _workflow(CODE, STATS)

    before = _look(workflow, tmp_path)
    job = _install(workflow, tmp_path)

    assert (_places(before), before.required_packages) == ([], [*SANDBOX, "seqkit"])
    assert before.env_id == get_environment_plan_id(_plan(workflow))
    assert job["status"] == "completed"
    assert [list(manifest["dependencies"]) for manifest in solver.solved] == [[*SANDBOX, "seqkit"]]


def test_a_workflow_of_nothing_else_has_nothing_to_install_on_a_mac(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    solver = _Pixi(monkeypatch, "osx-64")

    report = _look(_workflow(CODE), tmp_path)

    assert _places(report) == [("code", SENTENCE)]
    assert (report.installable, report.rest_ready, report.execution_ready) == (False, True, False)
    assert _install(_workflow(CODE), tmp_path)["status"] == "completed"
    assert solver.solved == []


def test_a_step_that_will_not_run_is_not_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _Pixi(monkeypatch, "osx-arm64")
    muted = {**CODE, "ui": {"muted": True}}

    report = _look(_workflow(muted, _node("name", "string_primitive")), tmp_path)

    assert (_places(report), report.execution_ready) == ([], True)


# The run -------------------------------------------------------------------------------------------------------------


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every program a step starts; none of them really runs."""
    commands: list[Any] = []

    async def start(cmd: Any, **_: Any) -> dict[str, Any]:
        commands.append(cmd)
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(context_module, "run_subprocess", start)
    monkeypatch.setattr(python_code, "run_subprocess", start)
    return commands


def _executor(workspace: Path) -> WorkflowExecutor:
    settings = SimpleNamespace(
        execution=SimpleNamespace(max_workers=1, content_hashing="off", env_isolation="auto"), api_secrets={}
    )
    return WorkflowExecutor(
        workspace_dir=workspace, cache_dir=workspace / "cache", registry=REGISTRY, settings=settings
    )


def _run(workflow: dict[str, Any], workspace: Path, **options: Any) -> dict[str, Any]:
    return asyncio.run(_executor(workspace).execute("run", workflow, options=options))


def _statuses(result: dict[str, Any]) -> dict[str, str]:
    return {node_id: step["status"] for node_id, step in result["node_results"].items()}


def _text(node_id: str) -> dict[str, Any]:
    # A value of its own: none is answered with the stored result of another.
    return _node(node_id, "string_primitive", {"value": node_id})


@pytest.mark.parametrize("host", MAC_PLATFORMS)
def test_on_a_mac_the_step_is_refused_and_the_steps_before_and_beside_it_run(
    host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: list[Any]
) -> None:
    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: host)
    workflow = _workflow(
        # First in the order, and with one worker: what stands beside it has not begun when it is refused.
        _node("alone", "python_code", {"code": "output = 1"}),
        _text("before"), CODE, _text("behind"), _text("beside"), _text("beside_too"),
        edges=(
            _edge("before", "value", "code", "inputs_json"),
            _edge("code", "stdout", "behind", "value"),
            _edge("beside", "value", "beside_too", "value"),
        ),
    )

    result = _run(workflow, tmp_path)

    assert _statuses(result) == {
        "alone": "failed", "before": "completed", "code": "failed", "behind": "skipped_cancelled",
        "beside": "completed", "beside_too": "completed",
    }
    assert result["status"] == "failed"
    assert result["node_results"]["code"]["error"] == f"Execution failed for code: {SENTENCE}"
    assert result["node_results"]["code"]["error_code"] == "linux_only"
    assert started == []
    assert not list(tmp_path.rglob("user_code.py"))


@pytest.mark.parametrize("step, place", [LEVELS["group"], LEVELS["nested"]], ids=["group", "nested"])
def test_a_group_with_such_a_step_fails_with_the_same_sentence_and_holds_nothing_up(
    step: dict[str, Any], place: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: list[Any]
) -> None:
    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: "osx-arm64")

    steps = [step, _text("beside"), _text("later")]

    result = _run(_workflow(*steps, edges=(_edge("beside", "value", "later", "value"),)), tmp_path)

    assert _statuses(result) == {"group": "failed", "beside": "completed", "later": "completed"}
    assert result["node_results"]["group"]["error"].endswith(SENTENCE)
    assert started == []


def test_a_group_that_also_fails_for_a_reason_of_its_own_stops_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: list[Any]
) -> None:
    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: "osx-arm64")
    broken = _node("broken", "sub_workflow", {"workflow_path": "nowhere.json"})

    steps = [_group("group", CODE, broken), _text("beside"), _text("later")]

    result = _run(_workflow(*steps, edges=(_edge("beside", "value", "later", "value"),)), tmp_path)

    assert _statuses(result)["group"] == "failed"
    assert _statuses(result)["later"] == "skipped_cancelled"


def _guarded(catch_errors: str, *handler: dict[str, Any], tried: dict[str, Any] = CODE) -> dict[str, Any]:
    """A Try/Catch around *tried*, with *handler* as its catch branch, and two linked steps beside it."""
    edges = [_edge("guard", "try", tried["id"], "inputs_json"), _edge(tried["id"], "stdout", "guard", "_try_result")]
    for step in handler:
        edges += [_edge("guard", "catch", step["id"], "value"), _edge(step["id"], "value", "guard", "_catch_result")]
    guard = _node(
        "guard", "try_catch", {"try_input": "{}", "catch_errors": catch_errors, "max_retries": 0, "retry_delay": 0}
    )
    return _workflow(
        guard, tried, *handler, _text("beside"), _text("later"),
        edges=(*edges, _edge("beside", "value", "later", "value")),
    )


@pytest.mark.parametrize(
    "workflow",
    [
        _guarded("tool_error"),
        _guarded("tool_error", _text("rescue")),
        _guarded("", {**_text("rescue"), "ui": {"muted": True}}),
        _guarded("", _node("rescue", "python_code", {"code": "output = 2"})),
    ],
    ids=["not caught", "not caught by its handler", "handler is muted", "handler is refused too"],
)
def test_a_try_catch_that_does_not_deal_with_the_refusal_holds_nothing_up(
    workflow: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: list[Any]
) -> None:
    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: "osx-arm64")

    result = _run(workflow, tmp_path)

    guard = result["node_results"]["guard"]
    assert result["status"] == "failed"
    assert (guard["status"], guard["error_code"]) == ("failed", "linux_only"), guard
    assert SENTENCE in guard["error"]
    assert (_statuses(result)["beside"], _statuses(result)["later"]) == ("completed", "completed")
    assert started == []


def test_a_try_catch_whose_tried_step_lacks_its_tools_as_well_stops_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: list[Any]
) -> None:
    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: "osx-arm64")

    async def refuse(self: Any, **_: Any) -> dict[str, Any]:
        raise EnvironmentMissingError("the environment is not installed")

    monkeypatch.setattr(REGISTRY.get("string_primitive"), "run", refuse)
    workflow = _guarded("", _node("rescue", "python_code", {"code": "output = 2"}), tried=_text("tried"))

    result = _run(workflow, tmp_path)

    assert result["node_results"]["guard"]["error_code"] == "environment_missing"
    assert _statuses(result)["later"] == "skipped_cancelled"


def test_an_inner_run_of_a_sub_workflow_uses_the_installed_tools_and_refuses_the_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: list[Any]
) -> None:
    _Pixi(monkeypatch, "osx-arm64")
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: Path("/opt/pixi"))
    reads = tmp_path / "reads.fastq"
    reads.write_text("@r\nA\n+\nI\n", encoding="utf-8")
    inner = _workflow(CODE, _node("stats", "seqkit_stats", {"input": [str(reads)]}))
    (tmp_path / "inner.json").write_text(json.dumps(inner), encoding="utf-8")
    assert _install(inner, tmp_path)["status"] == "completed"

    result = _run(_workflow(_node("sub", "sub_workflow", {"workflow_path": "inner.json"})), tmp_path)

    assert result["status"] == "failed"
    assert SENTENCE in result["node_results"]["sub"]["error"]
    # The tool beside it was started, inside the environment that this Mac installed for that workflow.
    assert len(started) == 1
    assert str(_env_dir(inner, tmp_path, "osx-arm64") / "pixi.toml") in str(started[0]).replace("\\\\", "\\")
    assert "user_code" not in str(started)
    assert not list(tmp_path.rglob("user_code.py"))


@pytest.mark.parametrize("host", OTHER_HOSTS)
def test_every_other_computer_starts_the_step_in_its_sandbox(
    host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: list[Any]
) -> None:
    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: host)

    result = _run(_workflow(CODE), tmp_path)

    assert [Path(command[1]).name for command in started] == ["sandbox_launcher.py"]
    assert SENTENCE not in result["node_results"]["code"]["error"]


@pytest.mark.parametrize("host", MAC_PLATFORMS)
def test_the_step_refuses_by_itself_whoever_calls_it(
    host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: list[Any]
) -> None:
    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: host)
    step = python_code.PythonCodeNode()

    with pytest.raises(LinuxOnlyError) as refused:
        asyncio.run(step.run(code="output = 1", context=SimpleNamespace(node_dir=tmp_path)))

    assert str(refused.value) == SENTENCE
    assert started == [] and list(tmp_path.iterdir()) == []


def test_any_class_that_says_it_needs_linux_is_refused_and_not_tried_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    class Mine(BaseNode):
        NODE_ID = "mine"
        RETURN_NAMES = ("out",)
        LINUX_ONLY = "it reads /proc"

        async def run(self, **_: Any) -> dict[str, Any]:
            calls.append("run")
            return {"outputs": {"out": 1}}

    class Policy(Mine):
        NODE_ID = "policy"
        LINUX_ONLY = ""

        async def run(self, context: Any = None, **_: Any) -> dict[str, Any]:
            context.run_metadata.setdefault("retry_policies", []).append(
                {"node_id": "policy", "max_retries": 2, "retry_on": "all", "delay_seconds": 0}
            )
            return {"outputs": {"out": 1}}

    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: "osx-64")
    executor = _executor(tmp_path)
    executor.registry = SimpleNamespace(
        get=lambda node_type: {"mine": Mine, "policy": Policy}.get(node_type) or REGISTRY.get(node_type)
    )
    workflow = _workflow(_node("policy", "policy"), _node("mine", "mine"), edges=(_edge("policy", "out", "mine", "x"),))

    result = asyncio.run(executor.execute("run", workflow))

    assert result["node_results"]["mine"]["error"] == (
        "Execution failed for mine: This step runs only on Linux, because it reads /proc. "
        "Run the workflow on the cloud, or take the step out."
    )
    assert result["node_results"]["mine"]["attempts"] == 1
    assert calls == []


def test_a_run_that_goes_on_after_errors_goes_on_after_this_one_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: list[Any]
) -> None:
    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: "osx-arm64")
    workflow = _workflow(CODE, _text("behind"), edges=(_edge("code", "error", "behind", "value"),))
    workflow["nodes"][0] = {**CODE, "meta": {"continue_on_fail": True}}

    result = _run(workflow, tmp_path)

    assert (result["status"], _statuses(result)["behind"]) == ("completed", "completed")
    assert SENTENCE in str(result["outputs"]["behind"])


@pytest.mark.parametrize("host, says", [("osx-arm64", SENTENCE), ("linux-64", None)])
def test_the_dry_run_says_it_too(host: str, says: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: host)

    plan = asyncio.run(_executor(tmp_path).dry_run("run", _workflow(CODE, _text("beside"))))

    steps = {entry["node_id"]: entry for entry in plan["nodes"]}
    assert steps["code"].get("linux_only") == says
    assert "linux_only" not in steps["beside"]


# What a class declares -----------------------------------------------------------------------------------------------


def test_the_sentence_is_the_one_the_editor_knows() -> None:
    assert python_code.PythonCodeNode.NODE_ID == FIXTURE["node_type"]
    assert python_code.PythonCodeNode.LINUX_ONLY == FIXTURE["reason"]
    assert pixi.explain_linux_only(FIXTURE["reason"]) == SENTENCE


def test_every_builtin_step_that_needs_the_sandbox_says_so() -> None:
    needs_it = {
        node_id for node_id, info in REGISTRY.object_info().items()
        if "bubblewrap" in info["required_conda_packages"] or "bwrap" in info["required_executables"]
    }

    assert needs_it == {"python_code"}
    assert all(REGISTRY.get(node_id).LINUX_ONLY for node_id in needs_it)


def test_the_reason_has_to_be_a_text() -> None:
    class Wrong(BaseNode):
        NODE_ID = "wrong"
        LINUX_ONLY = True  # type: ignore[assignment]

        async def run(self, **_: Any) -> tuple[Any, ...]:
            return ()

    with pytest.raises(ValueError, match="wrong.LINUX_ONLY"):
        Wrong.validate_metadata_contract()
