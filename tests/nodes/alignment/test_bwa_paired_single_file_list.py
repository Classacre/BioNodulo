"""Paired reads that arrive as a list with one file, as Input FASTQ hands them over."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.builtin.alignment_family.bwa import BWANode
from bionodulo.nodes.builtin.alignment_family.bwa_mem2 import BWAMem2Node
from bionodulo.nodes.builtin.alignment_family.bowtie2 import Bowtie2Node


def _reference(tmp_path: Path) -> str:
    reference = tmp_path / "reference.fa"
    reference.write_text(">chr1\nACGT\n", encoding="ascii")
    return str(reference)


def _bwa_inputs(tmp_path: Path, **overrides: Any) -> dict[str, Any]:
    inputs: dict[str, Any] = {
        "ref_file": _reference(tmp_path),
        "input_type_selector": "paired",
        "output": str(tmp_path / "out"),
    }
    inputs.update(overrides)
    return inputs


def _mem2_inputs(tmp_path: Path, **overrides: Any) -> dict[str, Any]:
    inputs: dict[str, Any] = {
        "ref_file": _reference(tmp_path),
        "fastq_input_selector": "paired",
        "output": str(tmp_path / "out"),
    }
    inputs.update(overrides)
    return inputs


@pytest.mark.parametrize(
    ("node_class", "build"),
    [(BWANode, _bwa_inputs), (BWAMem2Node, _mem2_inputs)],
    ids=["bwa", "bwa_mem2"],
)
@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("reads_1.fastq", "reads_2.fastq"),
        (["reads_1.fastq"], "reads_2.fastq"),
        ("reads_1.fastq", ["reads_2.fastq"]),
        (["reads_1.fastq"], ["reads_2.fastq"]),
    ],
    ids=["two-paths", "list-on-the-left", "list-on-the-right", "list-on-both-sides"],
)
def test_paired_mode_takes_a_one_file_list_on_either_side(
    tmp_path: Path,
    node_class: Any,
    build: Any,
    first: Any,
    second: Any,
) -> None:
    inputs = build(tmp_path, fastq_input1=first, fastq_input2=second)

    assert node_class.VALIDATE_INPUTS(inputs) is True

    command = " ".join(node_class.render_command(inputs))
    assert command.index("reads_1.fastq") < command.index("reads_2.fastq")


@pytest.mark.parametrize(
    ("node_class", "build"),
    [(BWANode, _bwa_inputs), (BWAMem2Node, _mem2_inputs)],
    ids=["bwa", "bwa_mem2"],
)
def test_paired_mode_names_the_input_that_holds_both_read_files(
    tmp_path: Path,
    node_class: Any,
    build: Any,
) -> None:
    inputs = build(tmp_path, fastq_input1=["a.fastq", "b.fastq"], fastq_input2="")

    refusal = node_class.VALIDATE_INPUTS(inputs)

    assert isinstance(refusal, str)
    assert "fastq_input1" in refusal
    assert "2" in refusal


@pytest.mark.parametrize(
    ("node_class", "build", "mode_key"),
    [
        (BWANode, _bwa_inputs, "input_type_selector"),
        (BWAMem2Node, _mem2_inputs, "fastq_input_selector"),
    ],
    ids=["bwa", "bwa_mem2"],
)
def test_single_mode_is_unchanged(
    tmp_path: Path,
    node_class: Any,
    build: Any,
    mode_key: str,
) -> None:
    one = build(tmp_path, fastq_input1=["reads.fastq"], **{mode_key: "single"})
    assert node_class.VALIDATE_INPUTS(one) is True

    two = build(tmp_path, fastq_input1=["a.fastq", "b.fastq"], **{mode_key: "single"})
    assert node_class.VALIDATE_INPUTS(two) != True  # noqa: E712 - a refusal sentence


def test_bwa_mem2_paired_interleaved_still_takes_one_path(tmp_path: Path) -> None:
    inputs = _mem2_inputs(tmp_path, fastq_input_selector="paired_iv", fastq_input1="interleaved.fastq")

    assert BWAMem2Node.VALIDATE_INPUTS(inputs) is True


@pytest.mark.parametrize(
    ("node_class", "build"),
    [(BWANode, _bwa_inputs), (BWAMem2Node, _mem2_inputs)],
    ids=["bwa", "bwa_mem2"],
)
@pytest.mark.parametrize(
    "wrap",
    [False, True],
    ids=["plain-paths", "one-file-lists"],
)
def test_paired_collection_takes_a_one_file_list_on_either_side(
    tmp_path: Path,
    node_class: Any,
    build: Any,
    wrap: bool,
) -> None:
    def side(name: str) -> Any:
        return [name] if wrap else name

    inputs = build(
        tmp_path,
        fastq_input1={"forward": side("reads_1.fastq"), "reverse": side("reads_2.fastq")},
    )
    inputs[
        "input_type_selector" if node_class is BWANode else "fastq_input_selector"
    ] = "paired_collection"

    assert node_class.VALIDATE_INPUTS(inputs) is True

    command = " ".join(node_class.render_command(inputs))
    assert command.index("reads_1.fastq") < command.index("reads_2.fastq")


def test_bowtie2_keeps_its_own_reading_of_the_first_input(tmp_path: Path) -> None:
    """Bowtie2 shares path_list but takes both read files from one input."""
    reference = _reference(tmp_path)
    flat = {
        "reference": reference,
        "library_type": "paired",
        "input_1": ["reads_1.fastq", "reads_2.fastq"],
        "output": str(tmp_path / "out"),
    }
    assert Bowtie2Node._reads(flat) == ["reads_1.fastq", "reads_2.fastq"]

    collection = dict(flat)
    collection["library_type"] = "paired_collection"
    collection["input_1"] = {"forward": "reads_1.fastq", "reverse": "reads_2.fastq"}
    assert Bowtie2Node._reads(collection) == ["reads_1.fastq", "reads_2.fastq"]
