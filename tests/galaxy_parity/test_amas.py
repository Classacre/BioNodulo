from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from tests.galaxy_parity._helpers import AMAS_START, _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_amas_summary_exposes_galaxy_aligned_outputs() -> None:
    info = shared_builtin_registry().object_info()["amas_summary"]

    assert info["output"] == ["TEXT", "DIRECTORY"]
    assert info["output_name"] == ["summary_out", "taxon_summaries"]


def test_amas_summary_renders_checked_multi_alignment_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("amas_summary")
    tools = _galaxy_helper(tmp_path, "check_interleaved.py")

    assert node_class.render_command(
        {
            "input_files": ["alignments/gene one.fas", "gene2.nex"],
            "input_labels": ["gene one.fas", "gene2.nex"],
            "input_format": "nex",
            "data_type": "dna",
            "by_taxon": True,
            "check_align": True,
            "tool_directory": str(tools),
            "output": "/work/amas_summary",
        }
    ) == (
        "set -eu && "
        f"IN_FORMAT=$(python {shlex.quote(str(tools / 'check_interleaved.py'))} "
        "'alignments/gene one.fas' gene2.nex --format nexus) && "
        "mkdir -p amas_inputs && "
        "ln -sfn 'alignments/gene one.fas' amas_inputs/gene_one.fas && "
        "ln -sfn gene2.nex amas_inputs/gene2.nex && "
        f"{AMAS_START} summary --summary-out /work/amas_summary/summary.txt --by-taxon "
        "--in-files amas_inputs/gene_one.fas amas_inputs/gene2.nex "
        '--in-format "${IN_FORMAT}" --data-type dna --cores "${GALAXY_SLOTS:-1}" --check-align && '
        "mkdir -p /work/amas_summary/taxon_summaries && "
        "find amas_inputs -maxdepth 1 -name '*-seq-summary.txt' -exec mv {} /work/amas_summary/taxon_summaries/ \\;"
    )

    assert node_class.PLAN_OUTPUTS({"by_taxon": True}, tmp_path) == [
        tmp_path / "amas_summary" / "summary.txt",
        tmp_path / "amas_summary" / "taxon_summaries",
    ]


def test_amas_summary_renders_minimal_command_and_summary_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    node_class = _node_class("amas_summary")
    monkeypatch.delenv("BIONODULO_AMAS_TOOL_DIR", raising=False)
    with pytest.raises(ValueError, match="needs check_interleaved.py"):
        node_class.render_command(
            {
                "input_files": ["gene1.fasta"],
                "data_type": "aa",
                "input_format": "fasta",
                "output": "/work/amas_summary",
            }
        )
    monkeypatch.setenv("BIONODULO_AMAS_TOOL_DIR", str(_galaxy_helper(tmp_path, "check_interleaved.py")))
    tools = _galaxy_helper(tmp_path)

    assert node_class.render_command(
        {
            "input_files": ["gene1.fasta"],
            "data_type": "aa",
            "input_format": "fasta",
            "output": "/work/amas_summary",
        }
    ) == (
        "set -eu && "
        f"IN_FORMAT=$(python {shlex.quote(str(tools / 'check_interleaved.py'))} "
        "gene1.fasta --format fasta) && "
        "mkdir -p amas_inputs && "
        "ln -sfn gene1.fasta amas_inputs/gene1.fasta && "
        f"{AMAS_START} summary --summary-out /work/amas_summary/summary.txt --in-files amas_inputs/gene1.fasta "
        '--in-format "${IN_FORMAT}" --data-type aa --cores "${GALAXY_SLOTS:-1}"'
    )

    assert node_class.PLAN_OUTPUTS({"by_taxon": False}, tmp_path) == [
        tmp_path / "amas_summary" / "summary.txt",
    ]


def test_amas_concat_exposes_galaxy_aligned_outputs() -> None:
    info = shared_builtin_registry().object_info()["amas_concat"]

    assert info["output"] == ["ALIGNMENT", "TEXT"]
    assert info["output_name"] == ["output", "partitions_out"]


