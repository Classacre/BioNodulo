from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

import pytest

from bionodulo.execution.posix_shell import posix_shell_program
from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_fasta_regex_finder_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["fasta_regex_finder"]

    assert node_info["display_name"] == "Fasta regular expression finder"
    assert node_info["category"] == "sequence"
    assert node_info["description"] == "Search FASTA sequences for regular-expression matches and report BED coordinates."
    assert node_info["output"] == ["BED"]
    assert node_info["output_name"] == ["output"]
    assert node_info["required_executables"] == ["python"]
    assert node_info["required_conda_packages"] == ["python"]
    assert node_info["documentation_url"] == "https://github.com/dariober/bioinformatics-cafe/tree/master/fastaRegexFinder"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/dariober/bioinformatics-cafe/tree/master/fastaRegexFinder"]
    assert "fastaRegexFinder" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "G-quadruplex" in node_info["search_aliases"]
    assert node_info["input"]["required"]["input"][0] == "FASTA"
    assert node_info["input"]["optional"]["regex"][1]["default"] == r"([gG]{3,}\w{1,7}){3,}[gG]{3,}"
    assert node_info["input"]["optional"]["advanced"][1]["default"] == "simple"
    assert node_info["input"]["optional"]["advanced"][1]["options"] == ["simple", "advanced"]
    assert node_info["input"]["optional"]["maxstr"][1]["default"] == 10000
    assert node_info["input"]["optional"]["script_path"][1]["default"] == "fastaregexfinder.py"


def test_fasta_regex_finder_renders_default_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("fasta_regex_finder")
    inputs = {
        "input": "TestSeqGroup-G4.fasta",
        "output": "/work/fasta_regex_finder",
    }

    with pytest.raises(ValueError, match="needs the helper script fastaregexfinder.py"):
        node_class.render_command(inputs)
    helper = _galaxy_helper(tmp_path, "fastaregexfinder.py") / "fastaregexfinder.py"
    assert node_class.render_command({**inputs, "script_path": str(helper)}) == (
        f"python {shlex.quote(str(helper))} --fasta TestSeqGroup-G4.fasta "
        "--regex '([gG]{3,}\\w{1,7}){3,}[gG]{3,}' --quiet > /work/fasta_regex_finder/output.bed"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "fasta_regex_finder" / "output.bed"]


def test_fasta_regex_finder_renders_advanced_command_with_flags(tmp_path: Path) -> None:
    node_class = _node_class("fasta_regex_finder")
    helper = _galaxy_helper(tmp_path, "fastaregexfinder.py") / "fastaregexfinder.py"

    assert node_class.render_command(
        {
            "input": "test.fas",
            "regex": "ACTG",
            "advanced": "advanced",
            "matchcase": True,
            "noreverse": True,
            "maxstr": 3,
            "seqnames": "HJ24-Shp2_oncogenicProtein2 HJ24-Shp2_oncogenicProtein",
            "script_path": str(helper),
            "output": "/work/fasta_regex_finder",
        }
    ) == (
        f"python {shlex.quote(str(helper))} --fasta test.fas --regex ACTG --matchcase --noreverse "
        "--maxstr 3 --seqnames HJ24-Shp2_oncogenicProtein2 HJ24-Shp2_oncogenicProtein "
        "'HJ24-Shp2_oncogenicProtein2 HJ24-Shp2_oncogenicProtein' "
        "--quiet > /work/fasta_regex_finder/output.bed"
    )


def test_fasta_regex_finder_validates_required_inputs_and_advanced_options() -> None:
    node_class = _node_class("fasta_regex_finder")

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa", "advanced": "bad"}) == (
        "advanced must be one of: simple, advanced"
    )
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa", "regex": ""}) == "regex is required"
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa", "advanced": "advanced", "maxstr": 0}) == (
        "maxstr must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa"}) is True


def test_cd_hit_exposes_galaxy_metadata_inputs_outputs_and_dois() -> None:
    node_info = shared_builtin_registry().object_info()["cd_hit"]

    assert node_info["display_name"] == "cd-hit"
    assert node_info["category"] == "clustering"
    assert node_info["description"] == "Cluster or compare biological sequence datasets with CD-HIT."
    assert node_info["output"] == ["TXT", "FASTA"]
    assert node_info["output_name"] == ["clusters_out", "fasta_out"]
    assert node_info["required_executables"] == ["cd-hit", "cd-hit-est", "cd-hit-2d", "cd-hit-est-2d"]
    assert node_info["required_conda_packages"] == ["cd-hit"]
    assert node_info["documentation_url"] == "https://github.com/weizhongli/cdhit"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btl158", "10.1093/bioinformatics/bts565"]
    assert node_info["citation_urls"] == [
        "https://doi.org/10.1093/bioinformatics/btl158",
        "https://doi.org/10.1093/bioinformatics/bts565",
    ]
    assert "CD-HIT" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "cd-hit-est-2d" in node_info["search_aliases"]
    assert node_info["input"]["required"]["fasta_in"][0] == "FASTA"
    assert node_info["input"]["optional"]["sequence_type"][1]["default"] == "protein"
    assert node_info["input"]["optional"]["sequence_type"][1]["options"] == ["protein", "nucleotide"]
    assert node_info["input"]["optional"]["operation"][1]["options"] == ["cluster", "2d"]
    assert node_info["input"]["optional"]["similarity"][1]["default"] == 0.9
    assert node_info["input"]["optional"]["protein_wordsize"][1]["max"] == 5
    assert node_info["input"]["optional"]["nucleotide_wordsize"][1]["max"] == 11
    assert node_info["input"]["optional"]["identity_style"][1]["options"] == ["global", "local"]
    assert node_info["input"]["optional"]["print_alignment_overlap"][1]["default"] is False


def test_cd_hit_renders_default_protein_cluster_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("cd_hit")

    assert node_class.render_command(
        {
            "fasta_in": "proteins.fasta",
            "output": "/work/cd_hit",
        }
    ) == (
        "cd-hit -i proteins.fasta -o /work/cd_hit/rep_seq -c 0.9 -n 5 -t 2 "
        "-b 20 -l 10 -aL 0.0 -AL 99999999 -aS 0.0 -AS 99999999 -A 0 -s 0.0 -S 999999 "
        "-uL 1.0 -uS 1.0 -U 99999999 -g 0 -B 0 -sc 0 -sf 0 -d 20 "
        "-M ${GALAXY_MEMORY_MB:-0} -T ${GALAXY_SLOTS:-1}"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "cd_hit" / "rep_seq.clstr",
        tmp_path / "cd_hit" / "rep_seq",
    ]


