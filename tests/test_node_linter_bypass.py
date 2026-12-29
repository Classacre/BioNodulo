"""The bypass report lists what a person should read, not everything a bypass passes on."""

from __future__ import annotations

from typing import Any

import pytest

from scripts import node_linter
from tests.support.builtin_registry import builtin_node_class


def _node(outputs: dict[str, str], required: dict[str, str], **extra: Any) -> type:
    return type("Probe", (), {
        "RETURN_TYPES": tuple(outputs.values()), "RETURN_NAMES": tuple(outputs),
        "INPUT_TYPES": classmethod(lambda cls: {"required": {name: (kind, {}) for name, kind in required.items()}}),
        **extra,
    })


@pytest.mark.parametrize(("output", "source", "reason"), [
    ("consensus", "reference", "auxiliary input"),
    ("fusions_tsv", "blacklist", "auxiliary input"),
    ("merged", "counts", "another kind of data"),
    ("sorted_bam", "alignment", None),
    ("trimmed_reads", "reads", None),
    ("output", "table", None),
    ("database", "database", None),
])
def test_port_names_say_what_looks_wrong(output: str, source: str, reason: str | None) -> None:
    assert node_linter.suspicious_pairing(output, source) == reason


def test_a_node_whose_bypass_passes_an_auxiliary_input_is_listed() -> None:
    probe = _node({"consensus": "FASTA"}, {"reference": "FASTA", "reads": "FASTQ"})

    assert node_linter.bypass_findings("probe", probe) == [
        ("WARN", "probe", "passes reference on as consensus: auxiliary input"),
    ]
    decided = _node({"consensus": "FASTA"}, {"reference": "FASTA"}, BYPASS={"consensus": "reference"})
    assert node_linter.bypass_findings("probe", decided) == []
    assert node_linter.bypass_findings("probe", _node({"sorted_bam": "BAM"}, {"alignment": "BAM"})) == []


@pytest.mark.parametrize("node_id", sorted(node_linter.NEEDS_BYPASS_MAP))
def test_the_named_nodes_exist_with_the_ports_their_map_names(node_id: str) -> None:
    node_class = builtin_node_class(node_id)
    declared = node_class.INPUT_TYPES()
    inputs = {name for section in ("required", "optional") for name in declared.get(section, {})}

    for output, source in node_linter.NEEDS_BYPASS_MAP[node_id].items():
        assert output in node_class.RETURN_NAMES
        assert source in inputs

    if not isinstance(getattr(node_class, "BYPASS", None), dict):
        (finding,) = node_linter.bypass_findings(node_id, node_class)
        assert "declares no BYPASS" in finding[2]
