from __future__ import annotations

from pathlib import Path

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_crossmap_bed_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["crossmap_bed"]

    assert info["display_name"] == "CrossMap BED"
    assert info["category"] == "annotation"
    assert info["description"] == "Lift BED genome coordinates between assemblies with CrossMap."
    assert info["output"] == ["BED", "BED", "BED"]
    assert info["output_name"] == ["output_valid", "output_failed", "output_combined"]
    assert info["required_executables"] == ["CrossMap"]
    assert info["required_conda_packages"] == ["crossmap"]
    assert info["documentation_url"] == "https://doi.org/10.1093/bioinformatics/btt730"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btt730"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btt730"]
    assert "CrossMap" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "liftover BED" in info["search_aliases"]
    assert info["input"]["required"]["input"][0] == "BED"
    assert info["input"]["required"]["input_chain"][0] == "TXT"
    assert info["input"]["optional"]["index_source"][1]["options"] == ["cached", "history"]
    assert info["input"]["optional"]["chromid"][1]["options"] == ["a", "l", "s"]
    assert info["input"]["optional"]["merge_unmapped_entries"][0] == "BOOLEAN"


def test_crossmap_bed_renders_separate_valid_failed_outputs(tmp_path: Path) -> None:
    node_class = _node_class("crossmap_bed")

    assert node_class.render_command(
        {
            "input": "regions.bed",
            "input_chain": "hg19ToHg38.over.chain",
            "chromid": "s",
            "merge_unmapped_entries": False,
            "output": "/work/crossmap_bed",
        }
    ) == (
        "CrossMap bed hg19ToHg38.over.chain regions.bed /work/crossmap_bed/output "
        "--unmap-file /work/crossmap_bed/output.unmap --chromid s"
    )
    assert node_class.PLAN_OUTPUTS({"merge_unmapped_entries": False}, tmp_path) == [
        tmp_path / "crossmap_bed" / "output",
        tmp_path / "crossmap_bed" / "output.unmap",
    ]


def test_crossmap_bed_renders_combined_output_and_quotes_paths(tmp_path: Path) -> None:
    node_class = _node_class("crossmap_bed")

    assert node_class.render_command(
        {
            "input": "old regions.bed",
            "input_chain": "chain files/a to b.over.chain",
            "merge_unmapped_entries": True,
            "output": "/work/crossmap_bed",
        }
    ) == (
        "CrossMap bed 'chain files/a to b.over.chain' 'old regions.bed' --chromid a "
        "> /work/crossmap_bed/output_combined.bed"
    )
    assert node_class.PLAN_OUTPUTS({"merge_unmapped_entries": True}, tmp_path) == [
        tmp_path / "crossmap_bed" / "output_combined.bed",
    ]


def test_crossmap_bed_validates_required_inputs_and_options() -> None:
    node_class = _node_class("crossmap_bed")

    assert node_class.VALIDATE_INPUTS({}) == "input BED is required"
    assert node_class.VALIDATE_INPUTS({"input": "regions.bed"}) == "input_chain is required"
    assert node_class.VALIDATE_INPUTS({"input": "regions.bed", "input_chain": "chain.over", "chromid": "bad"}) == (
        "chromid must be one of: a, l, s"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input": "regions.bed", "input_chain": "chain.over", "index_source": "remote"}
    ) == "index_source must be one of: cached, history"
    assert node_class.VALIDATE_INPUTS({"input": "regions.bed", "input_chain": "chain.over"}) is True


def test_crossmap_bam_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["crossmap_bam"]

    assert info["display_name"] == "CrossMap BAM"
    assert info["category"] == "alignment"
    assert info["description"] == "Lift BAM alignments between genome assemblies with CrossMap."
    assert info["output"] == ["BAM"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["CrossMap"]
    assert info["required_conda_packages"] == ["crossmap"]
    assert info["documentation_url"] == "https://doi.org/10.1093/bioinformatics/btt730"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btt730"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btt730"]
    assert "CrossMap" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "liftover BAM" in info["search_aliases"]
    assert info["input"]["required"]["input"][0] == "BAM"
    assert info["input"]["required"]["input_chain"][0] == "TXT"
    assert info["input"]["optional"]["optional_tags"][0] == "BOOLEAN"
    assert info["input"]["optional"]["insert_size"][1]["default"] == 200.0
    assert info["input"]["optional"]["insert_size_stdev"][1]["default"] == 30.0
    assert info["input"]["optional"]["insert_size_fold"][1]["default"] == 3.0
    assert info["input"]["optional"]["index_source"][1]["options"] == ["cached", "history"]