def test_cd_hit_renders_est_2d_local_alignment_command() -> None:
    node_class = _node_class("cd_hit")

    assert node_class.render_command(
        {
            "sequence_type": "nucleotide",
            "operation": "2d",
            "fasta_in": "db1 fasta.fa",
            "fasta_in2": "db2.fa",
            "similarity": 0.92,
            "nucleotide_wordsize": 9,
            "compare_both_strands": True,
            "mask": "NX",
            "match": 2,
            "mismatch": -3,
            "gap": -7,
            "gap_ext": -2,
            "identity_style": "local",
            "align_coverage_long": 0.8,
            "align_coverage_long_control": 100,
            "align_coverage_short": 0.9,
            "align_coverage_short_control": 50,
            "align_coverage_min": 25,
            "cutoff_diff_len": 0.7,
            "aa_cutoff_diff_len": 120,
            "cutoff_diff_len2": 0.95,
            "aa_cutoff_diff_len2": 10,
            "max_unmatched_per_l": 0.1,
            "max_unmatched_per_s": 0.2,
            "max_unmatched_len": 30,
            "accurate": True,
            "inram": False,
            "sort_cluster": True,
            "sort_fasta": True,
            "print_alignment_overlap": True,
            "desclen": 40,
            "output": "/work/cd_hit",
        }
    ) == (
        "cd-hit-est-2d -i 'db1 fasta.fa' -o /work/cd_hit/rep_seq -c 0.92 -n 9 "
        "-r 1 -mask NX -match 2 -mismatch -3 -gap -7 -gap-ext -2 -i2 db2.fa "
        "-s2 0.95 -S2 10 -b 20 -l 10 -G 0 -aL 0.8 -AL 100 -aS 0.9 -AS 50 "
        "-A 25 -s 0.7 -S 120 -uL 0.1 -uS 0.2 -U 30 -g 1 -B 1 -sc 1 -sf 1 "
        "-p 1 -d 40 -M ${GALAXY_MEMORY_MB:-0} -T ${GALAXY_SLOTS:-1}"
    )


def test_cd_hit_validates_modes_ranges_and_required_second_input() -> None:
    node_class = _node_class("cd_hit")

    assert node_class.VALIDATE_INPUTS({}) == "fasta_in is required"
    assert node_class.VALIDATE_INPUTS({"fasta_in": "seqs.fa", "sequence_type": "bad"}) == (
        "sequence_type must be one of: protein, nucleotide"
    )
    assert node_class.VALIDATE_INPUTS({"fasta_in": "seqs.fa", "operation": "bad"}) == (
        "operation must be one of: cluster, 2d"
    )
    assert node_class.VALIDATE_INPUTS({"fasta_in": "seqs.fa", "operation": "2d"}) == (
        "fasta_in2 is required when operation is 2d"
    )
    assert node_class.VALIDATE_INPUTS({"fasta_in": "seqs.fa", "similarity": 0.3}) == (
        "similarity must be between 0.4 and 1.0 for protein sequences"
    )
    assert node_class.VALIDATE_INPUTS({"fasta_in": "seqs.fa", "sequence_type": "nucleotide", "similarity": 0.7}) == (
        "similarity must be between 0.8 and 1.0 for nucleotide sequences"
    )
    assert node_class.VALIDATE_INPUTS({"fasta_in": "seqs.fa", "protein_wordsize": 6}) == (
        "protein_wordsize must be between 2 and 5"
    )
    assert node_class.VALIDATE_INPUTS({"fasta_in": "seqs.fa", "sequence_type": "nucleotide", "nucleotide_wordsize": 3}) == (
        "nucleotide_wordsize must be between 4 and 11"
    )
    assert node_class.VALIDATE_INPUTS({"fasta_in": "seqs.fa", "identity_style": "local", "align_coverage_short": 0.8}) is True


def test_extract_genomic_dna_exposes_galaxy_metadata_without_citation_doi() -> None:
    info = shared_builtin_registry().object_info()["Extract genomic DNA 1"]

    assert info["display_name"] == "Extract Genomic DNA"
    assert info["category"] == "sequence"
    assert info["description"] == "Fetch genomic DNA in FASTA or interval format from coordinate datasets."
    assert info["input"]["required"]["input"][0] == "FILE"
    assert info["input"]["required"]["genome"][0] == "STRING"
    assert info["input"]["required"]["reference_genome"][0] == "FILE"
    assert info["input"]["optional"]["input_format"][1]["options"] == ["interval", "gff"]
    assert info["input"]["optional"]["columns"][1]["default"] == ""
    assert info["input"]["optional"]["interpret_features"][1]["options"] == ["yes", "no"]
    assert info["input"]["optional"]["reference_genome_source"][1]["options"] == ["cached", "history"]
    assert info["input"]["optional"]["output_format"][1]["options"] == ["fasta", "interval"]
    assert info["input"]["optional"]["fasta_header_type"][1]["options"] == [
        "bedtools_getfasta_default",
        "char_delimited",
    ]
    assert info["input"]["optional"]["fasta_header_delimiter"][1]["options"] == [
        "underscore",
        "semicolon",
        "comma",
        "tilde",
        "vertical_bar",
    ]
    assert info["input"]["optional"]["script_path"][1]["default"] == "extract_genomic_dna.py"
    assert info["output"] == ["FASTA", "FILE"]
    assert info["output_name"] == ["output_fasta", "output_interval"]
    assert info["required_executables"] == ["python", "faToTwoBit"]
    assert info["required_conda_packages"] == ["bx-python", "six", "ucsc-fatotwobit"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/extract_genomic_dna"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/galaxyproject/tools-iuc/tree/main/tools/extract_genomic_dna"]
    assert "Extract Genomic DNA" in info["citation_text"]
    assert "twoBit" in info["search_aliases"]


def test_extract_genomic_dna_renders_default_interval_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("Extract genomic DNA 1")
    inputs = {
        "input": "targets.interval",
        "genome": "mm9",
        "reference_genome": "/indexes/mm9.2bit",
        "output": "/work/Extract genomic DNA 1",
    }

    with pytest.raises(ValueError, match="needs the helper script extract_genomic_dna.py"):
        node_class.render_command(inputs)
    helper = _galaxy_helper(tmp_path, "extract_genomic_dna.py") / "extract_genomic_dna.py"
    assert node_class.render_command({**inputs, "script_path": str(helper)}) == (
        f"mkdir -p '/work/Extract genomic DNA 1/output_dir' && python {shlex.quote(str(helper))} "
        "--input targets.interval --genome mm9 --input_format interval --columns 1,2,3,6,4 "
        "--reference_genome_source cached --reference_genome /indexes/mm9.2bit --output_format fasta "
        "--fasta_header_type bedtools_getfasta_default --output '/work/Extract genomic DNA 1/output.fasta'"
        f" && {{ [ -s '/work/Extract genomic DNA 1/output.fasta' ] || ! grep -qvE '^(#|[[:space:]]*$)' targets.interval || "
        f"{{ echo {shlex.quote(node_class.NOTHING_EXTRACTED)} >&2; exit 1; }}; }}"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "Extract genomic DNA 1" / "output.fasta",
    ]


