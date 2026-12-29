"""Locks for workflow environments: where they come from and whether one is installed.

A lock comes from the bundle committed under ``environments/locks/<id>/``
(the repository is the source of truth for curated environments), else from
an optional lock cache. Either way it must belong to the exact manifest the
plan renders. An installed environment records the digest of the lock it was
installed from, so a prefix made from another lock is never taken for ready.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import threading
from pathlib import Path
from typing import Callable, Iterable

from bionodulo.environments.plan import (
    DEFAULT_LOCK_PLATFORM,
    WorkflowEnvironmentPlan,
    _manifest_text_for_plan,
    get_environment_plan_id,
    needs_own_solve,
)

_COMMITTED_LOCKS_ROOT = Path(__file__).with_name("locks")
logger = logging.getLogger(__name__)

_LOCK_DIGEST_MARKER = ".bionodulo-lock-sha256"
# The line of pixi.lock for the virtual package of every Unix, without its build.
_UNIX_WITHOUT_BUILD = re.compile(rb"^( *- __unix=0)(\r?)$", re.MULTILINE)

# Optional second source of locks, consulted only when the repo has no committed
# bundle. Returns (manifest_text, lock_bytes), or None on a miss.
#
# One committed bundle per environment only covers the curated templates: a user
# who edits a workflow into a different package set produces an unknown
# environment ID, and the run dies *after* a VM is already provisioned. A cache
# populated by solving once at submit time closes that gap without relaxing the
# worker's rule — it still never solves, it only installs a lock it was handed.
LockCache = Callable[[str, str], "tuple[str, bytes] | None"]
_LOCK_CACHE: LockCache | None = None

# (plan id, platform) of locks known to exist. A lock that exists stays valid,
# but a miss is asked again: the cache may receive the lock a moment later.
_AVAILABLE_LOCKS: set[tuple[str, str]] = set()
_AVAILABLE_LOCKS_GUARD = threading.Lock()


def set_lock_cache(cache: LockCache | None) -> None:
    """Install (or clear) the fallback lock source.

    ``cache`` takes ``(environment_id, platform)``. Platform is passed
    explicitly because the environment ID deliberately does not hash it — an
    aarch64-solved lock must never be served to a linux-64 run.
    """
    global _LOCK_CACHE
    if cache is _LOCK_CACHE:
        return
    _LOCK_CACHE = cache
    with _AVAILABLE_LOCKS_GUARD:
        _AVAILABLE_LOCKS.clear()


def _lock_from_cache(
    env_id: str,
    platform: str,
    expected_manifest: str,
) -> tuple[str, bytes] | None:
    """Fetch and validate a cached bundle, or return None on a miss."""
    if _LOCK_CACHE is None:
        return None
    bundle = _LOCK_CACHE(env_id, platform)
    if bundle is None:
        return None
    manifest_text, lock_bytes = bundle
    if manifest_text != expected_manifest:
        # The same guard the committed path applies: a lock must belong to the
        # exact environment we asked for, or it is not usable.
        raise RuntimeError(f"Cached environment manifest is stale for {env_id} ({platform})")
    if not lock_bytes:
        raise RuntimeError(f"Cached environment lock is empty for {env_id} ({platform})")
    return manifest_text, lock_bytes


def _committed_bundle(env_id: str, platform: str, expected_manifest: str) -> tuple[Path, Path] | None:
    """The committed manifest and lock of *env_id*, or None when none is committed.

    None too for a Mac the committed lock does not cover: nothing in it could
    be installed there. A partial bundle, or one whose manifest is not the
    expected text, is an error: it can never be installed and must not be
    mistaken for a miss.
    """
    if needs_own_solve(env_id, platform):
        return None
    source_dir = _COMMITTED_LOCKS_ROOT / env_id
    source_manifest = source_dir / "pixi.toml"
    source_lock = source_dir / "pixi.lock"
    if not source_manifest.exists() and not source_lock.exists():
        return None
    if not source_manifest.is_file() or not source_lock.is_file():
        raise RuntimeError(f"Committed environment bundle is incomplete: {source_dir}")
    if source_manifest.read_text(encoding="utf-8") != expected_manifest:
        raise RuntimeError(f"Committed environment manifest is stale: {source_manifest}")
    return source_manifest, source_lock


def materialize_committed_environment(
    env_dir: str | Path,
    plan: WorkflowEnvironmentPlan,
    *,
    platform: str = DEFAULT_LOCK_PLATFORM,
) -> str | None:
    """Copy the manifest and lock of *plan* into ``env_dir``; return the lock's digest.

    The committed bundle wins over the lock cache. A partial or stale bundle
    is an error; ``None`` means this plan has no lock for *platform* from any
    source.
    """
    env_id = get_environment_plan_id(plan)
    expected_manifest = _manifest_text_for_plan(plan, platform)
    committed = _committed_bundle(env_id, platform, expected_manifest)
    env_path = Path(env_dir)
    if committed is None:
        cached = _lock_from_cache(env_id, platform, expected_manifest)
        if cached is None:
            return None
        manifest_text, lock_bytes = cached
        env_path.mkdir(parents=True, exist_ok=True)
        (env_path / "pixi.toml").write_text(manifest_text, encoding="utf-8")
        (env_path / "pixi.lock").write_bytes(lock_bytes)
        return hashlib.sha256(lock_bytes).hexdigest()

    source_manifest, source_lock = committed
    env_path.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_manifest, env_path / "pixi.toml")
    shutil.copy2(source_lock, env_path / "pixi.lock")
    return hashlib.sha256(source_lock.read_bytes()).hexdigest()


def environment_lock_available(
    plan: WorkflowEnvironmentPlan,
    *,
    platform: str = DEFAULT_LOCK_PLATFORM,
) -> bool:
    """Whether a lock for *plan* exists, committed or cached, without writing anything.

    Raises like :func:`materialize_committed_environment` for a partial or
    stale bundle. A lock that was found is remembered for the plan id; a miss
    is not, so a lock published to the cache afterwards is seen.
    """
    env_id = get_environment_plan_id(plan)
    key = (env_id, platform)
    with _AVAILABLE_LOCKS_GUARD:
        if key in _AVAILABLE_LOCKS:
            return True
    expected_manifest = _manifest_text_for_plan(plan, platform)
    available = (
        _committed_bundle(env_id, platform, expected_manifest) is not None
        or _lock_from_cache(env_id, platform, expected_manifest) is not None
    )
    if available:
        with _AVAILABLE_LOCKS_GUARD:
            _AVAILABLE_LOCKS.add(key)
    return available


def is_environment_manifest_current(
    env_dir: str | Path,
    plan: WorkflowEnvironmentPlan,
    platform: str = DEFAULT_LOCK_PLATFORM,
) -> bool:
    """Whether ``env_dir`` holds exactly the canonical manifest of *plan* for *platform*."""
    manifest_path = Path(env_dir) / "pixi.toml"
    try:
        return manifest_path.read_text(encoding="utf-8") == _manifest_text_for_plan(plan, platform)
    except (OSError, UnicodeError):
        return False


def accept_lock_of_newer_pixi(env_dir: str | Path) -> None:
    """Write one line of the environment's lock the way the pinned pixi reads it.

    pixi 0.84 to 0.86 left the build out of the virtual package ``__unix``. The
    pinned one takes such a lock for outdated and refuses to run the tools that
    are installed from it. alpha.10 fetched the newest pixi of the day, so there
    are such locks; no committed one is.
    """
    lock = Path(env_dir) / "pixi.lock"
    try:
        text = lock.read_bytes()
        mended = _UNIX_WITHOUT_BUILD.sub(rb"\1=0\2", text)
        if mended != text:
            partial = lock.with_name("pixi.lock.partial")
            partial.write_bytes(mended)
            os.replace(partial, lock)
    except OSError as exc:
        logger.warning("Could not mend %s: %s", lock, exc)


def is_env_ready(
    env_dir: str | Path,
    environment_names: Iterable[str] | None = None,
) -> bool:
    """Check that every requested Pixi environment prefix is installed.

    Without *environment_names* the environments the manifest declares are
    required.
    """
    env_dir = Path(env_dir)
    names = (
        tuple(environment_names)
        if environment_names is not None
        else _manifest_environment_names(env_dir / "pixi.toml")
    )
    if not names:
        return False
    return all(
        (env_dir / ".pixi" / "envs" / name).is_dir()
        and (env_dir / ".pixi" / "envs" / name / "bin").is_dir()
        for name in names
    )


def _manifest_environment_names(manifest: Path) -> tuple[str, ...]:
    """Return the Pixi prefixes declared by a workflow manifest."""
    try:
        import tomllib

        with manifest.open("rb") as handle:
            data = tomllib.load(handle)
        names: list[str] = []
        dependencies = data.get("dependencies")
        if isinstance(dependencies, dict) and dependencies:
            names.append("default")
        environments = data.get("environments")
        if isinstance(environments, dict):
            names.extend(
                str(name)
                for name in sorted(environments)
                if str(name) != "default"
            )
        return tuple(names) or ("default",)
    except (OSError, UnicodeError, ValueError):
        return ("default",)


def is_environment_ready_for_lock(
    env_dir: str | Path,
    lock_digest: str | None,
    plan: WorkflowEnvironmentPlan,
) -> bool:
    """Require every planned Pixi prefix plus the marker of the lock they came from.

    ``lock_digest`` None (an environment solved here rather than installed
    from a committed or cached lock) asks for the prefixes only.
    """
    if not is_env_ready(env_dir, plan.environment_names):
        return False
    if lock_digest is None:
        return True
    marker = Path(env_dir) / _LOCK_DIGEST_MARKER
    return marker.is_file() and marker.read_text(encoding="ascii").strip() == lock_digest


def mark_env_lock_installed(env_dir: str | Path, lock_digest: str | None) -> None:
    """Record the committed lock digest after a successful locked install."""
    if lock_digest is None:
        return
    (Path(env_dir) / _LOCK_DIGEST_MARKER).write_text(
        f"{lock_digest}\n",
        encoding="ascii",
    )