def test_crossmap_bam_renders_default_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("crossmap_bam")

    assert node_class.render_command(
        {
            "input": "alignments.bam",
            "input_chain": "hg19ToHg38.over.chain",
            "output": "/work/crossmap_bam",
        }
    ) == (
        "ln -sf alignments.bam /work/crossmap_bam/input.bam && "
        "CrossMap bam hg19ToHg38.over.chain -m 200.0 -s 30.0 -t 3.0 "
        "/work/crossmap_bam/input.bam /work/crossmap_bam/output"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "crossmap_bam" / "output.sorted.bam"]


def test_crossmap_bam_renders_optional_tags_and_custom_insert_parameters() -> None:
    node_class = _node_class("crossmap_bam")

    assert node_class.render_command(
        {
            "input": "old alignments.bam",
            "input_chain": "chain files/a to b.over.chain",
            "optional_tags": True,
            "insert_size": 350.5,
            "insert_size_stdev": 45.25,
            "insert_size_fold": 2.5,
            "output": "/work/crossmap_bam",
        }
    ) == (
        "ln -sf 'old alignments.bam' /work/crossmap_bam/input.bam && "
        "CrossMap bam 'chain files/a to b.over.chain' -a -m 350.5 -s 45.25 -t 2.5 "
        "/work/crossmap_bam/input.bam /work/crossmap_bam/output"
    )


def test_crossmap_bam_validates_required_inputs_and_numeric_parameters() -> None:
    node_class = _node_class("crossmap_bam")

    assert node_class.VALIDATE_INPUTS({}) == "input BAM is required"
    assert node_class.VALIDATE_INPUTS({"input": "alignments.bam"}) == "input_chain is required"
    assert node_class.VALIDATE_INPUTS(
        {"input": "alignments.bam", "input_chain": "chain.over", "index_source": "remote"}
    ) == "index_source must be one of: cached, history"
    assert node_class.VALIDATE_INPUTS(
        {"input": "alignments.bam", "input_chain": "chain.over", "insert_size": "bad"}
    ) == "insert_size must be a number"
    assert node_class.VALIDATE_INPUTS(
        {"input": "alignments.bam", "input_chain": "chain.over", "insert_size_stdev": -1}
    ) == "insert_size_stdev must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS({"input": "alignments.bam", "input_chain": "chain.over"}) is True


def test_crossmap_bw_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["crossmap_bw"]

    assert info["display_name"] == "CrossMap BigWig"
    assert info["category"] == "genomics"
    assert info["description"] == "Lift BigWig signal tracks between genome assemblies with CrossMap."
    assert info["output"] == ["BIGWIG"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["CrossMap"]
    assert info["required_conda_packages"] == ["crossmap"]
    assert info["documentation_url"] == "https://doi.org/10.1093/bioinformatics/btt730"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btt730"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btt730"]
    assert "CrossMap" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "liftover BigWig" in info["search_aliases"]
    assert info["input"]["required"]["input"][0] == "BIGWIG"
    assert info["input"]["required"]["input_chain"][0] == "TXT"
    assert info["input"]["optional"]["index_source"][1]["options"] == ["cached", "history"]


def test_crossmap_bw_renders_default_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("crossmap_bw")

    assert node_class.render_command(
        {
            "input": "signal.bw",
            "input_chain": "hg19ToHg38.over.chain",
            "output": "/work/crossmap_bw",
        }
    ) == "CrossMap bigwig hg19ToHg38.over.chain signal.bw /work/crossmap_bw/output"
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "crossmap_bw" / "output.bw"]


def test_crossmap_bw_quotes_paths() -> None:
    node_class = _node_class("crossmap_bw")

    assert node_class.render_command(
        {
            "input": "signal track.bw",
            "input_chain": "chain files/a to b.over.chain",
            "output": "/work/crossmap_bw",
        }
    ) == "CrossMap bigwig 'chain files/a to b.over.chain' 'signal track.bw' /work/crossmap_bw/output"