def test_extract_genomic_dna_renders_gff_history_reference_and_interval_output(tmp_path: Path) -> None:
    node_class = _node_class("Extract genomic DNA 1")
    helper = _galaxy_helper(tmp_path, "extract_genomic_dna.py") / "extract_genomic_dna.py"

    assert node_class.render_command(
        {
            "input": "mm9 input.gff",
            "genome": "mm9",
            "input_format": "gff",
            "interpret_features": "yes",
            "reference_genome_source": "history",
            "reference_genome": "mm9 genome.fasta",
            "output_format": "interval",
            "script_path": str(helper),
            "output": "/work/Extract genomic DNA 1",
        }
    ) == (
        "mkdir -p '/work/Extract genomic DNA 1/output_dir' && "
        f"python {shlex.quote(str(helper))} --input 'mm9 input.gff' --genome mm9 "
        "--input_format gff --columns 1,4,5,7 --interpret_features yes --reference_genome_source history "
        "--reference_genome 'mm9 genome.fasta' --output_format interval "
        "--output '/work/Extract genomic DNA 1/output.interval'"
        f" && {{ [ -s '/work/Extract genomic DNA 1/output.interval' ] || ! grep -qvE '^(#|[[:space:]]*$)' 'mm9 input.gff' || "
        f"{{ echo {shlex.quote(node_class.NOTHING_EXTRACTED)} >&2; exit 1; }}; }}"
    )
    assert node_class.PLAN_OUTPUTS({"output_format": "interval"}, tmp_path) == [
        tmp_path / "Extract genomic DNA 1" / "output.interval",
    ]


def test_extract_genomic_dna_renders_char_delimited_fasta_header(tmp_path: Path) -> None:
    node_class = _node_class("Extract genomic DNA 1")
    helper = _galaxy_helper(tmp_path, "extract_genomic_dna.py") / "extract_genomic_dna.py"

    assert node_class.render_command(
        {
            "input": "mm9_input1.gff",
            "genome": "mm9",
            "input_format": "gff",
            "interpret_features": "no",
            "reference_genome_source": "history",
            "reference_genome": "mm9.fasta",
            "output_format": "fasta",
            "fasta_header_type": "char_delimited",
            "fasta_header_delimiter": "tilde",
            "script_path": str(helper),
            "output": "/work/Extract genomic DNA 1",
        }
    ) == (
        f"mkdir -p '/work/Extract genomic DNA 1/output_dir' && python {shlex.quote(str(helper))} "
        "--input mm9_input1.gff --genome mm9 --input_format gff --columns 1,4,5,7 "
        "--interpret_features no --reference_genome_source history --reference_genome mm9.fasta "
        "--output_format fasta --fasta_header_type char_delimited --fasta_header_delimiter tilde "
        "--output '/work/Extract genomic DNA 1/output.fasta'"
        f" && {{ [ -s '/work/Extract genomic DNA 1/output.fasta' ] || ! grep -qvE '^(#|[[:space:]]*$)' mm9_input1.gff || "
        f"{{ echo {shlex.quote(node_class.NOTHING_EXTRACTED)} >&2; exit 1; }}; }}"
    )


def test_extract_genomic_dna_validates_required_inputs_and_options() -> None:
    node_class = _node_class("Extract genomic DNA 1")

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "targets.interval"}) == "genome is required"
    assert node_class.VALIDATE_INPUTS({"input": "targets.interval", "genome": "mm9"}) == "reference_genome is required"
    assert node_class.VALIDATE_INPUTS(
        {"input": "targets.interval", "genome": "mm9", "reference_genome": "mm9.2bit", "input_format": "bed"}
    ) == "input_format must be one of: interval, gff"
    assert node_class.VALIDATE_INPUTS(
        {
            "input": "targets.interval",
            "genome": "mm9",
            "reference_genome": "mm9.2bit",
            "input_format": "interval",
            "columns": "1,2,3",
        }
    ) == "columns must contain 5 comma-separated 1-based columns for interval input"
    assert node_class.VALIDATE_INPUTS(
        {
            "input": "targets.gff",
            "genome": "mm9",
            "reference_genome": "mm9.2bit",
            "input_format": "gff",
            "interpret_features": "maybe",
        }
    ) == "interpret_features must be one of: yes, no"
    assert node_class.VALIDATE_INPUTS(
        {
            "input": "targets.interval",
            "genome": "mm9",
            "reference_genome": "mm9.2bit",
            "reference_genome_source": "remote",
        }
    ) == "reference_genome_source must be one of: cached, history"
    assert node_class.VALIDATE_INPUTS(
        {
            "input": "targets.interval",
            "genome": "mm9",
            "reference_genome": "mm9.2bit",
            "output_format": "bed",
        }
    ) == "output_format must be one of: fasta, interval"
    assert node_class.VALIDATE_INPUTS(
        {
            "input": "targets.interval",
            "genome": "mm9",
            "reference_genome": "mm9.2bit",
            "fasta_header_type": "name",
        }
    ) == "fasta_header_type must be one of: bedtools_getfasta_default, char_delimited"
    assert node_class.VALIDATE_INPUTS(
        {
            "input": "targets.interval",
            "genome": "mm9",
            "reference_genome": "mm9.2bit",
            "fasta_header_type": "char_delimited",
            "fasta_header_delimiter": "space",
        }
    ) == "fasta_header_delimiter must be one of: underscore, semicolon, comma, tilde, vertical_bar"
    assert node_class.VALIDATE_INPUTS(
        {"input": "targets.interval", "genome": "mm9", "reference_genome": "mm9.2bit"}
    ) is True
    # Only the strand column may be missing (0).
    given = {"input": "targets.interval", "genome": "mm9", "reference_genome": "mm9.2bit"}
    assert node_class.VALIDATE_INPUTS({**given, "columns": "1,2,3,0,1"}) is True
    assert node_class.VALIDATE_INPUTS({**given, "columns": "1,2,3,6,0"}) == (
        "columns must contain 5 comma-separated 1-based columns for interval input"
    )


