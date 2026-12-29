"""Workflow environments under their historical import path.

Cloud worker images built before the website moved to the modules below, and
tests/nodes/samtools/test_adapter.py, import these names from here. The code
lives in ``plan`` (packages, ids, manifest text), ``lockfiles`` (committed and
cached locks, readiness), ``pixi`` (the pixi executable) and ``store`` (the
workspace's environment folders); provisioning is ``provision``.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from bionodulo.environments.lockfiles import (
    LockCache,
    environment_lock_available,
    is_env_ready,
    is_environment_manifest_current,
    is_environment_ready_for_lock,
    mark_env_lock_installed,
    materialize_committed_environment,
    set_lock_cache,
)
from bionodulo.environments.pixi import (
    explain_unsupported_platform,
    host_conda_subdir,
    manifest_platforms,
    run_pixi_install,
    run_pixi_lock,
)
from bionodulo.environments.plan import (
    DEFAULT_LOCK_PLATFORM,
    SUPPORTED_LOCK_PLATFORMS,
    WorkflowEnvironmentPlan,
    _manifest_text_for_plan,
    generate_environment_manifest,
    get_environment_plan_id,
    workflow_to_environment_plan,
)
from bionodulo.environments.store import (
    delete_env_dir,
    duplicate_env_dir,
    get_env_dir,
    get_env_meta,
    get_env_name,
    list_all_envs,
    set_env_meta,
)


def generate_manifest(env_dir: str | Path, packages: Iterable[str]) -> Path:
    """Write the canonical manifest of a package set without named environments."""
    return generate_environment_manifest(env_dir, WorkflowEnvironmentPlan(default_packages=tuple(packages)))


__all__ = [
    "DEFAULT_LOCK_PLATFORM", "SUPPORTED_LOCK_PLATFORMS", "LockCache", "WorkflowEnvironmentPlan",
    "_manifest_text_for_plan", "delete_env_dir", "duplicate_env_dir", "environment_lock_available",
    "explain_unsupported_platform", "generate_environment_manifest", "generate_manifest",
    "get_env_dir", "get_env_meta", "get_env_name", "get_environment_plan_id", "host_conda_subdir",
    "is_env_ready", "is_environment_manifest_current", "is_environment_ready_for_lock",
    "list_all_envs", "manifest_platforms", "mark_env_lock_installed",
    "materialize_committed_environment", "run_pixi_install", "run_pixi_lock", "set_env_meta",
    "set_lock_cache", "workflow_to_environment_plan",
]