def test_crossmap_bw_validates_required_inputs_and_options() -> None:
    node_class = _node_class("crossmap_bw")

    assert node_class.VALIDATE_INPUTS({}) == "input BigWig is required"
    assert node_class.VALIDATE_INPUTS({"input": "signal.bw"}) == "input_chain is required"
    assert node_class.VALIDATE_INPUTS(
        {"input": "signal.bw", "input_chain": "chain.over", "index_source": "remote"}
    ) == "index_source must be one of: cached, history"
    assert node_class.VALIDATE_INPUTS({"input": "signal.bw", "input_chain": "chain.over"}) is True


def test_crossmap_gff_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["crossmap_gff"]

    assert info["display_name"] == "CrossMap GFF"
    assert info["category"] == "annotation"
    assert info["description"] == "Lift GFF/GTF feature annotations between genome assemblies with CrossMap."
    assert info["output"] == ["GFF_GTF"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["CrossMap"]
    assert info["required_conda_packages"] == ["crossmap"]
    assert info["documentation_url"] == "https://doi.org/10.1093/bioinformatics/btt730"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btt730"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btt730"]
    assert "CrossMap" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "liftover GFF" in info["search_aliases"]
    assert info["input"]["required"]["input"][0] == "GFF_GTF"
    assert info["input"]["required"]["input_chain"][0] == "TXT"
    assert info["input"]["optional"]["include_fails"][0] == "BOOLEAN"
    assert info["input"]["optional"]["include_fails"][1]["default"] is False
    assert info["input"]["optional"]["index_source"][1]["options"] == ["cached", "history"]


def test_crossmap_gff_renders_only_matches_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("crossmap_gff")

    assert node_class.render_command(
        {
            "input": "annotation.gtf",
            "input_chain": "hg19ToHg38.over.chain",
            "include_fails": False,
            "output": "/work/crossmap_gff",
        }
    ) == "CrossMap gff hg19ToHg38.over.chain annotation.gtf > /work/crossmap_gff/output"
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "crossmap_gff" / "output"]


def test_crossmap_gff_renders_include_fails_and_quotes_paths() -> None:
    node_class = _node_class("crossmap_gff")

    assert node_class.render_command(
        {
            "input": "old annotation.gff3",
            "input_chain": "chain files/a to b.over.chain",
            "include_fails": True,
            "output": "/work/crossmap_gff",
        }
    ) == "CrossMap gff 'chain files/a to b.over.chain' 'old annotation.gff3' /work/crossmap_gff/output"


def test_crossmap_gff_validates_required_inputs_and_options() -> None:
    node_class = _node_class("crossmap_gff")

    assert node_class.VALIDATE_INPUTS({}) == "input GFF/GTF is required"
    assert node_class.VALIDATE_INPUTS({"input": "annotation.gff3"}) == "input_chain is required"
    assert node_class.VALIDATE_INPUTS(
        {"input": "annotation.gff3", "input_chain": "chain.over", "index_source": "remote"}
    ) == "index_source must be one of: cached, history"
    assert node_class.VALIDATE_INPUTS({"input": "annotation.gff3", "input_chain": "chain.over"}) is True


def test_crossmap_region_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["crossmap_region"]

    assert info["display_name"] == "CrossMap region"
    assert info["category"] == "annotation"
    assert info["description"] == "Lift whole BED regions between genome assemblies with CrossMap."
    assert info["output"] == ["BED"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["CrossMap"]
    assert info["required_conda_packages"] == ["crossmap"]
    assert info["documentation_url"] == "https://doi.org/10.1093/bioinformatics/btt730"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btt730"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btt730"]
    assert "CrossMap" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "liftover BED regions" in info["search_aliases"]
    assert info["input"]["required"]["input"][0] == "BED"
    assert info["input"]["required"]["input_chain"][0] == "TXT"
    assert info["input"]["optional"]["ratio"][1]["default"] == 0.85
    assert info["input"]["optional"]["ratio"][1]["min"] == 0
    assert info["input"]["optional"]["ratio"][1]["max"] == 1
    assert info["input"]["optional"]["chromid"][1]["options"] == ["a", "s", "l"]
    assert info["input"]["optional"]["index_source"][1]["options"] == ["cached", "history"]