@pytest.mark.parametrize(
    ("lines", "written", "accepted"),
    [("chr1\t1\t9\n", ">x\nACGT\n", True), ("chr1\t1\t9\n", "", False), ("#chrom\n\n", "", True), ("", "", True)],
)
def test_extract_genomic_dna_fails_when_every_line_was_skipped(
    tmp_path: Path, lines: str, written: str, accepted: bool
) -> None:
    node_class = _node_class("Extract genomic DNA 1")
    (tmp_path / "in.bed").write_text(lines, encoding="utf-8", newline="\n")
    step = tmp_path / "workspace" / "runs" / "run-1" / "step_1" / node_class.NODE_ID
    step.mkdir(parents=True)
    (step / "output.fasta").write_text(written, encoding="utf-8", newline="\n")
    helper = _galaxy_helper(tmp_path, "extract_genomic_dna.py") / "extract_genomic_dna.py"
    command = node_class.render_command(
        {"input": (tmp_path / "in.bed").as_posix(), "genome": "mm9", "reference_genome": "mm9.2bit",
         "script_path": str(helper), "output": step.as_posix()}
    )
    check = command[command.index("{ [ -s "):]

    ran = subprocess.run([posix_shell_program(), "-c", check], capture_output=True, text=True, timeout=60)

    assert (ran.returncode == 0) is accepted
    assert ("No sequence was extracted" in ran.stderr) is not accepted


def test_barcode_splitter_exposes_galaxy_metadata_and_software_doi() -> None:
    info = shared_builtin_registry().object_info()["barcode_splitter"]

    assert info["display_name"] == "Barcode Splitter"
    assert info["category"] == "sequence"
    assert info["description"] == "Split FASTQ reads into barcode-specific files using one or more index reads."
    assert info["input"]["required"]["bcfile"][0] == "TSV"
    assert info["input"]["optional"]["run_type"][1]["options"] == ["single", "paired", "flexible"]
    assert info["input"]["optional"]["mismatches"][1]["default"] == 1
    assert info["input"]["optional"]["mismatches"][1]["min"] == 0
    assert info["input"]["optional"]["mismatches"][1]["max"] == 2
    assert info["input"]["optional"]["barcodes_at_end"][1]["default"] is False
    assert info["input"]["optional"]["split_all"][1]["default"] is False
    assert info["input"]["optional"]["idxfiles"][1]["multiple"] is True
    assert info["input"]["optional"]["flexible_seqfiles"][1]["is_list"] is True
    assert info["output"] == ["TSV", "DIRECTORY"]
    assert info["output_name"] == ["summary", "split_output"]
    assert info["required_executables"] == ["barcode_splitter"]
    assert info["required_conda_packages"] == ["barcode_splitter"]
    assert info["documentation_url"] == "https://bitbucket.org/princeton_genomics/barcode_splitter/"
    assert info["citation_dois"] == ["10.5281/zenodo.2566616"]
    assert info["citation_urls"] == [
        "https://doi.org/10.5281/zenodo.2566616",
        "https://bitbucket.org/princeton_genomics/barcode_splitter/",
    ]
    assert "Barcode Splitter" in info["citation_text"]
    assert "index reads" in info["search_aliases"]


def test_barcode_splitter_renders_single_end_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("barcode_splitter")

    assert node_class.render_command(
        {
            "bcfile": "barcodes.tsv",
            "snglinput": "read 1.fastq",
            "idxfiles": ["index1.fastq", "index two.fastq"],
            "idxreadnames": ["index1", "index2"],
            "mismatches": 2,
            "split_all": True,
            "format": "fastq",
            "output": "/work/barcode_splitter",
        }
    ) == (
        "mkdir -p /work/barcode_splitter/split && barcode_splitter --bcfile barcodes.tsv --mismatches 2 "
        "--galaxy --prefix split/ 'read 1.fastq' index1.fastq 'index two.fastq' "
        "--idxread 2 3 --format fastq --suffix .fastq --split_all > /work/barcode_splitter/summary.tsv"
    )
    assert node_class.RUN_IN_NODE_OUTPUT_DIR is True
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "barcode_splitter" / "summary.tsv",
        tmp_path / "barcode_splitter" / "split",
    ]


def test_barcode_splitter_renders_paired_command_with_barcodes_at_end() -> None:
    node_class = _node_class("barcode_splitter")

    assert node_class.render_command(
        {
            "bcfile": "dual barcodes.tsv",
            "run_type": "paired",
            "fwdinput": "forward.fastq",
            "revinput": "reverse.fastq",
            "idxfiles": ["i7.fastq"],
            "mismatches": 0,
            "barcodes_at_end": True,
            "output": "/work/barcode_splitter",
        }
    ) == (
        "mkdir -p /work/barcode_splitter/split && barcode_splitter --bcfile 'dual barcodes.tsv' --mismatches 0 "
        "--galaxy --barcodes_at_end --prefix split/ forward.fastq reverse.fastq i7.fastq "
        "--idxread 3 --format fastq --suffix .fastq > /work/barcode_splitter/summary.tsv"
    )


def test_barcode_splitter_renders_flexible_command_and_auto_split_all() -> None:
    node_class = _node_class("barcode_splitter")

    assert node_class.render_command(
        {
            "bcfile": "dual.tsv",
            "run_type": "flexible",
            "flexible_seqfiles": [
                {"input": "read1.fastq", "readtype": "single", "readname": "read1"},
                {"input": "read2.fastq", "readtype": "singleindex", "readname": "read2"},
                {"input": "index2.fastq", "readtype": "index", "readname": "index2"},
            ],
            "mismatches": 2,
            "split_all": False,
            "format": "fastqsanger",
            "output": "/work/barcode_splitter",
        }
    ) == (
        "mkdir -p /work/barcode_splitter/split && barcode_splitter --bcfile dual.tsv --mismatches 2 "
        "--galaxy --prefix split/ read1.fastq read2.fastq index2.fastq "
        "--idxread 2 3 --format fastqsanger --suffix .fastqsanger --split_all "
        "> /work/barcode_splitter/summary.tsv"
    )


