"""One path from an environment plan to installed prefixes, and the jobs that run it."""
from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from bionodulo.environments import lockfiles, pixi, provision
from bionodulo.environments.lockfiles import set_lock_cache
from bionodulo.environments.plan import (
    WorkflowEnvironmentPlan,
    generate_environment_manifest,
    get_environment_plan_id,
)
from bionodulo.environments.provision import DependencyInstaller

UNLOCKED = WorkflowEnvironmentPlan(default_packages=("definitely-not-a-real-package-xyz",))
NAMED = WorkflowEnvironmentPlan(default_packages=("samtools",), named_environments=(("manta", ("manta",)),))


class _Node:
    REQUIRED_EXECUTABLES: list[str] = []
    REQUIRED_R_PACKAGES: list[str] = []

    def __init__(self, packages: list[str]) -> None:
        self.REQUIRED_CONDA_PACKAGES = packages


class _Registry:
    def get(self, node_type: str) -> Any:
        return _Node([node_type])


def _workflow(package: str) -> dict[str, Any]:
    return {"name": "Test", "nodes": [{"id": "n1", "type": package}], "edges": []}


def _make_prefixes(env_dir: Path, names: tuple[str, ...]) -> None:
    for name in names:
        (env_dir / ".pixi" / "envs" / name / "bin").mkdir(parents=True, exist_ok=True)


