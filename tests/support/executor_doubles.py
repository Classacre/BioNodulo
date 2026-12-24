"""Stand-ins for what a WorkflowExecutor is built from."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any


class StubRegistry:
    """A registry that holds only the classes a test defines, by node type."""

    def __init__(self, classes: dict[str, Any]) -> None:
        self._classes = classes

    def get(self, node_type: str) -> Any:
        return self._classes.get(node_type)


def execution_settings(**execution: Any) -> SimpleNamespace:
    """Settings that run one step at a time and do not hash file contents; keywords override."""
    return SimpleNamespace(
        execution=SimpleNamespace(**{"max_workers": 1, "content_hashing": "off", **execution}),
        api_secrets={},
    )
