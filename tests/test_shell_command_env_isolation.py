"""A shell command must run entirely inside its Pixi environment.

`env_prefix` is an argv prefix ending in `--` (e.g. `pixi run ... --`). A
SHELL=True node returns its command as a *string* containing shell operators.
Concatenating that string after the prefix lets the OUTER shell split on those
operators, so only the first segment runs inside the environment and everything
after `&&` / `|` / `;` runs outside it — where the tools do not exist.

Observed in production: featureCounts emitted
    export FC_PATH=$(command -v featureCounts | ...) && featureCounts ...
which became
    pixi run ... -- export FC_PATH=... && featureCounts ...
`pixi run -- export` exits 127 (no such binary), and the featureCounts call then
ran outside the environment. The same shape silently mis-executes any node whose
command starts with a real binary instead of a shell builtin.

The wrapped command is an argument list started without a shell, so no shell
outside the environment (cmd.exe on Windows) reads the command at all.
"""
from __future__ import annotations

import asyncio
import os
from collections.abc import Iterable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.environments import pixi
from bionodulo.environments.plan import get_environment_plan_id, workflow_to_environment_plan
from bionodulo.environments.store import get_env_dir
from bionodulo.execution.engine import context as context_module
from bionodulo.execution.engine.env_prefix import WorkflowEnv, resolve_workflow_env
from bionodulo.execution.executor import ExecutionContext
from bionodulo.execution.posix_shell import posix_shell_arguments


def _wrap(cmd, env_prefix):
    """Reproduce the wrapping ExecutionContext applies before spawning."""
    return ExecutionContext._wrap_with_env_prefix(cmd, env_prefix)


PREFIX = ["pixi", "run", "--locked", "--manifest-path", "/tmp/envs/abc/pixi.toml", "--"]


def _assert_whole_command_goes_to_bash(cmd: str) -> None:
    # Everything the node asked for must be a SINGLE argument handed to a shell
    # that itself runs inside the prefix. On Windows a line about PATH comes first.
    *before, script = _wrap(cmd, PREFIX)
    assert before == [*PREFIX, "bash", "-c"]
    assert [before[-1], script] == posix_shell_arguments(cmd)
    assert script == cmd if os.name != "nt" else script.endswith(f"\n{cmd}")


def test_shell_operators_stay_inside_the_environment() -> None:
    _assert_whole_command_goes_to_bash(
        "export FC_PATH=$(command -v featureCounts) && featureCounts -a ann.gff -o out"
    )


def test_pipes_and_redirects_also_stay_inside() -> None:
    _assert_whole_command_goes_to_bash("samtools view -h in.bam | grep -v '^@' > out.sam")


def test_argv_commands_are_unchanged() -> None:
    """A list command needs no shell and must keep its exact argv."""
    cmd = ["samtools", "faidx", "ref.fa"]
    assert _wrap(cmd, PREFIX) == PREFIX + cmd


def test_no_prefix_leaves_the_command_alone() -> None:
    assert _wrap("echo hi && echo there", []) == "echo hi && echo there"
    assert _wrap(["echo", "hi"], []) == ["echo", "hi"]


# A step that runs in the workflow's common environment still finds the tools
# the other steps brought: some of those tools now stand in a named
# environment of their own, so their program folders go on its PATH.


def _context(
    registry: Any,
    node_type: str,
    workflow_env: WorkflowEnv,
    node_dir: Path,
    env_prefix: list[str] | None = None,
) -> ExecutionContext:
    return ExecutionContext(
        run_id="run",
        node_id="step",
        node_type=node_type,
        node_dir=node_dir,
        workspace_dir=node_dir.parent,
        params={},
        api_secrets={},
        emit=lambda _event, _payload: None,
        cancel_event=asyncio.Event(),
        env_prefix=PREFIX if env_prefix is None else env_prefix,
        registry=registry,
        workflow_env=workflow_env,
    )


def _ready_env(workspace: Path, names: Iterable[str], tool_environments: Iterable[str]) -> WorkflowEnv:
    env_dir = workspace / "envs" / "abc"
    for name in names:
        (env_dir / ".pixi" / "envs" / name / "bin").mkdir(parents=True, exist_ok=True)
    (env_dir / "pixi.toml").write_text("[workspace]\nname = 'probe'\n", encoding="utf-8")
    return WorkflowEnv(
        ready=True,
        manifest_path=env_dir / "pixi.toml",
        tool_bin_dirs=tuple(str(env_dir / ".pixi" / "envs" / name / "bin") for name in tool_environments),
    )


@pytest.fixture
def handed_env(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str] | None]:
    """The environment every started command was handed."""
    handed: list[dict[str, str] | None] = []

    async def started(*, env: dict[str, str] | None = None, **_: Any) -> dict[str, Any]:
        handed.append(env)
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(context_module, "run_subprocess", started)
    return handed


