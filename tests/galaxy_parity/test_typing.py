from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_autobigs_cli_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["autobigs-cli"]

    assert node_info["display_name"] == "autoBIGS.cli"
    assert node_info["category"] == "typing"
    assert node_info["description"] == "Automated MLST typing with BIGSdb sequence definition databases."
    assert node_info["output"] == ["CSV", "CSV"]
    assert node_info["output_name"] == ["mlst_profiles_output", "info_schemes_out"]
    assert node_info["required_executables"] == ["autoBIGS"]
    assert node_info["required_conda_packages"] == ["autobigs-cli"]
    assert node_info["documentation_url"] == "https://github.com/Syph-and-VPD-Lab/autoBIGS.cli"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/Syph-and-VPD-Lab/autoBIGS.cli"]
    assert "Syph-and-VPD-Lab/autoBIGS.cli" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "MLST" in node_info["search_aliases"]
    assert node_info["input"]["required"]["bigsdb"][0] == "STRING"
    assert node_info["input"]["optional"]["operation"][1]["default"] == "st"
    assert node_info["input"]["optional"]["operation"][1]["options"] == ["st", "info"]
    assert node_info["input"]["optional"]["database_origin"][1]["options"] == ["pubmlst", "institutpasteur"]
    assert node_info["input"]["optional"]["scheme"][1]["default"] == "MLST"
    assert node_info["input"]["optional"]["fasta"][1]["is_list"] is True


