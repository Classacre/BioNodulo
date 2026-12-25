from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_alphagenome_interval_predictor_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["alphagenome_interval_predictor"]

    assert info["display_name"] == "AlphaGenome Interval Predictor"
    assert info["category"] == "ai"
    assert info["description"] == "Predict regulatory tracks for genomic intervals with AlphaGenome."
    assert info["input"]["required"]["input_bed"][0] == "BED"
    assert info["input"]["optional"]["organism"][1]["default"] == "human"
    assert info["input"]["optional"]["organism"][1]["options"] == ["human", "mouse"]
    assert info["input"]["optional"]["output_types"][0] == "STRING_LIST"
    assert info["input"]["optional"]["output_types"][1]["default"] == ["RNA_SEQ"]
    assert info["input"]["optional"]["output_types"][1]["multiple"] is True
    assert info["input"]["optional"]["output_types"][1]["options"] == [
        "RNA_SEQ",
        "ATAC",
        "CAGE",
        "DNASE",
        "CHIP_HISTONE",
        "CHIP_TF",
        "SPLICE_SITES",
        "PROCAP",
    ]
    assert info["input"]["optional"]["ontology_terms"][1]["default"] == ""
    assert info["input"]["optional"]["sequence_length"][1]["default"] == "1MB"
    assert info["input"]["optional"]["sequence_length"][1]["options"] == ["16KB", "128KB", "512KB", "1MB"]
    assert info["input"]["optional"]["max_intervals"][1]["default"] == 50
    assert info["input"]["optional"]["max_intervals"][1]["min"] == 1
    assert info["input"]["optional"]["max_intervals"][1]["max"] == 1000
    assert info["input"]["optional"]["output_mode"][1]["default"] == "summary"
    assert info["input"]["optional"]["output_mode"][1]["options"] == ["summary", "binned"]
    assert info["input"]["optional"]["bin_size"][1]["default"] == 128
    assert info["input"]["optional"]["bin_size"][1]["min"] == 1
    assert info["input"]["optional"]["bin_size"][1]["max"] == 4096
    assert info["input"]["optional"]["script_path"][1]["default"] == "alphagenome_interval_predictor.py"
    assert info["input"]["optional"]["script_path"][1]["advanced"] is True
    assert info["input"]["optional"]["test_fixture"][1]["default"] == ""
    assert info["input"]["optional"]["test_fixture"][1]["advanced"] is True
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["predictions"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["alphagenome", "cyvcf2", "pandas"]
    assert info["documentation_url"] == "https://www.alphagenomedocs.com/"
    assert info["citation_dois"] == ["10.1038/s41586-025-10014-0"]
    assert info["citation_urls"] == ["https://doi.org/10.1038/s41586-025-10014-0"]
    assert "Advancing regulatory variant effect prediction with AlphaGenome" in info["citation_text"]
    assert "AlphaGenome interval prediction" in info["search_aliases"]


def test_alphagenome_interval_predictor_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("alphagenome_interval_predictor")
    helper = _galaxy_helper(tmp_path, "alphagenome_interval_predictor.py") / "alphagenome_interval_predictor.py"
    quoted = shlex.quote(str(helper))

    with pytest.raises(ValueError, match="needs the helper script alphagenome_interval_predictor.py"):
        node_class.render_command({"output": "/work/alphagenome_interval_predictor"})

    assert node_class.render_command(
        {
            "input_bed": "intervals.bed",
            "organism": "human",
            "output_types": ["RNA_SEQ", "ATAC"],
            "ontology_terms": "UBERON:0002107,CL:0000746",
            "sequence_length": "16KB",
            "max_intervals": 3,
            "output_mode": "binned",
            "bin_size": 256,
            "script_path": str(helper),
            "test_fixture": "test-data/fixture_interval_predictor.json",
            "output": "/work/alphagenome_interval_predictor",
        }
    ) == (
        f"python {quoted} --input intervals.bed "
        "--output /work/alphagenome_interval_predictor/predictions.tsv --organism human "
        "--output-types RNA_SEQ ATAC --sequence-length 16KB --max-intervals 3 "
        "--output-mode binned --bin-size 256 --ontology-terms UBERON:0002107,CL:0000746 "
        "--test-fixture test-data/fixture_interval_predictor.json"
    )

    summary_command = node_class.render_command(
        {
            "input_bed": "region with space.bed",
            "output_types": ["RNA_SEQ"],
            "script_path": str(helper),
            "output": "/work/alphagenome_interval_predictor",
        }
    )
    assert summary_command == (
        f"python {quoted} --input 'region with space.bed' "
        "--output /work/alphagenome_interval_predictor/predictions.tsv --organism human "
        "--output-types RNA_SEQ --sequence-length 1MB --max-intervals 50 --output-mode summary"
    )
    assert "--bin-size" not in summary_command
    assert "--ontology-terms" not in summary_command
    assert "--test-fixture" not in summary_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "alphagenome_interval_predictor" / "predictions.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"input_bed": "", "output_types": ["RNA_SEQ"]}) == "input_bed is required"
    assert node_class.VALIDATE_INPUTS({"input_bed": "intervals.bed", "output_types": []}) == (
        "at least one output type is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "intervals.bed", "output_types": ["BAD"]}) == (
        "output_types contains unsupported values: BAD"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "intervals.bed", "organism": "rat"}) == (
        "organism must be one of: human, mouse"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "intervals.bed", "sequence_length": "2MB"}) == (
        "sequence_length must be one of: 16KB, 128KB, 512KB, 1MB"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "intervals.bed", "output_mode": "tracks"}) == (
        "output_mode must be one of: summary, binned"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "intervals.bed", "max_intervals": 0}) == (
        "max_intervals must be between 1 and 1000"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "intervals.bed", "output_mode": "binned", "bin_size": 0}) == (
        "bin_size must be between 1 and 4096"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "intervals.bed", "ontology_terms": "UBERON:0002107;rm"}) == (
        "ontology_terms may contain only letters, numbers, colons, commas, and spaces"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "intervals.bed", "output_types": ["RNA_SEQ"]}) is True


