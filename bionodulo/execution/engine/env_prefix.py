"""The pixi environment a run's tool nodes execute in, decided once per run."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bionodulo.environments.custom_steps import NamedVersion
from bionodulo.environments.lockfiles import accept_lock_of_newer_pixi, is_env_ready
from bionodulo.environments.plan import (
    get_environment_plan_id,
    node_environment_identity,
    node_environment_name,
    node_packages,
    workflow_to_environment_plan,
)
from bionodulo.environments.provision import platform_to_install
from bionodulo.environments.store import get_env_dir
from bionodulo.environments.tool_versions import TOOL_ENVIRONMENT_VERSIONS
from bionodulo.execution.engine.node_policy import node_class_for

if TYPE_CHECKING:
    from bionodulo.execution.executor import WorkflowExecutor

# litellm is a library of the app itself. The steps that declare it ask a
# model from the app's own Python and start no tool, so the workflow's
# environment does not change their result, and running them once more could
# cost money and give another answer.
APP_LIBRARY_PACKAGE = "litellm"


@dataclass(frozen=True)
class WorkflowEnv:
    """Where a run's tool nodes execute, decided once at the start of the run.

    ``ready`` is true only when environment isolation is on and the workflow's
    pixi environment is fully installed; otherwise tools run from the system
    PATH, except under isolation ``always``, where a step whose packages
    belong in the environment starts no command (see
    :func:`missing_environment_reason`). A half-installed environment still
    has a ``pixi.toml``, and wrapping commands in ``pixi run`` against it
    would make every node retry a solve that already failed. ``env_id`` names
    the environment the workflow's plan asks for, when isolation is on.

    ``tool_bin_dirs`` are the program folders of the run's tool environments
    -- the named environments a node was put in because of the version of its
    tool. A step that runs in the common environment is given them on its
    PATH, so a Shell Command or an R Script still finds a tool another step of
    the workflow brought, which before these environments stood in the common
    one. An environment a node's class names itself (manta, macs2) is left
    out: its tools were not visible to such a step before either.

    ``named_versions`` are the versions the plan holds because custom steps
    of the workflow name them, also while the environment is not installed:
    a stored result of a custom step is kept under them.

    ``on_path`` is for the one step of an exported pipeline: the pipeline made
    the environment of the step and put its programs in front of the PATH
    (``bionodulo.converter.run_step``).
    """

    isolation: str = "auto"
    ready: bool = False
    manifest_path: Path | None = None
    pixi_executable: str = "pixi"
    env_id: str = ""
    tool_bin_dirs: tuple[str, ...] = ()
    named_versions: tuple[NamedVersion, ...] = ()
    on_path: bool = False


def resolve_workflow_env(executor: WorkflowExecutor, workflow: dict[str, Any]) -> WorkflowEnv:
    """Decide once per run whether tool nodes run inside the workflow's pixi env.

    Every workflow has a content-addressed pixi manifest holding exactly
    the tools it needs, those of its subgraphs included. *workflow* is the
    one the run was started with: its nested levels run in the environment
    decided here. It is used only when isolation is ``auto`` or ``always``
    and the environment is fully installed; otherwise tools run from the
    system PATH, so a missing tool fails fast instead of every node
    re-triggering a doomed solve. Raises ``ValueError`` for a malformed
    named-environment declaration at any level.
    """
    execution = getattr(executor.settings, "execution", None) if executor.settings is not None else None
    isolation = getattr(execution, "env_isolation", "auto") if execution else "auto"
    if isolation not in ("auto", "always"):
        return WorkflowEnv(isolation=str(isolation))
    environment_plan = workflow_to_environment_plan(workflow, executor.registry, platform_to_install())
    env_id = get_environment_plan_id(environment_plan)
    env_dir = get_env_dir(env_id, executor.workspace_dir)
    manifest_path = env_dir / "pixi.toml"
    if not (manifest_path.exists() and is_env_ready(env_dir, environment_plan.environment_names)):
        return WorkflowEnv(isolation=isolation, env_id=env_id, named_versions=environment_plan.named_versions)
    from bionodulo.environments.pixi import get_pixi_path

    accept_lock_of_newer_pixi(env_dir)
    pixi_path = get_pixi_path()
    return WorkflowEnv(
        isolation=isolation,
        ready=True,
        manifest_path=manifest_path,
        pixi_executable=str(pixi_path) if pixi_path is not None else "pixi",
        env_id=env_id,
        tool_bin_dirs=tuple(
            str(env_dir / ".pixi" / "envs" / name / "bin")
            for name, _packages in environment_plan.named_environments
            if name in TOOL_ENVIRONMENT_VERSIONS
        ),
        named_versions=environment_plan.named_versions,
    )


def _runs_its_own_runtime(env_spec: Any) -> bool:
    return isinstance(env_spec, dict) and env_spec.get("type") == "declarative_cwl"


def missing_environment_reason(registry: Any, node: dict[str, Any], workflow_env: WorkflowEnv | None) -> str | None:
    """Why *node* may not start a command from the system PATH, or ``None`` when it may.

    Under isolation ``always`` the tools of a step whose packages belong in
    the run's environment never come from the system PATH: while that
    environment is not installed, another version of the tool on the
    computer could produce results that look valid. A step that needs no
    package, and a declarative CWL step (it brings its own verified
    runtime), may start its command.
    """
    if workflow_env is None or workflow_env.isolation != "always" or workflow_env.ready:
        return None
    packages, node_class = node_packages(node, registry)
    if not packages or _runs_its_own_runtime(getattr(node_class, "ENVIRONMENT", {}) if node_class else {}):
        return None
    return (
        f"Environment isolation is set to always, but this workflow's environment {workflow_env.env_id} is not "
        "installed: the step's tool is not started from the system PATH. Install the workflow's tools and run it "
        "again."
    )


def env_prefix_for_node(registry: Any, node: dict[str, Any], workflow_env: WorkflowEnv | None) -> list[str]:
    """Return the command prefix that runs *node* inside the run's environment."""
    if workflow_env is None or not (workflow_env.on_path or (workflow_env.ready and workflow_env.manifest_path)):
        return []
    packages, node_class = node_packages(node, registry)
    # The environment comes from the class the plan read, so the two cannot
    # disagree; a class attached to the node is consulted only for the
    # declarative runtime below, which is an exemption, not a selection.
    env_spec = getattr(node_class or node_class_for(registry, node), "ENVIRONMENT", {})
    if _runs_its_own_runtime(env_spec):
        # This shared runtime resolves an explicitly configured, fingerprinted
        # native prefix itself. A second ambient Pixi wrapper could change
        # library resolution and invalidate the executable it just verified.
        return []
    if workflow_env.on_path:
        # Steps that read a file with a Python package of their own go by the
        # prefix: without one they take the app's Python, which has no such
        # package. Exported pipelines run on Linux and macOS only.
        return ["env"] if packages and os.name == "posix" else []
    # A named Pixi environment is resolved inside the same committed
    # workflow bundle. Never fall back to ``pixi run -e`` from an ambient
    # cwd: that would permit a fresh solve and could select a different
    # lock than the one provisioned for this run.
    command = [
        workflow_env.pixi_executable,
        "run",
        "--locked",
        "--manifest-path",
        str(workflow_env.manifest_path),
    ]
    named_environment = node_environment_name(node_class, packages)
    if named_environment is not None:
        command.extend(["-e", named_environment])
    command.append("--")
    return command


