"""A link into a parameter sets that parameter, whatever the node's ui says.

The editor gives every parameter a connection point and no longer writes
``ui.promotedInputs`` (older editors wrote it before a parameter could take a
link). A run must read a linked parameter from its link with the flag and
without it, and never fall back to the value stored on the node.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry


def _workflow(ui: dict[str, Any]) -> dict[str, Any]:
    """``"+" -> String Operations (concat "hello" and "world", stored delimiter "-")``, linked into the delimiter."""
    ops: dict[str, Any] = {
        "id": "ops",
        "type": "string_operations",
        "position": [300, 0],
        "params": {"operation": "concat", "string": "hello", "string_b": "world", "delimiter": "-"},
    }
    if ui:
        ops["ui"] = ui
    return {
        "nodes": [
            {"id": "plus", "type": "string_primitive", "position": [0, 0], "params": {"value": "+"}},
            ops,
        ],
        "edges": [
            {"id": "e1", "from": {"node": "plus", "output": "value"}, "to": {"node": "ops", "input": "delimiter"}}
        ],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "ui", [{}, {"promotedInputs": ["delimiter"]}], ids=["as saved now", "as saved by older editors"]
)
async def test_a_linked_parameter_takes_the_value_of_its_link(tmp_path: Path, ui: dict[str, Any]) -> None:
    executor = WorkflowExecutor(
        workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=NodeRegistry.create_isolated()
    )

    result = await executor.execute("run", _workflow(ui), force=True, emit=lambda event, data: None)

    assert result["status"] == "completed"
    assert result["node_results"]["ops"]["outputs"]["result"] == "hello+world"