def test_alphagenome_ism_scanner_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["alphagenome_ism_scanner"]

    assert info["display_name"] == "AlphaGenome ISM Scanner"
    assert info["category"] == "ai"
    assert info["description"] == "Perform in-silico saturation mutagenesis with AlphaGenome."
    assert info["input"]["required"]["input_bed"][0] == "BED"
    assert info["input"]["optional"]["organism"][1]["default"] == "human"
    assert info["input"]["optional"]["organism"][1]["options"] == ["human", "mouse"]
    assert info["input"]["optional"]["scorers"][0] == "STRING_LIST"
    assert info["input"]["optional"]["scorers"][1]["default"] == ["RNA_SEQ", "ATAC"]
    assert info["input"]["optional"]["scorers"][1]["multiple"] is True
    assert info["input"]["optional"]["scorers"][1]["options"] == [
        "RNA_SEQ",
        "RNA_SEQ_ACTIVE",
        "ATAC",
        "ATAC_ACTIVE",
        "DNASE",
        "DNASE_ACTIVE",
        "CAGE",
        "CAGE_ACTIVE",
        "PROCAP",
        "PROCAP_ACTIVE",
        "CHIP_TF",
        "CHIP_TF_ACTIVE",
        "CHIP_HISTONE",
        "CHIP_HISTONE_ACTIVE",
        "SPLICE_SITES",
        "SPLICE_SITE_USAGE",
        "SPLICE_JUNCTIONS",
        "CONTACT_MAPS",
        "POLYADENYLATION",
    ]
    assert info["input"]["optional"]["sequence_length"][1]["default"] == "1MB"
    assert info["input"]["optional"]["sequence_length"][1]["options"] == ["16KB", "128KB", "512KB", "1MB"]
    assert info["input"]["optional"]["max_regions"][1]["default"] == 10
    assert info["input"]["optional"]["max_regions"][1]["min"] == 1
    assert info["input"]["optional"]["max_regions"][1]["max"] == 100
    assert info["input"]["optional"]["max_region_width"][1]["default"] == 200
    assert info["input"]["optional"]["max_region_width"][1]["min"] == 1
    assert info["input"]["optional"]["max_region_width"][1]["max"] == 1000
    assert info["input"]["optional"]["max_workers"][1]["default"] == 1
    assert info["input"]["optional"]["max_workers"][1]["advanced"] is True
    assert info["input"]["optional"]["script_path"][1]["default"] == "alphagenome_ism_scanner.py"
    assert info["input"]["optional"]["script_path"][1]["advanced"] is True
    assert info["input"]["optional"]["test_fixture"][1]["default"] == ""
    assert info["input"]["optional"]["mock_ism_results"][1]["default"] == ""
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["ism_scores"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["alphagenome", "cyvcf2", "pandas"]
    assert info["documentation_url"] == "https://www.alphagenomedocs.com/"
    assert info["citation_dois"] == ["10.1038/s41586-025-10014-0"]
    assert info["citation_urls"] == ["https://doi.org/10.1038/s41586-025-10014-0"]
    assert "Advancing regulatory variant effect prediction with AlphaGenome" in info["citation_text"]
    assert "AlphaGenome saturation mutagenesis" in info["search_aliases"]


def test_alphagenome_ism_scanner_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("alphagenome_ism_scanner")
    helper = _galaxy_helper(tmp_path, "alphagenome_ism_scanner.py") / "alphagenome_ism_scanner.py"
    quoted = shlex.quote(str(helper))

    with pytest.raises(ValueError, match="needs the helper script alphagenome_ism_scanner.py"):
        node_class.render_command({"output": "/work/alphagenome_ism_scanner"})

    assert node_class.render_command(
        {
            "input_bed": "regions.bed",
            "organism": "mouse",
            "scorers": ["RNA_SEQ", "ATAC_ACTIVE"],
            "sequence_length": "128KB",
            "max_regions": 2,
            "max_region_width": 25,
            "max_workers": 8,
            "script_path": str(helper),
            "test_fixture": "test-data/fixture_ism_scanner.json",
            "mock_ism_results": "test-data/mock_ism_multi_region.json",
            "output": "/work/alphagenome_ism_scanner",
        }
    ) == (
        f"python {quoted} --input regions.bed "
        "--output /work/alphagenome_ism_scanner/ism_scores.tsv --organism mouse "
        "--scorers RNA_SEQ ATAC_ACTIVE --sequence-length 128KB --max-regions 2 "
        "--max-region-width 25 --max-workers ${GALAXY_SLOTS:-8} "
        "--test-fixture test-data/fixture_ism_scanner.json "
        "--mock-ism-results test-data/mock_ism_multi_region.json"
    )

    default_command = node_class.render_command(
        {
            "input_bed": "regions with space.bed",
            "script_path": str(helper),
            "output": "/work/alphagenome_ism_scanner",
        }
    )
    assert default_command == (
        f"python {quoted} --input 'regions with space.bed' "
        "--output /work/alphagenome_ism_scanner/ism_scores.tsv --organism human "
        "--scorers RNA_SEQ ATAC --sequence-length 1MB --max-regions 10 "
        "--max-region-width 200 --max-workers ${GALAXY_SLOTS:-1}"
    )
    assert "--test-fixture" not in default_command
    assert "--mock-ism-results" not in default_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "alphagenome_ism_scanner" / "ism_scores.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"input_bed": "", "scorers": ["RNA_SEQ"]}) == "input_bed is required"
    assert node_class.VALIDATE_INPUTS({"input_bed": "regions.bed", "scorers": []}) == (
        "at least one scorer is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "regions.bed", "scorers": ["BAD"]}) == (
        "scorers contains unsupported values: BAD"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "regions.bed", "organism": "rat"}) == (
        "organism must be one of: human, mouse"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "regions.bed", "sequence_length": "2MB"}) == (
        "sequence_length must be one of: 16KB, 128KB, 512KB, 1MB"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "regions.bed", "max_regions": 0}) == (
        "max_regions must be between 1 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "regions.bed", "max_region_width": 1001}) == (
        "max_region_width must be between 1 and 1000"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "regions.bed", "max_workers": 0}) == (
        "max_workers must be between 1 and 128"
    )
    assert node_class.VALIDATE_INPUTS({"input_bed": "regions.bed", "scorers": ["RNA_SEQ"]}) is True


