from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from typing import Any

import pytest

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_chewbbaca_allelecall_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["chewbbaca_allelecall"]

    assert info["display_name"] == "ChewBBACA AlleleCall"
    assert info["category"] == "typing"
    assert info["description"] == "Determine allelic profiles for genome assemblies with a chewBBACA schema."
    assert info["output"] == ["TSV_LIST", "TXT_LIST", "FASTA", "FASTA", "FASTA", "TSV"]
    assert info["output_name"] == [
        "allelecall_results",
        "allelecall_log",
        "unclassified_fasta",
        "missing_fasta",
        "novel_fasta",
        "allelic_profiles",
    ]
    assert info["required_executables"] == ["chewBBACA.py", "unzip"]
    assert info["required_conda_packages"] == ["chewbbaca", "blast", "zip", "fasttree"]
    assert info["documentation_url"] == "https://chewbbaca.readthedocs.io/"
    assert info["citation_dois"] == ["10.1099/mgen.0.000166"]
    assert info["citation_urls"] == ["https://doi.org/10.1099/mgen.0.000166"]
    assert "chewBBACA" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "cgMLST" in info["search_aliases"]
    assert info["version"] == "3.3.10+galaxy1"
    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["is_list"] is True
    assert info["input"]["required"]["input_schema"][0] == "FILE"
    assert info["input"]["optional"]["output_selector"][1]["options"] == [
        "output_unclassified",
        "output_missing",
        "output_novel",
        "hash_profile",
    ]
    assert info["input"]["optional"]["prodigal_mode"][1]["options"] == ["single", "meta"]
    assert info["input"]["optional"]["mode"][1]["default"] == "4"


def test_chewbbaca_allelecall_renders_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chewbbaca_allelecall")

    assert node_class.render_command(
        {
            "input_file": ["GCA_000007265.fna", "Genome B.fa"],
            "input_schema": "schema files.zip",
            "training_file": "training.ptf",
            "genes_list": "genes.txt",
            "cds_input": True,
            "blast_score_ratio": 0.7,
            "minimum_length": 201,
            "translation_table": 11,
            "size_threshold": 0.2,
            "no_inferred": True,
            "prodigal_mode": "meta",
            "mode": "3",
            "output_selector": ["output_unclassified", "output_missing", "output_novel", "hash_profile"],
            "output": "/work/chewbbaca_allelecall",
        }
    ) == (
        "mkdir -p /work/chewbbaca_allelecall && cd /work/chewbbaca_allelecall && mkdir input && mkdir schema && "
        "ln -sf GCA_000007265.fna input/GCA_000007265.fna && ln -sf 'Genome B.fa' input/Genome_B.fa && "
        "unzip 'schema files.zip' -d schema && chewBBACA.py AlleleCall --ptf training.ptf --cds-input --gl genes.txt "
        "--bsr 0.7 --l 201 --t 11 --st 0.2 --no-inferred --pm meta --mode 3 --force-continue "
        "--output-unclassified --output-missing --output-novel --hash-profile md5 -i input -g schema/schema_seed/ -o output"
    )
    assert node_class.PLAN_OUTPUTS(
        {"output_selector": ["output_unclassified", "output_missing", "output_novel"]},
        tmp_path,
    ) == [
        tmp_path / "chewbbaca_allelecall" / "output" / "results_alleles.tsv",
        tmp_path / "chewbbaca_allelecall" / "output" / "logging_info.txt",
        tmp_path / "chewbbaca_allelecall" / "output" / "unclassified_sequences.fasta",
        tmp_path / "chewbbaca_allelecall" / "output" / "missing_classes.fasta",
        tmp_path / "chewbbaca_allelecall" / "output" / "novel_alleles.fasta",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "at least one input_file value is required"
    assert node_class.VALIDATE_INPUTS({"input_file": ["genome.fna"]}) == "input_schema is required"
    assert node_class.VALIDATE_INPUTS({"input_file": ["genome.fna"], "input_schema": "schema.zip", "mode": "bad"}) == (
        "mode must be one of: 1, 2, 3, 4"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_file": ["genome.fna"], "input_schema": "schema.zip", "prodigal_mode": "bad"}
    ) == "prodigal_mode must be one of: single, meta"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": ["genome.fna"], "input_schema": "schema.zip", "blast_score_ratio": 1.1}
    ) == "blast_score_ratio must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": ["genome.fna"], "input_schema": "schema.zip", "minimum_length": -1}
    ) == "minimum_length must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": ["genome.fna"], "input_schema": "schema.zip", "output_selector": ["bad"]}
    ) == "output_selector values must be one or more of: output_unclassified, output_missing, output_novel, hash_profile"
    assert node_class.VALIDATE_INPUTS({"input_file": ["genome.fna"], "input_schema": "schema.zip"}) is True


