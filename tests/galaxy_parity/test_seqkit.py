from __future__ import annotations

import re
from pathlib import Path

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_seqkit_stats_renders_statistics_command() -> None:
    node_class = _node_class("seqkit_stats")

    assert node_class.render_command(
        {
            "input": "reads.fastq.gz",
            "all": True,
            "basename": True,
            "skip_err": True,
            "tabular": True,
            "output": "/work/seqkit_stats",
        }
    ) == [
        "seqkit",
        "stats",
        "reads.fastq.gz",
        "--all",
        "--basename",
        "--skip-err",
        "--tabular",
        ">",
        "/work/seqkit_stats/stats.tsv",
    ]


def test_seqkit_grep_exposes_sequence_and_count_outputs() -> None:
    info = shared_builtin_registry().object_info()["seqkit_grep"]

    assert info["output"] == ["FASTQ", "FASTA", "STATS_FILE"]
    assert info["output_name"] == ["fastq_output", "fasta_output", "count"]


def test_seqkit_grep_renders_sequence_expression_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("seqkit_grep")

    assert node_class.render_command(
        {
            "input": "reads.fastq.gz",
            "pattern_mode": "expression",
            "pattern": "ATGC",
            "by_seq": True,
            "max_mismatch": 2,
            "ignore_case": True,
            "only_positive_strand": True,
            "region": "1:120",
            "threads": 6,
            "output_ext": "fastq.gz",
            "output": "/work/seqkit_grep",
        }
    ) == [
        "seqkit",
        "grep",
        "--threads",
        "6",
        "--pattern",
        "ATGC",
        "--by-seq",
        "--ignore-case",
        "--max-mismatch",
        "2",
        "--only-positive-strand",
        "--region",
        "1:120",
        "reads.fastq.gz",
        "-o",
        "/work/seqkit_grep/grep.fastq.gz",
    ]
    assert node_class.PLAN_OUTPUTS({"output_ext": "fastq.gz"}, tmp_path) == [
        tmp_path / "seqkit_grep" / "grep.fastq.gz",
    ]


def test_seqkit_grep_region_examples_have_both_ends() -> None:
    # SeqKit refuses a region such as :100 (cmd/helper.go reRegion needs a number on each side).
    text = _node_class("seqkit_grep").INPUT_TYPES()["optional"]["region"][1]["description"]
    examples = re.findall(r"-?\d*:-?\d*\d", text)

    assert examples and all(re.fullmatch(r"-?\d+:-?\d+", example) for example in examples)


def test_seqkit_grep_renders_pattern_file_count_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("seqkit_grep")

    assert node_class.render_command(
        {
            "input": "records.fasta.gz",
            "pattern_mode": "file",
            "pattern_file": "patterns.txt",
            "allow_duplicated_patterns": True,
            "by_name": True,
            "circular": True,
            "count": True,
            "degenerate": True,
            "delete_matched": True,
            "invert_match": True,
            "threads": 4,
            "output": "/work/seqkit_grep",
        }
    ) == [
        "seqkit",
        "grep",
        "--threads",
        "4",
        "--pattern-file",
        "patterns.txt",
        "--allow-duplicated-patterns",
        "--by-name",
        "--circular",
        "--count",
        "--degenerate",
        "--delete-matched",
        "--invert-match",
        "records.fasta.gz",
        "-o",
        "/work/seqkit_grep/count.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"count": True}, tmp_path) == [
        tmp_path / "seqkit_grep" / "count.txt",
    ]


def test_seqkit_head_exposes_galaxy_aligned_output_and_citation() -> None:
    info = shared_builtin_registry().object_info()["seqkit_head"]

    assert info["output"] == ["FASTQ"]
    assert info["output_name"] == ["head_output"]
    assert info["citation_dois"] == ["10.1371/journal.pone.0163962"]
    assert info["required_executables"] == ["seqkit"]
    assert info["required_conda_packages"] == ["seqkit"]