def test_alphagenome_sequence_predictor_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["alphagenome_sequence_predictor"]

    assert info["display_name"] == "AlphaGenome Sequence Predictor"
    assert info["category"] == "ai"
    assert info["description"] == "Predict regulatory tracks from DNA sequence with AlphaGenome."
    assert info["input"]["required"]["input_fasta"][0] == "FASTA"
    assert info["input"]["optional"]["organism"][1]["default"] == "human"
    assert info["input"]["optional"]["organism"][1]["options"] == ["human", "mouse"]
    assert info["input"]["optional"]["output_types"][0] == "STRING_LIST"
    assert info["input"]["optional"]["output_types"][1]["default"] == ["RNA_SEQ"]
    assert info["input"]["optional"]["output_types"][1]["multiple"] is True
    assert info["input"]["optional"]["output_types"][1]["options"] == [
        "RNA_SEQ",
        "ATAC",
        "CAGE",
        "DNASE",
        "CHIP_HISTONE",
        "CHIP_TF",
        "SPLICE_SITES",
        "PROCAP",
    ]
    assert info["input"]["optional"]["ontology_terms"][1]["default"] == ""
    assert info["input"]["optional"]["sequence_length"][1]["default"] == "16KB"
    assert info["input"]["optional"]["sequence_length"][1]["options"] == ["16KB", "128KB", "512KB", "1MB"]
    assert info["input"]["optional"]["max_sequences"][1]["default"] == 20
    assert info["input"]["optional"]["max_sequences"][1]["min"] == 1
    assert info["input"]["optional"]["max_sequences"][1]["max"] == 1000
    assert info["input"]["optional"]["output_mode"][1]["default"] == "summary"
    assert info["input"]["optional"]["output_mode"][1]["options"] == ["summary", "binned"]
    assert info["input"]["optional"]["bin_size"][1]["default"] == 128
    assert info["input"]["optional"]["bin_size"][1]["min"] == 1
    assert info["input"]["optional"]["bin_size"][1]["max"] == 4096
    assert info["input"]["optional"]["script_path"][1]["default"] == "alphagenome_sequence_predictor.py"
    assert info["input"]["optional"]["script_path"][1]["advanced"] is True
    assert info["input"]["optional"]["test_fixture"][1]["default"] == ""
    assert info["input"]["optional"]["test_fixture"][1]["advanced"] is True
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["sequence_predictions"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["alphagenome", "cyvcf2", "pandas"]
    assert info["documentation_url"] == "https://www.alphagenomedocs.com/"
    assert info["citation_dois"] == ["10.1038/s41586-025-10014-0"]
    assert info["citation_urls"] == ["https://doi.org/10.1038/s41586-025-10014-0"]
    assert "Advancing regulatory variant effect prediction with AlphaGenome" in info["citation_text"]
    assert "AlphaGenome sequence prediction" in info["search_aliases"]


def test_alphagenome_sequence_predictor_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("alphagenome_sequence_predictor")
    helper = _galaxy_helper(tmp_path, "alphagenome_sequence_predictor.py") / "alphagenome_sequence_predictor.py"
    quoted = shlex.quote(str(helper))

    with pytest.raises(ValueError, match="needs the helper script alphagenome_sequence_predictor.py"):
        node_class.render_command({"output": "/work/alphagenome_sequence_predictor"})

    assert node_class.render_command(
        {
            "input_fasta": "sequences.fa",
            "organism": "mouse",
            "output_types": ["RNA_SEQ", "PROCAP"],
            "ontology_terms": "UBERON:0002107,CL:0000746",
            "sequence_length": "512KB",
            "max_sequences": 4,
            "output_mode": "binned",
            "bin_size": 512,
            "script_path": str(helper),
            "test_fixture": "test-data/fixture_sequence_predictor.json",
            "output": "/work/alphagenome_sequence_predictor",
        }
    ) == (
        f"python {quoted} --input sequences.fa "
        "--output /work/alphagenome_sequence_predictor/sequence_predictions.tsv --organism mouse "
        "--output-types RNA_SEQ PROCAP --sequence-length 512KB --max-sequences 4 "
        "--output-mode binned --bin-size 512 --ontology-terms UBERON:0002107,CL:0000746 "
        "--test-fixture test-data/fixture_sequence_predictor.json"
    )

    summary_command = node_class.render_command(
        {
            "input_fasta": "designed sequence.fa",
            "script_path": str(helper),
            "output": "/work/alphagenome_sequence_predictor",
        }
    )
    assert summary_command == (
        f"python {quoted} --input 'designed sequence.fa' "
        "--output /work/alphagenome_sequence_predictor/sequence_predictions.tsv --organism human "
        "--output-types RNA_SEQ --sequence-length 16KB --max-sequences 20 --output-mode summary"
    )
    assert "--bin-size" not in summary_command
    assert "--ontology-terms" not in summary_command
    assert "--test-fixture" not in summary_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "alphagenome_sequence_predictor" / "sequence_predictions.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"input_fasta": "", "output_types": ["RNA_SEQ"]}) == "input_fasta is required"
    assert node_class.VALIDATE_INPUTS({"input_fasta": "sequences.fa", "output_types": []}) == (
        "at least one output type is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_fasta": "sequences.fa", "output_types": ["BAD"]}) == (
        "output_types contains unsupported values: BAD"
    )
    assert node_class.VALIDATE_INPUTS({"input_fasta": "sequences.fa", "organism": "rat"}) == (
        "organism must be one of: human, mouse"
    )
    assert node_class.VALIDATE_INPUTS({"input_fasta": "sequences.fa", "sequence_length": "2MB"}) == (
        "sequence_length must be one of: 16KB, 128KB, 512KB, 1MB"
    )
    assert node_class.VALIDATE_INPUTS({"input_fasta": "sequences.fa", "output_mode": "tracks"}) == (
        "output_mode must be one of: summary, binned"
    )
    assert node_class.VALIDATE_INPUTS({"input_fasta": "sequences.fa", "max_sequences": 0}) == (
        "max_sequences must be between 1 and 1000"
    )
    assert node_class.VALIDATE_INPUTS({"input_fasta": "sequences.fa", "output_mode": "binned", "bin_size": 0}) == (
        "bin_size must be between 1 and 4096"
    )
    assert node_class.VALIDATE_INPUTS({"input_fasta": "sequences.fa", "ontology_terms": "UBERON:0002107;rm"}) == (
        "ontology_terms may contain only letters, numbers, colons, commas, and spaces"
    )
    assert node_class.VALIDATE_INPUTS({"input_fasta": "sequences.fa", "output_types": ["RNA_SEQ"]}) is True