def test_autobigs_cli_renders_sequence_typing_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("autobigs-cli")

    assert node_class.render_command(
        {
            "bigsdb": "pubmlst_bordetella_seqdef",
            "fasta": ["tohama I.fasta", "B3921.fasta"],
            "scheme": "MLST",
            "output": "/work/autobigs-cli",
        }
    ) == (
        "autoBIGS st --scheme-name MLST 'tohama I.fasta' B3921.fasta "
        "pubmlst_bordetella_seqdef /work/autobigs-cli/mlst_profiles_output.csv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "autobigs-cli" / "mlst_profiles_output.csv"]


def test_autobigs_cli_renders_info_command(tmp_path: Path) -> None:
    node_class = _node_class("autobigs-cli")

    assert node_class.render_command(
        {
            "operation": "info",
            "database_origin": "institutpasteur",
            "bigsdb": "pubmlst_bordetella_seqdef",
            "output": "/work/autobigs-cli",
        }
    ) == (
        "autoBIGS info --retrieve-bigsdb-schemes pubmlst_bordetella_seqdef "
        "--csv /work/autobigs-cli/info_schemes_out.csv"
    )
    assert node_class.PLAN_OUTPUTS({"operation": "info"}, tmp_path) == [
        tmp_path / "autobigs-cli" / "info_schemes_out.csv",
    ]


def test_autobigs_cli_validates_operation_database_and_mode_inputs() -> None:
    node_class = _node_class("autobigs-cli")

    assert node_class.VALIDATE_INPUTS({}) == "bigsdb is required"
    assert node_class.VALIDATE_INPUTS({"bigsdb": "pubmlst_bordetella_seqdef", "operation": "bad"}) == (
        "operation must be one of: st, info"
    )
    assert node_class.VALIDATE_INPUTS({"bigsdb": "pubmlst_bordetella_seqdef", "database_origin": "bad"}) == (
        "database_origin must be one of: pubmlst, institutpasteur"
    )
    assert node_class.VALIDATE_INPUTS({"bigsdb": "pubmlst_bordetella_seqdef"}) == "fasta is required for st operation"
    assert node_class.VALIDATE_INPUTS({"bigsdb": "pubmlst_bordetella_seqdef", "fasta": "sample.fasta", "scheme": ""}) == (
        "scheme is required for st operation"
    )
    assert node_class.VALIDATE_INPUTS({"operation": "info", "bigsdb": "pubmlst_bordetella_seqdef"}) is True
    assert node_class.VALIDATE_INPUTS({"bigsdb": "pubmlst_bordetella_seqdef", "fasta": "sample.fasta"}) is True


def test_mlst_exposes_iuc_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["mlst"]

    assert node_info["display_name"] == "MLST"
    assert node_info["category"] == "typing"
    assert node_info["description"] == "Scan genome assemblies against PubMLST schemes with Torsten Seemann's MLST."
    assert node_info["output"] == ["TSV", "FASTA"]
    assert node_info["output_name"] == ["report", "novel_alleles"]
    assert node_info["required_executables"] == ["mlst"]
    assert node_info["required_conda_packages"] == ["mlst"]
    assert node_info["documentation_url"] == "https://github.com/tseemann/mlst"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/tseemann/mlst"]
    assert "Scan contig files against PubMLST typing schemes" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "PubMLST" in node_info["search_aliases"]
    assert "sequence typing" in node_info["search_aliases"]
    assert node_info["input"]["required"]["input_files"][0] == "FASTA"
    assert node_info["input"]["required"]["input_files"][1]["multiple"] is True
    assert node_info["input"]["optional"]["advanced"][1]["default"] == "simple"
    assert node_info["input"]["optional"]["advanced"][1]["options"] == ["simple", "advanced"]
    assert node_info["input"]["optional"]["set_scheme"][1]["options"] == ["auto", "list", "manual"]
    assert node_info["input"]["optional"]["scheme"][1]["default"] == ""
    assert node_info["input"]["optional"]["novel"][0] == "BOOLEAN"
    assert node_info["input"]["optional"]["legacy"][0] == "BOOLEAN"


def test_mlst_renders_simple_scan_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("mlst")

    assert node_class.render_command(
        {
            "input_files": ["MRSA 0252.fna", "Acetobacter.fna"],
            "input_labels": ["MRSA 0252.fna", "Acetobacter.fna"],
            "output": "/work/mlst",
        }
    ) == (
        "ln -s 'MRSA 0252.fna' 'MRSA 0252.fna' && "
        "ln -s Acetobacter.fna Acetobacter.fna && "
        "mlst --nopath --threads 1 'MRSA 0252.fna' Acetobacter.fna > /work/mlst/report.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "mlst" / "report.tsv",
    ]


def test_mlst_renders_advanced_manual_scheme_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("mlst")

    assert node_class.render_command(
        {
            "input_files": ["assembly.fa"],
            "advanced": "advanced",
            "minid": 99,
            "mincov": 80,
            "novel": True,
            "set_scheme": "manual",
            "scheme": "saureus",
            "legacy": True,
            "output": "/work/mlst",
        }
    ) == (
        "ln -s assembly.fa assembly.fa && "
        "mlst --nopath --threads 1 --minid=99 --mincov=80 "
        "--novel /work/mlst/novel_alleles.fasta --scheme=saureus --legacy assembly.fa > /work/mlst/report.tsv"
    )
    assert node_class.render_command(
        {
            "input_files": ["assembly.fa"],
            "advanced": "advanced",
            "set_scheme": "auto",
            "minscore": 70,
            "exclude": "ecoli_2,abaumannii",
            "output": "/work/mlst",
        }
    ) == (
        "ln -s assembly.fa assembly.fa && "
        "mlst --nopath --threads 1 --minscore=70 "
        "--exclude ecoli_2,abaumannii assembly.fa > /work/mlst/report.tsv"
    )
    assert node_class.PLAN_OUTPUTS({"advanced": "advanced", "novel": True}, tmp_path) == [
        tmp_path / "mlst" / "report.tsv",
        tmp_path / "mlst" / "novel_alleles.fasta",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "at least one input_files value is required"
    assert node_class.VALIDATE_INPUTS({"input_files": ["assembly.fa"], "advanced": "bad"}) == (
        "advanced must be one of: simple, advanced"
    )
    assert node_class.VALIDATE_INPUTS({"input_files": ["assembly.fa"], "advanced": "advanced", "minid": 101}) == (
        "minid must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"input_files": ["assembly.fa"], "advanced": "advanced", "mincov": -1}) == (
        "mincov must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"input_files": ["assembly.fa"], "advanced": "advanced", "set_scheme": "bad"}) == (
        "set_scheme must be one of: auto, list, manual"
    )
    assert node_class.VALIDATE_INPUTS({"input_files": ["assembly.fa"], "advanced": "advanced", "set_scheme": "manual"}) == (
        "scheme is required when set_scheme is list or manual"
    )
    assert node_class.VALIDATE_INPUTS({"input_files": ["assembly.fa"], "advanced": "advanced", "set_scheme": "auto"}) is True


@pytest.mark.parametrize("found", [True, False])
def test_mlst_without_novel_alleles_returns_the_report_alone(found: bool, tmp_path: Path) -> None:
    step = tmp_path / "mlst"

    class Tool:
        node_dir = tmp_path

        async def run_command(self, _command: Any, **_kwargs: Any) -> dict[str, Any]:
            (step / "report.tsv").write_text("", encoding="utf-8")
            if found:
                (step / "novel_alleles.fasta").write_text(">a", encoding="utf-8")
            return {"returncode": 0, "stdout": "", "stderr": ""}

    inputs = {"input_files": ["assembly.fa"], "advanced": "advanced", "novel": True}
    outputs = asyncio.run(_node_class("mlst")().run(context=Tool(), output_dir=str(tmp_path), **inputs))

    assert outputs == (str(step / "report.tsv"), str(step / "novel_alleles.fasta"))[: 1 + found]


def test_mlst_list_exposes_metadata_renders_command_and_outputs(tmp_path: Path) -> None:
    node_info = shared_builtin_registry().object_info()["mlst_list"]
    node_class = _node_class("mlst_list")

    assert node_info["display_name"] == "MLST List"
    assert node_info["category"] == "typing"
    assert node_info["output"] == ["TXT"]
    assert node_info["output_name"] == ["report"]
    assert node_info["required_executables"] == ["mlst"]
    assert node_info["required_conda_packages"] == ["mlst"]
    assert node_info["documentation_url"] == "https://github.com/tseemann/mlst"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/tseemann/mlst"]
    assert node_info["input"]["optional"]["list_type"][0] == "BOOLEAN"

    assert node_class.render_command({"list_type": False, "output": "/work/mlst_list"}) == (
        "mlst --list > /work/mlst_list/report.txt"
    )
    assert node_class.render_command({"list_type": True, "output": "/work/mlst_list"}) == (
        "mlst --longlist > /work/mlst_list/report.txt"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "mlst_list" / "report.txt"]
    assert node_class.VALIDATE_INPUTS({"list_type": "yes"}) == "Input 'list_type' must be a boolean"
    assert node_class.VALIDATE_INPUTS({"list_type": True}) is True


def test_seqsero2_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["seqsero2"]

    assert node_info["display_name"] == "SeqSero2"
    assert node_info["category"] == "typing"
    assert node_info["description"] == "Predict Salmonella serotypes from raw sequencing reads or genome assemblies."
    assert node_info["output"] == ["TSV", "TXT"]
    assert node_info["output_name"] == ["results", "log"]
    assert node_info["required_executables"] == ["SeqSero2_package.py"]
    assert node_info["required_conda_packages"] == ["seqsero2"]
    assert node_info["documentation_url"] == "https://github.com/denglab/SeqSero2"
    assert node_info["citation_dois"] == ["10.1128/AEM.01746-19"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1128/AEM.01746-19"]
    assert "Salmonella serotype determination" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "Salmonella serotype" in node_info["search_aliases"]
    assert node_info["input"]["required"]["input_type"][1]["options"] == [
        "paired",
        "collection",
        "assembly",
        "single",
        "nanopore",
        "interleaved",
    ]
    assert set(node_info["input"]["required"]) == {"input_type"}
    assert node_info["input"]["optional"]["read1"][0] == "FILE"
    assert node_info["input"]["optional"]["read2"][0] == "FASTQ"
    assert node_info["input"]["optional"]["workflow"][1]["default"] == "a"
    assert node_info["input"]["optional"]["workflow"][1]["options"] == ["a", "k"]
    assert node_info["input"]["optional"]["logfile"][1]["default"] is False


def test_seqsero2_renders_paired_collection_and_single_commands(tmp_path: Path) -> None:
    node_class = _node_class("seqsero2")

    assert node_class.render_command(
        {
            "input_type": "paired",
            "read1": "reads/R1.fastq.gz",
            "read2": "reads/R2.fastq.gz",
            "read1_label": "sample 1",
            "read2_label": "sample 1",
            "workflow": "a",
            "output": "/work/seqsero2",
        }
    ) == (
        "mkdir -p /work/seqsero2 && "
        "ln -s reads/R1.fastq.gz sample_1_forward.fastq.gz && "
        "ln -s reads/R2.fastq.gz sample_1_reverse.fastq.gz && "
        "SeqSero2_package.py -m a -t 2 -i sample_1_forward.fastq.gz sample_1_reverse.fastq.gz "
        "-p ${GALAXY_SLOTS:-4} -d /work/seqsero2/output"
    )

    assert node_class.render_command(
        {
            "input_type": "collection",
            "input_collection": {"forward": "R1.fq", "reverse": "R2.fq", "name": "paired reads"},
            "workflow": "k",
            "output": "/work/seqsero2",
        }
    ) == (
        "mkdir -p /work/seqsero2 && "
        "ln -s R1.fq paired_reads_forward.fastq && "
        "ln -s R2.fq paired_reads_reverse.fastq && "
        "SeqSero2_package.py -m k -t 2 -i paired_reads_forward.fastq paired_reads_reverse.fastq "
        "-p ${GALAXY_SLOTS:-4} -d /work/seqsero2/output"
    )

    assert node_class.render_command(
        {
            "input_type": "single",
            "read1": "interleaved reads.fastq",
            "read1_label": "sample",
            "workflow": "a",
            "output": "/work/seqsero2",
        }
    ) == (
        "mkdir -p /work/seqsero2 && "
        "ln -s 'interleaved reads.fastq' sample.fastq && "
        "SeqSero2_package.py -m a -t 3 -i sample.fastq -p ${GALAXY_SLOTS:-4} -d /work/seqsero2/output"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "seqsero2" / "output" / "SeqSero_result.tsv"]


def test_seqsero2_renders_assembly_and_nanopore_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("seqsero2")

    assert node_class.render_command(
        {
            "input_type": "assembly",
            "read1": "contigs.fa",
            "read1_label": "CP009102.1",
            "workflow": "a",
            "output": "/work/seqsero2",
        }
    ) == (
        "mkdir -p /work/seqsero2 && "
        "ln -s contigs.fa CP009102.1.fasta && "
        "SeqSero2_package.py -m k -t 4 -i CP009102.1.fasta -p ${GALAXY_SLOTS:-4} -d /work/seqsero2/output"
    )

    assert node_class.render_command(
        {
            "input_type": "nanopore",
            "read1": "nanopore reads.fa.gz",
            "read1_label": "ont sample",
            "output": "/work/seqsero2",
        }
    ) == (
        "mkdir -p /work/seqsero2 && "
        "ln -s 'nanopore reads.fa.gz' ont_sample.fasta.gz && "
        "SeqSero2_package.py -m k -t 5 -i ont_sample.fasta.gz -p ${GALAXY_SLOTS:-4} -d /work/seqsero2/output"
    )

    assert node_class.PLAN_OUTPUTS({"logfile": True}, tmp_path) == [
        tmp_path / "seqsero2" / "output" / "SeqSero_result.tsv",
        tmp_path / "seqsero2" / "output" / "SeqSero_log.txt",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "input_type must be one of: paired, collection, assembly, single, nanopore, interleaved"
    assert node_class.VALIDATE_INPUTS({"input_type": "bad"}) == (
        "input_type must be one of: paired, collection, assembly, single, nanopore, interleaved"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "paired", "read1": "R1.fq"}) == (
        "read2 is required for paired input"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "paired", "read1": "R1.fq", "read2": "R2.fq", "workflow": "bad"}) == (
        "workflow must be one of: a, k"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "collection"}) == (
        "input_collection with forward and reverse reads is required for collection input"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "assembly"}) == "read1 is required for assembly input"
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq", "workflow": "k"}) is True


