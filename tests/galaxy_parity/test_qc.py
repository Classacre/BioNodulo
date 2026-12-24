from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_falco_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["falco"]

    assert info["display_name"] == "Falco"
    assert info["category"] == "qc"
    assert info["description"] == (
        "Run high-speed FastQC-compatible quality control on FASTQ, SAM, or BAM sequencing reads."
    )
    assert info["output"] == ["HTML_REPORT", "TXT", "TXT"]
    assert info["output_name"] == ["html_file", "text_file", "summary_file"]
    assert info["required_executables"] == ["falco"]
    assert info["required_conda_packages"] == ["falco"]
    assert info["documentation_url"] == "https://falco.readthedocs.io"
    assert info["citation_dois"] == ["10.12688/f1000research.21142.2"]
    assert info["citation_urls"] == ["https://doi.org/10.12688/f1000research.21142.2"]
    assert "Falco: high-speed FastQC emulation" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "FastQC emulation" in info["search_aliases"]
    assert info["input"]["required"]["input_file"][0] == "FASTQ"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fastq", "fastq.gz", "bam", "sam"]
    assert info["input"]["optional"]["contaminants"][0] == "TSV"
    assert info["input"]["optional"]["adapters"][0] == "TSV"
    assert info["input"]["optional"]["limits"][0] == "TXT"
    assert info["input"]["optional"]["subsample"][1]["default"] == 1
    assert info["input"]["optional"]["generate_summary"][1]["default"] is False


def test_falco_renders_fastq_command_and_default_outputs(tmp_path: Path) -> None:
    node_class = _node_class("falco")

    assert node_class.render_command(
        {
            "input_file": "reads.fastq.gz",
            "input_ext": "fastq.gz",
            "output": "/work/falco",
        }
    ) == (
        "mkdir -p /work/falco && ln -sf reads.fastq.gz reads_fastq_gz && "
        "falco --outdir /work/falco --threads ${GALAXY_SLOTS:-2} --quiet "
        "-f fastq.gz reads_fastq_gz -skip-summary"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "falco" / "fastqc_report.html",
        tmp_path / "falco" / "fastqc_data.txt",
    ]


def test_falco_renders_optional_files_bam_flags_and_summary_output(tmp_path: Path) -> None:
    node_class = _node_class("falco")

    assert node_class.render_command(
        {
            "input_file": "aligned reads.bam",
            "input_ext": "bam",
            "contaminants": "contaminants.tsv",
            "adapters": "adapter list.tsv",
            "limits": "limits.txt",
            "nogroup": True,
            "subsample": 10,
            "bisulfite": True,
            "reverse_complement": True,
            "generate_summary": True,
            "output": "/work/falco",
        }
    ) == (
        "mkdir -p /work/falco && ln -sf 'aligned reads.bam' aligned_reads_bam && "
        "falco --outdir /work/falco --contaminants contaminants.tsv --adapters 'adapter list.tsv' "
        "--limits limits.txt --threads ${GALAXY_SLOTS:-2} --quiet --nogroup -f bam aligned_reads_bam "
        "-subsample 10 -bisulfite -reverse-complement"
    )
    assert node_class.PLAN_OUTPUTS({"generate_summary": True}, tmp_path) == [
        tmp_path / "falco" / "fastqc_report.html",
        tmp_path / "falco" / "fastqc_data.txt",
        tmp_path / "falco" / "summary.txt",
    ]


def test_falco_validates_required_input_format_and_subsample() -> None:
    node_class = _node_class("falco")

    assert node_class.VALIDATE_INPUTS({}) == "input_file is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "reads.fastq", "input_ext": "fasta"}) == (
        "input_ext must be one of: fastq, fastq.gz, bam, sam"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "reads.fastq", "subsample": 0}) == (
        "subsample must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "reads.fastq", "subsample": "bad"}) == (
        "subsample must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "reads.fastq", "input_ext": "fastq"}) is True


def test_coverage_report_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["CoverageReport2"]

    assert info["display_name"] == "Panel Coverage Report"
    assert info["category"] == "qc"
    assert info["description"] == "Create a PDF panel coverage report with mapping and target-region statistics."
    assert info["input"]["required"]["input1"][0] == "BAM"
    assert info["input"]["required"]["input2"][0] == "BED"
    assert info["input"]["optional"]["threshold"][1]["default"] == 40
    assert info["input"]["optional"]["frac"][1]["default"] == 0.2
    assert info["input"]["optional"]["perGene"][1]["default"] is True
    assert info["input"]["optional"]["PositionLevel"][1]["options"] == ["", "-s", "-S", "-A", "-L"]
    assert info["input"]["optional"]["sample_name"][1]["default"] == ""
    assert info["input"]["optional"]["script_path"][1]["default"] == "CoverageReport.pl"
    assert info["output"] == ["PDF"]
    assert info["output_name"] == ["output1"]
    assert info["required_executables"] == ["perl", "coverageBed", "samtools", "Rscript", "tectonic"]
    assert info["required_conda_packages"] == [
        "perl-number-format",
        "r-base",
        "bedtools",
        "samtools",
        "tectonic",
        "libcurl",
        "openssl",
    ]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/coverage_report"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/galaxyproject/tools-iuc/tree/main/tools/coverage_report"]
    assert "coverage report for QC purposes" in info["citation_text"]
    assert "mapping statistics" in info["search_aliases"]


