"""Node types the editor draws but the engine never runs.

A ``note`` carries documentation text and a ``group`` is the frame drawn
around a set of nodes. Both are saved as ordinary workflow nodes, so every
layer that reads a workflow for execution (dependency resolution, validation,
ordering, the executor, run records) has to leave them out; otherwise a frame
is reported as an uninstalled custom node and fails the run.
"""

from __future__ import annotations

from typing import Any

UI_ONLY_NODE_TYPES: frozenset[str] = frozenset({"note", "group"})


def is_ui_only(node_type: Any) -> bool:
    """Return True for a node type that is drawn on the canvas and never executed."""
    return isinstance(node_type, str) and node_type in UI_ONLY_NODE_TYPES


def node_flag(node: Any, name: str) -> bool:
    """Return whether the ``muted`` or ``bypassed`` toggle *name* is on for *node*.

    The editor stores the toggles under ``node.ui`` and saved templates under
    ``node.meta``; either one turns the behaviour on.
    """
    if not isinstance(node, dict):
        return False
    for section in ("ui", "meta"):
        values = node.get(section)
        if isinstance(values, dict) and values.get(name):
            return True
    return False
