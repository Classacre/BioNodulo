from __future__ import annotations

import asyncio
import json
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from bionodulo.core.paths import PYTHON_WITHOUT_WORKING_FOLDER, python_code_start
from bionodulo.nodes.builtin.ivar_family.adapter import NAMES_OF_NO_SAMPLE
from bionodulo.nodes.command_node import NodeConfigError, render_command_for_run
from bionodulo.nodes.scripts import script_path
from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.made_up_inputs import WritesWhatIsPlanned, as_the_engine_gives_them, made_up_inputs
from tests.test_node_value_injection import _shell, needs_shell


def test_artic_guppyplex_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["artic_guppyplex"]

    assert info["display_name"] == "ARTIC guppyplex"
    assert info["category"] == "sequence"
    assert info["description"] == "Filter Nanopore reads by read length and optionally quality with ARTIC guppyplex."
    assert info["input"]["required"]["reads"][0] == "FASTQ"
    assert info["input"]["optional"]["structure"][1]["default"] == "one_to_one"
    assert info["input"]["optional"]["structure"][1]["options"] == ["one_to_one", "one_to_many"]
    assert info["input"]["optional"]["input_ext"][1]["options"] == [
        "",
        "fastq",
        "fastq.gz",
        "fastqsanger",
        "fastqsanger.gz",
    ]
    assert info["input"]["optional"]["max_length"][1]["default"] == 700
    assert info["input"]["optional"]["min_length"][1]["default"] == 400
    assert info["input"]["optional"]["min_quality"][1]["default"] == 7
    assert info["output"] == ["FASTQ"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["artic", "bash", "gzip"]
    assert info["required_conda_packages"] == ["artic"]
    assert info["documentation_url"] == "https://artic.readthedocs.io/en/latest/"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/artic-network/fieldbioinformatics"]
    assert "ARTIC toolkit" in info["citation_text"]
    assert "guppyplex" in info["search_aliases"]


def test_artic_guppyplex_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("artic_guppyplex")

    assert node_class.render_command(
        {
            "reads": "sample reads.fastq.gz",
            "input_ext": "fastq.gz",
            "max_length": 800,
            "min_length": 300,
            "min_quality": 0,
            "output": "/work/artic_guppyplex",
        }
    ) == (
        "mkdir -p /work/artic_guppyplex/inputs && "
        "ln -s 'sample reads.fastq.gz' /work/artic_guppyplex/inputs/1.fastq.gz && "
        "artic guppyplex --min-length 300 --max-length 800 --skip-quality-check "
        "--directory /work/artic_guppyplex/inputs/ --output /work/artic_guppyplex/guppyplex_out.fastq && "
        "gzip /work/artic_guppyplex/guppyplex_out.fastq"
    )
    assert node_class.PLAN_OUTPUTS({"input_ext": "fastq.gz"}, tmp_path) == [
        tmp_path / "artic_guppyplex" / "guppyplex_out.fastq.gz",
    ]

    assert node_class.render_command(
        {
            "structure": "one_to_many",
            "reads": ["part A.fastq", "part B.fastq"],
            "input_ext": "fastq",
            "min_quality": 10,
            "output": "/work/artic_guppyplex",
        }
    ) == (
        "mkdir -p /work/artic_guppyplex/inputs && "
        "ln -s 'part A.fastq' /work/artic_guppyplex/inputs/0.fastq && "
        "ln -s 'part B.fastq' /work/artic_guppyplex/inputs/1.fastq && "
        "artic guppyplex --min-length 400 --max-length 700 --quality 10 "
        "--directory /work/artic_guppyplex/inputs/ --output /work/artic_guppyplex/guppyplex_out.fastq"
    )
    assert node_class.PLAN_OUTPUTS({"input_ext": "fastq"}, tmp_path) == [
        tmp_path / "artic_guppyplex" / "guppyplex_out.fastq",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "reads is required"
    assert node_class.VALIDATE_INPUTS({"reads": "reads.fastq", "structure": "bad"}) == (
        "structure must be one of: one_to_one, one_to_many"
    )
    assert node_class.VALIDATE_INPUTS({"reads": "reads.fastq", "input_ext": "bad"}) == (
        "input_ext must be one of: fastq, fastq.gz, fastqsanger, fastqsanger.gz"
    )
    assert node_class.VALIDATE_INPUTS({"reads": "reads.fastq", "min_length": 0}) == (
        "min_length must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"reads": "reads.fastq", "max_length": 0}) == (
        "max_length must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"reads": "reads.fastq", "min_quality": -1}) == (
        "min_quality must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"reads": "reads.fastq", "min_length": 800, "max_length": 700}) == (
        "max_length must be greater than or equal to min_length"
    )
    assert node_class.VALIDATE_INPUTS({"reads": "reads.fastq"}) is True


def test_artic_minion_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["artic_minion"]

    assert info["display_name"] == "ARTIC minion"
    assert info["category"] == "variant"
    assert info["description"] == (
        "Build consensus sequences and call variants from amplicon-based Nanopore reads with ARTIC minion."
    )
    assert info["input"]["required"]["read_file"][0] == "FASTQ"
    assert info["input"]["optional"]["fetch"][1]["default"] == "yes"
    assert info["input"]["optional"]["fetch"][1]["options"] == ["yes", "no"]
    assert info["input"]["optional"]["model_source"][1]["options"] == ["built-in", "datatable", "history"]
    assert info["input"]["optional"]["select_built_in"][1]["options"] == [
        "r941_prom_sup_g5014",
        "r941_prom_hac_g360+g422",
    ]
    assert info["input"]["optional"]["primer_scheme_source_selector"][1]["options"] == [
        "tool_data_table",
        "history",
    ]
    assert info["input"]["optional"]["reference_source_selector"][1]["options"] == ["cached", "history"]
    assert info["output"] == ["BAM", "TSV", "VCF_GZ", "VCF_GZ", "VCF_GZ", "FASTA", "TSV", "TXT"]
    assert info["output_name"] == [
        "alignment_trimmed",
        "alignment_report",
        "variants_merged_vcf",
        "variants_fail_vcf",
        "variants_pass_vcf",
        "consensus_fasta",
        "coverage_mask",
        "analysis_log",
    ]
    assert info["required_executables"] == ["artic", "run_clair3.sh", "samtools", "bgzip", "python", "tar"]
    assert info["required_conda_packages"] == ["artic"]
    assert info["documentation_url"] == "https://artic.readthedocs.io/en/latest/"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/artic-network/fieldbioinformatics"]
    assert "ARTIC toolkit" in info["citation_text"]
    assert "Clair3" in info["search_aliases"]


def _csv_to_tsv(node_class: Any) -> str:
    """How artic_minion starts Python for the report conversion, with the step folder off the module path."""
    return shlex.join(python_code_start(node_class.CSV_TO_TSV))


def test_artic_minion_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("artic_minion")

    assert node_class.render_command(
        {
            "read_file": "reads.fastq.gz",
            "sample_name": "sample01",
            "fetch": "yes",
            "scheme_name": "artic-inrb-mpox",
            "scheme_version": "v1.0.0",
            "scheme_length": 400,
            "model_source": "built-in",
            "select_built_in": "r941_prom_hac_g360+g422",
            "min_depth": 10,
            "min_mapq": 30,
            "primer_match_threshold": 40,
            "normalise": 250,
            "align_consensus": True,
            "linearise_fasta": True,
            "allow_mismatched_primers": True,
            "output": "/work/artic_minion",
        }
    ) == (
        "ln -s $(dirname $(which run_clair3.sh))/models/r941_prom_hac_g360+g422 clair3_model && "
        "artic minion --read-file reads.fastq.gz --threads 1 "
        "--scheme-name artic-inrb-mpox --scheme-version v1.0.0 --scheme-length 400 "
        "--model-dir . --model clair3_model --min-depth 10 --min-mapq 30 --primer-match-threshold 40 "
        "--align-consensus --linearise-fasta --allow-mismatched-primers --normalise 250 "
        "sample01 && bgzip -f sample01.fail.vcf && "
        f"PYTHONSAFEPATH=1 {_csv_to_tsv(node_class)} < sample01.alignreport.csv > sample01.alignreport.tsv"
    )
    assert node_class.RUN_IN_NODE_OUTPUT_DIR is True
    assert node_class.PLAN_OUTPUTS({"sample_name": "sample01"}, tmp_path) == [
        tmp_path / "artic_minion" / "sample01.primertrimmed.rg.sorted.bam",
        tmp_path / "artic_minion" / "sample01.alignreport.tsv",
        tmp_path / "artic_minion" / "sample01.merged.vcf.gz",
        tmp_path / "artic_minion" / "sample01.fail.vcf.gz",
        tmp_path / "artic_minion" / "sample01.pass.vcf.gz",
        tmp_path / "artic_minion" / "sample01.consensus.fasta",
        tmp_path / "artic_minion" / "sample01.coverage_mask.txt",
        tmp_path / "artic_minion" / "sample01.minion.log.txt",
    ]

    assert node_class.render_command(
        {
            "read_file": "reads sample.fastq.gz",
            "sample_name": "sample02",
            "fetch": "no",
            "primer_scheme_source_selector": "history",
            "bed": "primers.bed",
            "reference_source_selector": "history",
            "reference": "reference.fasta",
            "model_source": "history",
            "model": "clair3 model.tar.gz",
            "normalise": 0,
            "output": "/work/artic_minion",
        }
    ) == (
        "OUTNAME=$(tar -tf 'clair3 model.tar.gz' | head -1 | cut -f1 -d/) && "
        "tar -xf 'clair3 model.tar.gz' && mv $OUTNAME clair3_model && "
        "ln -s primers.bed primer.bed && ln -s reference.fasta reference.fasta && samtools faidx reference.fasta && "
        "artic minion --read-file 'reads sample.fastq.gz' --threads 1 "
        "--bed primer.bed --ref reference.fasta --model-dir . --model clair3_model "
        "--min-depth 20 --min-mapq 20 --primer-match-threshold 35 --normalise 0 sample02 && "
        "bgzip -f sample02.fail.vcf && "
        f"PYTHONSAFEPATH=1 {_csv_to_tsv(node_class)} < sample02.alignreport.csv > sample02.alignreport.tsv"
    )

    assert node_class.VALIDATE_INPUTS({}) == "read_file is required"
    assert node_class.VALIDATE_INPUTS({"read_file": "reads.fastq.gz", "fetch": "bad"}) == (
        "fetch must be one of: yes, no"
    )
    assert node_class.VALIDATE_INPUTS({"read_file": "reads.fastq.gz", "fetch": "yes"}) == (
        "scheme_name is required when fetch is yes"
    )
    assert node_class.VALIDATE_INPUTS(
        {"read_file": "reads.fastq.gz", "fetch": "yes", "scheme_name": "scheme"}
    ) == "scheme_version is required when fetch is yes"
    assert node_class.VALIDATE_INPUTS({"read_file": "reads.fastq.gz", "fetch": "no"}) == (
        "bed is required when fetch is no"
    )
    assert node_class.VALIDATE_INPUTS(
        {"read_file": "reads.fastq.gz", "fetch": "no", "bed": "primers.bed"}
    ) == "reference is required when fetch is no"
    assert node_class.VALIDATE_INPUTS(
        {
            "read_file": "reads.fastq.gz",
            "fetch": "yes",
            "scheme_name": "scheme",
            "scheme_version": "v1",
            "model_source": "datatable",
            "model": "rerio-model",
            "model_data_source": "rerio",
        }
    ) == "ont_license_agree is required for Rerio models"
    assert node_class.VALIDATE_INPUTS(
        {
            "read_file": "reads.fastq.gz",
            "fetch": "yes",
            "scheme_name": "scheme",
            "scheme_version": "v1",
            "normalise": -1,
        }
    ) == "normalise must be greater than or equal to 0"
    assert (
        node_class.VALIDATE_INPUTS(
            {"read_file": "reads.fastq.gz", "fetch": "yes", "scheme_name": "scheme", "scheme_version": "v1"}
        )
        is True
    )


def test_artic_minion_turns_the_comma_separated_report_into_a_table(tmp_path: Path) -> None:
    report = 'chrom,QueryName,CoverageAmplicon\r\nMN908947.3,"read,1",2\r\n'
    start = python_code_start(_node_class("artic_minion").CSV_TO_TSV)
    assert start[3].startswith(PYTHON_WITHOUT_WORKING_FOLDER)
    # artic minion fills the folder the step runs in, so a file named csv.py can lie beside the report.
    (tmp_path / "csv.py").write_text("raise SystemExit('the planted module ran')\n", encoding="utf-8")

    ran = subprocess.run(
        [sys.executable, *start[1:]], cwd=tmp_path,
        input=report.encode(), capture_output=True, timeout=60, check=True,
    )

    assert ran.stdout.decode().splitlines() == ["chrom\tQueryName\tCoverageAmplicon", "MN908947.3\tread,1\t2"]


def test_artic_minion_without_the_guard_would_import_the_planted_module(tmp_path: Path) -> None:
    """The control for the case above: the plain start imports csv.py from the folder it runs in."""
    code = _node_class("artic_minion").CSV_TO_TSV
    (tmp_path / "csv.py").write_text("raise SystemExit('the planted module ran')\n", encoding="utf-8")

    ran = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, input=b"a,b\n", capture_output=True, timeout=60)

    assert ran.returncode != 0 and b"the planted module ran" in ran.stderr


def test_lofreq_call_renders_configured_variant_call_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("lofreq_call")

    assert node_class.render_command(
        {
            "reads": "reads.bam",
            "reference": "ref.fa",
            "bed": "targets.bed",
            "variant_types": "--call-indels",
            "threads": 4,
            "min_cov": 5,
            "max_depth": 100000,
            "use_orphan": True,
            "min_bq": 10,
            "min_alt_bq": 12,
            "def_alt_bq": 20,
            "alnquals_to_use": "-A",
            "extended_baq": "-e",
            "min_mq": 20,
            "max_mq": 60,
            "src_qual": True,
            "ign_vcf": ["known.vcf.gz", "panel.vcf"],
            "def_nm_q": -1,
            "min_jq": 5,
            "min_alt_jq": 7,
            "def_alt_jq": 9,
            "sig": 0.01,
            "bonf": "dynamic",
            "no_default_filter": True,
            "output": "/work/lofreq",
        }
    ) == [
        "ln",
        "-sf",
        "ref.fa",
        "/work/lofreq/ref.fa",
        "&&",
        "ln",
        "-sf",
        "reads.bam",
        "/work/lofreq/reads.bam",
        "&&",
        "samtools",
        "faidx",
        "/work/lofreq/ref.fa",
        "&&",
        "samtools",
        "index",
        "/work/lofreq/reads.bam",
        "&&",
        "lofreq",
        "call-parallel",
        "--pp-threads",
        "4",
        "--verbose",
        "--ref",
        "/work/lofreq/ref.fa",
        "--out",
        "/work/lofreq/variants.vcf",
        "--call-indels",
        "--bed",
        "targets.bed",
        "--min-cov",
        "5",
        "--max-depth",
        "100000",
        "--use-orphan",
        "--min-bq",
        "10",
        "--min-alt-bq",
        "12",
        "--def-alt-bq",
        "20",
        "-A",
        "-e",
        "--min-mq",
        "20",
        "--max-mq",
        "60",
        "--src-qual",
        "--ign-vcf",
        "known.vcf.gz,panel.vcf",
        "--def-nm-q",
        "-1",
        "--min-jq",
        "5",
        "--min-alt-jq",
        "7",
        "--def-alt-jq",
        "9",
        "--sig",
        "0.01",
        "--bonf",
        "dynamic",
        "--no-default-filter",
        "/work/lofreq/reads.bam",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "lofreq_call" / "variants.vcf"]


def test_lofreq_alnqual_renders_alignment_quality_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("lofreq_alnqual")
    info = shared_builtin_registry().object_info()["lofreq_alnqual"]

    assert info["output"] == ["BAM"]
    assert info["output_name"] == ["reads_with_alignment_qualities"]
    assert info["input"]["optional"]["extended_baq"][1]["displayOptions"] == {
        "show": {"alnquals_to_use": ["", "-A"]},
    }
    assert node_class.render_command(
        {
            "reads": "reads.bam",
            "reference": "ref.fa",
            "alnquals_to_use": "",
            "extended_baq": True,
            "recompute_all": False,
            "output": "/work/lofreq_alnqual",
        }
    ) == [
        "lofreq",
        "alnqual",
        "-b",
        "reads.bam",
        "ref.fa",
    ]
    assert node_class.render_command(
        {
            "reads": "reads.bam",
            "reference": "ref.fa",
            "alnquals_to_use": "-B",
            "recompute_all": True,
            "output": "/work/lofreq_alnqual",
        }
    ) == [
        "lofreq",
        "alnqual",
        "-b",
        "-B",
        "-r",
        "reads.bam",
        "ref.fa",
    ]
    assert node_class.render_command(
        {
            "reads": "reads.bam",
            "reference": "ref.fa",
            "alnquals_to_use": "-B",
            "extended_baq": False,
            "output": "/work/lofreq_alnqual",
        }
    ) == [
        "lofreq",
        "alnqual",
        "-b",
        "-B",
        "reads.bam",
        "ref.fa",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "lofreq_alnqual" / "alnqual.bam"]


def test_lofreq_indelqual_renders_uniform_and_dindel_commands_and_output(tmp_path: Path) -> None:
    node_class = _node_class("lofreq_indelqual")
    info = shared_builtin_registry().object_info()["lofreq_indelqual"]

    assert info["output"] == ["BAM"]
    assert info["output_name"] == ["reads_with_indel_qualities"]
    assert "10.1093/nar/gks918" in info["citation_dois"]
    assert "10.1101/gr.112326.110" in info["citation_dois"]
    assert node_class.render_command(
        {
            "reads": "reads.bam",
            "strategy": "uniform",
            "insertions": 20,
            "deletions": 30,
            "output": "/work/lofreq_indelqual",
        }
    ) == [
        "lofreq",
        "indelqual",
        "--uniform",
        "20,30",
        "-o",
        "/work/lofreq_indelqual/indelqual.bam",
        "reads.bam",
    ]
    assert node_class.render_command(
        {
            "reads": "reads.bam",
            "strategy": "uniform",
            "insertions": 20,
            "deletions": "",
            "output": "/work/lofreq_indelqual",
        }
    ) == [
        "lofreq",
        "indelqual",
        "--uniform",
        "20",
        "-o",
        "/work/lofreq_indelqual/indelqual.bam",
        "reads.bam",
    ]
    assert node_class.render_command(
        {
            "reads": "reads.bam",
            "strategy": "dindel",
            "reference": "ref.fa",
            "output": "/work/lofreq_indelqual",
        }
    ) == [
        "lofreq",
        "indelqual",
        "--dindel",
        "--ref",
        "ref.fa",
        "-o",
        "/work/lofreq_indelqual/indelqual.bam",
        "reads.bam",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "lofreq_indelqual" / "indelqual.bam"]


def test_lofreq_filter_renders_quality_coverage_af_and_strand_bias_filters(tmp_path: Path) -> None:
    node_class = _node_class("lofreq_filter")
    info = shared_builtin_registry().object_info()["lofreq_filter"]

    assert info["output"] == ["VCF"]
    assert info["output_name"] == ["filtered_variants"]
    assert "10.1093/nar/gks918" in info["citation_dois"]
    assert info["input"]["optional"]["snvqual_thresh"][1]["displayOptions"] == {
        "show": {"snvqual_filter": ["min-phred"]},
    }
    assert info["input"]["optional"]["indelqual_alpha"][1]["displayOptions"] == {
        "show": {"indelqual_filter": ["mtc"]},
    }
    assert node_class.render_command(
        {
            "invcf": "calls.vcf",
            "keep_only": "",
            "snvqual_filter": "min-phred",
            "snvqual_thresh": 38,
            "indelqual_filter": "min-phred",
            "indelqual_thresh": 20,
            "cov_min": 12,
            "cov_max": 300,
            "af_min": 0.02,
            "af_max": 0.7,
            "strand_bias": "mtc",
            "sb_mtc": "fdr",
            "sb_alpha": 0.001,
            "sb_compound": False,
            "sb_indels": True,
            "flag_or_drop": "--print-all",
            "output": "/work/lofreq_filter",
        }
    ) == [
        "lofreq",
        "filter",
        "-i",
        "calls.vcf",
        "--no-defaults",
        "--verbose",
        "--print-all",
        "-Q",
        "38",
        "-K",
        "20",
        "-v",
        "12",
        "-V",
        "300",
        "-a",
        "0.02",
        "-A",
        "0.7",
        "-b",
        "fdr",
        "-c",
        "0.001",
        "--sb-no-compound",
        "--sb-incl-indels",
        "-o",
        "/work/lofreq_filter/filtered.vcf",
    ]
    assert node_class.render_command(
        {
            "invcf": "calls.vcf",
            "keep_only": "--only-snvs",
            "snvqual_filter": "mtc",
            "snvqual_mtc": "bonf",
            "snvqual_alpha": 0.01,
            "snvqual_ntests": 66,
            "cov_min": 0,
            "cov_max": 0,
            "af_min": 0.05,
            "af_max": 1,
            "strand_bias": "no",
            "output": "/work/lofreq_filter",
        }
    ) == [
        "lofreq",
        "filter",
        "-i",
        "calls.vcf",
        "--no-defaults",
        "--verbose",
        "--only-snvs",
        "-q",
        "bonf",
        "-r",
        "0.01",
        "-s",
        "66",
        "-v",
        "0",
        "-V",
        "0",
        "-a",
        "0.05",
        "-A",
        "1",
        "-o",
        "/work/lofreq_filter/filtered.vcf",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "lofreq_filter" / "filtered.vcf"]


def test_lofreq_viterbi_renders_realignment_sort_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("lofreq_viterbi")
    info = shared_builtin_registry().object_info()["lofreq_viterbi"]

    assert info["output"] == ["BAM"]
    assert info["output_name"] == ["realigned_reads"]
    assert "10.1093/nar/gks918" in info["citation_dois"]
    assert info["input"]["optional"]["defqual"][1]["displayOptions"] == {
        "show": {"replace_bq2": ["fixed"]},
    }
    assert node_class.render_command(
        {
            "reads": "reads.bam",
            "reference": "ref.fa",
            "keepflags": True,
            "replace_bq2": "fixed",
            "defqual": 17,
            "threads": 8,
            "output": "/work/lofreq_viterbi",
        }
    ) == [
        "lofreq",
        "viterbi",
        "--ref",
        "ref.fa",
        "--keepflags",
        "--defqual",
        "17",
        "--out",
        "/work/lofreq_viterbi/tmp.bam",
        "reads.bam",
        "&&",
        "samtools",
        "sort",
        "--no-PG",
        "-T",
        "/work/lofreq_viterbi/sort",
        "-@",
        "8",
        "-O",
        "BAM",
        "-o",
        "/work/lofreq_viterbi/realigned.bam",
        "/work/lofreq_viterbi/tmp.bam",
    ]
    assert node_class.render_command(
        {
            "reads": "reads.bam",
            "reference": "ref.fa",
            "replace_bq2": "dynamic",
            "output": "/work/lofreq_viterbi",
        }
    ) == [
        "lofreq",
        "viterbi",
        "--ref",
        "ref.fa",
        "--defqual",
        "-1",
        "--out",
        "/work/lofreq_viterbi/tmp.bam",
        "reads.bam",
        "&&",
        "samtools",
        "sort",
        "--no-PG",
        "-T",
        "/work/lofreq_viterbi/sort",
        "-@",
        "1",
        "-O",
        "BAM",
        "-o",
        "/work/lofreq_viterbi/realigned.bam",
        "/work/lofreq_viterbi/tmp.bam",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "lofreq_viterbi" / "realigned.bam"]


def test_ivar_trim_renders_primer_trim_pipeline_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ivar_trim")
    info = shared_builtin_registry().object_info()["ivar_trim"]

    assert info["output"] == ["BAM"]
    assert info["output_name"] == ["trimmed_bam"]
    assert "10.1186/s13059-018-1618-7" in info["citation_dois"]
    assert info["input"]["optional"]["amplicon_info"][1]["displayOptions"] == {
        "show": {"amplicon_mode": ["provided"]},
    }
    assert info["input"]["optional"]["min_len"][1]["displayOptions"] == {
        "show": {"trimmed_length_filter": ["custom"]},
    }
    assert node_class.render_command(
        {
            "input_bam": "aligned.sorted.bam",
            "input_bed": "primers.bed",
            "amplicon_mode": "provided",
            "amplicon_info": "pairs.tsv",
            "primer_pos_wiggle": 3,
            "include_reads_without_primers": True,
            "trimmed_length_filter": "custom",
            "min_len": 45,
            "min_qual": 25,
            "window_width": 6,
            "threads": 8,
            "output": "/work/ivar_trim",
        }
    ) == [
        "scheme-convert",
        "--to",
        "bed",
        "--bed-type",
        "ivar",
        "-o",
        "/work/ivar_trim/ivar.bed",
        "primers.bed",
        "&&",
        "scheme-convert",
        "-a",
        "pairs.tsv",
        "--to",
        "amplicon-info",
        "-r",
        "outer",
        "-o",
        "/work/ivar_trim/amplicon_info.tsv",
        "/work/ivar_trim/ivar.bed",
        "&&",
        "ivar",
        "trim",
        "-i",
        "aligned.sorted.bam",
        "-b",
        "/work/ivar_trim/ivar.bed",
        "-f",
        "/work/ivar_trim/amplicon_info.tsv",
        "-x",
        "3",
        "-e",
        "-m",
        "45",
        "-q",
        "25",
        "-s",
        "6",
        "|",
        "samtools",
        "sort",
        "-@",
        "8",
        "-T",
        "/work/ivar_trim/sort",
        "-o",
        "/work/ivar_trim/aligned.sorted.trimmed.sorted.bam",
        "-",
    ]

    computed_cmd = node_class.render_command(
        {
            "input_bam": "aligned.sorted.bam",
            "input_bed": "primers.bed",
            "amplicon_mode": "computed",
            "trimmed_length_filter": "auto",
            "output": "/work/ivar_trim",
        }
    )
    assert "-a" not in computed_cmd
    assert "-f" in computed_cmd
    assert "-1" in computed_cmd

    no_filter_cmd = node_class.render_command(
        {
            "input_bam": "aligned.sorted.bam",
            "input_bed": "primers.bed",
            "amplicon_mode": "none",
            "trimmed_length_filter": "off",
            "output": "/work/ivar_trim",
        }
    )
    assert "amplicon-info" not in no_filter_cmd
    assert "-f" not in no_filter_cmd
    assert no_filter_cmd[no_filter_cmd.index("-m") + 1] == "0"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "ivar_trim" / "trimmed.sorted.bam"]