def test_coverage_report_renders_default_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("CoverageReport2")
    inputs = {"input1": "sample.bam", "input2": "targets.bed", "output": "/work/CoverageReport2"}

    with pytest.raises(ValueError, match="needs the helper script CoverageReport.pl"):
        node_class.render_command(inputs)
    helper = _galaxy_helper(tmp_path, "CoverageReport.pl") / "CoverageReport.pl"
    assert node_class.render_command({**inputs, "script_path": str(helper)}) == (
        f"perl {shlex.quote(str(helper))} -b sample.bam -t targets.bed -o /work/CoverageReport2/output1.pdf "
        "-r -m 40 -f 0.2 -n sample"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "CoverageReport2" / "output1.pdf"]


def test_coverage_report_renders_position_level_and_sample_name_options(tmp_path: Path) -> None:
    node_class = _node_class("CoverageReport2")
    helper = _galaxy_helper(tmp_path, "CoverageReport.pl") / "CoverageReport.pl"

    assert node_class.render_command(
        {
            "input1": "mapped reads.bam",
            "input2": "clinical targets.bed",
            "threshold": 75,
            "frac": 0.35,
            "perGene": False,
            "PositionLevel": "-L",
            "sample_name": "Patient_A.v1.bam",
            "script_path": str(helper),
            "output": "/work/CoverageReport2",
        }
    ) == (
        f"perl {shlex.quote(str(helper))} -b 'mapped reads.bam' -t 'clinical targets.bed' "
        "-o /work/CoverageReport2/output1.pdf -L -m 75 -f 0.35 -n Patient_A.v1.bam"
    )


def test_coverage_report_validates_required_inputs_and_options() -> None:
    node_class = _node_class("CoverageReport2")

    assert node_class.VALIDATE_INPUTS({}) == "input1 is required"
    assert node_class.VALIDATE_INPUTS({"input1": "sample.bam"}) == "input2 is required"
    assert node_class.VALIDATE_INPUTS({"input1": "sample.bam", "input2": "targets.bed", "threshold": "bad"}) == (
        "threshold must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"input1": "sample.bam", "input2": "targets.bed", "threshold": -1}) == (
        "threshold must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"input1": "sample.bam", "input2": "targets.bed", "frac": "bad"}) == (
        "frac must be a number"
    )
    assert node_class.VALIDATE_INPUTS({"input1": "sample.bam", "input2": "targets.bed", "frac": -0.1}) == (
        "frac must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"input1": "sample.bam", "input2": "targets.bed", "PositionLevel": "bad"}) == (
        "PositionLevel must be one of: , -s, -S, -A, -L"
    )
    assert node_class.VALIDATE_INPUTS({"input1": "sample.bam", "input2": "targets.bed"}) is True


def test_fasta_stats_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["fasta-stats"]

    assert node_info["display_name"] == "Fasta Statistics"
    assert node_info["category"] == "qc"
    assert node_info["description"] == "Display summary statistics for a FASTA or Multi-FASTA file."
    assert node_info["output"] == ["TSV", "BED"]
    assert node_info["output_name"] == ["stats_output", "gaps_output"]
    assert node_info["required_executables"] == ["python"]
    assert node_info["required_conda_packages"] == ["python", "numpy", "biopython"]
    assert node_info["documentation_url"] == (
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/fasta_stats"
    )
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == [
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/fasta_stats"
    ]
    assert "Fasta Statistics: Display summary statistics for a fasta file" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "NG50" in node_info["search_aliases"]
    assert node_info["input"]["required"]["fasta"][0] == "FASTA"
    assert node_info["input"]["optional"]["genome_size"][0] == "INT"
    assert node_info["input"]["optional"]["genome_size"][1]["min"] == 0
    assert node_info["input"]["optional"]["gaps_option"][1]["default"] is False
    assert node_info["input"]["optional"]["script_path"][1]["default"] == "fasta-stats.py"
    assert node_info["input"]["optional"]["script_path"][1]["advanced"] is True