def test_abricate_exposes_galaxy_aligned_metadata_and_software_citation() -> None:
    info = shared_builtin_registry().object_info()["abricate"]

    assert info["display_name"] == "ABRicate"
    assert info["category"] == "annotation"
    assert info["description"] == "Mass screen contigs for antimicrobial resistance and virulence genes with ABRicate."
    assert info["input"]["required"]["file_input"][0] == "FILE"
    assert info["input"]["optional"]["db"][1]["default"] == "ncbi"
    assert info["input"]["optional"]["db"][1]["options"] == [
        "argannot",
        "card",
        "ecoh",
        "ncbi",
        "resfinder",
        "plasmidfinder",
        "vfdb",
        "megares",
        "ecoli_vf",
        "upec_expec_vf",
        "bacmet2",
        "victors",
    ]
    assert info["input"]["optional"]["no_header"][1]["default"] is False
    assert info["input"]["optional"]["min_dna_id"][1]["default"] == 80
    assert info["input"]["optional"]["min_dna_id"][1]["min"] == 0
    assert info["input"]["optional"]["min_dna_id"][1]["max"] == 100
    assert info["input"]["optional"]["min_cov"][1]["default"] == 80
    assert info["input"]["optional"]["min_cov"][1]["min"] == 0
    assert info["input"]["optional"]["min_cov"][1]["max"] == 100
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["report"]
    assert info["required_executables"] == ["abricate"]
    assert info["required_conda_packages"] == ["abricate"]
    assert info["documentation_url"] == "https://github.com/tseemann/abricate"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/tseemann/abricate"]
    assert "ABRicate: mass screening of contigs for antibiotic resistance genes" in info["citation_text"]
    assert "antimicrobial resistance" in info["search_aliases"]