def test_alphagenome_variant_effect_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["alphagenome_variant_effect"]

    assert info["display_name"] == "AlphaGenome Variant Effect"
    assert info["category"] == "ai"
    assert info["description"] == "Annotate VCF variants with AlphaGenome variant-effect scores."
    assert info["input"]["required"]["input_vcf"][0] == "VCF"
    assert info["input"]["optional"]["organism"][1]["default"] == "human"
    assert info["input"]["optional"]["organism"][1]["options"] == ["human", "mouse"]
    assert info["input"]["optional"]["output_types"][0] == "STRING_LIST"
    assert info["input"]["optional"]["output_types"][1]["default"] == ["RNA_SEQ"]
    assert info["input"]["optional"]["output_types"][1]["multiple"] is True
    assert info["input"]["optional"]["output_types"][1]["options"] == [
        "RNA_SEQ",
        "ATAC",
        "CAGE",
        "DNASE",
        "CHIP_HISTONE",
        "CHIP_TF",
        "SPLICE_SITES",
        "PROCAP",
    ]
    assert info["input"]["optional"]["ontology_terms"][1]["default"] == ""
    assert info["input"]["optional"]["sequence_length"][1]["default"] == "1MB"
    assert info["input"]["optional"]["sequence_length"][1]["options"] == ["16KB", "128KB", "512KB", "1MB"]
    assert info["input"]["optional"]["max_variants"][1]["default"] == 100
    assert info["input"]["optional"]["max_variants"][1]["min"] == 1
    assert info["input"]["optional"]["max_variants"][1]["max"] == 10000
    assert info["input"]["optional"]["script_path"][1]["default"] == "alphagenome_variant_effect.py"
    assert info["input"]["optional"]["script_path"][1]["advanced"] is True
    assert info["input"]["optional"]["test_fixture"][1]["default"] == ""
    assert info["input"]["optional"]["test_fixture"][1]["advanced"] is True
    assert info["output"] == ["VCF"]
    assert info["output_name"] == ["annotated_vcf"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["alphagenome", "cyvcf2", "pandas"]
    assert info["documentation_url"] == "https://www.alphagenomedocs.com/"
    assert info["citation_dois"] == ["10.1038/s41586-025-10014-0"]
    assert info["citation_urls"] == ["https://doi.org/10.1038/s41586-025-10014-0"]
    assert "Advancing regulatory variant effect prediction with AlphaGenome" in info["citation_text"]
    assert "AlphaGenome variant effect" in info["search_aliases"]


def test_alphagenome_variant_effect_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("alphagenome_variant_effect")
    helper = _galaxy_helper(tmp_path, "alphagenome_variant_effect.py") / "alphagenome_variant_effect.py"
    quoted = shlex.quote(str(helper))

    with pytest.raises(ValueError, match="needs the helper script alphagenome_variant_effect.py"):
        node_class.render_command({"output": "/work/alphagenome_variant_effect"})

    assert node_class.render_command(
        {
            "input_vcf": "variants.vcf",
            "organism": "mouse",
            "output_types": ["RNA_SEQ", "ATAC"],
            "ontology_terms": "UBERON:0002107,CL:0000746",
            "sequence_length": "128KB",
            "max_variants": 3,
            "script_path": str(helper),
            "test_fixture": "test-data/fixture_variant_effect.json",
            "output": "/work/alphagenome_variant_effect",
        }
    ) == (
        f"python {quoted} --input variants.vcf "
        "--output /work/alphagenome_variant_effect/annotated.vcf --organism mouse "
        "--output-types RNA_SEQ ATAC --sequence-length 128KB --max-variants 3 "
        "--ontology-terms UBERON:0002107,CL:0000746 --test-fixture test-data/fixture_variant_effect.json"
    )

    default_command = node_class.render_command(
        {
            "input_vcf": "variants with space.vcf",
            "script_path": str(helper),
            "output": "/work/alphagenome_variant_effect",
        }
    )
    assert default_command == (
        f"python {quoted} --input 'variants with space.vcf' "
        "--output /work/alphagenome_variant_effect/annotated.vcf --organism human "
        "--output-types RNA_SEQ --sequence-length 1MB --max-variants 100"
    )
    assert "--ontology-terms" not in default_command
    assert "--test-fixture" not in default_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "alphagenome_variant_effect" / "annotated.vcf",
    ]
    assert node_class.VALIDATE_INPUTS({"input_vcf": "", "output_types": ["RNA_SEQ"]}) == "input_vcf is required"
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "output_types": []}) == (
        "at least one output type is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "output_types": ["BAD"]}) == (
        "output_types contains unsupported values: BAD"
    )
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "organism": "rat"}) == (
        "organism must be one of: human, mouse"
    )
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "sequence_length": "2MB"}) == (
        "sequence_length must be one of: 16KB, 128KB, 512KB, 1MB"
    )
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "max_variants": 0}) == (
        "max_variants must be between 1 and 10000"
    )
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "ontology_terms": "UBERON:0002107;rm"}) == (
        "ontology_terms may contain only letters, numbers, colons, commas, and spaces"
    )
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "output_types": ["RNA_SEQ"]}) is True


