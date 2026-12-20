"""A workflow as it leaves the engine in a file.

Desktop builds from before frames became nodes (commit d5a2a8de is the one
people have installed) keep frames in a list beside the nodes. Their undo
history reads that list without a default and their import adds none, so in
a file without it they cannot add a node or undo. Every file with a workflow
inside therefore carries the list, empty, and the editor of this build takes
an empty list away again when it reads one.
"""

from __future__ import annotations

from typing import Any


def workflow_for_file(workflow: dict[str, Any]) -> dict[str, Any]:
    """A new dict of ``workflow`` with an empty list of groups, or the list it holds kept as it is."""
    listed = workflow.get("groups")
    return {**workflow, "groups": listed if isinstance(listed, list) else []}
