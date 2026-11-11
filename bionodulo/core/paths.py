"""Path utilities for BioNodulo.

Provides filesystem-safe name sanitization and security checks
for path containment within root directories.
"""

from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path
from typing import Any

# One path segment chosen by a request: a package, environment or template
# name. No separators, no leading dot (so never "." or ".."), bounded length.
_SAFE_SEGMENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

# File names that conventionally hold credentials, wherever they sit, plus the
# default settings/config names as a second layer behind the resolved-path check.
_SECRET_NAME_PATTERNS = (
    ".env*", "credentials*", "*.pem", "*.key",
    "bionodulo.settings.json", "bionodulo.yaml", "bionodulo.yml",
)
_CONFIG_FILE_NAMES = ("bionodulo.yaml", "bionodulo.yml", "bionodulo.json")


def safe_node_dir_name(node_id: str) -> str:
    """Sanitize a node ID for safe use as a filesystem directory name.

    Replaces unsafe characters with underscores and collapses multiple
    underscores into one. Strips leading/trailing underscores.

    Args:
        node_id: The node identifier to sanitize.

    Returns:
        A filesystem-safe directory name.

    Example:
        >>> safe_node_dir_name("FastQC_v0.11.9")
        \'FastQC_v0_11_9\'
    """
    # Replace any non-alphanumeric, non-hyphen, non-underscore with underscore
    safe = re.sub(r"[^a-zA-Z0-9_\-]", "_", node_id)
    # Collapse multiple underscores
    safe = re.sub(r"_+", "_", safe)
    # Strip leading/trailing underscores
    safe = safe.strip("_")
    # Ensure not empty
    if not safe:
        safe = "node"
    return safe


def ensure_within(path: Path, root: Path) -> Path:
    """Ensure a resolved path is within a root directory.

    Resolves both paths absolutely and raises ValueError if the
    target path attempts to escape the root directory (path traversal).

    Args:
        path: The path to validate and resolve.
        root: The root directory that must contain path.

    Returns:
        The resolved absolute path.

    Raises:
        ValueError: If the path is outside the root directory.
    """
    resolved_root = root.resolve()
    # Strip leading slash so absolute-looking paths are treated as relative to root
    path_str = str(path)
    if path_str.startswith('/'):
        path_str = path_str[1:]
    resolved_path = (resolved_root / path_str).resolve()

    # Check path containment
    try:
        resolved_path.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError(
            f"Path \'{path}\' is outside root directory \'{root}\'"
        ) from exc

    return resolved_path


def safe_segment(name: str) -> str:
    """Return *name* if it is one safe path segment, else raise ValueError.

    Accepts letters, digits, ``.``, ``_`` and ``-`` (first character
    alphanumeric, at most 128 characters), so separators, drive letters,
    ``.``/``..`` and hidden names are all rejected before any filesystem call.
    """
    if not isinstance(name, str) or not _SAFE_SEGMENT_RE.fullmatch(name):
        raise ValueError(f"Invalid name: {name!r}")
    return name


def safe_child(root: Path, name: str) -> Path:
    """Resolve ``root / name`` for a request-supplied single segment.

    Raises ValueError when *name* is not a safe segment or when the resolved
    path (after following symlinks) leaves *root*.
    """
    return ensure_within(Path(safe_segment(name)), root)


def workspace_secret_files(settings: Any, root: Path | None = None) -> set[Path]:
    """Resolved paths of the files that hold this install's own secrets.

    The UI settings file stores provider API keys and the config file may hold
    ``api_secrets``. Both names are configurable, so callers compare resolved
    paths rather than base names.
    """
    workspace = Path(root if root is not None else getattr(settings, "project_root", Path.cwd()))
    candidates: list[Path] = []
    settings_file = getattr(settings, "settings_file", None)
    candidates.append(Path(settings_file) if settings_file else workspace / "bionodulo.settings.json")
    configured = os.environ.get("BIONODULO_CONFIG", "").strip()
    if configured:
        candidates.append(Path(configured))
    # Settings.from_env looks for the config file in BIONODULO_ROOT (or the
    # working directory) before a config may move project_root elsewhere.
    config_roots = {workspace, Path(os.environ.get("BIONODULO_ROOT") or Path.cwd())}
    for config_root in config_roots:
        candidates.extend(config_root / name for name in _CONFIG_FILE_NAMES)
    resolved: set[Path] = set()
    for candidate in candidates:
        try:
            resolved.add(candidate.resolve())
        except (OSError, RuntimeError):
            continue
    return resolved


def is_sensitive_workspace_path(path: Path, settings: Any, *, root: Path | None = None) -> bool:
    """Return True when a workspace path must never be served or read back.

    Sensitive means: any component below the workspace root starts with a dot
    (``.git``, ``.env``, legacy secret files), the path is this install's
    settings or config file, or its name matches a credential convention
    (``.env*``, ``credentials*``, ``*.pem``, ``*.key``) or a default
    settings/config name (``bionodulo.settings.json``, ``bionodulo.yaml``/``.yml``).
    """
    workspace = Path(root if root is not None else getattr(settings, "project_root", Path.cwd()))
    try:
        target = Path(path).resolve()
        workspace_root = workspace.resolve()
    except (OSError, RuntimeError):
        return True
    try:
        relative_parts = target.relative_to(workspace_root).parts
    except ValueError:
        relative_parts = ()
    if any(part.startswith(".") for part in relative_parts):
        return True
    name = target.name.lower()
    if any(fnmatch.fnmatchcase(name, pattern) for pattern in _SECRET_NAME_PATTERNS):
        return True
    return target in workspace_secret_files(settings, workspace)


def get_run_dir(runs_dir: Path, run_id: str) -> Path:
    """Return the run-specific directory path, creating it if needed.

    Args:
        runs_dir: Base runs directory from settings.
        run_id: Unique run identifier.

    Returns:
        Resolved path to the run directory.
    """
    run_dir = (runs_dir / run_id).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def get_node_output_dir(run_dir: Path, node_id: str) -> Path:
    """Return the output directory for a specific node within a run.

    Args:
        run_dir: The run directory.
        node_id: Node identifier (will be sanitized).

    Returns:
        Resolved path to the node output directory.
    """
    safe = safe_node_dir_name(node_id)
    node_dir = (run_dir / "nodes" / safe).resolve()
    node_dir.mkdir(parents=True, exist_ok=True)
    return node_dir