def test_freyja_variants_renders_variant_and_depth_command_outputs(tmp_path: Path) -> None:
    node_class = _node_class("freyja_variants")
    info = shared_builtin_registry().object_info()["freyja_variants"]

    assert info["output"] == ["TSV", "TSV"]
    assert info["output_name"] == ["variants", "depths"]
    assert "10.1038/s41586-022-05049-6" in info["citation_dois"]
    assert node_class.render_command(
        {
            "bam_file": "aligned.bam",
            "ref_file": "NC_045512_Hu-1.fasta",
            "output": "/work/freyja_variants",
        }
    ) == [
        "freyja",
        "variants",
        "aligned.bam",
        "--variants",
        "/work/freyja_variants/variants.tsv",
        "--depths",
        "/work/freyja_variants/depths.tsv",
        "--ref",
        "NC_045512_Hu-1.fasta",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "freyja_variants" / "variants.tsv",
        tmp_path / "freyja_variants" / "depths.tsv",
    ]


def test_freyja_demix_renders_lineage_abundance_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("freyja_demix")
    info = shared_builtin_registry().object_info()["freyja_demix"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["abundances"]
    assert "10.1038/s41586-022-05049-6" in info["citation_dois"]
    assert info["input"]["optional"]["usher_barcodes"][1]["displayOptions"] == {
        "show": {"barcodes_source": ["custom"]},
    }
    assert node_class.render_command(
        {
            "variants_in": "variants.tsv",
            "depth_file": "depths.tsv",
            "sample_name_source": "manual",
            "sample_name": "Sample One",
            "barcodes_source": "custom",
            "usher_barcodes": "barcodes.csv",
            "meta": "lineage_meta.json",
            "eps": 0.0001,
            "confirmedonly": True,
            "wgisaid": False,
            "depth_cutoff": 20,
            "output": "/work/freyja_demix",
        }
    ) == [
        "ln",
        "-sf",
        "barcodes.csv",
        "/work/freyja_demix/usher_barcodes.csv",
        "&&",
        "ln",
        "-sf",
        "variants.tsv",
        "/work/freyja_demix/Sample_One.tsv",
        "&&",
        "freyja",
        "demix",
        "/work/freyja_demix/Sample_One.tsv",
        "depths.tsv",
        "--eps",
        "0.0001",
        "--meta",
        "lineage_meta.json",
        "--confirmedonly",
        "--barcodes",
        "/work/freyja_demix/usher_barcodes.csv",
        "--covcut",
        "20",
        "--output",
        "/work/freyja_demix/abundances_raw.tsv",
        "&&",
        "sed",
        "1s/\\t.*/\\tSample One/",
        "/work/freyja_demix/abundances_raw.tsv",
        ">",
        "/work/freyja_demix/abundances.tsv",
    ]

    auto_cmd = node_class.render_command(
        {
            "variants_in": "/inputs/wastewater-sample.vcf",
            "depth_file": "depths.tsv",
            "barcodes_source": "repo",
            "output": "/work/freyja_demix",
        }
    )
    assert "/work/freyja_demix/wastewater-sample.vcf" in auto_cmd
    assert "--barcodes" not in auto_cmd
    refused = node_class.VALIDATE_INPUTS({"wgisaid": True})
    assert refused == "wgisaid: freyja demix 2.0.1 has no --wgisaid option; switch it off"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "freyja_demix" / "abundances.tsv"]