def test_alphagenome_variant_scorer_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["alphagenome_variant_scorer"]

    assert info["display_name"] == "AlphaGenome Variant Scorer"
    assert info["category"] == "ai"
    assert info["description"] == "Score variants with AlphaGenome gene-level quantile-normalized scores."
    assert info["input"]["required"]["input_vcf"][0] == "VCF"
    assert info["input"]["optional"]["organism"][1]["default"] == "human"
    assert info["input"]["optional"]["organism"][1]["options"] == ["human", "mouse"]
    assert info["input"]["optional"]["scorers"][0] == "STRING_LIST"
    assert info["input"]["optional"]["scorers"][1]["default"] == ["RNA_SEQ", "ATAC", "SPLICE_SITES"]
    assert info["input"]["optional"]["scorers"][1]["multiple"] is True
    assert info["input"]["optional"]["scorers"][1]["options"] == [
        "RNA_SEQ",
        "RNA_SEQ_ACTIVE",
        "ATAC",
        "ATAC_ACTIVE",
        "DNASE",
        "DNASE_ACTIVE",
        "CAGE",
        "CAGE_ACTIVE",
        "PROCAP",
        "PROCAP_ACTIVE",
        "CHIP_TF",
        "CHIP_TF_ACTIVE",
        "CHIP_HISTONE",
        "CHIP_HISTONE_ACTIVE",
        "SPLICE_SITES",
        "SPLICE_SITE_USAGE",
        "SPLICE_JUNCTIONS",
        "CONTACT_MAPS",
        "POLYADENYLATION",
    ]
    assert info["input"]["optional"]["sequence_length"][1]["default"] == "1MB"
    assert info["input"]["optional"]["sequence_length"][1]["options"] == ["16KB", "128KB", "512KB", "1MB"]
    assert info["input"]["optional"]["max_variants"][1]["default"] == 100
    assert info["input"]["optional"]["max_variants"][1]["min"] == 1
    assert info["input"]["optional"]["max_variants"][1]["max"] == 10000
    assert info["input"]["optional"]["script_path"][1]["default"] == "alphagenome_variant_scorer.py"
    assert info["input"]["optional"]["script_path"][1]["advanced"] is True
    assert info["input"]["optional"]["test_fixture"][1]["default"] == ""
    assert info["input"]["optional"]["test_fixture"][1]["advanced"] is True
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["variant_scores"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["alphagenome", "cyvcf2", "pandas"]
    assert info["documentation_url"] == "https://www.alphagenomedocs.com/"
    assert info["citation_dois"] == ["10.1038/s41586-025-10014-0"]
    assert info["citation_urls"] == ["https://doi.org/10.1038/s41586-025-10014-0"]
    assert "Advancing regulatory variant effect prediction with AlphaGenome" in info["citation_text"]
    assert "AlphaGenome variant scoring" in info["search_aliases"]


def test_alphagenome_variant_scorer_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("alphagenome_variant_scorer")
    helper = _galaxy_helper(tmp_path, "alphagenome_variant_scorer.py") / "alphagenome_variant_scorer.py"
    quoted = shlex.quote(str(helper))

    with pytest.raises(ValueError, match="needs the helper script alphagenome_variant_scorer.py"):
        node_class.render_command({"output": "/work/alphagenome_variant_scorer"})

    assert node_class.render_command(
        {
            "input_vcf": "variants.vcf",
            "organism": "mouse",
            "scorers": ["RNA_SEQ", "CONTACT_MAPS"],
            "sequence_length": "128KB",
            "max_variants": 3,
            "script_path": str(helper),
            "test_fixture": "test-data/fixture_variant_scorer.json",
            "output": "/work/alphagenome_variant_scorer",
        }
    ) == (
        f"python {quoted} --input variants.vcf "
        "--output /work/alphagenome_variant_scorer/variant_scores.tsv --organism mouse "
        "--scorers RNA_SEQ CONTACT_MAPS --sequence-length 128KB --max-variants 3 "
        "--test-fixture test-data/fixture_variant_scorer.json"
    )

    default_command = node_class.render_command(
        {
            "input_vcf": "variants with space.vcf",
            "script_path": str(helper),
            "output": "/work/alphagenome_variant_scorer",
        }
    )
    assert default_command == (
        f"python {quoted} --input 'variants with space.vcf' "
        "--output /work/alphagenome_variant_scorer/variant_scores.tsv --organism human "
        "--scorers RNA_SEQ ATAC SPLICE_SITES --sequence-length 1MB --max-variants 100"
    )
    assert "--test-fixture" not in default_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "alphagenome_variant_scorer" / "variant_scores.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"input_vcf": "", "scorers": ["RNA_SEQ"]}) == "input_vcf is required"
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "scorers": []}) == (
        "at least one scorer is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "scorers": ["BAD"]}) == (
        "scorers contains unsupported values: BAD"
    )
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "organism": "rat"}) == (
        "organism must be one of: human, mouse"
    )
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "sequence_length": "2MB"}) == (
        "sequence_length must be one of: 16KB, 128KB, 512KB, 1MB"
    )
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "max_variants": 0}) == (
        "max_variants must be between 1 and 10000"
    )
    assert node_class.VALIDATE_INPUTS({"input_vcf": "variants.vcf", "scorers": ["RNA_SEQ"]}) is True


