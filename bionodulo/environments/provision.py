"""Turn an environment plan into installed Pixi prefixes: the one path from lock to environment.

:func:`provision` takes the committed or cached lock when there is one and
installs exactly that lock. Without one it solves a lock first, but only when
the caller allows it (the desktop app does; a cloud worker never solves).
:class:`DependencyInstaller` runs provisioning as background jobs, one per
environment at a time.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from collections import deque
from dataclasses import dataclass, field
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
    WorkflowEnvironmentPlan,
    generate_environment_manifest,
    get_environment_plan_id,
    workflow_to_environment_plan,
)
from bionodulo.environments.store import get_env_dir, get_env_name, set_env_meta

logger = logging.getLogger(__name__)

EmitCallback = Callable[[str, dict[str, Any]], Any]
StepCallback = Callable[[str], None]

# The editor translates these progress messages by their exact text.
GENERATING_MANIFEST = "Generating pixi.toml manifest..."
LOCKING_DEPENDENCIES = "Locking dependencies with pixi (this may take a moment)..."
INSTALLING_PACKAGES = "Installing packages into environment..."
INSTALLATION_CANCELLED = "Installation cancelled"

# Finished jobs answered by /manager/status; older ones are forgotten.
MAX_FINISHED_JOBS = 50


@dataclass(frozen=True)
class ProvisionResult:
    """Outcome of :func:`provision`.

    ``lock_digest`` is the sha256 of the committed or cached lock the
    environment was installed from, None when the lock was solved here.
    """

    ok: bool
    message: str
    lock_digest: str | None = None


async def solve_lock(
    plan: WorkflowEnvironmentPlan,
    env_dir: str | Path,
    *,
    emit: EmitCallback | None = None,
    job_id: str | None = None,
    on_step: StepCallback | None = None,
) -> tuple[bool, str]:
    """Write the canonical manifest of *plan* into *env_dir* and solve its lock with pixi.

    The message of a failed solve starts with the versions that custom steps
    name, with their steps: pixi knows the packages only.
    """
    env_dir = Path(env_dir)
    if not is_environment_manifest_current(env_dir, plan):
        _step(on_step, GENERATING_MANIFEST)
        generate_environment_manifest(env_dir, plan)
        # pixi keeps a lock that still satisfies a changed manifest; the lock
        # must be solved for exactly this one.
        (env_dir / "pixi.lock").unlink(missing_ok=True)
    _step(on_step, LOCKING_DEPENDENCIES)
    ok, message = await pixi.run_pixi_lock(env_dir, emit=emit, job_id=job_id)
    note = "" if ok else named_versions_note(plan.named_versions)
    return ok, f"{note}\n{message}" if note else message


async def provision(
    plan: WorkflowEnvironmentPlan,
    env_dir: str | Path,
    *,
    allow_solve: bool,
    emit: EmitCallback | None = None,
    job_id: str | None = None,
    on_step: StepCallback | None = None,
    platform: str = DEFAULT_LOCK_PLATFORM,
) -> ProvisionResult:
    """Install the environment of *plan* into *env_dir*.

    A committed or cached lock is materialised and installed with
    ``pixi install --locked``, and its digest is recorded beside the prefixes;
    an environment already installed from that lock is left alone. Without
    such a lock the lock is solved here when *allow_solve* is true, else
    nothing is done and the result says why. Pixi output goes to *emit* as
    ``install.log`` events; *on_step* receives each step's message.
    """
    if not plan.environment_names:
        # Nothing to install: such a workflow runs without a Pixi environment.
        return ProvisionResult(True, "No packages to install")
    env_dir = Path(env_dir)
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
            ok, message = await solve_lock(plan, env_dir, emit=emit, job_id=job_id, on_step=on_step)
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

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "total_steps": self.total_steps,
            "completed_steps": self.completed_steps,
            "current_step": self.current_step,
            "message": self.message,
            "errors": self.errors,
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
            plan = workflow_to_environment_plan(workflow, registry)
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
            result = await provision(
                plan, env_dir, allow_solve=True, emit=emit, job_id=job.job_id, on_step=step,
            )
            if result.ok:
                job.progress.status = "completed"
                job.progress.message = f"Environment {env_id[:8]} ready with {len(packages)} packages"
            else:
                job.progress.status = "failed"
                job.progress.message = result.message
                job.progress.errors.append(result.message)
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