def test_abricate_renders_scan_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("abricate")

    assert node_class.render_command(
        {
            "file_input": "MRSA 0252.fna.gz",
            "db": "card",
            "no_header": True,
            "min_dna_id": 95.5,
            "min_cov": 90,
            "output": "/work/abricate",
        }
    ) == (
        "ln -sf 'MRSA 0252.fna.gz' MRSA_0252.fna.gz && "
        "abricate MRSA_0252.fna.gz --noheader --minid=95.5 --mincov=90 --db=card "
        "> /work/abricate/report.tsv"
    )

    assert node_class.render_command(
        {
            "file_input": "assembly.fa",
            "output": "/work/abricate",
        }
    ) == (
        "ln -sf assembly.fa assembly.fa && "
        "abricate assembly.fa --minid=80 --mincov=80 --db=ncbi > /work/abricate/report.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "abricate" / "report.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"file_input": ""}) == "file_input is required"
    assert node_class.VALIDATE_INPUTS({"file_input": "assembly.fa", "db": "bad"}) == (
        "db must be one of: argannot, card, ecoh, ncbi, resfinder, plasmidfinder, vfdb, megares, ecoli_vf, "
        "upec_expec_vf, bacmet2, victors"
    )
    assert node_class.VALIDATE_INPUTS({"file_input": "assembly.fa", "min_dna_id": -1}) == (
        "min_dna_id must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"file_input": "assembly.fa", "min_cov": 101}) == (
        "min_cov must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"file_input": "assembly.fa", "min_cov": "many"}) == (
        "min_cov must be a number"
    )
    assert node_class.VALIDATE_INPUTS({"file_input": "assembly.fa", "db": "card"}) is True