def tool_bin_dirs_for_node(
    registry: Any,
    node: dict[str, Any],
    workflow_env: WorkflowEnv | None,
) -> tuple[str, ...]:
    """Program folders of the run's tool environments that *node* may see on its PATH.

    Only a step that runs in the workflow's common environment gets them: it
    is the step that used to find every tool of the workflow beside its own,
    and some of those tools now stand in an environment of their own. A step
    that runs in a named environment keeps exactly what that environment has.
    """
    if workflow_env is None or not workflow_env.tool_bin_dirs:
        return ()
    packages, node_class = node_packages(node, registry)
    if node_environment_name(node_class, packages) is not None:
        return ()
    return workflow_env.tool_bin_dirs


def environment_identity(registry: Any, node: dict[str, Any], workflow_env: WorkflowEnv | None) -> dict[str, Any] | None:
    """What of the run's environment the result of *node* depends on, or None when that says nothing about it.

    None without isolation, for a step that needs no package, for one that
    asks a model from the app's own Python and for a declarative CWL step,
    which brings its own runtime.
    """
    if workflow_env is None or workflow_env.isolation not in ("auto", "always"):
        return None
    identity = node_environment_identity(node, registry, workflow_env.named_versions)
    env_spec = getattr(node_class_for(registry, node), "ENVIRONMENT", {})
    if identity is None or APP_LIBRARY_PACKAGE in identity["packages"] or _runs_its_own_runtime(env_spec):
        return None
    return identity