def test_chewbbaca_allelecallevaluator_exposes_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["chewbbaca_allelecallevaluator"]

    assert info["display_name"] == "chewBBACA AlleleCallEvaluator"
    assert info["category"] == "typing"
    assert info["description"] == "Build an interactive report for chewBBACA allele calling result evaluation."
    assert info["output"] == ["HTML_REPORT", "FASTA", "TSV", "TSV", "TSV", "TSV"]
    assert info["output_name"] == [
        "html_file",
        "cgMLST_MSA",
        "cgMLST_profiles",
        "distance_matrix_symmetric",
        "masked_profiles",
        "presence_absence",
    ]
    assert info["required_executables"] == ["chewBBACA.py", "unzip", "cp", "mv"]
    assert info["required_conda_packages"] == ["chewbbaca", "blast", "zip", "fasttree"]
    assert info["documentation_url"] == "https://chewbbaca.readthedocs.io/"
    assert info["citation_dois"] == ["10.1099/mgen.0.000166"]
    assert info["citation_urls"] == ["https://doi.org/10.1099/mgen.0.000166"]
    assert "chewBBACA" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "AlleleCallEvaluator" in info["search_aliases"]
    assert info["version"] == "3.3.10+galaxy1"
    assert info["input"]["required"]["input_file"][0] == "TSV"
    assert info["input"]["required"]["input_file"][1]["is_list"] is True
    assert info["input"]["required"]["input_schema"][0] == "FILE"
    assert info["input"]["optional"]["computation"][1]["options"] == [
        "light",
        "no-pa",
        "no-dm",
        "no-tree",
        "cg-alignment",
    ]
    assert info["input"]["optional"]["output_selector"][1]["options"] == [
        "cgMLST_MSA.fasta",
        "cgMLST_profiles.tsv",
        "distance_matrix_symmetric.tsv",
        "masked_profiles.tsv",
        "presence_absence.tsv",
    ]