def test_crossmap_region_renders_default_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("crossmap_region")

    assert node_class.render_command(
        {
            "input": "regions.bed",
            "input_chain": "hg19ToHg38.over.chain",
            "output": "/work/crossmap_region",
        }
    ) == (
        "CrossMap region hg19ToHg38.over.chain regions.bed /work/crossmap_region/output "
        "--chromid a --ratio 0.85"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "crossmap_region" / "output"]


def test_crossmap_region_renders_custom_options_and_quotes_paths() -> None:
    node_class = _node_class("crossmap_region")

    assert node_class.render_command(
        {
            "input": "old regions.bed",
            "input_chain": "chain files/a to b.over.chain",
            "chromid": "l",
            "ratio": 0.5,
            "output": "/work/crossmap_region",
        }
    ) == (
        "CrossMap region 'chain files/a to b.over.chain' 'old regions.bed' /work/crossmap_region/output "
        "--chromid l --ratio 0.5"
    )


def test_crossmap_region_validates_required_inputs_and_options() -> None:
    node_class = _node_class("crossmap_region")

    assert node_class.VALIDATE_INPUTS({}) == "input BED is required"
    assert node_class.VALIDATE_INPUTS({"input": "regions.bed"}) == "input_chain is required"
    assert node_class.VALIDATE_INPUTS({"input": "regions.bed", "input_chain": "chain.over", "chromid": "bad"}) == (
        "chromid must be one of: a, s, l"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input": "regions.bed", "input_chain": "chain.over", "index_source": "remote"}
    ) == "index_source must be one of: cached, history"
    assert node_class.VALIDATE_INPUTS({"input": "regions.bed", "input_chain": "chain.over", "ratio": "bad"}) == (
        "ratio must be a number"
    )
    assert node_class.VALIDATE_INPUTS({"input": "regions.bed", "input_chain": "chain.over", "ratio": -0.1}) == (
        "ratio must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "regions.bed", "input_chain": "chain.over", "ratio": 1.1}) == (
        "ratio must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "regions.bed", "input_chain": "chain.over"}) is True


def test_crossmap_vcf_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["crossmap_vcf"]

    assert info["display_name"] == "CrossMap VCF"
    assert info["category"] == "variant"
    assert info["description"] == "Lift VCF variants between genome assemblies with CrossMap."
    assert info["output"] == ["VCF", "VCF"]
    assert info["output_name"] == ["output", "output_unmapped"]
    assert info["required_executables"] == ["CrossMap", "ln"]
    assert info["required_conda_packages"] == ["crossmap", "coreutils"]
    assert info["documentation_url"] == "https://doi.org/10.1093/bioinformatics/btt730"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btt730"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btt730"]
    assert "CrossMap" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "liftover VCF" in info["search_aliases"]
    assert info["input"]["required"]["input"][0] == "VCF"
    assert info["input"]["required"]["input_fasta"][0] == "FASTA"
    assert info["input"]["required"]["input_chain"][0] == "TXT"
    assert info["input"]["optional"]["index_source_s"][1]["options"] == ["cached", "history"]
    assert info["input"]["optional"]["index_source"][1]["options"] == ["cached", "history"]
    assert info["input"]["optional"]["no_comp_alleles"][0] == "BOOLEAN"
    assert info["input"]["optional"]["no_comp_alleles"][1]["default"] is False


def test_crossmap_vcf_renders_default_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("crossmap_vcf")

    assert node_class.render_command(
        {
            "input": "variants.vcf",
            "input_fasta": "hg38.fa",
            "input_chain": "hg19ToHg38.over.chain",
            "output": "/work/crossmap_vcf",
        }
    ) == (
        "ln -s hg38.fa /work/crossmap_vcf/genome.fasta && "
        "CrossMap vcf hg19ToHg38.over.chain variants.vcf /work/crossmap_vcf/genome.fasta /work/crossmap_vcf/output"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "crossmap_vcf" / "output",
        tmp_path / "crossmap_vcf" / "output.unmap",
    ]


