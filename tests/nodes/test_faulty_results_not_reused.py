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
    ("node_id", "inputs", "stored_under"),
    [
        ("bctools_remove_tail", {"reads_fastq": "reads.fastq", "length": 0}, None),
        ("Extract genomic DNA 1", {"input": "regions.bed", "genome": "hg38", "reference_genome": "hg38.fa"}, None),
        ("seqtk_subseq", {"in_file": "reads.fasta", "regions": "regions.bed", "s": True, "t": True}, None),
        # Read through the index of the file as it was before.
        ("seqkit_faidx", {"sequence": "ref.fa", "region_file": "regions.txt"}, "2.13.0-index"),
        ("seqkit_subseq", {"sequence": "ref.fa", "bed": "regions.bed"}, "2.13.0-flanks"),
        ("seqkit_shuffle", {"sequence": "ref.fa", "two_pass": True}, None),
        ("seqkit_split", {"sequence": "ref.fa", "by_id": True, "two_pass": True}, None),
        ("seqkit_split", {"sequence": "ref.fa", "by_id": True, "by_part": 2}, None),
        # An empty digest, an empty table, a table made of one haplotype.
        ("seqkit_sum", {"sequence": "plasmid.fa", "circular": True}, "2.13.0-dna"),
        ("vcflib_wcfst", {"input": "a.vcf", "target": "0,1", "background": "2,3", "type": "GT"}, None),
        ("vcflib_meltehh", {"input": "a.vcf.gz", "target": "0", "region": "1", "type": "GT", "position": 1}, "1.0.15-position"),
        ("vcflib_haplrt", {"input": "a.vcf", "target": "0", "background": "1", "type": "GT"}, None),
        # Without the substitutions, and without the regions that have no file.
        ("vcflib_vcfallelicprimitives", {"input": "a.vcf"}, None),
        ("vcflib_vcfregionreduce", {"input": "regions.txt", "directory": "calls"}, None),
        ("vcflib_vcfregionreduce_and_cut", {"input": "regions.txt", "directory": "calls"}, None),
        ("vcflib_vcfregionreduce_pipe", {"input": "regions.txt", "directory": "calls"}, None),
        ("vcflib_vcfregionreduce_uncompressed", {"input": "regions.txt", "directory": "calls"}, None),
    ],
)
def test_a_result_stored_under_an_earlier_revision_is_not_found(
    node_id: str, inputs: dict[str, Any], stored_under: str | None, builtin_registry: Any, tmp_path: Path
) -> None:
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=builtin_registry)
    node = builtin_registry.get(node_id)
    before = type(node.__name__, (node,), {"CACHE_VERSION": stored_under})

    def key(node_class: type) -> str | None:
        return node_cache_key(
            executor, node_type=node_id, node_class=node_class, params=inputs, inputs={}, upstream_keys={}
        )

    assert key(node) == key(node)
    assert key(node) != key(before)