def test_chewbbaca_allelecallevaluator_renders_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chewbbaca_allelecallevaluator")

    assert node_class.render_command(
        {
            "input_file": ["cds coordinates.tsv", "results_alleles.tsv"],
            "element_identifiers": ["cds_coordinates", "results_alleles"],
            "input_schema": "schema files.zip",
            "annotations": "schema annotations.tsv",
            "computation": ["light", "no-pa", "no-dm", "no-tree", "cg-alignment"],
            "output_selector": [
                "cgMLST_MSA.fasta",
                "cgMLST_profiles.tsv",
                "distance_matrix_symmetric.tsv",
                "masked_profiles.tsv",
                "presence_absence.tsv",
            ],
            "output": "/work/chewbbaca_allelecallevaluator",
        }
    ) == (
        "mkdir -p /work/chewbbaca_allelecallevaluator && cd /work/chewbbaca_allelecallevaluator && "
        "mkdir input && mkdir schema && "
        "ln -sf 'cds coordinates.tsv' input/cds_coordinates.tsv && "
        "ln -sf results_alleles.tsv input/results_alleles.tsv && unzip 'schema files.zip' -d schema && "
        "chewBBACA.py AlleleCallEvaluator -a 'schema annotations.tsv' --light --no-pa --no-dm --no-tree "
        "--cg-alignment -i input -g schema/schema_seed/ -o /work/chewbbaca_allelecallevaluator/html_files && "
        "cp /work/chewbbaca_allelecallevaluator/html_files/allelecall_report.html "
        "/work/chewbbaca_allelecallevaluator/output.html && "
        'for file in html_files/*.fasta html_files/*.tsv; do if [ -e "$file" ]; then mv "$file" .; fi; done'
    )
    assert node_class.PLAN_OUTPUTS(
        {
            "output_selector": [
                "cgMLST_MSA.fasta",
                "cgMLST_profiles.tsv",
                "distance_matrix_symmetric.tsv",
                "masked_profiles.tsv",
                "presence_absence.tsv",
            ]
        },
        tmp_path,
    ) == [
        tmp_path / "chewbbaca_allelecallevaluator" / "output.html",
        tmp_path / "chewbbaca_allelecallevaluator" / "cgMLST_MSA.fasta",
        tmp_path / "chewbbaca_allelecallevaluator" / "cgMLST_profiles.tsv",
        tmp_path / "chewbbaca_allelecallevaluator" / "distance_matrix_symmetric.tsv",
        tmp_path / "chewbbaca_allelecallevaluator" / "masked_profiles.tsv",
        tmp_path / "chewbbaca_allelecallevaluator" / "presence_absence.tsv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "at least one input_file value is required"
    assert node_class.VALIDATE_INPUTS({"input_file": ["results.tsv"]}) == "input_schema is required"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": ["results.tsv"], "input_schema": "schema.zip", "computation": ["bad"]}
    ) == "computation values must be one or more of: light, no-pa, no-dm, no-tree, cg-alignment"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": ["results.tsv"], "input_schema": "schema.zip", "output_selector": ["bad"]}
    ) == (
        "output_selector values must be one or more of: cgMLST_MSA.fasta, cgMLST_profiles.tsv, "
        "distance_matrix_symmetric.tsv, masked_profiles.tsv, presence_absence.tsv"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": ["results.tsv"], "input_schema": "schema.zip"}) is True


def test_chewbbaca_createschema_exposes_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["chewbbaca_createschema"]

    assert info["display_name"] == "chewBBACA CreateSchema"
    assert info["category"] == "typing"
    assert info["description"] == "Create a gene-by-gene schema."
    assert info["output"] == ["ZIP", "TXT", "TSV"]
    assert info["output_name"] == ["schema", "txt_file", "tsv_file"]
    assert info["required_executables"] == ["chewBBACA.py", "zip"]
    assert info["required_conda_packages"] == ["chewbbaca", "blast", "zip", "fasttree"]
    assert info["documentation_url"] == "https://chewbbaca.readthedocs.io/"
    assert info["citation_dois"] == ["10.1099/mgen.0.000166"]
    assert info["citation_urls"] == ["https://doi.org/10.1099/mgen.0.000166"]
    assert "chewBBACA" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "CreateSchema" in info["search_aliases"]
    assert info["version"] == "3.3.10+galaxy1"
    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["is_list"] is True
    assert info["input"]["optional"]["minimum_length"][1]["default"] == 201
    assert info["input"]["optional"]["blast_score_ratio"][1]["default"] == 0.6
    assert info["input"]["optional"]["prodigal_mode"][1]["options"] == ["single", "meta"]


def test_chewbbaca_createschema_renders_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chewbbaca_createschema")

    assert node_class.render_command(
        {
            "input_file": ["GCA_000007265.fna", "Genome B.fa"],
            "element_identifiers": ["GCA_000007265", "Genome B"],
            "element_extensions": ["fna", "fasta"],
            "training_file": "training.ptf",
            "cds_input": True,
            "blast_score_ratio": 0.7,
            "minimum_length": 201,
            "translation_table": 11,
            "size_threshold": 0.2,
            "prodigal_mode": "meta",
            "output": "/work/chewbbaca_createschema",
        }
    ) == (
        "mkdir -p /work/chewbbaca_createschema && cd /work/chewbbaca_createschema && mkdir input && "
        "ln -sf GCA_000007265.fna input/GCA_000007265.fna && "
        "ln -sf 'Genome B.fa' input/Genome_B.fasta && "
        "chewBBACA.py CreateSchema --ptf training.ptf --cds-input --bsr 0.7 --l 201 --t 11 --st 0.2 "
        "--pm meta -i input -o output && cd output/ && zip -r schema_seed.zip schema_seed"
    )
    assert node_class.PLAN_OUTPUTS(
        {"show_cds_invalid": True, "show_cds_coord": True},
        tmp_path,
    ) == [
        tmp_path / "chewbbaca_createschema" / "output" / "schema_seed.zip",
        tmp_path / "chewbbaca_createschema" / "output" / "invalid_cds.txt",
        tmp_path / "chewbbaca_createschema" / "output" / "cds_coordinates.tsv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "at least one input_file value is required"
    assert node_class.VALIDATE_INPUTS({"input_file": ["genome.fna"], "prodigal_mode": "bad"}) == (
        "prodigal_mode must be one of: single, meta"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": ["genome.fna"], "blast_score_ratio": 1.1}) == (
        "blast_score_ratio must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": ["genome.fna"], "minimum_length": -1}) == (
        "minimum_length must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": ["genome.fna"], "translation_table": "bad"}) == (
        "translation_table must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": ["genome.fna"]}) is True