def test_crossmap_vcf_renders_no_comp_alleles_and_quotes_paths() -> None:
    node_class = _node_class("crossmap_vcf")

    assert node_class.render_command(
        {
            "input": "old variants.vcf",
            "input_fasta": "target genome.fa",
            "input_chain": "chain files/a to b.over.chain",
            "no_comp_alleles": True,
            "output": "/work/crossmap_vcf",
        }
    ) == (
        "ln -s 'target genome.fa' /work/crossmap_vcf/genome.fasta && "
        "CrossMap vcf 'chain files/a to b.over.chain' 'old variants.vcf' "
        "/work/crossmap_vcf/genome.fasta --no-comp-alleles /work/crossmap_vcf/output"
    )


def test_crossmap_vcf_validates_required_inputs_and_options() -> None:
    node_class = _node_class("crossmap_vcf")

    assert node_class.VALIDATE_INPUTS({}) == "input VCF is required"
    assert node_class.VALIDATE_INPUTS({"input": "variants.vcf"}) == "input_fasta FASTA is required"
    assert node_class.VALIDATE_INPUTS({"input": "variants.vcf", "input_fasta": "hg38.fa"}) == (
        "input_chain is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input": "variants.vcf", "input_fasta": "hg38.fa", "input_chain": "chain.over", "index_source_s": "remote"}
    ) == "index_source_s must be one of: cached, history"
    assert node_class.VALIDATE_INPUTS(
        {"input": "variants.vcf", "input_fasta": "hg38.fa", "input_chain": "chain.over", "index_source": "remote"}
    ) == "index_source must be one of: cached, history"
    assert node_class.VALIDATE_INPUTS(
        {"input": "variants.vcf", "input_fasta": "hg38.fa", "input_chain": "chain.over"}
    ) is True


def test_crossmap_wig_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["crossmap_wig"]

    assert info["display_name"] == "CrossMap Wig"
    assert info["category"] == "genomics"
    assert info["description"] == "Lift Wiggle signal tracks between genome assemblies with CrossMap."
    assert info["output"] == ["BIGWIG", "BEDGRAPH"]
    assert info["output_name"] == ["output", "output_bedgraph"]
    assert info["required_executables"] == ["CrossMap"]
    assert info["required_conda_packages"] == ["crossmap"]
    assert info["documentation_url"] == "https://doi.org/10.1093/bioinformatics/btt730"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btt730"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btt730"]
    assert "CrossMap" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "liftover Wiggle" in info["search_aliases"]
    assert info["input"]["required"]["input"][0] == "FILE"
    assert info["input"]["required"]["input_chain"][0] == "TXT"
    assert info["input"]["optional"]["index_source"][1]["options"] == ["cached", "history"]


def test_crossmap_wig_renders_default_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("crossmap_wig")

    assert node_class.render_command(
        {
            "input": "signal.wig",
            "input_chain": "hg19ToHg38.over.chain",
            "output": "/work/crossmap_wig",
        }
    ) == "CrossMap wig hg19ToHg38.over.chain signal.wig /work/crossmap_wig/output"
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "crossmap_wig" / "output.bw",
        tmp_path / "crossmap_wig" / "output.sorted.bgr",
    ]


def test_crossmap_wig_quotes_paths() -> None:
    node_class = _node_class("crossmap_wig")

    assert node_class.render_command(
        {
            "input": "signal track.wig",
            "input_chain": "chain files/a to b.over.chain",
            "output": "/work/crossmap_wig",
        }
    ) == "CrossMap wig 'chain files/a to b.over.chain' 'signal track.wig' /work/crossmap_wig/output"


def test_crossmap_wig_validates_required_inputs_and_options() -> None:
    node_class = _node_class("crossmap_wig")

    assert node_class.VALIDATE_INPUTS({}) == "input Wiggle is required"
    assert node_class.VALIDATE_INPUTS({"input": "signal.wig"}) == "input_chain is required"
    assert node_class.VALIDATE_INPUTS(
        {"input": "signal.wig", "input_chain": "chain.over", "index_source": "remote"}
    ) == "index_source must be one of: cached, history"
    assert node_class.VALIDATE_INPUTS({"input": "signal.wig", "input_chain": "chain.over"}) is True