def test_abricate_list_exposes_galaxy_aligned_metadata_and_software_citation() -> None:
    info = shared_builtin_registry().object_info()["abricate_list"]

    assert info["display_name"] == "ABRicate List"
    assert info["category"] == "annotation"
    assert info["description"] == "List ABRicate databases available in the local installation."
    assert info["input"]["required"] == {}
    assert info["input"]["optional"] == {}
    assert info["output"] == ["TXT"]
    assert info["output_name"] == ["report"]
    assert info["required_executables"] == ["abricate"]
    assert info["required_conda_packages"] == ["abricate"]
    assert info["documentation_url"] == "https://github.com/tseemann/abricate"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/tseemann/abricate"]
    assert "ABRicate: mass screening of contigs for antibiotic resistance genes" in info["citation_text"]
    assert "ABRicate databases" in info["search_aliases"]


def test_abricate_list_renders_database_list_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("abricate_list")

    assert node_class.render_command({"output": "/work/abricate_list"}) == (
        "abricate --list > /work/abricate_list/databases.txt"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "abricate_list" / "databases.txt",
    ]
    assert node_class.VALIDATE_INPUTS({}) is True


def test_abricate_summary_exposes_galaxy_aligned_metadata_and_software_citation() -> None:
    info = shared_builtin_registry().object_info()["abricate_summary"]

    assert info["display_name"] == "ABRicate Summary"
    assert info["category"] == "annotation"
    assert info["description"] == "Combine ABRicate reports into a gene presence and coverage matrix."
    assert info["input"]["required"]["abricate_reports"][0] == "TSV_LIST"
    assert info["input"]["required"]["abricate_reports"][1]["multiple"] is True
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["summary"]
    assert info["required_executables"] == ["abricate"]
    assert info["required_conda_packages"] == ["abricate"]
    assert info["documentation_url"] == "https://github.com/tseemann/abricate"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/tseemann/abricate"]
    assert "ABRicate: mass screening of contigs for antibiotic resistance genes" in info["citation_text"]
    assert "presence absence matrix" in info["search_aliases"]


