"""Turn an environment plan into installed Pixi prefixes: the one path from lock to environment.

:func:`provision` takes the committed or cached lock when there is one and
installs exactly that lock. Without one it solves a lock first, but only when
the caller allows it (the desktop app does; a cloud worker never solves). A Mac
that no lock covers solves for itself, and learns which tools it cannot get.
:class:`DependencyInstaller` runs provisioning as background jobs, one per
environment at a time.
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
import time
import uuid
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

from bionodulo.environments import pixi
from bionodulo.environments.custom_steps import named_versions_note
from bionodulo.environments.lockfiles import (
    is_env_ready,
    is_environment_manifest_current,
    is_environment_ready_for_lock,
    mark_env_lock_installed,
    materialize_committed_environment,
)
from bionodulo.environments.plan import (
    DEFAULT_LOCK_PLATFORM,
    MAC_PLATFORMS,
    WorkflowEnvironmentPlan,
    generate_environment_manifest,
    get_environment_plan_id,
    manifest_text,
    needs_own_solve,
    runs_on,
    workflow_to_environment_plan,
)
from bionodulo.environments.store import get_env_dir, get_env_name, remember_refusal, set_env_meta

logger = logging.getLogger(__name__)

EmitCallback = Callable[[str, dict[str, Any]], Any]
StepCallback = Callable[[str], None]

# The editor translates these progress messages by their exact text.
GENERATING_MANIFEST = "Generating pixi.toml manifest..."
LOCKING_DEPENDENCIES = "Locking dependencies with pixi (this may take a moment)..."
FETCHING_PIXI = "Fetching pixi, the program that installs the tools..."
FINDING_REFUSED_TOOLS = "Finding out which tools are not available for this Mac..."
INSTALLING_PACKAGES = "Installing packages into environment..."
INSTALLATION_CANCELLED = "Installation cancelled"

# A solve for one platform takes seconds, and a refusal needs one per tool that
# is missing. What was not found by then is not named.
_REFUSED_TOOLS_SECONDS = 120

# Finished jobs answered by /manager/status; older ones are forgotten.
MAX_FINISHED_JOBS = 50


@dataclass(frozen=True)
class ProvisionResult:
    """Outcome of :func:`provision`.

    ``lock_digest`` is the sha256 of the committed or cached lock the
    environment was installed from, None when the lock was solved here.
    ``refused_tools`` are the tools this Mac cannot get, in the groups of
    :func:`tools_refused_for`.
    """

    ok: bool
    message: str
    lock_digest: str | None = None
    refused_tools: tuple[tuple[str, ...], ...] = ()


def platform_to_install() -> str:
    """The platform whose lock this computer installs: its own on a Mac, linux-64 everywhere else.

    Nothing is installed natively on Windows, and ``pixi.run_pixi_install``
    says so there.
    """
    host = pixi.host_conda_subdir()
    return host if host in MAC_PLATFORMS else DEFAULT_LOCK_PLATFORM


def refusal_on_this_computer(node_class: Any | None) -> str:
    """Why a step of *node_class* is not started on this computer, whatever is installed; empty when it may start."""
    if runs_on(node_class, platform_to_install()):
        return ""
    return pixi.explain_linux_only(str(getattr(node_class, "LINUX_ONLY", "")))


async def solve_lock(
    plan: WorkflowEnvironmentPlan,
    env_dir: str | Path,
    *,
    emit: EmitCallback | None = None,
    job_id: str | None = None,
    on_step: StepCallback | None = None,
    platform: str = DEFAULT_LOCK_PLATFORM,
    explain: Callable[[Sequence[str]], str] = pixi.explain_incompatible_tools,
) -> tuple[bool, str]:
    """Write the canonical manifest of *plan* for *platform* into *env_dir* and solve its lock with pixi.

    The message of a failed solve starts with the versions that custom steps
    name, with their steps: pixi knows the packages only.
    """
    env_dir = Path(env_dir)
    if not is_environment_manifest_current(env_dir, plan, platform):
        _step(on_step, GENERATING_MANIFEST)
        generate_environment_manifest(env_dir, plan, platform)
        # pixi keeps a lock that still satisfies a changed manifest; the lock
        # must be solved for exactly this one.
        (env_dir / "pixi.lock").unlink(missing_ok=True)
    _step(on_step, LOCKING_DEPENDENCIES)
    ok, message = await pixi.run_pixi_lock(env_dir, emit=emit, job_id=job_id, explain=explain)
    note = "" if ok else named_versions_note(plan.named_versions)
    return ok, f"{note}\n{message}" if note else message


async def tools_refused_for(plan: WorkflowEnvironmentPlan, platform: str) -> tuple[tuple[str, ...], ...]:
    """The tools of *plan* that keep it from being installed on *platform*, in groups.

    A group of one is a tool no channel has for the platform, or one that
    needs something no channel has. A group of several exclude each other
    there. pixi stops at the first thing in its way, so each environment of
    the plan is asked about alone, without the tools named so far, until the
    rest of it solves or a group excludes each other: which of them to leave
    out is not for the app to say.
    """
    groups: list[tuple[str, ...]] = []
    end = time.monotonic() + _REFUSED_TOOLS_SECONDS
    with tempfile.TemporaryDirectory(prefix="bionodulo-solve-", ignore_cleanup_errors=True) as folder:
        for environment in plan.environment_names:
            packages = plan.packages_for(environment)
            while packages and time.monotonic() < end:
                is_default = environment == "default"
                part = replace(
                    plan,
                    default_packages=packages if is_default else (),
                    named_environments=() if is_default else ((environment, packages),),
                )
                (Path(folder) / "pixi.toml").write_text(manifest_text(part, [platform]), encoding="utf-8")
                (Path(folder) / "pixi.lock").unlink(missing_ok=True)
                named: list[str] = []
                await pixi.run_pixi_lock(
                    folder, timeout=max(1, int(end - time.monotonic())), explain=_collect_refused_tools(named),
                )
                group = tuple(_spelled(tool) for tool in named)
                if group and group not in groups:
                    groups.append(group)
                names = {tool.split(" ")[0] for tool in named}
                left = tuple(package for package in packages if package not in names)
                if len(named) != 1 or left == packages:
                    break
                packages = left
    return tuple(groups)


def _collect_refused_tools(named: list[str]) -> Callable[[Sequence[str]], str]:
    """An ``explain`` for pixi that writes the refused tools into *named* and adds no sentence."""

    def explain(lines: Sequence[str]) -> str:
        named.extend(pixi.refused_tools(lines))
        return ""

    return explain


def _spelled(tool: str) -> str:
    """A tool as pixi names it, written for a person: ``manta ==1.6.0`` is manta 1.6.0, ``r-qgraph *`` is r-qgraph."""
    return tool.replace(" ==", " ").removesuffix(" *")


async def provision(
    plan: WorkflowEnvironmentPlan,
    env_dir: str | Path,
    *,
    allow_solve: bool,
    emit: EmitCallback | None = None,
    job_id: str | None = None,
    on_step: StepCallback | None = None,
    platform: str | None = None,
) -> ProvisionResult:
    """Install the environment of *plan* into *env_dir*.

    A committed or cached lock is materialised and installed with
    ``pixi install --locked``, and its digest is recorded beside the prefixes;
    an environment already installed from that lock is left alone. Without
    such a lock the lock is solved here when *allow_solve* is true, else
    nothing is done and the result says why. Pixi output goes to *emit* as
    ``install.log`` events; *on_step* receives each step's message.

    *platform* is the one the lock is for, by default this computer's
    (:func:`platform_to_install`). When the solver has no answer for a Mac, the
    result names the tools that are in the way, and they are kept beside the
    environment for the next look at the workflow (``store.remembered_refusal``).
    """
    if not plan.environment_names:
        # Nothing to install: such a workflow runs without a Pixi environment.
        return ProvisionResult(True, "No packages to install")
    env_dir = Path(env_dir)
    platform = platform or platform_to_install()
    lock_digest = materialize_committed_environment(env_dir, plan, platform=platform)
    if lock_digest is not None:
        if is_environment_ready_for_lock(env_dir, lock_digest, plan):
            return ProvisionResult(True, "Environment already installed", lock_digest)
    elif not allow_solve:
        return ProvisionResult(
            False,
            f"Environment {get_environment_plan_id(plan)} has no committed or cached Pixi lock, "
            "and this installation does not solve one.",
        )
    else:
        if not is_env_ready(env_dir, plan.environment_names):
            own = needs_own_solve(get_environment_plan_id(plan), platform)
            named: list[str] = []
            ok, message = await solve_lock(
                plan, env_dir, emit=emit, job_id=job_id, on_step=on_step, platform=platform,
                explain=_collect_refused_tools(named) if own else pixi.explain_incompatible_tools,
            )
            refused: tuple[tuple[str, ...], ...] = ()
            if named:
                _step(on_step, FINDING_REFUSED_TOOLS)
                refused = await tools_refused_for(plan, platform) or (tuple(_spelled(tool) for tool in named),)
            if own and (ok or refused):
                remember_refusal(env_dir, platform, refused)
            if refused:
                sentences = (pixi.explain_refused_tools(refused, platform), named_versions_note(plan.named_versions))
                return ProvisionResult(False, " ".join(filter(None, sentences)), refused_tools=refused)
            if not ok:
                return ProvisionResult(False, message)
        if is_env_ready(env_dir, plan.environment_names):
            return ProvisionResult(True, "Environment already installed")

    _step(on_step, INSTALLING_PACKAGES)
    ok, message = await pixi.run_pixi_install(
        env_dir,
        emit=emit,
        job_id=job_id,
        locked=lock_digest is not None,
        # Without named environments the default one is all there is.
        all_environments=bool(plan.named_environments),
    )
    if not ok:
        return ProvisionResult(False, message, lock_digest)
    if not is_env_ready(env_dir, plan.environment_names):
        return ProvisionResult(
            False,
            f"pixi install finished, but environment {', '.join(plan.environment_names)} is missing from {env_dir}",
            lock_digest,
        )
    mark_env_lock_installed(env_dir, lock_digest)
    return ProvisionResult(True, message, lock_digest)


def _step(on_step: StepCallback | None, message: str) -> None:
    if on_step is not None:
        on_step(message)


async def _fetch_missing_pixi(
    plan: WorkflowEnvironmentPlan, emit: EmitCallback | None, job_id: str, step: StepCallback,
) -> tuple[bool, str]:
    """Install the pinned pixi when this computer lacks it, as every new one does.

    Returns whether there is a pixi to go on with, and what kept the pinned one
    away. One of another version is only used when that one cannot be fetched.
    """
    if not plan.environment_names or await asyncio.to_thread(pixi.has_pinned_pixi):
        return True, ""
    platform, host = platform_to_install(), pixi.host_conda_subdir()
    if host != platform:
        # Nothing is installed natively on Windows: no download for that answer.
        return pixi.is_pixi_installed(), pixi.explain_unsupported_platform([platform], host)
    step(FETCHING_PIXI)
    said: list[str] = []

    def log(level: str, data: dict[str, Any]) -> None:
        said.append(str(data.get("message", "")))
        if emit:
            emit("install.log", {**data, "job_id": job_id, "level": level})

    if await asyncio.to_thread(pixi.install_managed_pixi, emit=log):
        return True, ""
    return pixi.is_pixi_installed(), said[-1] if said else "pixi could not be installed."


@dataclass
class InstallProgress:
    """Progress of an install job, as /manager/status reports it."""

    job_id: str
    status: str = "pending"  # pending, running, completed, failed, cancelled
    total_steps: int = 0
    completed_steps: int = 0
    current_step: str = ""
    message: str = ""
    errors: list[str] = field(default_factory=list)
    refused_tools: tuple[tuple[str, ...], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "total_steps": self.total_steps,
            "completed_steps": self.completed_steps,
            "current_step": self.current_step,
            "message": self.message,
            "errors": self.errors,
            "refused_tools": self.refused_tools,
        }


class InstallJob:
    """One provisioning job: its progress and the task that runs it."""

    def __init__(self, job_id: str, env_key: str | None) -> None:
        self.job_id = job_id
        self.env_key = env_key
        self.progress = InstallProgress(job_id=job_id)
        self._task: asyncio.Task[Any] | None = None


class DependencyInstaller:
    """Background provisioning jobs for workflow environments.

    A request for an environment that is already being installed gets the
    running job instead of a second ``pixi install`` into the same folder.
    """

    def __init__(self) -> None:
        self.jobs: dict[str, InstallJob] = {}
        self._running: dict[str, InstallJob] = {}
        self._finished: deque[str] = deque()

    async def install_workflow_env(
        self,
        workflow: dict[str, Any],
        registry: Any,
        workspace_dir: str | Path,
        emit: EmitCallback | None = None,
    ) -> str:
        """Start provisioning the workflow's environment; return the job id to poll."""
        try:
            plan = workflow_to_environment_plan(workflow, registry, platform_to_install())
            env_id = get_environment_plan_id(plan)
            env_dir = get_env_dir(env_id, workspace_dir)
        except Exception as exc:
            logger.exception("Could not plan the workflow environment")
            job = self._new_job(None)
            self._fail(job, str(exc), emit)
            self._finish(job)
            return job.job_id

        env_key = str(env_dir)
        running = self._running.get(env_key)
        if running is not None:
            return running.job_id

        job = self._new_job(env_key)
        job.progress.status = "running"
        self._running[env_key] = job
        wf_name = workflow.get("name", "") if isinstance(workflow, dict) else ""
        job._task = asyncio.create_task(self._run(job, plan, env_id, env_dir, wf_name, emit))
        job._task.add_done_callback(lambda task: self._handle_job_done(job, task))
        return job.job_id

    def _new_job(self, env_key: str | None) -> InstallJob:
        job = InstallJob(str(uuid.uuid4())[:8], env_key)
        self.jobs[job.job_id] = job
        return job

    async def _run(
        self,
        job: InstallJob,
        plan: WorkflowEnvironmentPlan,
        env_id: str,
        env_dir: Path,
        wf_name: str,
        emit: EmitCallback | None,
    ) -> None:
        packages = plan.all_packages

        def report() -> None:
            if emit:
                emit("install.progress", {"job_id": job.job_id, **job.progress.to_dict()})

        def step(message: str) -> None:
            job.progress.message = message
            report()

        try:
            if wf_name and not get_env_name(env_dir):
                set_env_meta(env_dir, name=wf_name)
            step(f"Resolved {len(packages)} packages for env {env_id[:8]}")
            go_on, problem = await _fetch_missing_pixi(plan, emit, job.job_id, step)
            result = await provision(
                plan, env_dir, allow_solve=True, emit=emit, job_id=job.job_id, on_step=step,
            ) if go_on else ProvisionResult(False, problem)
            if go_on and problem and not result.ok and problem not in result.message:
                # A pixi of another version was tried and failed: the missing pinned one is the thing to solve.
                result = replace(result, message=f"{problem}\n{result.message}")
            if result.ok:
                job.progress.status = "completed"
                job.progress.message = f"Environment {env_id[:8]} ready with {len(packages)} packages"
            else:
                job.progress.status = "failed"
                job.progress.message = result.message
                job.progress.errors.append(result.message)
                job.progress.refused_tools = result.refused_tools
        except Exception as exc:
            logger.exception("Install job %s failed", job.job_id)
            job.progress.status = "failed"
            job.progress.message = str(exc)
            job.progress.errors.append(str(exc))
        finally:
            report()

    def _fail(self, job: InstallJob, message: str, emit: EmitCallback | None) -> None:
        job.progress.status = "failed"
        job.progress.message = message
        job.progress.errors.append(message)
        if emit:
            emit("install.progress", {"job_id": job.job_id, **job.progress.to_dict()})

    def _handle_job_done(self, job: InstallJob, task: asyncio.Task[Any]) -> None:
        try:
            task.result()
        except asyncio.CancelledError:
            job.progress.status = "cancelled"
            job.progress.message = INSTALLATION_CANCELLED
        except Exception:
            logger.exception("Install job %s task failed unexpectedly", job.job_id)
        self._finish(job)

    def _finish(self, job: InstallJob) -> None:
        if job.env_key is not None and self._running.get(job.env_key) is job:
            del self._running[job.env_key]
        self._finished.append(job.job_id)
        while len(self._finished) > MAX_FINISHED_JOBS:
            self.jobs.pop(self._finished.popleft(), None)

    def get_job(self, job_id: str) -> InstallJob | None:
        """Get a job by ID."""
        return self.jobs.get(job_id)

    async def shutdown(self) -> None:
        """Cancel and await any running installation jobs."""
        tasks: list[asyncio.Task[Any]] = []
        for job in list(self._running.values()):
            task = job._task
            if task is not None and not task.done():
                job.progress.status = "cancelled"
                task.cancel()
                tasks.append(task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
