"""Build a WorkflowExecutor outside the server: batch jobs, scripts and the cloud worker.

Settings come from the workspace's config file and the environment, like the
server's. Node classes are looked up through the node index on first use, so
a run imports only the node modules its workflow needs.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from bionodulo.core.config import Settings
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry

if TYPE_CHECKING:
    from bionodulo.execution.run_store import RunStore

logger = logging.getLogger(__name__)


def build_executor(
    workspace: str | Path,
    *,
    settings: Settings | None = None,
    registry: NodeRegistry | None = None,
    cache_dir: str | Path | None = None,
    run_store: RunStore | None = None,
    takes_over: bool = False,
) -> WorkflowExecutor:
    """A WorkflowExecutor for *workspace*.

    Without *settings*, ``Settings.from_env(workspace)`` supplies them. Without
    *registry*, the shared registry serves the builtin nodes (every builtin is
    imported only when the node index is missing) and the workspace's custom
    nodes are loaded; a custom node that cannot be loaded is logged and left
    out rather than stopping the run. The cache lives in ``settings.cache_dir``
    unless *cache_dir* names another place. *takes_over* says that the workspace
    may be what another machine left (see :class:`WorkflowExecutor`).
    """
    workspace = Path(workspace)
    if settings is None:
        settings = Settings.from_env(workspace)
    if registry is None:
        registry = NodeRegistry()
        if not registry.has_index():
            registry.load_builtin_nodes()
        try:
            registry.load_custom_nodes(settings.custom_nodes_dir)
        except Exception as error:
            logger.warning("Custom nodes in %s were not loaded: %s", settings.custom_nodes_dir, error)
    return WorkflowExecutor(
        workspace_dir=workspace,
        cache_dir=cache_dir if cache_dir is not None else settings.cache_dir,
        registry=registry,
        settings=settings,
        run_store=run_store,
        takes_over=takes_over,
    )
