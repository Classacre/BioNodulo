"""What the SeqFu nodes return and say, where a rendered command does not show it."""

from __future__ import annotations

import asyncio
import gzip
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.nodes.builtin.seqfu_family.seqfu_check import SeqfuCheckNode
from bionodulo.nodes.builtin.seqfu_family.seqfu_list import SeqfuListNode
from bionodulo.nodes.builtin.seqfu_family.seqfu_metadata import SeqfuMetadataNode
from bionodulo.nodes.builtin.seqfu_family.seqfu_stats import SeqfuStatsNode
from bionodulo.nodes.builtin.seqfu_family.seqfu_tail import SeqfuTailNode
from bionodulo.nodes.builtin.seqfu_family.seqfu_tofasta import SeqfuTofastaNode
from bionodulo.nodes.builtin.seqfu_family.seqfu_trim import SeqfuTrimNode


def _run_trim(folder: Path, written: dict[str, str], **inputs: Any) -> dict[str, str]:
    async def run_command(_command: Any, **_streams: Any) -> dict[str, Any]:
        for name, text in written.items():
            (folder / SeqfuTrimNode.NODE_ID / name).write_text(text, encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    context = SimpleNamespace(node_dir=folder, run_command=run_command)
    return asyncio.run(SeqfuTrimNode().run(context=context, **inputs))["outputs"]


def test_trimming_one_file_returns_the_captured_reads(tmp_path: Path) -> None:
    step = tmp_path / SeqfuTrimNode.NODE_ID

    outputs = _run_trim(tmp_path, {"seqfu_trim.out": "@r\nA\n+\nI\n"}, input="a.fq")
    all_filtered = _run_trim(tmp_path / "none", {"seqfu_trim.out": ""}, input="a.fq")

    assert outputs == {"output": str(step / "seqfu_trim.out")}
    assert list(all_filtered) == ["output"]


def test_trimming_a_pair_returns_the_two_files_the_tool_names(tmp_path: Path) -> None:
    step = tmp_path / SeqfuTrimNode.NODE_ID

    # The captured standard output of a paired run is empty and is not one of the results.
    outputs = _run_trim(tmp_path, {"seqfu_trim.out": "", "trimmed_R1.fastq": "x", "trimmed_R2.fastq": "x"}, r1="a_R1.fq")

    assert outputs == {
        "output_r1": str(step / "trimmed_R1.fastq"),
        "output_r2": str(step / "trimmed_R2.fastq"),
    }


def test_a_pair_without_its_second_file_fails(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="trimmed_R2.fastq"):
        _run_trim(tmp_path, {"seqfu_trim.out": "", "trimmed_R1.fastq": "x"}, r1="a_R1.fq")


@pytest.mark.parametrize(("name", "content", "planned"), [
    ("reads.fq.gz", None, "selected.fastq"),
    ("reads.fa.gz", None, "selected.fasta"),
    ("seqfu_head.out", "@r1\nACGT\n+\nIIII\n", "selected.fastq"),
    ("seqfu_head.out", ">r1\nACGT\n", "selected.fasta"),
])
def test_the_selected_records_are_named_after_the_format_they_have(
    tmp_path: Path, name: str, content: str | None, planned: str
) -> None:
    source = tmp_path / name
    if content is not None:
        source.write_text(content, encoding="utf-8")

    outputs = SeqfuListNode.PLAN_OUTPUTS({"input": [str(source)], "names": "n.txt"}, tmp_path / "run")

    assert [path.name for path in outputs] == [planned]


def test_a_compressed_file_from_another_step_is_read_to_name_the_output(tmp_path: Path) -> None:
    source = tmp_path / "reads.gz"
    source.write_bytes(gzip.compress(b"@r1\nACGT\n+\nIIII\n"))

    outputs = SeqfuListNode.PLAN_OUTPUTS({"input": str(source), "names": "n.txt"}, tmp_path / "run")

    assert [path.name for path in outputs] == ["selected.fastq"]


@pytest.mark.parametrize(("node", "name", "says"), [
    # The deep check of seqfu 1.28.0 never stores its counts.
    (SeqfuCheckNode, "deep", "does not compare the number of reads of a pair"),
    (SeqfuMetadataNode, "ont", "only for format bactopia"),
    (SeqfuMetadataNode, "rev_tag", "reverse reads"),
    (SeqfuStatsNode, "gc", "a fraction from 0 to 1"),
    (SeqfuTailNode, "basename", "prefix is then not used"),
    (SeqfuTofastaNode, "replace_iupac", "also the ambiguity codes and U"),
    (SeqfuTrimNode, "cut_tail", "done even when not ticked"),
])
def test_an_input_says_what_the_tool_does_with_it(node: Any, name: str, says: str) -> None:
    declared = node.INPUT_TYPES()

    assert says in {**declared["required"], **declared["optional"]}[name][1]["description"]