def uses_environment(workflow_env: WorkflowEnv | None) -> bool:
    """Whether a step that belongs in the run's environment gets its tool from there, and not from the system PATH."""
    return workflow_env is not None and (workflow_env.ready or workflow_env.isolation == "always")


def result_cache_keys(
    executor: WorkflowExecutor,
    node: dict[str, Any],
    key: str,
    workflow_env: WorkflowEnv | None,
) -> tuple[str, tuple[str, ...]]:
    """The key a result of *node* is stored under when it is made now, and every key an earlier one is looked for under.

    *key* is what :func:`~bionodulo.execution.engine.node_policy.node_cache_key`
    returned; it says nothing about where the step's tool comes from. A
    result made in the run's environment is stored under a key that also
    holds the step's own packages, their pins and the named environment. It
    leaves out ``workflow_env.env_id``: that id covers every tool of the
    workflow, so one added step would run all the others again. The pins of a
    custom step are those of the run's plan, where another custom step may
    have named the version. A result made with a tool from the system PATH
    keeps the plain *key*.
    """
    identity = environment_identity(executor.registry, node, workflow_env)
    if identity is None:
        return key, (key,)
    environment_key = hashlib.sha256(json.dumps([key, identity], sort_keys=True).encode("utf-8")).hexdigest()
    return environment_key if uses_environment(workflow_env) else key, (environment_key, key)


async def result_cache_key(
    executor: WorkflowExecutor,
    node: dict[str, Any],
    key: str | None,
    workflow_env: WorkflowEnv | None,
    *,
    trust_times: bool = True,
) -> tuple[str | None, dict[str, Any] | None, str | None]:
    """The key *node*'s result is stored under in this run, the usable result already stored there, and why there is none.

    The reason is given only when one is stored whose files are not whole any
    more (:func:`~bionodulo.execution.cache.why_not_whole`).

    *key* is that of :func:`result_cache_keys`, or None for a step without one.
    A result from the system PATH is not found once the environment is
    installed, and never under isolation ``always``. The other way round,
    isolation ``auto`` with nothing installed looks for a result of the
    environment first: a result of the right tool stays good while another
    tool of the workflow waits to be installed, which is the state after every
    added tool.

    The stored result comes back with the key because a second lookup may
    miss (its files were cleaned up in between): the step would then run from
    the system PATH and be stored as a result of the environment.
    """
    if key is None:
        return None, None, None
    cache = executor.cache
    made_now, found_under = result_cache_keys(executor, node, key, workflow_env)
    stored, why_not = await cache.find(found_under[0], trust_times=trust_times)
    if stored is not None or made_now == found_under[0]:
        return found_under[0], stored, why_not
    stored, why_not_either = await cache.find(key, trust_times=trust_times)
    return key, stored, why_not or why_not_either