def test_amas_concat_renders_partitioned_concat_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("amas_concat")
    tools = _galaxy_helper(tmp_path, "check_interleaved.py")

    assert node_class.render_command(
        {
            "input_files": ["gene A.fasta", "geneB.fasta"],
            "input_labels": ["gene A.fasta", "geneB.fasta"],
            "input_format": "fasta",
            "out_format": "phylip",
            "part_format": "nexus",
            "data_type": "dna",
            "check_align": True,
            "tool_directory": str(tools),
            "output": "/work/amas_concat",
        }
    ) == (
        "set -eu && "
        f"IN_FORMAT=$(python {shlex.quote(str(tools / 'check_interleaved.py'))} "
        "'gene A.fasta' geneB.fasta --format fasta) && "
        "mkdir -p amas_inputs && "
        "ln -sfn 'gene A.fasta' amas_inputs/gene_A.fasta && "
        "ln -sfn geneB.fasta amas_inputs/geneB.fasta && "
        f"{AMAS_START} concat --concat-part /work/amas_concat/partitions.nex "
        "--concat-out /work/amas_concat/concatenated.phy "
        "--part-format nexus --out-format phylip --in-files amas_inputs/gene_A.fasta amas_inputs/geneB.fasta "
        '--in-format "${IN_FORMAT}" --data-type dna --cores "${GALAXY_SLOTS:-1}" --check-align'
    )

    assert node_class.PLAN_OUTPUTS({"out_format": "phylip", "part_format": "nexus"}, tmp_path) == [
        tmp_path / "amas_concat" / "concatenated.phy",
        tmp_path / "amas_concat" / "partitions.nex",
    ]


def test_amas_concat_plans_interleaved_nexus_and_raxml_partitions(tmp_path: Path) -> None:
    node_class = _node_class("amas_concat")

    assert node_class.PLAN_OUTPUTS({"out_format": "nexus-int", "part_format": "raxml"}, tmp_path) == [
        tmp_path / "amas_concat" / "concatenated.nex",
        tmp_path / "amas_concat" / "partitions.txt",
    ]


def test_amas_split_exposes_galaxy_aligned_outputs() -> None:
    info = shared_builtin_registry().object_info()["amas_split"]

    assert info["output"] == ["DIRECTORY"]
    assert info["output_name"] == ["split_alignments"]


def test_amas_split_renders_checked_split_command_and_directory_output(tmp_path: Path) -> None:
    node_class = _node_class("amas_split")
    tools = _galaxy_helper(tmp_path, "check_interleaved.py")

    assert node_class.render_command(
        {
            "input_file": "concat result.phy",
            "input_label": "concat result.phy",
            "input_format": "phylip",
            "split_by": "partitions.txt",
            "remove_empty": True,
            "out_format": "fasta",
            "data_type": "dna",
            "check_align": True,
            "tool_directory": str(tools),
            "output": "/work/amas_split",
        }
    ) == (
        "set -eu && "
        f"IN_FORMAT=$(python {shlex.quote(str(tools / 'check_interleaved.py'))} "
        "'concat result.phy' --format phylip) && "
        "mkdir -p amas_inputs && "
        "ln -sfn 'concat result.phy' amas_inputs/concat_result.phy && "
        f"{AMAS_START} split --split-by partitions.txt --remove-empty "
        "--out-format fasta --in-files amas_inputs/concat_result.phy "
        '--in-format "${IN_FORMAT}" --data-type dna --cores "${GALAXY_SLOTS:-1}" --check-align && '
        "mkdir -p /work/amas_split/split_alignments && "
        "find amas_inputs -maxdepth 1 -name '*-out.*' -exec mv {} /work/amas_split/split_alignments/ \\;"
    )

    assert node_class.PLAN_OUTPUTS({"out_format": "fasta"}, tmp_path) == [
        tmp_path / "amas_split" / "split_alignments",
    ]