def test_abricate_summary_renders_summary_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("abricate_summary")

    assert node_class.render_command(
        {
            "abricate_reports": ["output_db-card.txt", "megares results.tsv"],
            "abricate_report_labels": ["Card Results.txt", "megares results.tsv"],
            "output": "/work/abricate_summary",
        }
    ) == (
        "mkdir -p /work/abricate_summary/reports && "
        "ln -sf output_db-card.txt /work/abricate_summary/reports/Card_Results.txt && "
        "ln -sf 'megares results.tsv' /work/abricate_summary/reports/megares_results.tsv && "
        "cd /work/abricate_summary/reports && abricate --summary Card_Results.txt megares_results.tsv "
        "> /work/abricate_summary/summary.tsv"
    )

    assert node_class.render_command(
        {
            "abricate_reports": ["card.tsv", "megares.tsv"],
            "output": "/work/abricate_summary",
        }
    ) == (
        "mkdir -p /work/abricate_summary/reports && "
        "ln -sf card.tsv /work/abricate_summary/reports/card.tsv && "
        "ln -sf megares.tsv /work/abricate_summary/reports/megares.tsv && "
        "cd /work/abricate_summary/reports && abricate --summary card.tsv megares.tsv "
        "> /work/abricate_summary/summary.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "abricate_summary" / "summary.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"abricate_reports": []}) == "at least one ABRicate report is required"
    assert node_class.VALIDATE_INPUTS({"abricate_reports": ["card.tsv"], "abricate_report_labels": ["a", "b"]}) == (
        "abricate_report_labels must match the number of reports"
    )
    assert node_class.VALIDATE_INPUTS({"abricate_reports": ["card.tsv", "megares.tsv"]}) is True


def test_kleborate_exposes_galaxy_metadata_inputs_outputs_and_dois() -> None:
    node_info = shared_builtin_registry().object_info()["kleborate"]

    assert node_info["display_name"] == "Kleborate"
    assert node_info["category"] == "typing"
    assert node_info["description"] == (
        "Screen Klebsiella genome assemblies for species, MLST, virulence, resistance, and K/O loci."
    )
    assert node_info["input"]["required"]["assemblies"][0] == "FASTA"
    assert node_info["input"]["required"]["assemblies"][1]["multiple"] is True
    assert node_info["input"]["optional"]["resistance"][1]["default"] is True
    assert node_info["input"]["optional"]["kaptive_k"][1]["default"] is False
    assert node_info["input"]["optional"]["kaptive_o"][1]["default"] is False
    assert node_info["input"]["optional"]["min_identity"][1]["default"] == 90
    assert node_info["input"]["optional"]["min_coverage"][1]["default"] == 80
    assert node_info["input"]["optional"]["min_spurious_identity"][1]["default"] == 80
    assert node_info["input"]["optional"]["min_spurious_coverage"][1]["default"] == 40
    assert node_info["output"] == ["TSV", "TSV", "TSV", "TSV"]
    assert node_info["output_name"] == ["concise", "full", "kaptive_k", "kaptive_o"]
    assert node_info["required_executables"] == ["kleborate"]
    assert node_info["required_conda_packages"] == ["kleborate", "kaptive", "setuptools"]
    assert node_info["documentation_url"] == "https://github.com/klebgenomics/Kleborate"
    assert node_info["citation_dois"] == ["10.1038/s41467-021-24448-3", "10.1099/mgen.0.000102"]
    assert node_info["citation_urls"] == [
        "https://doi.org/10.1038/s41467-021-24448-3",
        "https://doi.org/10.1099/mgen.0.000102",
    ]
    assert "genomic surveillance framework" in node_info["citation_text"]
    assert "Kaptive" in node_info["citation_text"]
    assert "Klebsiella" in node_info["search_aliases"]