@pytest.mark.asyncio
@pytest.mark.parametrize("node_type", ["generic_command", "r_script"])
async def test_a_step_of_the_common_environment_gets_the_tool_folders_first(
    node_type: str,
    builtin_registry: Any,
    handed_env: list[dict[str, str] | None],
    tmp_path: Path,
) -> None:
    """A Shell Command names no package; an R Script asks for r-base and may call system2()."""
    workflow_env = _ready_env(tmp_path, ("default", "barrnap", "vsearch"), ("barrnap", "vsearch"))

    await _context(builtin_registry, node_type, workflow_env, tmp_path).run_command(["tool"])

    path = (handed_env[0] or {})["PATH"].split(os.pathsep)
    assert path[: len(workflow_env.tool_bin_dirs)] == list(workflow_env.tool_bin_dirs)
    assert path[len(workflow_env.tool_bin_dirs) :] == os.environ.get("PATH", "").split(os.pathsep)


@pytest.mark.asyncio
async def test_a_step_in_its_own_environment_gets_nothing_added(
    builtin_registry: Any, handed_env: list[dict[str, str] | None], tmp_path: Path,
) -> None:
    workflow_env = _ready_env(tmp_path, ("default", "barrnap"), ("barrnap",))

    await _context(builtin_registry, "barrnap", workflow_env, tmp_path).run_command(["barrnap"])

    assert handed_env == [None]


@pytest.mark.asyncio
async def test_a_workflow_without_a_tool_environment_hands_on_what_the_caller_gave(
    builtin_registry: Any, handed_env: list[dict[str, str] | None], tmp_path: Path,
) -> None:
    workflow_env = _ready_env(tmp_path, ("default",), ())

    context = _context(builtin_registry, "generic_command", workflow_env, tmp_path)
    await context.run_command(["tool"])
    await context.run_command(["tool"], env={"OMP_NUM_THREADS": "1"})

    assert handed_env == [None, {"OMP_NUM_THREADS": "1"}]


def test_an_environment_a_node_names_itself_is_not_handed_out(
    builtin_registry: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """Manta's tools were not visible to a Shell Command step before either."""
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: Path("/opt/pixi"))
    workflow = {"nodes": [{"id": "a", "type": "barrnap"}, {"id": "b", "type": "manta_call"}], "edges": []}
    executor = SimpleNamespace(
        settings=SimpleNamespace(execution=SimpleNamespace(env_isolation="auto")),
        registry=builtin_registry,
        workspace_dir=tmp_path,
    )
    plan = workflow_to_environment_plan(workflow, builtin_registry)
    env_dir = get_env_dir(get_environment_plan_id(plan), tmp_path)
    for name in plan.environment_names:
        (env_dir / ".pixi" / "envs" / name / "bin").mkdir(parents=True, exist_ok=True)
    (env_dir / "pixi.toml").write_text("[workspace]\nname = 'probe'\n", encoding="utf-8")

    workflow_env = resolve_workflow_env(executor, workflow)

    assert workflow_env.ready is True
    assert workflow_env.tool_bin_dirs == (str(env_dir / ".pixi" / "envs" / "barrnap" / "bin"),)


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="the stand-in for pixi is a POSIX shell script")
async def test_the_common_environment_still_wins_for_a_program_both_have(
    builtin_registry: Any, tmp_path: Path,
) -> None:
    """The tool folders go behind the one ``pixi run`` activates, never in front of it."""
    workflow_env = _ready_env(tmp_path, ("default", "barrnap"), ("barrnap",))
    envs = tmp_path / "envs" / "abc" / ".pixi" / "envs"
    for environment, programs in (
        ("default", {"shared": "default"}),
        ("barrnap", {"shared": "barrnap", "only-here": "barrnap"}),
    ):
        for program, answer in programs.items():
            script = envs / environment / "bin" / program
            script.write_text(f"#!/bin/sh\necho {answer} {program}\n", encoding="utf-8", newline="\n")
            script.chmod(0o755)
    pixi_stand_in = tmp_path / "pixi"
    pixi_stand_in.write_text(
        "#!/bin/sh\n"
        'while [ "$1" != "--" ]; do shift; done\n'
        "shift\n"
        f'PATH="{envs / "default" / "bin"}:$PATH"\n'
        'exec "$@"\n',
        encoding="utf-8",
        newline="\n",
    )
    pixi_stand_in.chmod(0o755)
    prefix = [str(pixi_stand_in), "run", "--locked", "--manifest-path", str(workflow_env.manifest_path), "--"]

    context = _context(builtin_registry, "generic_command", workflow_env, tmp_path, env_prefix=prefix)
    result = await context.run_command("only-here; shared")

    assert result["returncode"] == 0
    assert result["stdout"].split() == ["barrnap", "only-here", "default", "shared"]