def test_amas_split_renders_minimal_nexus_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    node_class = _node_class("amas_split")
    monkeypatch.delenv("BIONODULO_AMAS_TOOL_DIR", raising=False)
    with pytest.raises(ValueError, match="needs check_interleaved.py"):
        node_class.render_command(
            {
                "input_file": "combined.nex",
                "split_by": "parts.txt",
                "out_format": "nexus-int",
                "data_type": "aa",
                "output": "/work/amas_split",
            }
        )
    monkeypatch.setenv("BIONODULO_AMAS_TOOL_DIR", str(_galaxy_helper(tmp_path, "check_interleaved.py")))
    tools = _galaxy_helper(tmp_path)

    assert node_class.render_command(
        {
            "input_file": "combined.nex",
            "split_by": "parts.txt",
            "out_format": "nexus-int",
            "data_type": "aa",
            "output": "/work/amas_split",
        }
    ) == (
        "set -eu && "
        f"IN_FORMAT=$(python {shlex.quote(str(tools / 'check_interleaved.py'))} "
        "combined.nex --format nexus) && "
        "mkdir -p amas_inputs && "
        "ln -sfn combined.nex amas_inputs/combined.nex && "
        f"{AMAS_START} split --split-by parts.txt --out-format nexus-int "
        "--in-files amas_inputs/combined.nex "
        '--in-format "${IN_FORMAT}" --data-type aa --cores "${GALAXY_SLOTS:-1}" && '
        "mkdir -p /work/amas_split/split_alignments && "
        "find amas_inputs -maxdepth 1 -name '*-out.*' -exec mv {} /work/amas_split/split_alignments/ \\;"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "amas_split" / "split_alignments",
    ]


def test_amas_remove_exposes_galaxy_aligned_outputs() -> None:
    info = shared_builtin_registry().object_info()["amas_remove"]

    assert info["output"] == ["DIRECTORY"]
    assert info["output_name"] == ["reduced_alignments"]


def test_amas_remove_renders_checked_multi_alignment_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("amas_remove")
    tools = _galaxy_helper(tmp_path, "check_interleaved.py")

    assert node_class.render_command(
        {
            "input_files": ["alignments/gene one.fas", "gene2.nex"],
            "input_labels": ["gene one.fas", "gene2.nex"],
            "input_format": "nex",
            "taxa_to_remove": "OTU9 OTU10 Sample_A",
            "out_format": "nexus-int",
            "data_type": "dna",
            "check_align": True,
            "tool_directory": str(tools),
            "output": "/work/amas_remove",
        }
    ) == (
        "set -eu && "
        f"IN_FORMAT=$(python {shlex.quote(str(tools / 'check_interleaved.py'))} "
        "'alignments/gene one.fas' gene2.nex --format nexus) && "
        "mkdir -p amas_inputs && "
        "ln -sfn 'alignments/gene one.fas' amas_inputs/gene_one.fas && "
        "ln -sfn gene2.nex amas_inputs/gene2.nex && "
        f"{AMAS_START} remove --taxa-to-remove OTU9 OTU10 Sample_A "
        "--out-format nexus-int --in-files amas_inputs/gene_one.fas amas_inputs/gene2.nex "
        '--in-format "${IN_FORMAT}" --data-type dna --cores "${GALAXY_SLOTS:-1}" --check-align && '
        "mkdir -p /work/amas_remove/reduced_alignments && "
        "find . -maxdepth 1 -name '*-out.*' -exec mv {} /work/amas_remove/reduced_alignments/ \\;"
    )

    assert node_class.PLAN_OUTPUTS({"out_format": "nexus-int"}, tmp_path) == [
        tmp_path / "amas_remove" / "reduced_alignments",
    ]


def test_amas_remove_renders_minimal_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    node_class = _node_class("amas_remove")
    monkeypatch.delenv("BIONODULO_AMAS_TOOL_DIR", raising=False)
    with pytest.raises(ValueError, match="needs check_interleaved.py"):
        node_class.render_command(
            {
                "input_files": ["gene1.fasta"],
                "taxa_to_remove": "BadTaxon",
                "out_format": "fasta",
                "data_type": "aa",
                "output": "/work/amas_remove",
            }
        )
    monkeypatch.setenv("BIONODULO_AMAS_TOOL_DIR", str(_galaxy_helper(tmp_path, "check_interleaved.py")))
    tools = _galaxy_helper(tmp_path)

    assert node_class.render_command(
        {
            "input_files": ["gene1.fasta"],
            "taxa_to_remove": "BadTaxon",
            "out_format": "fasta",
            "data_type": "aa",
            "output": "/work/amas_remove",
        }
    ) == (
        "set -eu && "
        f"IN_FORMAT=$(python {shlex.quote(str(tools / 'check_interleaved.py'))} "
        "gene1.fasta --format fasta) && "
        "mkdir -p amas_inputs && "
        "ln -sfn gene1.fasta amas_inputs/gene1.fasta && "
        f"{AMAS_START} remove --taxa-to-remove BadTaxon --out-format fasta "
        "--in-files amas_inputs/gene1.fasta "
        '--in-format "${IN_FORMAT}" --data-type aa --cores "${GALAXY_SLOTS:-1}" && '
        "mkdir -p /work/amas_remove/reduced_alignments && "
        "find . -maxdepth 1 -name '*-out.*' -exec mv {} /work/amas_remove/reduced_alignments/ \\;"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "amas_remove" / "reduced_alignments",
    ]