def test_barcode_splitter_validates_required_inputs_modes_and_index_reads() -> None:
    node_class = _node_class("barcode_splitter")

    assert node_class.VALIDATE_INPUTS({}) == "bcfile is required"
    assert node_class.VALIDATE_INPUTS({"bcfile": "barcodes.tsv", "run_type": "bad"}) == (
        "run_type must be one of: single, paired, flexible"
    )
    assert node_class.VALIDATE_INPUTS({"bcfile": "barcodes.tsv", "mismatches": 3}) == "mismatches must be between 0 and 2"
    assert node_class.VALIDATE_INPUTS({"bcfile": "barcodes.tsv", "format": "fasta"}) == (
        "format must be one of: fastq, fastqsanger, fastqsolexa, fastqillumina"
    )
    assert node_class.VALIDATE_INPUTS({"bcfile": "barcodes.tsv", "run_type": "single"}) == "snglinput is required"
    assert node_class.VALIDATE_INPUTS({"bcfile": "barcodes.tsv", "run_type": "single", "snglinput": "reads.fastq"}) == (
        "at least one index read is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"bcfile": "barcodes.tsv", "run_type": "paired", "fwdinput": "forward.fastq", "idxfiles": ["i7.fastq"]}
    ) == "revinput is required"
    assert node_class.VALIDATE_INPUTS({"bcfile": "barcodes.tsv", "run_type": "flexible", "flexible_seqfiles": []}) == (
        "flexible_seqfiles must include at least one read"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "bcfile": "barcodes.tsv",
            "run_type": "flexible",
            "flexible_seqfiles": [{"input": "reads.fastq", "readtype": "single"}],
        }
    ) == "at least one index read is required"
    assert node_class.VALIDATE_INPUTS(
        {
            "bcfile": "barcodes.tsv",
            "run_type": "flexible",
            "flexible_seqfiles": [{"input": "reads.fastq", "readtype": "weird"}],
        }
    ) == "readtype must be one of: single, forward, reverse, index, singleindex, forwardindex, reverseindex"
    assert node_class.VALIDATE_INPUTS(
        {"bcfile": "barcodes.tsv", "run_type": "single", "snglinput": "reads.fastq", "idxfiles": ["i7.fastq"]}
    ) is True


def test_chopin2_renders_supervised_learning_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chopin2")
    node_info = shared_builtin_registry().object_info()["chopin2"]

    assert node_info["display_name"] == "chopin2"
    assert node_info["category"] == "ai"
    assert node_info["description"] == "Domain-agnostic supervised learning with hyperdimensional computing."
    assert node_info["input"]["required"]["dataset"][0] == "FILE"
    assert node_info["input"]["optional"]["dataset_ext"][1]["default"] == "csv"
    assert node_info["input"]["optional"]["dataset_ext"][1]["options"] == ["csv", "tabular"]
    assert node_info["input"]["optional"]["dimensionality"][1]["default"] == 10000
    assert node_info["input"]["optional"]["dimensionality"][1]["min"] == 100
    assert node_info["input"]["optional"]["levels"][1]["default"] == 1000
    assert node_info["input"]["optional"]["levels"][1]["min"] == 2
    assert node_info["input"]["optional"]["enable_fs"][1]["default"] is False
    assert node_info["input"]["optional"]["accuracy_threshold"][1]["max"] == 100
    assert node_info["output"] == ["TSV", "TSV"]
    assert node_info["output_name"] == ["summary", "selection"]
    assert node_info["required_executables"] == ["chopin2"]
    assert node_info["required_conda_packages"] == ["chopin2"]
    assert node_info["documentation_url"] == "https://github.com/cumbof/chopin2"
    assert node_info["citation_dois"] == ["10.3390/a13090233"]
    assert node_info["citation_urls"] == ["https://doi.org/10.3390/a13090233"]
    assert "A Brain-Inspired Hyperdimensional Computing Approach" in node_info["citation_text"]
    assert "hyperdimensional computing" in node_info["search_aliases"]
    assert "feature selection" in node_info["search_aliases"]
    assert node_info["version"] == "1.0.9.post1+galaxy0"

    assert node_class.render_command(
        {
            "dataset": "iris data.csv",
            "dataset_ext": "csv",
            "dataset_identifier": "iris.csv",
            "dimensionality": 1000,
            "levels": 100,
            "retrain": 10,
            "folds": 5,
            "enable_fs": True,
            "group_min": 2,
            "accuracy_threshold": 70.5,
            "accuracy_uncertainty_perc": 4.5,
            "threads": 8,
            "output": "/work/chopin2",
        }
    ) == (
        "mkdir -p /work/chopin2 && cd /work/chopin2 && ln -s 'iris data.csv' iris.csv && "
        "threads=${GALAXY_SLOTS:-8} && cores=$(getconf _NPROCESSORS_ONLN) && "
        "chopin2 --dataset iris.csv --fieldsep , --dimensionality 1000 --levels 100 --retrain 10 "
        "--stop --crossv_k 5 --select_features --group_min 2 --accuracy_threshold 70.5 "
        "--accuracy_uncertainty_perc 4.5 --dump --cleanup --nproc $((threads < cores ? threads : cores)) --verbose"
    )
    assert node_class.render_command(
        {
            "dataset": "iris.tsv",
            "dataset_ext": "tabular",
            "output": "/work/chopin2",
        }
    ) == (
        "mkdir -p /work/chopin2 && cd /work/chopin2 && ln -s iris.tsv iris.tsv && "
        "threads=${GALAXY_SLOTS:-4} && cores=$(getconf _NPROCESSORS_ONLN) && "
        "chopin2 --dataset iris.tsv --fieldsep $'\\t' --dimensionality 10000 --levels 1000 --retrain 0 "
        "--stop --crossv_k 2 --dump --cleanup --nproc $((threads < cores ? threads : cores)) --verbose"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "chopin2" / "summary.txt"]
    assert node_class.PLAN_OUTPUTS({"enable_fs": True}, tmp_path) == [
        tmp_path / "chopin2" / "summary.txt",
        tmp_path / "chopin2" / "selection.txt",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "dataset is required"
    assert node_class.VALIDATE_INPUTS({"dataset": "iris.csv", "dataset_ext": "xlsx"}) == (
        "dataset_ext must be one of: csv, tabular"
    )
    assert node_class.VALIDATE_INPUTS({"dataset": "iris.csv", "dimensionality": 99}) == (
        "dimensionality must be greater than or equal to 100"
    )
    assert node_class.VALIDATE_INPUTS({"dataset": "iris.csv", "levels": 1}) == (
        "levels must be greater than or equal to 2"
    )
    assert node_class.VALIDATE_INPUTS({"dataset": "iris.csv", "retrain": -1}) == (
        "retrain must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"dataset": "iris.csv", "folds": 1}) == (
        "folds must be greater than or equal to 2"
    )
    assert node_class.VALIDATE_INPUTS({"dataset": "iris.csv", "enable_fs": True, "group_min": 0}) == (
        "group_min must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"dataset": "iris.csv", "enable_fs": True, "accuracy_threshold": 101}) == (
        "accuracy_threshold must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS(
        {"dataset": "iris.csv", "enable_fs": True, "accuracy_uncertainty_perc": -1}
    ) == "accuracy_uncertainty_perc must be between 0 and 100"
    assert node_class.VALIDATE_INPUTS({"dataset": "iris.csv", "enable_fs": True}) is True


def test_ampligone_renders_primer_removal_command_and_optional_export(tmp_path: Path) -> None:
    node_class = _node_class("ampligone")
    info = shared_builtin_registry().object_info()["ampligone"]

    assert info["output"] == ["FASTQ", "BED"]
    assert info["output_name"] == ["cleaned_reads", "primer_coordinates"]
    assert "10.5281/zenodo.7684307" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input": "reads.fastq.gz",
            "input_ext": "fastqsanger.gz",
            "reference": "SARS CoV 2.fa",
            "primers": "ARTIC primers.fasta",
            "primers_ext": "fasta",
            "export_primers": True,
            "amplicon_type": "fragmented",
            "fragment_lookaround_size": 15,
            "error_rate": 0.08,
            "threads": 8,
            "output": "/work/ampligone",
        }
    ) == [
        "ln",
        "-sf",
        "reads.fastq.gz",
        "/work/ampligone/reads.fastq.gz",
        "&&",
        "touch",
        "/work/ampligone/cleaned_reads.fastq.gz",
        "&&",
        "ln",
        "-sf",
        "/work/ampligone/cleaned_reads.fastq.gz",
        "/work/ampligone/output.fastq.gz",
        "&&",
        "ln",
        "-sf",
        "SARS CoV 2.fa",
        "/work/ampligone/reference.fasta",
        "&&",
        "ln",
        "-sf",
        "ARTIC primers.fasta",
        "/work/ampligone/primers.fasta",
        "&&",
        "touch",
        "/work/ampligone/primer_coordinates.bed",
        "&&",
        "ln",
        "-sf",
        "/work/ampligone/primer_coordinates.bed",
        "/work/ampligone/primers.bed",
        "&&",
        "ampligone",
        "--input",
        "/work/ampligone/reads.fastq.gz",
        "--reference",
        "/work/ampligone/reference.fasta",
        "--primers",
        "/work/ampligone/primers.fasta",
        "--threads",
        "${GALAXY_SLOTS:-8}",
        "--amplicon-type",
        "fragmented",
        "--fragment-lookaround-size",
        "15",
        "--error-rate",
        "0.08",
        "--export-primers",
        "/work/ampligone/primers.bed",
        "--output",
        "/work/ampligone/output.fastq.gz",
    ]

    assert node_class.PLAN_OUTPUTS({"input_ext": "fastqsanger.gz", "primers_ext": "fasta", "export_primers": True}, tmp_path) == [
        tmp_path / "ampligone" / "cleaned_reads.fastq.gz",
        tmp_path / "ampligone" / "primer_coordinates.bed",
    ]
    assert node_class.PLAN_OUTPUTS({"input_ext": "bam", "primers_ext": "bed", "export_primers": True}, tmp_path) == [
        tmp_path / "ampligone" / "cleaned_reads.fastq",
    ]


