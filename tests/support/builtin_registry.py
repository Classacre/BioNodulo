"""One builtin node registry per test process.

Importing the 1,370 builtin modules takes seconds and registering them into a
fresh registry still costs about a third of a second, so tests that only read
the catalogue share one registry instead of rebuilding it per test. A test
that registers, unregisters or counts nodes builds its own with
``NodeRegistry.create_isolated()``; the guard in conftest.py fails any test
that changes the shared one.
"""

from __future__ import annotations

from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.registry import NodeRegistry

_shared: NodeRegistry | None = None
# What the registry held when it was built: the generation counter and the classes by id.
_built_as: tuple[int, dict[str, type[BaseNode]]] | None = None


def shared_builtin_registry() -> NodeRegistry:
    """The process-wide registry with every builtin node loaded; never mutate it."""
    global _shared, _built_as
    if _shared is None:
        registry = NodeRegistry.create_isolated()
        registry.load_builtin_nodes(strict=True)
        _built_as = (registry._generation, registry.all())
        _shared = registry
    return _shared


def builtin_node_class(node_id: str) -> type[BaseNode]:
    node_class = shared_builtin_registry().get(node_id)
    assert node_class is not None, f"{node_id} is not registered"
    return node_class


def changes_to_shared_registry() -> str | None:
    """Describe how the shared registry differs from when it was built, or None.

    A registry that was changed is dropped, so one offending test fails once
    and the tests after it get a fresh one.
    """
    global _shared, _built_as
    if _shared is None or _built_as is None:
        return None
    generation, classes = _built_as
    current = _shared.all()
    added = sorted(set(current) - set(classes))
    removed = sorted(set(classes) - set(current))
    replaced = sorted(node_id for node_id in set(classes) & set(current) if current[node_id] is not classes[node_id])
    if not (added or removed or replaced) and _shared._generation == generation:
        return None
    _shared = _built_as = None
    parts = [
        f"{label} {', '.join(names[:5])}{' and more' if len(names) > 5 else ''}"
        for label, names in (("added", added), ("removed", removed), ("replaced", replaced))
        if names
    ]
    return "; ".join(parts) or "its generation counter moved"
