"""The workspace's environment folders: where they live, their names, listing, copy and delete.

Each environment is ``<workspace>/envs/<id>/`` (or ``~/.bionodulo/envs/<id>/``,
see :func:`envs_root`) with its ``pixi.toml``, its
``pixi.lock``, the installed prefixes under ``.pixi/envs/`` and a
``meta.json`` that holds the display name.
"""
from __future__ import annotations

import json
import logging
import shutil
import sys
import threading
import time
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from bionodulo.core.paths import safe_segment
from bionodulo.environments.lockfiles import is_env_ready
from bionodulo.environments.pixi import host_conda_subdir

logger = logging.getLogger(__name__)

_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_CONDA_ARCHIVE_SUFFIXES = (".conda", ".tar.bz2")

# How long the solver's refusal of a workflow's tools counts. After that the
# app offers the installation again: the channels may have got the tool since.
REFUSAL_KEPT_SECONDS = 7 * 24 * 60 * 60

# Locked versions per lock file, kept until the file changes.
_LOCKED_VERSIONS: dict[tuple[str, str], tuple[tuple[int, int], dict[str, str]]] = {}
_LOCKED_VERSIONS_GUARD = threading.Lock()


def envs_root(workspace_dir: str | Path) -> Path:
    """The folder that holds the environments of a workspace: ``envs`` inside it, unless its path has a space.

    An installed program knows its own path, and the start script of R holds it
    without quotes: below a path with a space every step that uses R stops. On
    a Mac the desktop app kept its workspace in ``~/Library/Application
    Support`` until 0.1.1-alpha.10, and one that is there stays, so its
    environments go to ``~/.bionodulo/envs``. A link would not do, because pixi
    writes the path behind it. An environment is named after its packages, so
    workspaces can share one. Windows is left out: nothing is installed
    natively there.
    """
    inside = Path(workspace_dir) / "envs"
    if sys.platform == "win32" or " " not in str(inside.absolute()):
        return inside
    outside = Path.home() / ".bionodulo" / "envs"
    return inside if " " in str(outside) else outside


def get_env_dir(env_id: str, workspace_dir: str | Path) -> Path:
    """Return the directory for a given environment ID.

    Raises ValueError when *env_id* is not a single safe path segment. The
    result is deliberately not resolved, so a symlinked or junctioned
    ``envs/`` directory keeps working.
    """
    return envs_root(workspace_dir) / safe_segment(env_id)


def _meta_path(env_dir: str | Path) -> Path:
    return Path(env_dir) / "meta.json"


def get_env_meta(env_dir: str | Path) -> dict[str, Any]:
    """Read metadata for an environment."""
    path = _meta_path(env_dir)
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def set_env_meta(env_dir: str | Path, **kwargs: Any) -> None:
    """Write metadata for an environment."""
    env_dir = Path(env_dir)
    env_dir.mkdir(parents=True, exist_ok=True)
    path = _meta_path(env_dir)
    meta = get_env_meta(env_dir)
    meta.update(kwargs)
    path.write_text(json.dumps(meta, indent=2), encoding="utf-8")


def get_env_name(env_dir: str | Path, fallback: str = "") -> str:
    """Get the display name for an environment."""
    return get_env_meta(env_dir).get("name") or fallback


def remember_refusal(env_dir: str | Path, platform: str, refused: Sequence[Sequence[str]]) -> None:
    """Keep which tools the solver refused for *platform*, in groups; none of them forgets an earlier refusal."""
    if refused:
        groups = [list(group) for group in refused]
        set_env_meta(env_dir, refused={"platform": platform, "tools": groups, "at": time.time()})
    elif get_env_meta(env_dir).get("refused"):
        set_env_meta(env_dir, refused=None)


def remembered_refusal(env_dir: str | Path, platform: str) -> list[list[str]]:
    """The groups of tools the solver refused for *platform* lately, so that nobody is offered the same refusal again."""
    entry = get_env_meta(env_dir).get("refused")
    if not isinstance(entry, dict) or entry.get("platform") != platform:
        return []
    at, groups = entry.get("at"), entry.get("tools")
    if not isinstance(at, (int, float)) or not 0 <= time.time() - at < REFUSAL_KEPT_SECONDS:
        return []
    return [[str(tool) for tool in group] for group in groups if group] if isinstance(groups, list) else []


def _conda_name_and_version(url: str) -> tuple[str, str] | None:
    """Name and version of a conda package from its archive URL.

    Conda archives are named ``<name>-<version>-<build>``, and neither the
    version nor the build contains a dash.
    """
    filename = url.rsplit("/", 1)[-1]
    for suffix in _CONDA_ARCHIVE_SUFFIXES:
        if filename.endswith(suffix):
            parts = filename[: -len(suffix)].rsplit("-", 2)
            if len(parts) == 3 and all(parts):
                return parts[0], parts[1]
    return None