def test_freyja_boot_renders_bootstrap_command_and_optional_plots(tmp_path: Path) -> None:
    node_class = _node_class("freyja_boot")
    info = shared_builtin_registry().object_info()["freyja_boot"]

    assert info["output"] == ["CSV", "CSV", "PDF", "PDF"]
    assert info["output_name"] == [
        "boot_lineages",
        "boot_summarized",
        "boot_lineages_plot",
        "boot_summarized_plot",
    ]
    assert "10.1038/s41586-022-05049-6" in info["citation_dois"]
    assert info["input"]["optional"]["usher_barcodes"][1]["displayOptions"] == {
        "show": {"barcodes_source": ["custom"]},
    }
    assert node_class.render_command(
        {
            "variants_file": "variants.tsv",
            "depth_file": "depths.tsv",
            "barcodes_source": "custom",
            "usher_barcodes": "barcodes.csv",
            "meta": "lineage_meta.json",
            "eps": 0.0001,
            "confirmedonly": True,
            "pathogen": "SARS-CoV-2",
            "threads": 8,
            "nb": 100,
            "boxplot_pdf": True,
            "output": "/work/freyja_boot",
        }
    ) == [
        "ln",
        "-sf",
        "barcodes.csv",
        "/work/freyja_boot/usher_barcodes.csv",
        "&&",
        "freyja",
        "boot",
        "variants.tsv",
        "depths.tsv",
        "--eps",
        "0.0001",
        "--meta",
        "lineage_meta.json",
        "--confirmedonly",
        "--pathogen",
        "SARS-CoV-2",
        "--nt",
        "8",
        "--nb",
        "100",
        "--output_base",
        "/work/freyja_boot/boot_output",
        "--barcodes",
        "/work/freyja_boot/usher_barcodes.csv",
        "--boxplot",
        "pdf",
    ]

    assert node_class.PLAN_OUTPUTS({"boxplot_pdf": True}, tmp_path) == [
        tmp_path / "freyja_boot" / "boot_output_lineages.csv",
        tmp_path / "freyja_boot" / "boot_output_summarized.csv",
        tmp_path / "freyja_boot" / "boot_output_lineages.pdf",
        tmp_path / "freyja_boot" / "boot_output_summarized.pdf",
    ]
    assert node_class.PLAN_OUTPUTS({"boxplot_pdf": False}, tmp_path) == [
        tmp_path / "freyja_boot" / "boot_output_lineages.csv",
        tmp_path / "freyja_boot" / "boot_output_summarized.csv",
    ]