def test_tracy_basecall_renders_chromatogram_basecall_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("tracy_basecall")
    info = shared_builtin_registry().object_info()["tracy_basecall"]

    assert info["display_name"] == "tracy Basecall"
    assert info["description"] == "Basecall a Sanger chromatogram trace file with Tracy."
    assert info["input"]["required"]["tracefile"][0] == "FILE"
    assert info["input"]["optional"]["pratio"][1]["default"] == 0.33
    assert info["input"]["optional"]["pratio"][1]["min"] == 0
    assert info["input"]["optional"]["format"][1]["default"] == "fasta"
    assert info["input"]["optional"]["format"][1]["options"] == ["fasta", "fastq", "tsv", "json"]
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["basecalls"]
    assert info["documentation_url"] == "https://www.gear-genomics.com/docs/tracy/cli/#basecalling-a-chromatogram-trace-file"
    assert info["citation_dois"] == ["10.1186/s12864-020-6635-8"]
    assert info["citation_urls"] == ["https://doi.org/10.1186/s12864-020-6635-8"]
    assert "Sanger chromatogram trace files" in info["citation_text"]
    assert "tracy Sanger basecalling" in info["search_aliases"]
    assert node_class.render_command(
        {
            "tracefile": "input1_r.ab1",
            "output": "/work/tracy_basecall",
        }
    ) == [
        "tracy",
        "basecall",
        "--pratio",
        "0.33",
        "--format",
        "fasta",
        "--output",
        "/work/tracy_basecall/basecalls.fasta",
        "input1_r.ab1",
    ]
    assert node_class.render_command(
        {
            "tracefile": "trace file.scf",
            "pratio": 0.2,
            "format": "json",
            "output": "/work/tracy basecall",
        }
    ) == [
        "tracy",
        "basecall",
        "--pratio",
        "0.2",
        "--format",
        "json",
        "--output",
        "/work/tracy basecall/basecalls.json",
        "trace file.scf",
    ]
    assert node_class.PLAN_OUTPUTS({"format": "fasta"}, tmp_path) == [tmp_path / "tracy_basecall" / "basecalls.fasta"]
    assert node_class.PLAN_OUTPUTS({"format": "fastq"}, tmp_path) == [tmp_path / "tracy_basecall" / "basecalls.fastq"]
    assert node_class.PLAN_OUTPUTS({"format": "tsv"}, tmp_path) == [tmp_path / "tracy_basecall" / "basecalls.tsv"]
    assert node_class.PLAN_OUTPUTS({"format": "json"}, tmp_path) == [tmp_path / "tracy_basecall" / "basecalls.json"]
    assert node_class.VALIDATE_INPUTS({}) == "tracefile is required"
    assert node_class.VALIDATE_INPUTS({"tracefile": "input.ab1", "pratio": -0.1}) == "pratio must be >= 0"
    assert node_class.VALIDATE_INPUTS({"tracefile": "input.ab1", "pratio": "bad"}) == "pratio must be a number"
    assert node_class.VALIDATE_INPUTS({"tracefile": "input.ab1", "format": "xml"}) == (
        "format must be one of: fasta, fastq, tsv, json"
    )
    assert node_class.VALIDATE_INPUTS({"tracefile": "input.ab1", "format": "fastq"}) is True