def test_chewbbaca_downloadschema_exposes_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["chewbbaca_downloadschema"]

    assert info["display_name"] == "chewBBACA DownloadSchema"
    assert info["category"] == "typing"
    assert info["description"] == "Download a schema from Chewie-NS."
    assert info["output"] == ["ZIP"]
    assert info["output_name"] == ["schema"]
    assert info["required_executables"] == ["chewBBACA.py", "mv", "zip"]
    assert info["required_conda_packages"] == ["chewbbaca", "blast", "zip", "fasttree"]
    assert info["documentation_url"] == "https://chewbbaca.readthedocs.io/"
    assert info["citation_dois"] == ["10.1099/mgen.0.000166"]
    assert info["citation_urls"] == ["https://doi.org/10.1099/mgen.0.000166"]
    assert "chewBBACA" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "Chewie-NS" in info["search_aliases"]
    assert info["version"] == "3.3.10+galaxy1"
    assert info["input"]["required"]["species_id"][0] == "STRING"
    assert info["input"]["required"]["species_id"][1]["options"][0] == "1"
    assert info["input"]["required"]["species_id"][1]["option_labels"]["13"] == "Clostridium chauvoei"
    assert info["input"]["optional"]["schema_id"][1]["default"] == 1
    assert info["input"]["optional"]["schema_id"][1]["min"] == 1


def test_chewbbaca_downloadschema_renders_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chewbbaca_downloadschema")

    assert node_class.render_command({"species_id": "13", "schema_id": 1, "output": "/work/chewbbaca_downloadschema"}) == (
        "mkdir -p /work/chewbbaca_downloadschema && cd /work/chewbbaca_downloadschema && "
        "chewBBACA.py DownloadSchema -sp 13 -sc 1 -o output && mv output/* schema_seed && "
        "zip -r schema_seed.zip schema_seed"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "chewbbaca_downloadschema" / "schema_seed.zip"
    ]

    assert node_class.VALIDATE_INPUTS({}) == "species_id is required"
    assert node_class.VALIDATE_INPUTS({"species_id": "99"}) == (
        "species_id must be one of: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16"
    )
    assert node_class.VALIDATE_INPUTS({"species_id": "13", "schema_id": 0}) == (
        "schema_id must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"species_id": "13", "schema_id": "bad"}) == "schema_id must be an integer"
    assert node_class.VALIDATE_INPUTS({"species_id": "13"}) is True


def test_chewbbaca_extractcgmlst_exposes_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["chewbbaca_extractcgmlst"]

    assert info["display_name"] == "chewBBACA ExtractCgMLST"
    assert info["category"] == "typing"
    assert info["description"] == "Determine the set of loci that constitute the core genome."
    assert info["output"] == ["DIRECTORY"]
    assert info["output_name"] == ["output_collection"]
    assert info["required_executables"] == ["chewBBACA.py"]
    assert info["required_conda_packages"] == ["chewbbaca", "blast", "zip", "fasttree"]
    assert info["documentation_url"] == "https://chewbbaca.readthedocs.io/"
    assert info["citation_dois"] == ["10.1099/mgen.0.000166"]
    assert info["citation_urls"] == ["https://doi.org/10.1099/mgen.0.000166"]
    assert "chewBBACA" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "core genome" in info["search_aliases"]
    assert info["version"] == "3.3.10+galaxy1"
    assert info["input"]["required"]["input_file"][0] == "TSV"
    assert info["input"]["optional"]["threshold"][1]["default"] == "0.95 0.99 1"
    assert info["input"]["optional"]["genes2remove"][0] == "TSV"
    assert info["input"]["optional"]["genomes2remove"][0] == "TXT"


def test_chewbbaca_extractcgmlst_renders_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chewbbaca_extractcgmlst")

    assert node_class.render_command(
        {
            "input_file": "results alleles.tsv",
            "threshold": "0.95 0.99 1",
            "genes2remove": "paralogous counts.tsv",
            "genomes2remove": "genomes to remove.txt",
            "output": "/work/chewbbaca_extractcgmlst",
        }
    ) == (
        "mkdir -p /work/chewbbaca_extractcgmlst && cd /work/chewbbaca_extractcgmlst && "
        "chewBBACA.py ExtractCgMLST --t 0.95 0.99 1 --r 'paralogous counts.tsv' "
        "--g 'genomes to remove.txt' -i 'results alleles.tsv' -o output_collection"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "chewbbaca_extractcgmlst" / "output_collection"
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input_file is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "results.tsv", "threshold": "0.95,0.99"}) == (
        "threshold may contain only spaces, periods, and digits"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "results.tsv", "threshold": ""}) == "threshold is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "results.tsv"}) is True