def test_freyja_aggregate_plot_renders_aggregate_dashboard_and_plot_outputs(tmp_path: Path) -> None:
    node_class = _node_class("freyja_aggregate_plot")
    info = shared_builtin_registry().object_info()["freyja_aggregate_plot"]

    assert info["output"] == ["TSV", "HTML_REPORT", "PDF"]
    assert info["output_name"] == ["aggregated", "abundances_dashboard", "abundances_plot"]
    assert "10.1038/s41586-022-05049-6" in info["citation_dois"]
    assert node_class.render_command(
        {
            "aggregation_mode": "aggregate",
            "demix_file": ["sample A.tsv", "sample_B.tsv"],
            "plot_format": "plot_and_dash",
            "csv_meta": "metadata.csv",
            "plot_title": "Local WW Dashboard",
            "plot_intro": "Variant surveillance",
            "lineages": True,
            "mincov": 75,
            "interval": "D",
            "output": "/work/freyja_aggregate_plot",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/freyja_aggregate_plot/demix_outputs",
        "&&",
        "ln",
        "-sf",
        "sample A.tsv",
        "/work/freyja_aggregate_plot/demix_outputs/1_sample_A.tsv",
        "&&",
        "ln",
        "-sf",
        "sample_B.tsv",
        "/work/freyja_aggregate_plot/demix_outputs/2_sample_B.tsv",
        "&&",
        "freyja",
        "aggregate",
        "/work/freyja_aggregate_plot/demix_outputs/",
        "--output",
        "/work/freyja_aggregate_plot/aggregated.tsv",
        "&&",
        "printf",
        "%s",
        "Local WW Dashboard",
        ">",
        "/work/freyja_aggregate_plot/plot_title.txt",
        "&&",
        "printf",
        "%s",
        "Variant surveillance",
        ">",
        "/work/freyja_aggregate_plot/plot_intro.txt",
        "&&",
        "freyja",
        "dash",
        "--mincov",
        "75",
        "/work/freyja_aggregate_plot/aggregated.tsv",
        "metadata.csv",
        "/work/freyja_aggregate_plot/plot_title.txt",
        "/work/freyja_aggregate_plot/plot_intro.txt",
        "--output",
        "/work/freyja_aggregate_plot/abundances_dashboard.html",
        "&&",
        "freyja",
        "plot",
        "--lineages",
        "--mincov",
        "75",
        "/work/freyja_aggregate_plot/aggregated.tsv",
        "--output",
        "/work/freyja_aggregate_plot/abundances_plot.pdf",
        "--times",
        "metadata.csv",
        "--interval",
        "D",
        "--windowsize",
        "70",
    ]

    provided_cmd = node_class.render_command(
        {
            "aggregation_mode": "provided",
            "tsv_aggregated": "already_aggregated.tsv",
            "plot_format": "plot",
            "lineages": False,
            "mincov": 60,
            "metadata_mode": "none",
            "output": "/work/freyja_aggregate_plot",
        }
    )
    assert "aggregate" not in provided_cmd
    assert "already_aggregated.tsv" in provided_cmd
    assert "--times" not in provided_cmd

    assert node_class.PLAN_OUTPUTS({"aggregation_mode": "aggregate", "plot_format": "plot_and_dash"}, tmp_path) == [
        tmp_path / "freyja_aggregate_plot" / "aggregated.tsv",
        tmp_path / "freyja_aggregate_plot" / "abundances_dashboard.html",
        tmp_path / "freyja_aggregate_plot" / "abundances_plot.pdf",
    ]
    assert node_class.PLAN_OUTPUTS({"aggregation_mode": "provided", "plot_format": "dash"}, tmp_path) == [
        tmp_path / "freyja_aggregate_plot" / "abundances_dashboard.html",
    ]


def test_ivar_variants_renders_mpileup_pipeline_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("ivar_variants")

    assert node_class.render_command(
        {
            "input_bam": "sorted.bam",
            "ref": "ref.fa",
            "min_qual": 25,
            "min_freq": 0.1,
            "output_format": "tabular_and_vcf",
            "gtf": "genes.gff",
            "pass_only": True,
            "output": "/work/ivar",
        }
    ) == [
        "set",
        "-o",
        "pipefail",
        "&&",
        "samtools",
        "mpileup",
        "-A",
        "-d",
        "0",
        "--reference",
        "ref.fa",
        "-B",
        "-Q",
        "0",
        "sorted.bam",
        "|",
        "ivar",
        "variants",
        "-p",
        "/work/ivar/variants",
        "-q",
        "25",
        "-t",
        "0.1",
        "-r",
        "ref.fa",
        "-g",
        "genes.gff",
        "&&",
        "python",
        str(script_path("ivar_variants_to_vcf.py")),
        "--pass_only",
        "/work/ivar/variants.tsv",
        "/work/ivar/variants.vcf",
    ]

    assert node_class.PLAN_OUTPUTS({"output_format": "tabular_and_vcf"}, tmp_path) == [
        tmp_path / "ivar_variants" / "variants.tsv",
        tmp_path / "ivar_variants" / "variants.vcf",
    ]


def _demix_table(path: Path, header: str) -> str:
    """A table as freyja demix 2.0.1 writes it; the column header is the sample."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"\t{header}\nsummarized\t[('Omicron', 1.0)]\nresid\t10.0\ncoverage\t99.0\n", encoding="utf-8")
    return path.as_posix()


def _aggregated(tmp_path: Path, *headers: str, **settings: Any) -> list[Any]:
    """The commands Freyja Aggregate starts for one demix table per header."""
    tables = [_demix_table(tmp_path / f"demix_{number}" / "abundances.tsv", name) for number, name in enumerate(headers)]
    context = _Starts(tmp_path / "step")
    inputs = {"aggregation_mode": "aggregate", "plot_format": "none", "demix_file": tables, **settings}
    asyncio.run(_node_class("freyja_aggregate_plot")().run(context=context, **inputs))
    return context.commands


class _Starts:
    """The context of a step that notes each command and leaves the table freyja aggregate would write."""

    def __init__(self, node_dir: Path) -> None:
        self.node_dir, self.commands = node_dir, []

    async def run_command(self, cmd: Any, **_kwargs: Any) -> dict[str, Any]:
        self.commands.append(cmd)
        (self.node_dir / "freyja_aggregate_plot" / "aggregated.tsv").write_text("made up\n", encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}


def test_freyja_aggregate_takes_samples_with_names_of_their_own(tmp_path: Path) -> None:
    (command,) = _aggregated(tmp_path, "Site A", "Site B", "variants.tsv")
    assert "freyja aggregate" in command


@pytest.mark.parametrize(
    ("headers", "repeated"),
    [
        (("variants.tsv", "Site B", "variants.tsv"), "'variants.tsv' in "),
        # Freyja keeps what stands behind the last slash.
        (("/runs/1/variants.tsv", "/runs/2/variants.tsv"), "'variants.tsv' in "),
        (('"Site A"', "Site A"), "'Site A' in "),
    ],
)
def test_freyja_aggregate_stops_before_the_call_when_two_tables_name_one_sample(
    tmp_path: Path, headers: tuple[str, ...], repeated: str
) -> None:
    """Freyja reads the folder in any order and names a row after the column header, so nobody could tell the rows apart."""
    with pytest.raises(NodeConfigError) as refused:
        _aggregated(tmp_path, *headers)

    message = str(refused.value)
    first, last = (tmp_path / f"demix_{number}" / "abundances.tsv" for number in (0, len(headers) - 1))
    assert f"{repeated}{first.as_posix()}, {last.as_posix()}" in message
    assert "sample_name_source to manual" in message
    assert not any(f"demix_{number}" in message for number in range(1, len(headers) - 1))
    assert not (tmp_path / "step" / "freyja_aggregate_plot" / "aggregated.tsv").exists()


def test_freyja_aggregate_leaves_a_table_it_cannot_read_to_freyja(tmp_path: Path) -> None:
    missing = [(tmp_path / name).as_posix() for name in ("a.tsv", "b.tsv")]
    empty = [_demix_table(tmp_path / name, "x") for name in ("c.tsv", "d.tsv")]
    for path in empty:
        Path(path).write_text("", encoding="utf-8")

    assert len(_aggregated(tmp_path, demix_file=missing + empty)) == 1


def test_a_provided_aggregate_table_is_not_checked_for_demix_tables(tmp_path: Path) -> None:
    node_class = _node_class("freyja_aggregate_plot")
    twice = [_demix_table(tmp_path / name, "variants.tsv") for name in ("a.tsv", "b.tsv")]

    node_class.PREPARE_EXECUTION({"aggregation_mode": "provided", "demix_file": twice}, [])


def test_freyja_demix_says_what_auto_gives_after_the_variant_callers(tmp_path: Path) -> None:
    text = _node_class("freyja_demix").INPUT_TYPES()["optional"]["sample_name_source"][1]["description"]
    assert "variants.tsv for every sample after Freyja Variants and iVar Variants" in text
    for caller in ("freyja_variants", "ivar_variants"):
        table = _node_class(caller).PLAN_OUTPUTS({}, tmp_path)[0]
        assert _node_class("freyja_demix")._sample_name({"variants_in": str(table)}) == "variants.tsv"


def test_ivar_consensus_renders_mpileup_pipeline_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ivar_consensus")
    info = shared_builtin_registry().object_info()["ivar_consensus"]

    assert info["output"] == ["FASTA"]
    assert info["output_name"] == ["consensus_fasta"]
    assert "10.1186/s13059-018-1618-7" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input_bam": "sorted.bam",
            "min_qual": 25,
            "min_freq": 0.5,
            "min_indel_freq": 0.9,
            "min_depth": 12,
            "depth_action": "-n -",
            "output": "/work/ivar_consensus",
        }
    ) == [
        "set",
        "-o",
        "pipefail",
        "&&",
        "samtools",
        "mpileup",
        "-A",
        "-a",
        "-d",
        "0",
        "-Q",
        "0",
        "sorted.bam",
        "|",
        "ivar",
        "consensus",
        "-p",
        "/work/ivar_consensus/consensus",
        "-i",
        "sorted",
        "-q",
        "25",
        "-t",
        "0.5",
        "-c",
        "0.9",
        "-m",
        "12",
        "-n",
        "-",
    ]
    assert node_class.render_command(
        {
            "input_bam": "sorted.bam",
            "depth_action": "-k",
            "output": "/work/ivar_consensus",
        }
    )[-1] == "-k"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "ivar_consensus" / "consensus.fa"]


@pytest.mark.parametrize(
    ("given", "header"),
    [
        ({"input_bam": "/runs/siteA.sorted.bam"}, "siteA.sorted"),
        ({"input_bam": "/runs/site B (2).bam", "sample_name": ""}, "site_B__2_"),
        ({"input_bam": "/runs/trimmed.sorted.bam", "sample_name": " Site C "}, "Site C"),
        # One argument, whatever it looks like: no end of the command and no file.
        ({"input_bam": "/runs/a.bam", "sample_name": ">x"}, ">x"),
        ({"input_bam": "/runs/a.bam", "sample_name": "a;b"}, "a;b"),
    ],
)
def test_ivar_consensus_names_the_sequence_after_the_sample(given: dict[str, Any], header: str) -> None:
    """Without -i every sample gets the header Consensus_consensus_threshold_0_quality_20."""
    node_class = _node_class("ivar_consensus")
    inputs = {"min_qual": 20, "min_freq": 0.0, "min_indel_freq": 0.8, "min_depth": 10, "depth_action": "-n N", **given}

    assert node_class.VALIDATE_INPUTS(inputs) is True
    command = render_command_for_run(node_class, {**inputs, "output": "/work/ivar_consensus"})[0]

    words = shlex.split(command)
    assert words[words.index("-i") + 1] == header
    assert words[-2:] == ["-n", "N"]


@pytest.mark.parametrize("between", [[], ["ivar_removereads"], ["ivar_trim"]])
@pytest.mark.parametrize(
    ("bam", "sample"),
    [
        ("/uploads/siteA.bam", "siteA"), ("/uploads/siteB.sorted.bam", "siteB.sorted"), ("/uploads/site C (2).bam", "site_C__2_"),
        ("/uploads/S1.v2.trimmed.sorted.bam", "S1.v2"),
    ],
)
def test_a_sample_keeps_its_name_from_ivar_trim_to_the_consensus(
    tmp_path: Path, bam: str, sample: str, between: list[str]
) -> None:
    for number, node_id in enumerate(["ivar_trim", *between]):
        node_class = _node_class(node_id)
        inputs = {"input_bam": bam, "input_bed": "primers.bed", "output": (tmp_path / str(number) / node_id).as_posix()}
        (planned,) = node_class.PLAN_OUTPUTS(inputs, tmp_path / str(number))
        # The command writes the file the step plans.
        assert planned.as_posix() in render_command_for_run(node_class, inputs)[0]
        bam = str(planned)

    command = render_command_for_run(_node_class("ivar_consensus"), {"input_bam": bam, "output": "/work/ivar_consensus"})[0]
    words = shlex.split(command)
    assert words[words.index("-i") + 1] == sample


def test_the_names_that_tell_no_sample_are_those_the_library_gives(tmp_path: Path) -> None:
    """A step that calls its BAM file the same whatever goes in is on the list, or the consensus of two samples gets one name."""
    known = json.loads((Path(__file__).parents[1] / "fixtures" / "node_library_rules.json").read_text(encoding="utf-8"))
    names: set[str] = set()
    for node_id, node_class in shared_builtin_registry().all().items():
        if not any("BAM" in str(kind) for kind in node_class.RETURN_TYPES) or not hasattr(node_class, "PLAN_OUTPUTS"):
            continue
        inputs = as_the_engine_gives_them(node_class, made_up_inputs(node_class, tmp_path, known["extra_inputs"].get(node_id)))
        planned = node_class.PLAN_OUTPUTS(inputs, tmp_path / "steps")
        given = {Path(value).stem for value in inputs.values() if isinstance(value, str)}
        names |= {
            path.stem for path in map(Path, planned)
            if path.suffix == ".bam" and not any(path.name.startswith(f"{name}.") for name in given if name)
        }
    assert len(names) > 30
    assert names <= NAMES_OF_NO_SAMPLE


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("bam", "sample_name", "warned"),
    [
        ("/runs/1/bwa_mem2/aligned.bam", "", True), ("/runs/1/ivar_trim/trimmed.sorted.bam", "", True),
        ("/runs/1/bwa_mem2/aligned.bam", "siteA", False), ("/uploads/siteA.trimmed.sorted.bam", "", False),
        # A person who types it wants it.
        ("/uploads/siteA.bam", "aligned", False),
    ],
)
async def test_ivar_consensus_says_when_every_sample_gets_the_same_name(
    tmp_path: Path, bam: str, sample_name: str, warned: bool
) -> None:
    node_class = _node_class("ivar_consensus")
    inputs = as_the_engine_gives_them(node_class, {"input_bam": bam, "sample_name": sample_name})
    context = WritesWhatIsPlanned(node_class, inputs, tmp_path)
    said: list[tuple[str, str]] = []
    context.log = lambda level, message: said.append((level, message))  # type: ignore[method-assign]

    await node_class().run(context=context, **inputs)

    assert [level for level, _message in said] == ["warn"] * warned
    assert all(f"called '{Path(bam).stem}'" in message and "Set sample_name" in message for _level, message in said)


def test_ivar_consensus_refuses_a_name_that_would_add_lines_to_the_fasta() -> None:
    node_class = _node_class("ivar_consensus")
    inputs = {"input_bam": "a.bam", "min_qual": 20, "min_freq": 0.0, "min_indel_freq": 0.8, "min_depth": 10}

    assert "one line of text" in node_class.VALIDATE_INPUTS({**inputs, "sample_name": "a\nACGT"})


def test_ivar_filtervariants_renders_replicate_filter_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ivar_filtervariants")
    info = shared_builtin_registry().object_info()["ivar_filtervariants"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["filtered_variants"]
    assert "10.1186/s13059-018-1618-7" in info["citation_dois"]
    assert node_class.render_command(
        {
            "inputs": ["replicate-a.tsv", "replicate-b.tsv", "replicate-c.tsv"],
            "min_fraction": 0.5,
            "output": "/work/ivar_filtervariants",
        }
    ) == [
        "set",
        "-o",
        "pipefail",
        "&&",
        "cut",
        "-f1-19",
        "replicate-a.tsv",
        ">",
        "/work/ivar_filtervariants/1_replicate-a.tsv",
        "&&",
        "cut",
        "-f1-19",
        "replicate-b.tsv",
        ">",
        "/work/ivar_filtervariants/2_replicate-b.tsv",
        "&&",
        "cut",
        "-f1-19",
        "replicate-c.tsv",
        ">",
        "/work/ivar_filtervariants/3_replicate-c.tsv",
        "&&",
        "cd",
        "/work/ivar_filtervariants",
        "&&",
        "ivar",
        "filtervariants",
        "-t",
        "0.5",
        "-p",
        "filtered",
        "1_replicate-a.tsv",
        "2_replicate-b.tsv",
        "3_replicate-c.tsv",
        "|",
        "awk",
        "/did not match/ { skipped = 1 } { print } END { exit skipped }",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "ivar_filtervariants" / "filtered.tsv"]


def test_ivar_complete_mask_expands_masked_primers_to_full_amplicons(tmp_path: Path) -> None:
    from bionodulo.nodes.scripts.ivar_complete_mask import complete_mask_file

    masked = tmp_path / "masked_primers.txt"
    amplicons = tmp_path / "amplicon_info.tsv"
    masked.write_text("400_2_out_L\t400_3_out_R\n", encoding="utf-8")
    amplicons.write_text(
        "400_1_out_L\t400_1_out_R\n"
        "400_2_out_L\t400_2_out_R\n"
        "400_3_out_L\t400_3_out_R\n",
        encoding="utf-8",
    )

    result = complete_mask_file(masked, amplicons)

    assert result == ["400_2_out_L", "400_2_out_R", "400_3_out_L", "400_3_out_R"]
    assert masked.read_text(encoding="utf-8") == "400_2_out_L\t400_2_out_R\t400_3_out_L\t400_3_out_R\n"


def test_ivar_removereads_renders_mask_and_remove_pipeline_and_output(tmp_path: Path) -> None:
    from bionodulo.nodes.scripts import script_path

    node_class = _node_class("ivar_removereads")
    info = shared_builtin_registry().object_info()["ivar_removereads"]

    assert info["output"] == ["BAM"]
    assert info["output_name"] == ["filtered_bam"]
    assert "10.1186/s13059-018-1618-7" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input_bam": "trimmed.sorted.bam",
            "variants_tsv": "primer_variants.tsv",
            "input_bed": "primers.bed",
            "amplicon_mode": "provided",
            "amplicon_info": "pairs.tsv",
            "output": "/work/ivar_removereads",
        }
    ) == [
        "scheme-convert",
        "--to",
        "bed",
        "--bed-type",
        "ivar",
        "-o",
        "/work/ivar_removereads/ivar.bed",
        "primers.bed",
        "&&",
        "scheme-convert",
        "-a",
        "pairs.tsv",
        "--to",
        "amplicon-info",
        "-o",
        "/work/ivar_removereads/amplicon_info.tsv",
        "/work/ivar_removereads/ivar.bed",
        "&&",
        "ivar",
        "getmasked",
        "-i",
        "primer_variants.tsv",
        "-b",
        "/work/ivar_removereads/ivar.bed",
        "-f",
        "/work/ivar_removereads/amplicon_info.tsv",
        "-p",
        "/work/ivar_removereads/masked_primers",
        "&&",
        "python",
        str(script_path("ivar_complete_mask.py")),
        "/work/ivar_removereads/masked_primers.txt",
        "/work/ivar_removereads/amplicon_info.tsv",
        "&&",
        "ivar",
        "removereads",
        "-i",
        "trimmed.sorted.bam",
        "-b",
        "/work/ivar_removereads/ivar.bed",
        "-p",
        "/work/ivar_removereads/removed_reads.bam",
        "-t",
        "/work/ivar_removereads/masked_primers.txt",
    ]

    computed_cmd = node_class.render_command(
        {
            "input_bam": "trimmed.sorted.bam",
            "variants_tsv": "primer_variants.tsv",
            "input_bed": "primers.bed",
            "amplicon_mode": "computed",
            "output": "/work/ivar_removereads",
        }
    )
    assert "-a" not in computed_cmd
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "ivar_removereads" / "removed_reads.bam"]


@needs_shell
def test_ivar_filtervariants_hands_ivar_tables_whose_header_it_reads(tmp_path: Path) -> None:
    node_class = _node_class("ivar_filtervariants")
    columns = (
        "REGION POS REF ALT REF_DP REF_RV REF_QUAL ALT_DP ALT_RV ALT_QUAL ALT_FREQ TOTAL_DP PVAL PASS "
        "GFF_FEATURE REF_CODON REF_AA ALT_CODON ALT_AA"
    ).split()
    inputs = []
    for sample in ("one", "two"):
        table = tmp_path / "given here" / sample / "variants.tsv"
        table.parent.mkdir(parents=True)
        # What iVar 1.4.4 variants writes: the nineteen columns and POS_AA.
        table.write_text("\t".join([*columns, "POS_AA"]) + "\n", encoding="utf-8", newline="\n")
        inputs.append(table.as_posix())
    step = tmp_path / "run" / "ivar_filtervariants"
    step.mkdir(parents=True)
    command, _shown = render_command_for_run(
        node_class, {"inputs": inputs, "min_fraction": 1.0, "output": step.as_posix()}
    )
    # A stand-in that reads a header as iVar 1.4.4 does: nineteen names, else the file is skipped with a line.
    ivar = (
        'shift 5\n'
        'for table in "$@"; do\n'
        '  if [ "$(head -n 1 "$table" | awk -F \'\\t\' \'{print NF}\')" != 19 ]; then\n'
        '    echo "Header format of $table did not match!"\n'
        '  fi\n'
        'done\n'
        'echo "$@" > filtered.tsv'
    )

    ran = _shell(tmp_path, str(command), {"ivar": ivar})

    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert (step / "filtered.tsv").read_text(encoding="utf-8").split() == ["1_variants.tsv", "2_variants.tsv"]

    # A file iVar cannot read stops the step instead of being left out of the result.
    Path(inputs[1]).write_text("CHROM\tPOS\n", encoding="utf-8", newline="\n")
    ran = _shell(tmp_path, str(command), {"ivar": ivar})

    assert ran.returncode != 0
    assert "did not match" in ran.stdout


@needs_shell
def test_lofreq_call_leaves_a_text_vcf_when_call_parallel_copies_its_gzip_file(tmp_path: Path) -> None:
    node_class = _node_class("lofreq_call")
    data = tmp_path / "given here"
    data.mkdir()
    for name in ("sample.bam", "genome.fasta"):
        (data / name).write_text(name, encoding="utf-8", newline="\n")
    step = tmp_path / "run" / "lofreq_call"
    step.mkdir(parents=True)
    command, _shown = render_command_for_run(
        node_class,
        {
            "reads": (data / "sample.bam").as_posix(),
            "reference": (data / "genome.fasta").as_posix(),
            "bonf": "1000",
            "no_default_filter": True,
            "output": step.as_posix(),
        },
    )
    # call-parallel with a fixed bonf and no default filter: the .vcf name gets the gzip file and its index.
    programs = {
        "samtools": 'case "$1" in faidx) : > "$2.fai";; index) : > "$2.bai";; esac',
        "lofreq": (
            'while [ "$#" -gt 1 ]; do\n'
            '  case "$1" in --ref) ref=$2;; --out) out=$2;; esac\n'
            '  shift\n'
            'done\n'
            '[ -f "$ref.fai" ] && [ -f "$1.bai" ] || exit 1\n'
            'printf "##fileformat=VCFv4.0\\n" | gzip -c > "$out"\n'
            ': > "$out.tbi"'
        ),
    }

    ran = _shell(tmp_path, str(command), programs)

    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert (step / "variants.vcf").read_bytes() == b"##fileformat=VCFv4.0\n"
    assert not (step / "variants.vcf.tbi").exists()
    assert sorted(path.name for path in data.iterdir()) == ["genome.fasta", "sample.bam"]


def test_ivar_variants_vcf_converter_writes_indels_filters_and_one_line_per_variant(tmp_path: Path) -> None:
    from bionodulo.nodes.scripts.ivar_variants_to_vcf import convert

    columns = (
        "REGION POS REF ALT REF_DP REF_RV REF_QUAL ALT_DP ALT_RV ALT_QUAL ALT_FREQ TOTAL_DP PVAL PASS "
        "GFF_FEATURE REF_CODON REF_AA ALT_CODON ALT_AA POS_AA"
    ).split()

    def row(pos: str, ref: str, alt: str, passed: str, feature: str = "NA") -> str:
        values = ["MN908947.3", pos, ref, alt, "30", "10", "37", "70", "20", "36", "0.7", "100", "0.001", passed]
        return "\t".join([*values, feature, "NA", "NA", "NA", "NA", "NA"])

    table = tmp_path / "variants.tsv"
    rows = [
        row("241", "C", "T", "TRUE", "cds-1"),
        row("241", "C", "T", "TRUE", "cds-2"),  # the same variant, once per annotated feature
        row("500", "A", "+GG", "TRUE"),
        row("600", "G", "-TAC", "FALSE"),
    ]
    table.write_text("\n".join(["\t".join(columns), *rows]) + "\n", encoding="utf-8", newline="\n")

    convert(table, tmp_path / "all.vcf")
    convert(table, tmp_path / "pass.vcf", pass_only=True)

    lines = (tmp_path / "all.vcf").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "##fileformat=VCFv4.2"
    assert all(line.startswith("##") and line.endswith(">") for line in lines[2 : lines.index(
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO")])
    records = [line.split("\t") for line in lines if not line.startswith("#")]
    assert [record[:7] for record in records] == [
        ["MN908947.3", "241", ".", "C", "T", ".", "PASS"],
        ["MN908947.3", "500", ".", "A", "AGG", ".", "PASS"],
        ["MN908947.3", "600", ".", "GTAC", "G", ".", "FAIL"],
    ]
    assert records[0][7] == (
        "DP=100;REF_DP=30;REF_RV=10;REF_QUAL=37;ALT_DP=70;ALT_RV=20;ALT_QUAL=36;AF=0.7;DP4=20,10,50,20"
    )
    assert records[1][7].split(";")[-2] == "INDEL"
    passed = [line.split("\t")[1] for line in (tmp_path / "pass.vcf").read_text(encoding="utf-8").splitlines()
              if not line.startswith("#")]
    assert passed == ["241", "500"]