def test_tracy_align_renders_trace_alignment_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("tracy_align")
    info = shared_builtin_registry().object_info()["tracy_align"]

    assert info["display_name"] == "tracy Align"
    assert info["description"] == "Align a Sanger chromatogram trace file to a FASTA, ABI, or SCF reference with Tracy."
    assert info["input"]["required"]["reference"][0] == "FILE"
    assert info["input"]["required"]["tracefile"][0] == "FILE"
    assert info["input"]["optional"]["index_genome"][1]["default"] is False
    assert info["input"]["optional"]["kmer"][1]["default"] == 15
    assert info["input"]["optional"]["support"][1]["default"] == 3
    assert info["input"]["optional"]["gapopen"][1]["default"] == -10
    assert info["input"]["optional"]["optional_outputs"][1]["multiple"] is True
    assert info["input"]["optional"]["optional_outputs"][1]["options"] == ["json", "tabular"]
    assert info["output"] == ["TXT", "FASTA", "JSON", "TSV"]
    assert info["output_name"] == ["report", "alignment", "json", "stats"]
    assert info["documentation_url"] == "https://www.gear-genomics.com/docs/tracy/cli/#trace-alignment"
    assert info["citation_dois"] == ["10.1186/s12864-020-6635-8"]
    assert "Sanger chromatogram trace files" in info["citation_text"]
    assert "tracy trace alignment" in info["search_aliases"]
    assert node_class.render_command(
        {
            "reference": "reference.fa",
            "tracefile": "input1_r.ab1",
            "output": "/work/tracy_align",
        }
    ) == (
        "tracy align --reference reference.fa --pratio 0.33 --kmer 15 --support 3 --maxindel 1000 "
        "--trim 0 --trimLeft 50 --trimRight 50 --linelimit 60 --gapopen -10 --gapext -4 --match 3 "
        "--mismatch -5 --output /work/tracy_align input1_r.ab1"
    )
    assert node_class.render_command(
        {
            "reference": "large reference.fa",
            "tracefile": "trace file.scf",
            "index_genome": True,
            "pratio": 0.2,
            "kmer": 17,
            "support": 4,
            "maxindel": 500,
            "trim": 3,
            "trimLeft": 20,
            "trimRight": 25,
            "linelimit": 80,
            "gapopen": -12,
            "gapext": -3,
            "match": 4,
            "mismatch": -6,
            "optional_outputs": ["json", "tabular"],
            "output": "/work/tracy align",
        }
    ) == (
        "bgzip -c 'large reference.fa' > '/work/tracy align/genome.fasta.gz' && "
        "tracy index -o '/work/tracy align/genome.fasta.fm9' '/work/tracy align/genome.fasta.gz' && "
        "tracy align --reference '/work/tracy align/genome.fasta.gz' --pratio 0.2 --kmer 17 --support 4 "
        "--maxindel 500 --trim 3 --trimLeft 20 --trimRight 25 --linelimit 80 --gapopen -12 --gapext -3 "
        "--match 4 --mismatch -6 --output '/work/tracy align' 'trace file.scf'"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "tracy_align" / "out.txt",
        tmp_path / "tracy_align" / "out.align.fa",
    ]
    assert node_class.PLAN_OUTPUTS({"optional_outputs": ["json", "tabular"]}, tmp_path) == [
        tmp_path / "tracy_align" / "out.txt",
        tmp_path / "tracy_align" / "out.align.fa",
        tmp_path / "tracy_align" / "out.json",
        tmp_path / "tracy_align" / "out.abif",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "reference is required"
    assert node_class.VALIDATE_INPUTS({"reference": "reference.fa"}) == "tracefile is required"
    assert node_class.VALIDATE_INPUTS({"reference": "reference.fa", "tracefile": "trace.ab1", "pratio": "bad"}) == (
        "pratio must be a number"
    )
    assert node_class.VALIDATE_INPUTS({"reference": "reference.fa", "tracefile": "trace.ab1", "kmer": 0}) == (
        "kmer must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"reference": "reference.fa", "tracefile": "trace.ab1", "gapopen": 1}) == (
        "gapopen must be <= 0"
    )
    assert node_class.VALIDATE_INPUTS(
        {"reference": "reference.fa", "tracefile": "trace.ab1", "optional_outputs": ["xml"]}
    ) == "optional_outputs contains unsupported values: xml"
    assert node_class.VALIDATE_INPUTS(
        {"reference": "reference.fa", "tracefile": "trace.ab1", "optional_outputs": ["json"]}
    ) is True


def test_tracy_assemble_renders_trace_assembly_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("tracy_assemble")
    info = shared_builtin_registry().object_info()["tracy_assemble"]

    assert info["display_name"] == "tracy Assemble"
    assert info["description"] == "Assemble overlapping Sanger chromatogram trace files into a consensus sequence with Tracy."
    assert info["input"]["required"]["tracefiles"][0] == "FILE"
    assert info["input"]["required"]["tracefiles"][1]["multiple"] is True
    assert info["input"]["optional"]["useref"][1]["default"] == "no"
    assert info["input"]["optional"]["format"][1]["options"] == ["fasta", "fastq"]
    assert info["input"]["optional"]["json_output"][1]["default"] is False
    assert info["output"] == ["FASTA", "FASTA", "JSON"]
    assert info["output_name"] == ["consensus", "alignment", "json"]
    assert info["documentation_url"] == "https://www.gear-genomics.com/docs/tracy/cli/#trace-assembly"
    assert info["citation_dois"] == ["10.1186/s12864-020-6635-8"]
    assert "Sanger chromatogram trace files" in info["citation_text"]
    assert "tracy trace assembly" in info["search_aliases"]
    assert node_class.render_command(
        {
            "tracefiles": ["input1_f.ab1", "input1_r.ab1"],
            "output": "/work/tracy_assemble",
        }
    ) == (
        "tracy assemble --pratio 0.33 --trim 4 --fracmatch 0.5 --called 0.1 --format fasta "
        "--gapopen -10 --gapext -4 --match 3 --mismatch -5 input1_f.ab1 input1_r.ab1 && "
        "mv out.cons.fa /work/tracy_assemble/out.cons.fa"
    )
    assert node_class.render_command(
        {
            "tracefiles": ["forward trace.ab1", "reverse trace.scf"],
            "useref": "yes",
            "reference": "reference genome.fa",
            "incref": True,
            "pratio": 0.2,
            "trim": 6,
            "fracmatch": 0.7,
            "called": 0.25,
            "format": "fastq",
            "inccons": True,
            "gapopen": -12,
            "gapext": -3,
            "match": 4,
            "mismatch": -6,
            "json_output": True,
            "output": "/work/tracy assemble",
        }
    ) == (
        "tracy assemble --reference 'reference genome.fa' --incref --pratio 0.2 --trim 6 --fracmatch 0.7 "
        "--called 0.25 --format fastq --inccons --gapopen -12 --gapext -3 --match 4 --mismatch -6 "
        "'forward trace.ab1' 'reverse trace.scf' && mv out.cons.fq '/work/tracy assemble/out.cons.fq'"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "tracy_assemble" / "out.cons.fa",
        tmp_path / "tracy_assemble" / "out.align.fa",
    ]
    assert node_class.PLAN_OUTPUTS({"format": "fastq", "json_output": True}, tmp_path) == [
        tmp_path / "tracy_assemble" / "out.cons.fq",
        tmp_path / "tracy_assemble" / "out.align.fa",
        tmp_path / "tracy_assemble" / "out.json",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "at least one tracefile is required"
    assert node_class.VALIDATE_INPUTS({"tracefiles": ["input.ab1"], "useref": "maybe"}) == "useref must be one of: yes, no"
    assert node_class.VALIDATE_INPUTS({"tracefiles": ["input.ab1"], "useref": "yes"}) == (
        "reference is required when useref is yes"
    )
    assert node_class.VALIDATE_INPUTS({"tracefiles": ["input.ab1"], "format": "json"}) == "format must be one of: fasta, fastq"
    assert node_class.VALIDATE_INPUTS({"tracefiles": ["input.ab1"], "trim": 0}) == "trim must be >= 1"
    assert node_class.VALIDATE_INPUTS({"tracefiles": ["input.ab1"], "fracmatch": 1.2}) == "fracmatch must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"tracefiles": ["input.ab1"], "called": -0.1}) == "called must be >= 0"
    assert node_class.VALIDATE_INPUTS({"tracefiles": ["input.ab1"], "gapext": 1}) == "gapext must be <= 0"
    assert node_class.VALIDATE_INPUTS({"tracefiles": ["input.ab1", "input2.scf"], "format": "fastq"}) is True


def test_tracy_decompose_renders_heterozygous_decomposition_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("tracy_decompose")
    info = shared_builtin_registry().object_info()["tracy_decompose"]

    assert info["display_name"] == "tracy Decompose"
    assert info["description"] == "Decompose heterozygous Sanger chromatogram mutations and optionally call variants with Tracy."
    assert info["input"]["required"]["genome"][0] == "FILE"
    assert info["input"]["required"]["tracefile"][0] == "FILE"
    assert info["input"]["optional"]["index_genome"][1]["default"] is False
    assert info["input"]["optional"]["callVariants"][1]["default"] is False
    assert info["input"]["optional"]["optional_outputs"][1]["multiple"] is True
    assert info["input"]["optional"]["optional_outputs"][1]["options"] == ["json", "tabular"]
    assert info["output"] == ["FASTA", "FASTA", "FASTA", "JSON", "TSV", "BCF"]
    assert info["output_name"] == ["allele1", "allele2", "both_alleles", "json", "stats", "variants"]
    assert info["documentation_url"] == "https://www.gear-genomics.com/docs/tracy/cli/#deconvolution-of-heterozygous-mutations"
    assert info["citation_dois"] == ["10.1186/s12864-020-6635-8"]
    assert "Sanger chromatogram trace files" in info["citation_text"]
    assert "tracy heterozygous deconvolution" in info["search_aliases"]
    assert node_class.render_command(
        {
            "genome": "reference.fa",
            "tracefile": "input1_r.ab1",
            "output": "/work/tracy_decompose",
        }
    ) == (
        "tracy decompose --genome reference.fa --pratio 0.33 --kmer 15 --support 3 --maxindel 1000 "
        "--trim 0 --trimLeft 50 --trimRight 50 --linelimit 60 --gapopen -10 --gapext -4 --match 3 "
        "--mismatch -5 --output /work/tracy_decompose input1_r.ab1"
    )
    assert node_class.render_command(
        {
            "genome": "large genome.fa",
            "tracefile": "trace file.scf",
            "index_genome": True,
            "callVariants": True,
            "pratio": 0.2,
            "kmer": 17,
            "support": 4,
            "maxindel": 500,
            "trim": 3,
            "trimLeft": 20,
            "trimRight": 25,
            "linelimit": 80,
            "gapopen": -12,
            "gapext": -3,
            "match": 4,
            "mismatch": -6,
            "optional_outputs": ["json", "tabular"],
            "output": "/work/tracy decompose",
        }
    ) == (
        "bgzip -c 'large genome.fa' > '/work/tracy decompose/genome.fasta.gz' && "
        "tracy index -o '/work/tracy decompose/genome.fasta.fm9' '/work/tracy decompose/genome.fasta.gz' && "
        "tracy decompose --genome '/work/tracy decompose/genome.fasta.gz' --callVariants --pratio 0.2 --kmer 17 "
        "--support 4 --maxindel 500 --trim 3 --trimLeft 20 --trimRight 25 --linelimit 80 --gapopen -12 "
        "--gapext -3 --match 4 --mismatch -6 --output '/work/tracy decompose' 'trace file.scf'"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "tracy_decompose" / "out.align1",
        tmp_path / "tracy_decompose" / "out.align2",
        tmp_path / "tracy_decompose" / "out.align3",
    ]
    assert node_class.PLAN_OUTPUTS({"callVariants": True, "optional_outputs": ["json", "tabular"]}, tmp_path) == [
        tmp_path / "tracy_decompose" / "out.align1",
        tmp_path / "tracy_decompose" / "out.align2",
        tmp_path / "tracy_decompose" / "out.align3",
        tmp_path / "tracy_decompose" / "out.json",
        tmp_path / "tracy_decompose" / "out.abif",
        tmp_path / "tracy_decompose" / "out.bcf",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "genome is required"
    assert node_class.VALIDATE_INPUTS({"genome": "reference.fa"}) == "tracefile is required"
    assert node_class.VALIDATE_INPUTS({"genome": "reference.fa", "tracefile": "trace.ab1", "pratio": "bad"}) == (
        "pratio must be a number"
    )
    assert node_class.VALIDATE_INPUTS({"genome": "reference.fa", "tracefile": "trace.ab1", "kmer": 0}) == (
        "kmer must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"genome": "reference.fa", "tracefile": "trace.ab1", "gapopen": 1}) == (
        "gapopen must be <= 0"
    )
    assert node_class.VALIDATE_INPUTS(
        {"genome": "reference.fa", "tracefile": "trace.ab1", "optional_outputs": ["xml"]}
    ) == "optional_outputs contains unsupported values: xml"
    assert node_class.VALIDATE_INPUTS(
        {"genome": "reference.fa", "tracefile": "trace.ab1", "optional_outputs": ["json"], "callVariants": True}
    ) is True