def test_chewbbaca_joinprofiles_exposes_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["chewbbaca_joinprofiles"]

    assert info["display_name"] == "chewBBACA JoinProfiles"
    assert info["category"] == "typing"
    assert info["description"] == "Join allele calling results from different runs."
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["JoinedProfile"]
    assert info["required_executables"] == ["chewBBACA.py"]
    assert info["required_conda_packages"] == ["chewbbaca", "blast", "zip", "fasttree"]
    assert info["documentation_url"] == "https://chewbbaca.readthedocs.io/"
    assert info["citation_dois"] == ["10.1099/mgen.0.000166"]
    assert info["citation_urls"] == ["https://doi.org/10.1099/mgen.0.000166"]
    assert "chewBBACA" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "JoinProfiles" in info["search_aliases"]
    assert info["version"] == "3.3.10+galaxy1"
    assert info["input"]["required"]["input1"][0] == "TSV"
    assert info["input"]["required"]["input1"][1]["is_list"] is True
    assert info["input"]["optional"]["common"][0] == "BOOLEAN"


def test_chewbbaca_joinprofiles_renders_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chewbbaca_joinprofiles")

    assert node_class.render_command(
        {
            "input1": ["results_alleles.tsv", "second run.tsv"],
            "common": True,
            "output": "/work/chewbbaca_joinprofiles",
        }
    ) == (
        "mkdir -p /work/chewbbaca_joinprofiles && cd /work/chewbbaca_joinprofiles && "
        "chewBBACA.py JoinProfiles -p results_alleles.tsv 'second run.tsv' -o JoinedProfile.tsv --common"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "chewbbaca_joinprofiles" / "JoinedProfile.tsv"
    ]

    assert node_class.VALIDATE_INPUTS({}) == "at least one input1 value is required"
    assert node_class.VALIDATE_INPUTS({"input1": ["results.tsv", "more.tsv"]}) is True