def test_fasta_stats_renders_default_stats_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("fasta-stats")
    inputs = {"fasta": "assembly.fa", "output": "/work/fasta-stats"}

    with pytest.raises(ValueError, match="needs the helper script fasta-stats.py"):
        node_class.render_command(inputs)
    helper = _galaxy_helper(tmp_path, "fasta-stats.py") / "fasta-stats.py"
    assert node_class.render_command({**inputs, "script_path": str(helper)}) == (
        f"python {shlex.quote(str(helper))} --fasta assembly.fa --stats_output "
        "/work/fasta-stats/stats.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "fasta-stats" / "stats.tsv",
    ]


def test_fasta_stats_renders_gap_stats_and_genome_size(tmp_path: Path) -> None:
    node_class = _node_class("fasta-stats")
    helper = _galaxy_helper(tmp_path, "fasta-stats.py") / "fasta-stats.py"

    assert node_class.render_command(
        {
            "fasta": "assembly with Ns.fasta",
            "genome_size": 4000,
            "gaps_option": True,
            "script_path": str(helper),
            "output": "/work/fasta-stats",
        }
    ) == (
        f"python {shlex.quote(str(helper))} --fasta 'assembly with Ns.fasta' "
        "--stats_output /work/fasta-stats/stats.tsv --gaps_output "
        "/work/fasta-stats/gaps.bed --genome_size 4000"
    )
    assert node_class.PLAN_OUTPUTS({"gaps_option": True}, tmp_path) == [
        tmp_path / "fasta-stats" / "stats.tsv",
        tmp_path / "fasta-stats" / "gaps.bed",
    ]


def test_fasta_stats_validates_required_fasta_and_genome_size() -> None:
    node_class = _node_class("fasta-stats")

    assert node_class.VALIDATE_INPUTS({}) == "fasta is required"
    assert node_class.VALIDATE_INPUTS({"fasta": "assembly.fa", "genome_size": -1}) == (
        "genome_size must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"fasta": "assembly.fa", "genome_size": "large"}) == (
        "genome_size must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"fasta": "assembly.fa"}) is True


def test_preseq_c_curve_renders_library_complexity_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("preseq_c_curve")
    info = shared_builtin_registry().object_info()["preseq_c_curve"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["complexity_curve"]
    assert "10.1038/nmeth.2375" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input_bam": "aligned.sorted.bam",
            "step_size": 2000,
            "max_read_len": 150,
            "verbose": True,
            "output": "/work/preseq_c_curve",
        }
    ) == [
        "ln",
        "-sf",
        "aligned.sorted.bam",
        "/work/preseq_c_curve/input.bam",
        "&&",
        "preseq",
        "c_curve",
        "-B",
        "/work/preseq_c_curve/input.bam",
        "-v",
        "-s",
        "2000",
        "-l",
        "150",
        "-o",
        "/work/preseq_c_curve/complexity_curve.tsv",
    ]

    no_limit_cmd = node_class.render_command(
        {
            "input_bam": "aligned.sorted.bam",
            "step_size": 1000,
            "output": "/work/preseq_c_curve",
        }
    )
    assert "-l" not in no_limit_cmd
    assert "-v" not in no_limit_cmd
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "preseq_c_curve" / "complexity_curve.tsv"]


def test_preseq_lc_extrap_renders_library_yield_extrapolation_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("preseq_lc_extrap")
    info = shared_builtin_registry().object_info()["preseq_lc_extrap"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["yield_extrapolation"]
    assert "10.1038/nmeth.2375" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input_bam": "aligned.sorted.bam",
            "extrap_limit": 100000,
            "step_size": 10000,
            "verbose": True,
            "output": "/work/preseq_lc_extrap",
        }
    ) == [
        "ln",
        "-sf",
        "aligned.sorted.bam",
        "/work/preseq_lc_extrap/input.bam",
        "&&",
        "preseq",
        "lc_extrap",
        "-B",
        "/work/preseq_lc_extrap/input.bam",
        "-v",
        "-e",
        "100000",
        "-s",
        "10000",
        "-o",
        "/work/preseq_lc_extrap/yield_extrapolation.tsv",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "preseq_lc_extrap" / "yield_extrapolation.tsv",
    ]