def _read_locked_versions(lock: Path, platform: str) -> dict[str, str]:
    """Package versions the lock installs on *platform*, across all its environments."""
    text = lock.read_text(encoding="utf-8")
    # The environments come first and name every package by its URL; the
    # package table after them is not needed and is most of the file.
    head, separator, _packages = text.partition("\npackages:\n")
    data = yaml.load(head if separator else text, Loader=_YAML_LOADER)
    environments = data.get("environments") if isinstance(data, dict) else None
    versions: dict[str, str] = {}
    if not isinstance(environments, dict):
        return versions
    for _name, environment in sorted(environments.items(), key=lambda item: item[0] != "default"):
        entries = ((environment or {}).get("packages") or {}).get(platform) or []
        for entry in entries:
            url = entry.get("conda") if isinstance(entry, dict) else None
            parsed = _conda_name_and_version(url) if isinstance(url, str) else None
            if parsed is not None:
                versions.setdefault(parsed[0].lower(), parsed[1])
    return versions


def locked_versions(env_dir: str | Path, platform: str | None = None) -> dict[str, str]:
    """Versions the environment's lock installs on this host, by lowercase package name.

    ``pixi install`` installs exactly what the lock names, so this is what an
    installed environment holds, read without starting pixi. Empty when there
    is no lock or it has nothing for the platform.
    """
    lock = Path(env_dir) / "pixi.lock"
    target = platform or host_conda_subdir()
    try:
        stat = lock.stat()
    except OSError:
        return {}
    key = (str(lock), target)
    stamp = (stat.st_mtime_ns, stat.st_size)
    with _LOCKED_VERSIONS_GUARD:
        cached = _LOCKED_VERSIONS.get(key)
    if cached is not None and cached[0] == stamp:
        return dict(cached[1])
    try:
        versions = _read_locked_versions(lock, target)
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        logger.warning("Could not read package versions from %s: %s", lock, error)
        versions = {}
    with _LOCKED_VERSIONS_GUARD:
        _LOCKED_VERSIONS[key] = (stamp, versions)
    return dict(versions)


def list_all_envs(workspace_dir: str | Path) -> list[dict[str, Any]]:
    """List all environments in the workspace.

    Returns a list of dicts with keys: id, name, path, packages, ready.
    """
    root = envs_root(workspace_dir)
    if not root.exists():
        return []

    results: list[dict[str, Any]] = []
    for entry in sorted(root.iterdir(), key=lambda e: e.name):
        if not entry.is_dir():
            continue
        manifest = entry / "pixi.toml"
        if not manifest.exists():
            continue

        meta = get_env_meta(entry)
        pkg_names = _parse_manifest_packages(manifest)
        versions = locked_versions(entry)

        packages = [
            {"name": name, "version": versions.get(name.lower(), "*")}
            for name in pkg_names
        ]

        ready = is_env_ready(entry)
        if meta.get("ready") is False:
            ready = False

        results.append({
            "id": entry.name,
            "name": meta.get("name") or f"Env {entry.name[:8]}",
            "path": str(entry),
            "packages": packages,
            "package_count": len(packages),
            "ready": ready,
            "status": "ready" if ready else "not_ready",
        })

    return results


def delete_env_dir(env_dir: str | Path) -> tuple[bool, str]:
    """Delete an environment directory.

    Returns (success, message).
    """
    env_dir = Path(env_dir)
    if not env_dir.exists():
        return False, "Environment not found"
    try:
        shutil.rmtree(env_dir)
        return True, f"Deleted environment {env_dir.name}"
    except Exception as exc:
        return False, str(exc)


def duplicate_env_dir(
    env_dir: str | Path, workspace_dir: str | Path
) -> tuple[bool, str, str | None]:
    """Duplicate an environment directory.

    Creates a copy with a new random ID and updates the display name.
    Returns (success, message, new_env_id).
    """
    env_dir = Path(env_dir)
    if not env_dir.exists():
        return False, "Environment not found", None

    new_id = uuid.uuid4().hex[:16]
    new_dir = envs_root(workspace_dir) / new_id
    if new_dir.exists():
        return False, "Destination already exists", None

    try:
        shutil.copytree(env_dir, new_dir)
        meta = get_env_meta(new_dir)
        old_name = meta.get("name") or f"Env {env_dir.name[:8]}"
        set_env_meta(new_dir, name=f"{old_name} (copy)")
        return True, f"Duplicated to {new_id}", new_id
    except Exception as exc:
        return False, str(exc), None


def _parse_manifest_packages(manifest: Path) -> list[str]:
    """Parse package names across default and named Pixi environments."""
    if not manifest.exists():
        return []
    try:
        import tomllib

        with manifest.open("rb") as handle:
            data = tomllib.load(handle)
        packages = set(data.get("dependencies", {}))
        features = data.get("feature", {})
        if isinstance(features, dict):
            for feature in features.values():
                if not isinstance(feature, dict):
                    continue
                dependencies = feature.get("dependencies", {})
                if isinstance(dependencies, dict):
                    packages.update(dependencies)
        return sorted(str(package) for package in packages)
    except (OSError, UnicodeError, ValueError):
        names: set[str] = set()
        in_deps = False
        try:
            lines = manifest.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            return []
        for line in lines:
            stripped = line.strip()
            if stripped == "[dependencies]" or (
                stripped.startswith("[feature.")
                and stripped.endswith(".dependencies]")
            ):
                in_deps = True
                continue
            if stripped.startswith("[") and stripped.endswith("]"):
                in_deps = False
                continue
            if in_deps and "=" in stripped:
                names.add(stripped.split("=", 1)[0].strip())
        return sorted(names)