def test_chewbbaca_nsstats_exposes_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["chewbbaca_nsstats"]

    assert info["display_name"] == "chewBBACA NSStats"
    assert info["category"] == "typing"
    assert info["description"] == "Retrieve basic information about the species and schemas in Chewie-NS."
    assert info["output"] == ["TXT"]
    assert info["output_name"] == ["NSStats"]
    assert info["required_executables"] == ["chewBBACA.py"]
    assert info["required_conda_packages"] == ["chewbbaca", "blast", "zip", "fasttree"]
    assert info["documentation_url"] == "https://chewbbaca.readthedocs.io/"
    assert info["citation_dois"] == ["10.1099/mgen.0.000166"]
    assert info["citation_urls"] == ["https://doi.org/10.1099/mgen.0.000166"]
    assert "chewBBACA" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "NSStats" in info["search_aliases"]
    assert info["version"] == "3.3.10+galaxy1"
    assert info["input"]["required"]["mode"][0] == "STRING"
    assert info["input"]["required"]["mode"][1]["options"] == ["species", "schemas"]
    assert info["input"]["optional"]["species_id"][1]["option_labels"]["16"] == "Clostridium neonatale"
    assert info["input"]["optional"]["schema_id"][1]["min"] == 1


def test_chewbbaca_nsstats_renders_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chewbbaca_nsstats")

    assert node_class.render_command(
        {"mode": "schemas", "species_id": "13", "schema_id": 1, "output": "/work/chewbbaca_nsstats"}
    ) == (
        "mkdir -p /work/chewbbaca_nsstats && cd /work/chewbbaca_nsstats && "
        "chewBBACA.py NSStats -m schemas --sp 13 --sc 1 > NSStats.txt"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "chewbbaca_nsstats" / "NSStats.txt"]

    assert node_class.VALIDATE_INPUTS({}) == "mode is required"
    assert node_class.VALIDATE_INPUTS({"mode": "bad"}) == "mode must be one of: species, schemas"
    assert node_class.VALIDATE_INPUTS({"mode": "species", "species_id": "99"}) == (
        "species_id must be one of: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16"
    )
    assert node_class.VALIDATE_INPUTS({"mode": "species", "schema_id": 0}) == (
        "schema_id must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"mode": "species", "schema_id": "bad"}) == "schema_id must be an integer"
    assert node_class.VALIDATE_INPUTS({"mode": "species"}) is True


def test_chewbbaca_prepexternalschema_exposes_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["chewbbaca_prepexternalschema"]

    assert info["display_name"] == "chewBBACA PrepExternalSchema"
    assert info["category"] == "typing"
    assert info["description"] == "Adapt an external schema to be used with chewBBACA."
    assert info["output"] == ["ZIP"]
    assert info["output_name"] == ["schema"]
    assert info["required_executables"] == ["unzip", "chewBBACA.py", "zip"]
    assert info["required_conda_packages"] == ["chewbbaca", "blast", "zip", "fasttree"]
    assert info["documentation_url"] == "https://chewbbaca.readthedocs.io/"
    assert info["citation_dois"] == ["10.1099/mgen.0.000166"]
    assert info["citation_urls"] == ["https://doi.org/10.1099/mgen.0.000166"]
    assert "chewBBACA" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "PrepExternalSchema" in info["search_aliases"]
    assert info["version"] == "3.3.10+galaxy1"
    assert info["input"]["required"]["input_schema"][0] == "FILE"
    assert info["input"]["optional"]["minimum_length"][1]["default"] == 0
    assert info["input"]["optional"]["blast_score_ratio"][1]["default"] == 0.6
    assert info["input"]["optional"]["size_filter"][0] == "BOOLEAN"


def test_chewbbaca_prepexternalschema_renders_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chewbbaca_prepexternalschema")

    assert node_class.render_command(
        {
            "input_schema": "external schema.zip",
            "training_file": "training.ptf",
            "genes_list": "genes.txt",
            "blast_score_ratio": 0.7,
            "minimum_length": 201,
            "translation_table": 11,
            "size_threshold": 0.2,
            "size_filter": True,
            "output": "/work/chewbbaca_prepexternalschema",
        }
    ) == (
        "mkdir -p /work/chewbbaca_prepexternalschema && cd /work/chewbbaca_prepexternalschema && "
        "unzip 'external schema.zip' -d schema && chewBBACA.py PrepExternalSchema --ptf training.ptf "
        "--gl genes.txt --bsr 0.7 --l 201 --t 11 --st 0.2 --size-filter -g schema/ -o schema_seed && "
        "zip -r PExternalschema_seed.zip schema_seed"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "chewbbaca_prepexternalschema" / "PExternalschema_seed.zip"
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input_schema is required"
    assert node_class.VALIDATE_INPUTS({"input_schema": "schema.zip", "blast_score_ratio": 1.1}) == (
        "blast_score_ratio must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_schema": "schema.zip", "minimum_length": -1}) == (
        "minimum_length must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_schema": "schema.zip", "translation_table": "bad"}) == (
        "translation_table must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"input_schema": "schema.zip"}) is True


@pytest.mark.parametrize("node_id", ["chewbbaca_allelecall", "chewbbaca_createschema", "chewbbaca_extractcgmlst"])
def test_the_result_folder_is_left_for_the_tool_to_make(node_id: str, tmp_path: Path) -> None:
    _node_class(node_id).PLAN_OUTPUTS({}, tmp_path)

    assert list((tmp_path / node_id).iterdir()) == []


class _WritesFiles:
    """Stands in for the tool: the command only leaves *files* in the folder of the step."""

    def __init__(self, node_dir: Path, files: dict[str, str]) -> None:
        self.node_dir, self.files = node_dir, files

    async def run_command(self, _command: Any, **_kwargs: Any) -> dict[str, Any]:
        for name, text in self.files.items():
            path = self.node_dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}