def test_amas_replicate_exposes_galaxy_aligned_outputs() -> None:
    info = shared_builtin_registry().object_info()["amas_replicate"]

    assert info["output"] == ["DIRECTORY"]
    assert info["output_name"] == ["replicate_alignments"]


def test_amas_replicate_renders_checked_multi_alignment_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("amas_replicate")
    tools = _galaxy_helper(tmp_path, "check_interleaved.py")

    assert node_class.render_command(
        {
            "input_files": ["alignments/locus one.fas", "locus2.nex"],
            "input_labels": ["locus one.fas", "locus2.nex"],
            "input_format": "nex",
            "replicate_replicates": 10,
            "replicate_loci": 2,
            "out_format": "nexus",
            "data_type": "dna",
            "check_align": True,
            "tool_directory": str(tools),
            "output": "/work/amas_replicate",
        }
    ) == (
        "set -eu && "
        f"IN_FORMAT=$(python {shlex.quote(str(tools / 'check_interleaved.py'))} "
        "'alignments/locus one.fas' locus2.nex --format nexus) && "
        "mkdir -p amas_inputs && "
        "ln -sfn 'alignments/locus one.fas' amas_inputs/locus_one.fas && "
        "ln -sfn locus2.nex amas_inputs/locus2.nex && "
        f"{AMAS_START} replicate --rep-aln 10 2 --out-format nexus "
        "--in-files amas_inputs/locus_one.fas amas_inputs/locus2.nex "
        '--in-format "${IN_FORMAT}" --data-type dna --cores "${GALAXY_SLOTS:-1}" --check-align && '
        "mkdir -p /work/amas_replicate/replicate_alignments && "
        "find . -maxdepth 1 -name '*-out.*' -exec mv {} /work/amas_replicate/replicate_alignments/ \\;"
    )

    assert node_class.PLAN_OUTPUTS({"out_format": "nexus"}, tmp_path) == [
        tmp_path / "amas_replicate" / "replicate_alignments",
    ]


def test_amas_replicate_renders_minimal_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    node_class = _node_class("amas_replicate")
    monkeypatch.delenv("BIONODULO_AMAS_TOOL_DIR", raising=False)
    with pytest.raises(ValueError, match="needs check_interleaved.py"):
        node_class.render_command(
            {
                "input_files": ["locus1.fasta"],
                "replicate_replicates": 2,
                "replicate_loci": 1,
                "out_format": "fasta",
                "data_type": "aa",
                "output": "/work/amas_replicate",
            }
        )
    monkeypatch.setenv("BIONODULO_AMAS_TOOL_DIR", str(_galaxy_helper(tmp_path, "check_interleaved.py")))
    tools = _galaxy_helper(tmp_path)

    assert node_class.render_command(
        {
            "input_files": ["locus1.fasta"],
            "replicate_replicates": 2,
            "replicate_loci": 1,
            "out_format": "fasta",
            "data_type": "aa",
            "output": "/work/amas_replicate",
        }
    ) == (
        "set -eu && "
        f"IN_FORMAT=$(python {shlex.quote(str(tools / 'check_interleaved.py'))} "
        "locus1.fasta --format fasta) && "
        "mkdir -p amas_inputs && "
        "ln -sfn locus1.fasta amas_inputs/locus1.fasta && "
        f"{AMAS_START} replicate --rep-aln 2 1 --out-format fasta "
        "--in-files amas_inputs/locus1.fasta "
        '--in-format "${IN_FORMAT}" --data-type aa --cores "${GALAXY_SLOTS:-1}" && '
        "mkdir -p /work/amas_replicate/replicate_alignments && "
        "find . -maxdepth 1 -name '*-out.*' -exec mv {} /work/amas_replicate/replicate_alignments/ \\;"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "amas_replicate" / "replicate_alignments",
    ]
