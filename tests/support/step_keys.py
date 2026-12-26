"""The key a step's result is stored under, for tests of what a repair does to the results stored before it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bionodulo.execution.engine.inputs import with_defaults
from bionodulo.execution.engine.node_policy import node_cache_key
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.base import BaseNode


def step_key(folder: Path, node_class: Any, **params: Any) -> str | None:
    """The key of a step of *node_class* with *params*, in a workspace at *folder*."""
    executor = WorkflowExecutor(workspace_dir=folder, cache_dir=folder / "cache")
    try:
        node = {"id": "n", "type": node_class.NODE_ID, "params": params}
        return node_cache_key(
            executor,
            node_type=node_class.NODE_ID,
            node_class=node_class,
            params=with_defaults(node, {}, node_class),
            inputs={},
            upstream_keys={},
        )
    finally:
        executor.cache.close()


def without_own_is_changed(node_class: Any) -> Any:
    """*node_class* as it was before it told some of its results apart with an ``IS_CHANGED`` of its own."""
    return type(node_class.__name__, (node_class,), {"IS_CHANGED": classmethod(BaseNode.IS_CHANGED.__func__)})
