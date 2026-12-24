"""A stored result that a node now refuses to make is not handed on from the cache.

The engine looks for a stored result before the node checks its inputs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.node_policy import node_cache_key
from bionodulo.execution.executor import WorkflowExecutor


@pytest.mark.parametrize(
    ("node_id", "inputs"),
    [
        ("bctools_remove_tail", {"reads_fastq": "reads.fastq", "length": 0}),
        ("Extract genomic DNA 1", {"input": "regions.bed", "genome": "hg38", "reference_genome": "hg38.fa"}),
        ("seqtk_subseq", {"in_file": "reads.fasta", "regions": "regions.bed", "s": True, "t": True}),
    ],
)
def test_a_result_stored_under_the_tool_version_alone_is_not_found(
    node_id: str, inputs: dict[str, Any], builtin_registry: Any, tmp_path: Path
) -> None:
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=builtin_registry)
    node = builtin_registry.get(node_id)
    before = type(node.__name__, (node,), {"CACHE_VERSION": None})

    def key(node_class: type) -> str | None:
        return node_cache_key(
            executor, node_type=node_id, node_class=node_class, params=inputs, inputs={}, upstream_keys={}
        )

    assert key(node) == key(node)
    assert key(node) != key(before)
