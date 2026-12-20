"""Workspace path helpers shared by CLI, server, and collaboration modules."""

from __future__ import annotations

import os
from pathlib import Path


def project_root() -> Path:
    """Return the repository/application root directory."""
    return Path(__file__).resolve().parent.parent.parent


def default_workspace_root(base_dir: Path | None = None) -> Path:
    """Return the default BioNodulo workspace, avoiding spaces in tool paths."""
    base = base_dir or project_root()
    workspace = (base / "workspace").resolve()
    if " " in str(workspace):
        workspace = (Path.home() / ".bionodulo" / "workspace").resolve()
    return workspace


def resolve_workspace_root(base_dir: Path | None = None) -> Path:
    """The workspace root: ``BIONODULO_ROOT`` when set, else the default under *base_dir*.

    This is the one default for every reader. Nothing writes the result back
    into the environment, so a process keeps the root it was started with.
    """
    root = os.environ.get("BIONODULO_ROOT", "")
    if root:
        return Path(root).resolve()
    return default_workspace_root(base_dir)

