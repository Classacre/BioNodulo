"""The shared builtin registry of the test suite notices a test that changes it."""

from __future__ import annotations

from bionodulo.nodes.base import BaseNode
from tests.support.builtin_registry import (
    builtin_node_class,
    changes_to_shared_registry,
    shared_builtin_registry,
)


class _ExtraNode(BaseNode):
    NODE_ID = "test_extra_node"

    async def run(self, **_: object) -> dict[str, object]:
        return {"outputs": {}}


def test_reading_the_shared_registry_is_no_change() -> None:
    registry = shared_builtin_registry()
    assert builtin_node_class("featurecounts") is registry.get("featurecounts")
    assert registry.get("not_a_node") is None
    registry.object_info()

    assert changes_to_shared_registry() is None
    assert shared_builtin_registry() is registry


def test_a_change_is_reported_and_the_next_test_gets_a_fresh_registry() -> None:
    registry = shared_builtin_registry()
    registry.register(_ExtraNode)

    assert changes_to_shared_registry() == "added test_extra_node"
    assert shared_builtin_registry() is not registry
    assert shared_builtin_registry().get("test_extra_node") is None
    assert changes_to_shared_registry() is None


def test_a_cleared_registry_is_reported() -> None:
    shared_builtin_registry().clear()

    changed = changes_to_shared_registry()

    assert changed is not None and changed.startswith("removed ")
    assert changed.endswith(" and more")
