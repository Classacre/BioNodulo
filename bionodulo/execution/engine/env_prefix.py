"""The pixi environment a run's tool nodes execute in, decided once per run."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bionodulo.environments.lockfiles import is_env_ready
from bionodulo.environments.plan import (
    get_environment_plan_id,
    node_environment_identity,
    node_packages,
    workflow_to_environment_plan,
)
from bionodulo.environments.store import get_env_dir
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
    """

    isolation: str = "auto"
    ready: bool = False
    manifest_path: Path | None = None
    pixi_executable: str = "pixi"
    env_id: str = ""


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
    environment_plan = workflow_to_environment_plan(workflow, executor.registry)
    env_id = get_environment_plan_id(environment_plan)
    env_dir = get_env_dir(env_id, executor.workspace_dir)
    manifest_path = env_dir / "pixi.toml"
    if not (manifest_path.exists() and is_env_ready(env_dir, environment_plan.environment_names)):
        return WorkflowEnv(isolation=isolation, env_id=env_id)
    from bionodulo.environments.pixi import get_pixi_path

    pixi_path = get_pixi_path()
    return WorkflowEnv(
        isolation=isolation,
        ready=True,
        manifest_path=manifest_path,
        pixi_executable=str(pixi_path) if pixi_path is not None else "pixi",
        env_id=env_id,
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
    if workflow_env is None or not workflow_env.ready or workflow_env.manifest_path is None:
        return []
    node_class = node_class_for(registry, node)
    env_spec = getattr(node_class, "ENVIRONMENT", {}) if node_class else {}
    if _runs_its_own_runtime(env_spec):
        # This shared runtime resolves an explicitly configured, fingerprinted
        # native prefix itself. A second ambient Pixi wrapper could change
        # library resolution and invalidate the executable it just verified.
        return []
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
    if isinstance(env_spec, dict) and env_spec.get("type") == "pixi":
        named_environment = str(env_spec.get("name", "")).strip()
        if named_environment:
            command.extend(["-e", named_environment])
    command.append("--")
    return command


def result_cache_key(
    executor: WorkflowExecutor,
    node: dict[str, Any],
    key: str | None,
    workflow_env: WorkflowEnv | None,
) -> tuple[str | None, dict[str, Any] | None]:
    """The key *node*'s result is stored under in this run, and the usable result already stored there.

    *key* is what :func:`~bionodulo.execution.engine.node_policy.node_cache_key`
    returned; it says nothing about where the step's tool comes from. A
    result made in the run's environment is stored under a key that also
    holds the step's own packages, their pins and the named environment. It
    leaves out ``workflow_env.env_id``: that id covers every tool of the
    workflow, so one added step would run all the others again.

    A result made with a tool from the system PATH keeps the plain *key*, so
    it is not found once the environment is installed, and never under
    isolation ``always``. The other way round, isolation ``auto`` with
    nothing installed looks for a result of the environment first: a result
    of the right tool stays good while another tool of the workflow waits to
    be installed, which is the state after every added tool.

    The stored result comes back with the key because a second lookup may
    miss (its files were cleaned up in between): the step would then run from
    the system PATH and be stored as a result of the environment.
    """
    if key is None:
        return None, None
    cache = executor.cache
    if workflow_env is None or workflow_env.isolation not in ("auto", "always"):
        return key, cache.lookup(key)
    identity = node_environment_identity(node, executor.registry)
    env_spec = getattr(node_class_for(executor.registry, node), "ENVIRONMENT", {})
    if identity is None or APP_LIBRARY_PACKAGE in identity["packages"] or _runs_its_own_runtime(env_spec):
        return key, cache.lookup(key)
    environment_key = hashlib.sha256(json.dumps([key, identity], sort_keys=True).encode("utf-8")).hexdigest()
    stored = cache.lookup(environment_key)
    if stored is not None or workflow_env.ready or workflow_env.isolation == "always":
        return environment_key, stored
    return key, cache.lookup(key)