@pytest.mark.parametrize("node_id", ["alphagenome_ism_scanner", "alphagenome_variant_scorer"])
def test_alphagenome_polyadenylation_scorer_is_refused_for_mouse(node_id: str) -> None:
    node_class = _node_class(node_id)
    inputs = {"input_bed": "regions.bed", "input_vcf": "variants.vcf", "scorers": ["POLYADENYLATION"]}
    assert node_class.VALIDATE_INPUTS({**inputs, "organism": "human"}) is True
    answer = node_class.VALIDATE_INPUTS({**inputs, "organism": "mouse"})
    assert isinstance(answer, str) and "POLYADENYLATION" in answer and "human" in answer
    assert node_class.VALIDATE_INPUTS({**inputs, "scorers": ["RNA_SEQ"], "organism": "mouse"}) is True


def test_alphagenome_texts_say_where_the_helper_comes_from_and_what_is_cut() -> None:
    registry = shared_builtin_registry().object_info()
    for node_id in (
        "alphagenome_interval_predictor",
        "alphagenome_ism_scanner",
        "alphagenome_sequence_predictor",
        "alphagenome_variant_effect",
        "alphagenome_variant_scorer",
    ):
        text = registry[node_id]["input"]["optional"]["script_path"][1]["description"]
        assert "galaxyproject/tools-iuc" in text and f"tools/alphagenome/{node_id}.py" in text, node_id
    interval = registry["alphagenome_interval_predictor"]["input"]["optional"]["sequence_length"][1]["description"]
    assert "central" in interval
    for node_id in ("alphagenome_variant_effect", "alphagenome_variant_scorer"):
        text = registry[node_id]["input"]["required"]["input_vcf"][1]["description"]
        assert "first ALT" in text and "max_variants" in text, node_id