def _outputs(node_id: str, tmp_path: Path, files: dict[str, str], **inputs: Any) -> dict[str, Any]:
    context = _WritesFiles(tmp_path / node_id, files)
    return asyncio.run(_node_class(node_id)().run(context=context, output_dir=str(tmp_path), **inputs))["outputs"]


ALLELE_CALL = {"input_file": ["genome.fna"], "input_schema": "schema.zip"}
CALLED = {
    "output/results_alleles.tsv": "", "output/results_statistics.tsv": "", "output/logging_info.txt": "", "output/invalid_cds.txt": "",
}


def test_chewbbaca_allelecall_hands_on_its_tables_and_logs_as_files(tmp_path: Path) -> None:
    folder = tmp_path / "chewbbaca_allelecall" / "output"

    outputs = _outputs("chewbbaca_allelecall", tmp_path, CALLED, **ALLELE_CALL)

    assert outputs == {
        "allelecall_results": [str(folder / "results_alleles.tsv"), str(folder / "results_statistics.tsv")],
        "allelecall_log": [str(folder / "invalid_cds.txt"), str(folder / "logging_info.txt")],
        "allelic_profiles": str(folder / "results_alleles.tsv"),
    }


@pytest.mark.parametrize("found", [True, False])
def test_chewbbaca_allelecall_without_novel_alleles_has_no_such_file(found: bool, tmp_path: Path) -> None:
    files = {**CALLED, "output/novel_alleles.fasta": ">a"} if found else CALLED

    outputs = _outputs("chewbbaca_allelecall", tmp_path, files, **ALLELE_CALL, output_selector=["output_novel"])

    assert ("novel_fasta" in outputs) is found


def test_chewbbaca_allelecallevaluator_returns_a_report_with_its_script_and_the_tables_written(tmp_path: Path) -> None:
    outputs = _outputs(
        "chewbbaca_allelecallevaluator",
        tmp_path,
        {
            "output.html": '<body><script src="./report_bundle.js"></script></body>',
            "html_files/report_bundle.js": "show('</script>');",
            "masked_profiles.tsv": "",
        },
        input_file=["results_alleles.tsv"],
        input_schema="schema.zip",
        output_selector=["cgMLST_MSA.fasta", "masked_profiles.tsv"],
    )

    script = base64.b64encode(b"show('</script>');").decode("ascii")
    assert Path(outputs["html_file"]).read_text(encoding="utf-8") == (
        f'<body><script src="data:text/javascript;base64,{script}"></script></body>'
    )
    assert set(outputs) == {"html_file", "masked_profiles"}


def test_chewbbaca_allelecallevaluator_offers_the_presence_table_with_no_pa() -> None:
    inputs = {"input_file": ["results.tsv"], "input_schema": "schema.zip", "output_selector": ["presence_absence.tsv"]}

    assert _node_class("chewbbaca_allelecallevaluator").VALIDATE_INPUTS({**inputs, "computation": ["no-pa"]}) is True