def test_kleborate_renders_default_and_kaptive_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("kleborate")

    assert node_class.render_command(
        {
            "assemblies": ["KP011 S63.scfd.fasta", "KP012_S64.scfd.fasta"],
            "assembly_labels": ["KP011 S63.scfd.fasta", "KP012_S64.scfd.fasta"],
            "resistance": True,
            "kaptive_k": True,
            "kaptive_o": True,
            "min_identity": 92,
            "min_coverage": 85,
            "min_spurious_identity": 75,
            "min_spurious_coverage": 35,
            "output": "/work/kleborate",
        }
    ) == (
        "ln -s 'KP011 S63.scfd.fasta' KP011_S63.scfd.fasta && "
        "ln -s KP012_S64.scfd.fasta KP012_S64.scfd.fasta && "
        "kleborate --resistance -o /work/kleborate/kleborate_results.tsv --kaptive_k "
        "--kaptive_k_outfile /work/kleborate/kleborate_kaptive_k_results.tsv --kaptive_o "
        "--kaptive_o_outfile /work/kleborate/kleborate_kaptive_o_results.tsv --min_identity 92 "
        "--min_coverage 85 --min_spurious_identity 75 --min_spurious_coverage 35 --assemblies "
        "KP011_S63.scfd.fasta KP012_S64.scfd.fasta > /work/kleborate/kleborate_concise_results.tsv"
    )

    assert node_class.render_command(
        {
            "assemblies": ["KP011.fasta", "KP012.fasta"],
            "resistance": False,
            "kaptive_k": False,
            "kaptive_o": False,
            "output": "/work/kleborate",
        }
    ) == (
        "ln -s KP011.fasta KP011.fasta && "
        "ln -s KP012.fasta KP012.fasta && "
        "kleborate -o /work/kleborate/kleborate_results.tsv --min_identity 90 --min_coverage 80 "
        "--min_spurious_identity 80 --min_spurious_coverage 40 --assemblies KP011.fasta KP012.fasta "
        "> /work/kleborate/kleborate_concise_results.tsv"
    )

    assert node_class.PLAN_OUTPUTS({"kaptive_k": True, "kaptive_o": True}, tmp_path) == [
        tmp_path / "kleborate" / "kleborate_concise_results.tsv",
        tmp_path / "kleborate" / "kleborate_results.tsv",
        tmp_path / "kleborate" / "kleborate_kaptive_k_results.tsv",
        tmp_path / "kleborate" / "kleborate_kaptive_o_results.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "kleborate" / "kleborate_concise_results.tsv",
        tmp_path / "kleborate" / "kleborate_results.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"assemblies": []}) == "at least one assembly FASTA is required"
    assert node_class.VALIDATE_INPUTS({"assemblies": ["assembly.fa"], "min_identity": -1}) == (
        "min_identity must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"assemblies": ["assembly.fa"], "min_coverage": 101}) == (
        "min_coverage must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"assemblies": ["assembly.fa"], "min_spurious_identity": "high"}) == (
        "min_spurious_identity must be a number"
    )
    assert node_class.VALIDATE_INPUTS({"assemblies": ["assembly.fa"], "assembly_labels": ["a", "b"]}) == (
        "assembly_labels must match the number of assemblies"
    )
    assert node_class.VALIDATE_INPUTS({"assemblies": ["assembly.fa"]}) is True