class _Pixi:
    """Stands in for pixi lock and pixi install and records how they were asked."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, creates_prefixes: bool = True) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.release = asyncio.Event()
        self.release.set()
        self.creates_prefixes = creates_prefixes
        monkeypatch.setattr(pixi, "has_pinned_pixi", lambda: True)
        monkeypatch.setattr(pixi, "run_pixi_lock", self.lock)
        monkeypatch.setattr(pixi, "run_pixi_install", self.install)

    async def lock(self, env_dir: str | Path, **kwargs: Any) -> tuple[bool, str]:
        self.calls.append(("lock", kwargs))
        (Path(env_dir) / "pixi.lock").write_text("version: 7\n", encoding="utf-8")
        return True, "Lockfile updated"

    async def install(self, env_dir: str | Path, **kwargs: Any) -> tuple[bool, str]:
        self.calls.append(("install", kwargs))
        await self.release.wait()
        if self.creates_prefixes:
            env_dir = Path(env_dir)
            text = (env_dir / "pixi.toml").read_text(encoding="utf-8")
            _make_prefixes(env_dir, ("default", "manta") if "[environments]" in text else ("default",))
        return True, "Environment installed"

    def names(self) -> list[str]:
        return [name for name, _kwargs in self.calls]


@pytest.fixture(autouse=True)
def _no_lock_cache():
    set_lock_cache(None)
    yield
    set_lock_cache(None)


@pytest.mark.asyncio
async def test_a_committed_lock_is_installed_locked_and_recorded_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _Pixi(monkeypatch)
    plan = WorkflowEnvironmentPlan(default_packages=("samtools",))
    lock = Path(lockfiles.__file__).with_name("locks") / get_environment_plan_id(plan) / "pixi.lock"
    steps: list[str] = []

    result = await provision.provision(plan, tmp_path, allow_solve=False, on_step=steps.append)

    digest = hashlib.sha256(lock.read_bytes()).hexdigest()
    assert result == provision.ProvisionResult(True, "Environment installed", digest)
    assert fake.calls == [("install", {"emit": None, "job_id": None, "locked": True, "all_environments": False})]
    assert steps == [provision.INSTALLING_PACKAGES]
    assert (tmp_path / ".bionodulo-lock-sha256").read_text(encoding="ascii").strip() == digest

    again = await provision.provision(plan, tmp_path, allow_solve=False)

    assert again == provision.ProvisionResult(True, "Environment already installed", digest)
    assert fake.names() == ["install"]


@pytest.mark.asyncio
async def test_without_allow_solve_the_solver_is_never_invoked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _Pixi(monkeypatch)

    result = await provision.provision(UNLOCKED, tmp_path, allow_solve=False)

    assert result.ok is False
    assert get_environment_plan_id(UNLOCKED) in result.message
    assert result.lock_digest is None
    assert fake.calls == []
    assert not (tmp_path / "pixi.lock").exists()


@pytest.mark.asyncio
async def test_a_lock_is_solved_then_installed_when_solving_is_allowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _Pixi(monkeypatch)
    (tmp_path / "pixi.toml").write_text("[workspace]\nname = 'an older manifest'\n", encoding="utf-8")
    (tmp_path / "pixi.lock").write_text("a lock of the older manifest\n", encoding="utf-8")
    steps: list[str] = []

    result = await provision.provision(UNLOCKED, tmp_path, allow_solve=True, on_step=steps.append)

    assert result == provision.ProvisionResult(True, "Environment installed", None)
    assert fake.names() == ["lock", "install"]
    assert fake.calls[1][1]["locked"] is False
    assert steps == [provision.GENERATING_MANIFEST, provision.LOCKING_DEPENDENCIES, provision.INSTALLING_PACKAGES]
    assert (tmp_path / "pixi.lock").read_text(encoding="utf-8") == "version: 7\n"
    assert not (tmp_path / ".bionodulo-lock-sha256").exists()


@pytest.mark.asyncio
async def test_named_environments_are_installed_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _Pixi(monkeypatch)
    committed = tmp_path / "committed"
    bundle = committed / get_environment_plan_id(NAMED)
    generate_environment_manifest(bundle, NAMED)
    (bundle / "pixi.lock").write_text("version: 7\n", encoding="utf-8")
    monkeypatch.setattr(lockfiles, "_COMMITTED_LOCKS_ROOT", committed)

    result = await provision.provision(NAMED, tmp_path / "env", allow_solve=False)

    assert result.ok is True
    assert fake.calls[0][1]["all_environments"] is True
    assert fake.calls[0][1]["locked"] is True


@pytest.mark.asyncio
async def test_a_plan_without_packages_installs_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Pixi(monkeypatch)

    result = await provision.provision(WorkflowEnvironmentPlan(default_packages=()), tmp_path / "env", allow_solve=True)

    assert result.ok is True
    assert fake.calls == []
    assert not (tmp_path / "env").exists()


@pytest.mark.asyncio
async def test_an_install_that_leaves_a_prefix_missing_is_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _Pixi(monkeypatch, creates_prefixes=False)

    result = await provision.provision(
        WorkflowEnvironmentPlan(default_packages=("samtools",)), tmp_path, allow_solve=False,
    )

    assert result.ok is False
    assert "missing" in result.message
    assert not (tmp_path / ".bionodulo-lock-sha256").exists()


@pytest.mark.asyncio
async def test_a_provisioned_pixi_sees_none_of_the_credentials_of_the_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The credentials a cloud worker carries while it provisions (run token,
    # storage keys, forwarded AI keys): an install may run a package's build
    # scripts, which must not be able to read them.
    secrets = (
        "BIONODULO_RUN_TOKEN", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY", "NCBI_API_KEY", "BIONODULO_LLM_API_KEY", "BIONODULO_NIM_API_KEY",
    )
    for name in secrets:
        monkeypatch.setenv(name, "stand-in")
    monkeypatch.setenv("BIONODULO_PROBE_SETTING", "kept")
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    seen = tmp_path / "seen.json"
    # The pixi started is this Python, which runs the file named like the
    # subcommand from the environment folder.
    (env_dir / "install").write_text(
        "import json, os, pathlib\n"
        f"pathlib.Path({str(seen)!r}).write_text(json.dumps(sorted(os.environ)), encoding='utf-8')\n"
        "pathlib.Path('.pixi', 'envs', 'default', 'bin').mkdir(parents=True)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: Path(sys.executable))
    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: "linux-64")

    result = await provision.provision(
        WorkflowEnvironmentPlan(default_packages=("samtools",)), env_dir, allow_solve=False,
    )

    assert result.ok is True, result
    names = {name.upper() for name in json.loads(seen.read_text(encoding="utf-8"))}
    assert "BIONODULO_PROBE_SETTING" in names
    assert names.isdisjoint(secrets)


async def _settled(installer: DependencyInstaller, job_id: str) -> Any:
    job = installer.get_job(job_id)
    assert job is not None and job._task is not None
    await job._task
    await asyncio.sleep(0)
    return job


@pytest.mark.asyncio
async def test_a_second_request_for_a_running_environment_gets_the_running_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _Pixi(monkeypatch)
    fake.release.clear()
    installer = DependencyInstaller()

    first = await installer.install_workflow_env(_workflow("samtools"), _Registry(), tmp_path)
    for _ in range(50):
        if fake.calls:
            break
        await asyncio.sleep(0.01)
    second = await installer.install_workflow_env(_workflow("samtools"), _Registry(), tmp_path)
    other = await installer.install_workflow_env(_workflow("bwa"), _Registry(), tmp_path)

    assert second == first
    assert other != first
    fake.release.set()
    job = await _settled(installer, first)
    await _settled(installer, other)

    assert job.progress.status == "completed"
    # One install per environment: samtools once, bwa once.
    assert fake.names().count("install") == 2

    # A finished job does not hold the environment: the next request starts anew.
    third = await installer.install_workflow_env(_workflow("samtools"), _Registry(), tmp_path)
    assert third != first
    await _settled(installer, third)


@pytest.mark.asyncio
async def test_the_job_reports_the_steps_the_editor_translates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _Pixi(monkeypatch)
    events: list[tuple[str, dict[str, Any]]] = []
    installer = DependencyInstaller()

    job_id = await installer.install_workflow_env(
        _workflow("samtools"), _Registry(), tmp_path, emit=lambda event, data: events.append((event, data)),
    )
    job = await _settled(installer, job_id)

    env_id = get_environment_plan_id(WorkflowEnvironmentPlan(default_packages=("samtools",)))
    messages = [data["message"] for event, data in events if event == "install.progress"]
    assert messages == [
        f"Resolved 1 packages for env {env_id[:8]}",
        provision.INSTALLING_PACKAGES,
        f"Environment {env_id[:8]} ready with 1 packages",
    ]
    assert job.progress.to_dict()["status"] == "completed"
    assert (tmp_path / "envs" / env_id / "meta.json").exists()


async def _install_without_pixi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, host: str, works: bool = True, theirs: bool = False,
) -> tuple[dict[str, Any], list[str], _Pixi, list[str]]:
    """The first installation on a computer without the pinned pixi, or with one of another version (*theirs*).

    Returns the job, the steps it told, what pixi was asked, and the downloads.
    """
    fake = _Pixi(monkeypatch)
    downloads: list[str] = []

    def install_pixi(*, emit: Any) -> bool:
        downloads.append(pixi.PIXI_VERSION)
        emit("info" if works else "error", {"message": "Downloading" if works else "Failed to install pixi: it could not be downloaded."})
        return works

    monkeypatch.setattr(pixi, "has_pinned_pixi", lambda: False)
    monkeypatch.setattr(pixi, "is_pixi_installed", lambda: theirs)
    monkeypatch.setattr(pixi, "install_managed_pixi", install_pixi)
    monkeypatch.setattr(pixi, "host_conda_subdir", lambda: host)
    steps: list[str] = []

    def emit(event: str, data: dict[str, Any]) -> None:
        if event == "install.progress" and data["status"] == "running":
            steps.append(data["message"])

    installer = DependencyInstaller()
    job = await _settled(installer, await installer.install_workflow_env(
        _workflow("definitely-not-a-real-package-xyz"), _Registry(), tmp_path, emit=emit,
    ))
    return job.progress.to_dict(), steps, fake, downloads


@pytest.mark.asyncio
async def test_a_new_computer_gets_pixi_with_its_first_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """"Install and run" failed on every new computer until its person found the button for pixi."""
    job, steps, fake, downloads = await _install_without_pixi(tmp_path, monkeypatch, host="linux-64")

    assert job["status"] == "completed", job
    assert len(downloads) == 1
    assert steps[1:] == [
        provision.FETCHING_PIXI, provision.GENERATING_MANIFEST, provision.LOCKING_DEPENDENCIES, provision.INSTALLING_PACKAGES,
    ]
    assert fake.names() == ["lock", "install"]


@pytest.mark.asyncio
async def test_without_internet_the_job_says_that_pixi_could_not_be_fetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    job, _steps, fake, _downloads = await _install_without_pixi(tmp_path, monkeypatch, host="linux-64", works=False)

    assert job["status"] == "failed"
    assert job["message"] == "Failed to install pixi: it could not be downloaded."
    assert fake.names() == []


@pytest.mark.asyncio
async def test_when_another_pixi_fails_too_the_message_begins_with_the_download_that_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def refuse(_self: _Pixi, _env_dir: Any, **_kwargs: Any) -> tuple[bool, str]:
        return False, "pixi lock failed: Error: lock file version 7 is newer than supported"

    monkeypatch.setattr(_Pixi, "lock", refuse)
    job, _steps, _fake, _downloads = await _install_without_pixi(
        tmp_path, monkeypatch, host="linux-64", works=False, theirs=True,
    )

    assert job["status"] == "failed"
    assert job["message"].splitlines() == [
        "Failed to install pixi: it could not be downloaded.",
        "pixi lock failed: Error: lock file version 7 is newer than supported",
    ]


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_a_lock_of_pixi_0_84_to_0_86_is_written_the_way_the_pinned_one_reads_it(tmp_path: Path, newline: str) -> None:
    """The pinned pixi called it outdated: the tools alpha.10 had installed stopped once it was there."""
    lines = ["environments:", "  - __unix=0", "  - __unix=0=0", "  - __linux=4.18=0", "  - __unix=0.1", "- depends: __unix"]
    lock = tmp_path / "pixi.lock"
    lock.write_bytes(newline.join([*lines, ""]).encode())

    lockfiles.accept_lock_of_newer_pixi(tmp_path)

    lines[1] = "  - __unix=0=0"
    assert lock.read_bytes() == newline.join([*lines, ""]).encode()
    written = lock.stat().st_mtime_ns
    lockfiles.accept_lock_of_newer_pixi(tmp_path)
    assert lock.stat().st_mtime_ns == written
    lockfiles.accept_lock_of_newer_pixi(tmp_path / "nothing here")
    assert [entry.name for entry in tmp_path.iterdir()] == ["pixi.lock"]


@pytest.mark.asyncio
@pytest.mark.parametrize("works", [True, False])
async def test_a_pixi_of_another_version_is_used_only_when_the_pinned_one_cannot_be_fetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, works: bool,
) -> None:
    """An older pixi refuses the committed locks, and no press of Run ever got past that."""
    job, steps, fake, downloads = await _install_without_pixi(
        tmp_path, monkeypatch, host="linux-64", works=works, theirs=True,
    )

    assert len(downloads) == 1 and provision.FETCHING_PIXI in steps
    assert job["status"] == "completed", job
    assert fake.names() == ["lock", "install"]


@pytest.mark.asyncio
async def test_windows_without_its_linux_is_told_so_and_downloads_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    job, _steps, fake, downloads = await _install_without_pixi(tmp_path, monkeypatch, host="win-64")

    assert job["status"] == "failed"
    assert "enable local execution in Settings" in job["message"]
    assert downloads == [] and fake.names() == []


@pytest.mark.asyncio
async def test_a_workflow_that_cannot_be_planned_gets_a_failed_job(tmp_path: Path) -> None:
    class Invalid:
        REQUIRED_CONDA_PACKAGES = ["samtools"]
        ENVIRONMENT = {"type": "pixi", "name": "Not Valid"}

    class Registry:
        def get(self, _node_type: str) -> Any:
            return Invalid

    installer = DependencyInstaller()
    job_id = await installer.install_workflow_env(_workflow("x"), Registry(), tmp_path)

    job = installer.get_job(job_id)
    assert job is not None
    assert job.progress.status == "failed"
    assert "invalid named Pixi environment" in job.progress.message


@pytest.mark.asyncio
async def test_finished_jobs_are_kept_up_to_the_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _Pixi(monkeypatch)
    installer = DependencyInstaller()
    job_ids = []
    for _ in range(provision.MAX_FINISHED_JOBS + 5):
        job_id = await installer.install_workflow_env(_workflow("samtools"), _Registry(), tmp_path)
        await _settled(installer, job_id)
        job_ids.append(job_id)

    assert len(installer.jobs) == provision.MAX_FINISHED_JOBS
    assert all(installer.get_job(job_id) is None for job_id in job_ids[:5])
    assert all(installer.get_job(job_id) is not None for job_id in job_ids[5:])


@pytest.mark.asyncio
async def test_shutdown_cancels_a_running_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Pixi(monkeypatch)
    fake.release.clear()
    installer = DependencyInstaller()
    job_id = await installer.install_workflow_env(_workflow("samtools"), _Registry(), tmp_path)
    for _ in range(50):
        if fake.calls:
            break
        await asyncio.sleep(0.01)

    await installer.shutdown()
    await asyncio.sleep(0)

    job = installer.get_job(job_id)
    assert job is not None
    assert job.progress.status == "cancelled"
    assert job.progress.message == provision.INSTALLATION_CANCELLED
    second = await installer.install_workflow_env(_workflow("samtools"), _Registry(), tmp_path)
    assert second != job_id
    fake.release.set()
    await _settled(installer, second)