def test_seqkit_head_renders_head_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("seqkit_head")

    assert node_class.render_command(
        {
            "input": "reads.fastq.gz",
            "number": 25,
            "threads": 8,
            "output_ext": "fastq.gz",
            "output": "/work/seqkit_head",
        }
    ) == (
        "ln -sf reads.fastq.gz input.fastq.gz && "
        "seqkit head input.fastq.gz --number 25 -o /work/seqkit_head/head.fastq.gz --threads 8"
    )
    assert node_class.PLAN_OUTPUTS({"output_ext": "fastq.gz"}, tmp_path) == [
        tmp_path / "seqkit_head" / "head.fastq.gz",
    ]


def test_seqkit_fx2tab_exposes_galaxy_aligned_output_and_citation() -> None:
    info = shared_builtin_registry().object_info()["seqkit_fx2tab"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["tabular"]
    assert info["citation_dois"] == ["10.1371/journal.pone.0163962"]
    assert info["required_executables"] == ["seqkit"]
    assert info["required_conda_packages"] == ["seqkit"]


def test_seqkit_fx2tab_renders_rich_conversion_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("seqkit_fx2tab")

    assert node_class.render_command(
        {
            "input": "reads.fastq.gz",
            "input_ext": "fastqsanger.gz",
            "alphabet": True,
            "avg_qual": True,
            "base_percentages": ["A", "T"],
            "base_counts": ["A", "N"],
            "gc": True,
            "gc_skew": True,
            "header_line": True,
            "length": True,
            "name": True,
            "no_qual": True,
            "only_id": True,
            "seq_hash": True,
            "qual_ascii_base": 33,
            "output": "/work/seqkit_fx2tab",
        }
    ) == (
        "ln -sf reads.fastq.gz input.fastqsanger.gz && "
        "seqkit fx2tab input.fastqsanger.gz --alphabet --avg-qual -B A,T -C A,N --gc --gc-skew "
        "--header-line --length --name --no-qual --only-id --qual-ascii-base 33 --seq-hash "
        "> /work/seqkit_fx2tab/fx2tab.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "seqkit_fx2tab" / "fx2tab.tsv",
    ]


def test_seqkit_sort_exposes_galaxy_aligned_output_and_citation() -> None:
    info = shared_builtin_registry().object_info()["seqkit_sort"]

    assert info["output"] == ["FASTQ"]
    assert info["output_name"] == ["sorted_sequences"]
    assert info["citation_dois"] == ["10.1371/journal.pone.0163962"]
    assert info["required_executables"] == ["seqkit"]
    assert info["required_conda_packages"] == ["seqkit"]


def test_seqkit_sort_renders_sort_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("seqkit_sort")

    assert node_class.render_command(
        {
            "input": "reads.fastq.gz",
            "input_ext": "fastq.gz",
            "output_ext": "fastq.gz",
            "sort_by": "--by-seq",
            "reverse": True,
            "threads": 12,
            "output": "/work/seqkit_sort",
        }
    ) == (
        "ln -sf reads.fastq.gz input.fastq.gz && "
        "seqkit sort input.fastq.gz --reverse --by-seq -o /work/seqkit_sort/sorted.fastq.gz --threads 12"
    )
    assert node_class.PLAN_OUTPUTS({"output_ext": "fasta.gz"}, tmp_path) == [
        tmp_path / "seqkit_sort" / "sorted.fasta.gz",
    ]


def test_seqkit_locate_exposes_galaxy_aligned_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["seqkit_locate"]

    assert info["output"] == ["TSV", "BED", "GFF_GTF"]
    assert info["output_name"] == ["tabular", "bed", "gtf"]
    assert info["citation_dois"] == ["10.1371/journal.pone.0163962"]
    assert info["required_executables"] == ["seqkit"]
    assert info["required_conda_packages"] == ["seqkit"]


def test_seqkit_locate_renders_expression_bed_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("seqkit_locate")

    assert node_class.render_command(
        {
            "input": "genome.fasta.gz",
            "input_ext": "fasta.gz",
            "pattern_mode": "expression",
            "pattern": "A[TU]G",
            "use_regexp": True,
            "output_mode": "--bed",
            "circular": True,
            "hide_matched": True,
            "ignore_case": True,
            "max_mismatch": 1,
            "only_positive_strand": True,
            "id_ncbi": True,
            "seq_type": "dna",
            "threads": 8,
            "output": "/work/seqkit_locate",
        }
    ) == (
        "ln -sf genome.fasta.gz input.fasta.gz && "
        "seqkit locate --threads 8 --pattern 'A[TU]G' --use-regexp --bed --circular "
        "--hide-matched --ignore-case --max-mismatch 1 --only-positive-strand --id-ncbi "
        "--seq-type dna input.fasta.gz > /work/seqkit_locate/locate.bed"
    )
    assert node_class.PLAN_OUTPUTS({"output_mode": "--bed"}, tmp_path) == [
        tmp_path / "seqkit_locate" / "locate.bed",
    ]


def test_seqkit_locate_renders_pattern_file_gtf_command_without_incompatible_fmi(tmp_path: Path) -> None:
    node_class = _node_class("seqkit_locate")
    # seqkit refuses mismatches with degenerate motifs; the command below shows what is left out.
    assert "max_mismatch" in node_class.VALIDATE_INPUTS(
        {"input": "records.fasta", "pattern": "ACGR", "pattern_mode": "expression", "degenerate": True, "max_mismatch": 2}
    )

    command = node_class.render_command(
        {
            "input": "records.fasta",
            "input_ext": "fasta",
            "pattern_mode": "file",
            "pattern_file": "motifs.fasta",
            "output_mode": "--gtf",
            "degenerate": True,
            "max_mismatch": 2,
            "use_fmi": True,
            "non_greedy": True,
            "seq_type": "protein",
            "threads": 4,
            "output": "/work/seqkit_locate",
        }
    )

    assert command == (
        "ln -sf records.fasta input.fasta && "
        "seqkit locate --threads 4 --pattern-file motifs.fasta --gtf --degenerate "
        "--non-greedy --seq-type protein input.fasta > /work/seqkit_locate/locate.gtf"
    )
    assert "--max-mismatch" not in command
    assert "--use-fmi" not in command
    assert node_class.PLAN_OUTPUTS({"output_mode": "--gtf"}, tmp_path) == [
        tmp_path / "seqkit_locate" / "locate.gtf",
    ]


def test_seqkit_translate_exposes_galaxy_aligned_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["seqkit_translate"]

    assert info["output"] == ["FASTA", "FASTQ"]
    assert info["output_name"] == ["translated_fasta", "translated_fastq"]
    assert info["citation_dois"] == ["10.1371/journal.pone.0163962"]
    assert info["required_executables"] == ["seqkit"]
    assert info["required_conda_packages"] == ["seqkit"]


def test_seqkit_translate_renders_multiframe_unknown_codon_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("seqkit_translate")

    assert node_class.render_command(
        {
            "input": "cds.fasta.gz",
            "frame": ["2", "3"],
            "unknown_action": "translate",
            "allow_unknown_codon": True,
            "append_frame": True,
            "clean": True,
            "init_codon_as_M": True,
            "transl_table": "3",
            "output_ext": "fasta.gz",
            "output": "/work/seqkit_translate",
        }
    ) == [
        "seqkit",
        "translate",
        "cds.fasta.gz",
        "-o",
        "/work/seqkit_translate/translated.fasta.gz",
        "--allow-unknown-codon",
        "--append-frame",
        "--clean",
        "-f",
        "2,3",
        "--init-codon-as-M",
        "-T",
        "3",
    ]
    assert node_class.PLAN_OUTPUTS({"output_ext": "fasta.gz"}, tmp_path) == [
        tmp_path / "seqkit_translate" / "translated.fasta.gz",
    ]


def test_seqkit_translate_renders_trim_fastq_command_without_unknown_translation(tmp_path: Path) -> None:
    node_class = _node_class("seqkit_translate")

    command = node_class.render_command(
        {
            "input": "reads.fastq.gz",
            "unknown_action": "trimming",
            "trim": True,
            "allow_unknown_codon": True,
            "output_ext": "fastq.gz",
            "output": "/work/seqkit_translate",
        }
    )

    assert command == [
        "seqkit",
        "translate",
        "reads.fastq.gz",
        "-o",
        "/work/seqkit_translate/translated.fastq.gz",
        "--trim",
        "-f",
        "1",
        "-T",
        "1",
    ]
    assert "--allow-unknown-codon" not in command
    assert node_class.PLAN_OUTPUTS({"output_ext": "fastq.gz"}, tmp_path) == [
        tmp_path / "seqkit_translate" / "translated.fastq.gz",
    ]


def test_seqkit_split2_exposes_galaxy_aligned_directory_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["seqkit_split2"]

    assert info["output"] == ["DIRECTORY", "DIRECTORY"]
    assert info["output_name"] == ["split_files", "paired_split_files"]
    assert info["citation_dois"] == ["10.1371/journal.pone.0163962"]
    assert info["required_executables"] == ["seqkit"]
    assert info["required_conda_packages"] == ["seqkit"]


def test_seqkit_split2_renders_single_length_split_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("seqkit_split2")

    assert node_class.render_command(
        {
            "input_type": "single",
            "input_1": "hairpin.fa.gz",
            "input_1_ext": "fasta.gz",
            "split_selector": "by_length",
            "by_length": "50K",
            "threads": 6,
            "output": "/work/seqkit_split2",
        }
    ) == (
        "mkdir -p /work/seqkit_split2/split_files && "
        "ln -sf hairpin.fa.gz input.fasta.gz && "
        "seqkit split2 input.fasta.gz -l 50K -o seqkit_split2 "
        "-O /work/seqkit_split2/split_files -j 6"
    )
    assert node_class.PLAN_OUTPUTS({"input_type": "single"}, tmp_path) == [
        tmp_path / "seqkit_split2" / "split_files",
    ]


def test_seqkit_split2_renders_paired_part_split_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("seqkit_split2")

    assert node_class.render_command(
        {
            "input_type": "paired_collection",
            "input_1": "reads_1.fq.gz",
            "input_2": "reads_2.fq.gz",
            "input_1_ext": "fastqsanger.gz",
            "input_2_ext": "fastqsanger.gz",
            "split_selector": "by_part",
            "by_part": 2,
            "threads": 8,
            "output": "/work/seqkit_split2",
        }
    ) == (
        "mkdir -p /work/seqkit_split2/paired_split_files && "
        "ln -sf reads_1.fq.gz input_1.fastqsanger.gz && "
        "ln -sf reads_2.fq.gz input_2.fastqsanger.gz && "
        "seqkit split2 -1 input_1.fastqsanger.gz -2 input_2.fastqsanger.gz "
        "-p 2 --by-part-prefix 'seqkit_split2_R{read}_' -o seqkit_split2 "
        "-O /work/seqkit_split2/paired_split_files -j 8 && "
        "(find /work/seqkit_split2/paired_split_files/ -type f -name 'seqkit_split2_*.*' | "
        "while read -r file; do mv \"$file\" \"$(echo \"$file\" | "
        "sed -E 's/(seqkit_split2)_(R1|R2)_([0-9]+)(\\..+)/\\1_\\3_\\2\\4/' | "
        "sed -E 's/_R1/_forward/; s/_R2/_reverse/')\"; done)"
    )
    assert node_class.PLAN_OUTPUTS({"input_type": "paired_collection"}, tmp_path) == [
        tmp_path / "seqkit_split2" / "paired_split_files",
    ]
