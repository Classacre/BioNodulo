"""Helper scripts invoked by built-in command nodes."""
from __future__ import annotations

from pathlib import Path


def script_path(name: str) -> Path:
    """Return the absolute path of the helper script ``name`` shipped in this package.

    Raises at lookup time so a node with a wrong script name fails while it is
    being configured, not later as an opaque "can't open file" from the tool.
    """
    path = Path(__file__).resolve().parent / name
    if not path.is_file():
        raise FileNotFoundError(f"BioNodulo helper script not found: {path}")
    return path
