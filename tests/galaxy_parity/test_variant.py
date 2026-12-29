from __future__ import annotations

from pathlib import Path
import shutil

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.paths import posix


def test_basil_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["basil"]

    assert node_info["display_name"] == "basil"
    assert node_info["category"] == "variant"
    assert node_info["description"] == "Detect structural-variant breakpoints, including large insertions, from BAM reads."
    assert node_info["output"] == ["VCF"]
    assert node_info["output_name"] == ["vcf"]
    assert node_info["required_executables"] == ["basil"]
    assert node_info["required_conda_packages"] == ["anise_basil"]
    assert node_info["documentation_url"] == "https://doi.org/10.1093/bioinformatics/btv051"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btv051"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btv051"]
    assert "detect breakpoints for structural variants" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "large insertions" in node_info["search_aliases"]
    assert node_info["input"]["required"]["bam"][0] == "BAM"
    assert node_info["input"]["required"]["ref"][0] == "FASTA"
    assert node_info["input"]["optional"]["reference_source_selector"][1]["default"] == "history"
    assert node_info["input"]["optional"]["reference_source_selector"][1]["options"] == ["cached", "history"]
    assert node_info["input"]["optional"]["min_oea_each_side"][1]["default"] == 2
    assert node_info["input"]["optional"]["min_oea_each_side"][1]["min"] == 1


def test_basil_renders_history_reference_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("basil")

    assert node_class.render_command(
        {
            "ref": "ref.fa",
            "bam": "simulated.bam",
            "min_oea_each_side": 2,
            "output": "/work/basil",
        }
    ) == (
        "ln -f -s ref.fa ref.fa && ln -s simulated.bam in.bam && "
        "basil --input-reference ref.fa --input-mapping in.bam --out-vcf /work/basil/out.vcf "
        "--oea-min-support-each-side 2"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "basil" / "out.vcf"]


def test_basil_renders_cached_reference_and_support_threshold() -> None:
    node_class = _node_class("basil")

    assert node_class.render_command(
        {
            "reference_source_selector": "cached",
            "ref": "/refs/hg38.fa",
            "bam": "sample alignments.bam",
            "min_oea_each_side": 10,
            "output": "/work/basil",
        }
    ) == (
        "ln -f -s /refs/hg38.fa ref.fa && ln -s 'sample alignments.bam' in.bam && "
        "basil --input-reference ref.fa --input-mapping in.bam --out-vcf /work/basil/out.vcf "
        "--oea-min-support-each-side 10"
    )


def test_basil_validates_required_inputs_reference_source_and_support_threshold() -> None:
    node_class = _node_class("basil")

    assert node_class.VALIDATE_INPUTS({}) == "ref is required"
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa"}) == "bam is required"
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa", "bam": "sample.bam", "reference_source_selector": "bad"}) == (
        "reference_source_selector must be one of: cached, history"
    )
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa", "bam": "sample.bam", "min_oea_each_side": "bad"}) == (
        "min_oea_each_side must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa", "bam": "sample.bam", "min_oea_each_side": 0}) == (
        "min_oea_each_side must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa", "bam": "sample.bam"}) is True


def test_happy_sompy_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["som.py"]

    assert info["display_name"] == "som.py and hap.py"
    assert info["category"] == "variant"
    assert info["description"] == (
        "Compare truth and query VCF callsets with hap.py haplotype benchmarking or som.py allele matching."
    )
    assert info["output"] == ["TSV", "JSON", "JSON", "CSV", "CSV"]
    assert info["output_name"] == ["results", "sompy_metrics", "happy_metrics", "stats", "summary"]
    assert info["required_executables"] == ["som.py", "hap.py", "samtools"]
    assert info["required_conda_packages"] == ["hap.py", "samtools"]
    assert info["documentation_url"] == "https://github.com/Illumina/hap.py"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/Illumina/hap.py"]
    assert "hap.py" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "variant benchmarking" in info["search_aliases"]
    assert info["input"]["required"]["truth"][0] == "VCF"
    assert info["input"]["required"]["query"][0] == "VCF"
    assert info["input"]["optional"]["program_select"][1]["options"] == ["som.py", "hap.py"]
    assert info["input"]["optional"]["reference_source"][1]["options"] == ["indexed", "history"]
    assert info["input"]["optional"]["history_item"][0] == "FASTA"


def test_happy_sompy_renders_history_reference_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("som.py")

    assert node_class.render_command(
        {
            "program_select": "som.py",
            "reference_source": "history",
            "history_item": "chr21.fa",
            "truth": "truth.vcf",
            "query": "query.vcf",
            "output": "/work/som.py",
        }
    ) == (
        "ln -sf chr21.fa /work/som.py/reference.fasta && samtools faidx /work/som.py/reference.fasta && "
        "export HGREF=/work/som.py/reference.fasta && som.py truth.vcf query.vcf "
        "-r /work/som.py/reference.fasta -o /work/som.py/output | "
        "sed 's/\\s\\+/\\t/g' | tail -n+2 > /work/som.py/results.tsv"
    )
    assert node_class.PLAN_OUTPUTS({"program_select": "som.py"}, tmp_path) == [
        tmp_path / "som.py" / "results.tsv",
        tmp_path / "som.py" / "output.metrics.json",
        tmp_path / "som.py" / "output.stats.csv",
    ]


def test_happy_sompy_renders_happy_indexed_reference_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("som.py")

    assert node_class.render_command(
        {
            "program_select": "hap.py",
            "reference_source": "indexed",
            "reference_path": "/data/hg38.fa",
            "truth": "truth calls.vcf.gz",
            "query": "query calls.vcf.gz",
            "output": "/work/som.py",
        }
    ) == (
        "export HGREF=/data/hg38.fa && hap.py 'truth calls.vcf.gz' 'query calls.vcf.gz' "
        "-r /data/hg38.fa -o /work/som.py/output | "
        "sed 's/\\s\\+/\\t/g' | tail -n+2 > /work/som.py/results.tsv"
    )
    assert node_class.PLAN_OUTPUTS({"program_select": "hap.py"}, tmp_path) == [
        tmp_path / "som.py" / "results.tsv",
        tmp_path / "som.py" / "output.metrics.json.gz",
        tmp_path / "som.py" / "output.summary.csv",
    ]


def test_happy_sompy_validates_program_reference_and_vcfs() -> None:
    node_class = _node_class("som.py")

    assert node_class.VALIDATE_INPUTS({}) == "truth VCF is required"
    assert node_class.VALIDATE_INPUTS({"truth": "truth.vcf"}) == "query VCF is required"
    assert node_class.VALIDATE_INPUTS({"truth": "truth.vcf", "query": "query.vcf", "program_select": "bad"}) == (
        "program_select must be one of: som.py, hap.py"
    )
    assert node_class.VALIDATE_INPUTS(
        {"truth": "truth.vcf", "query": "query.vcf", "reference_source": "indexed"}
    ) == "reference_path is required for indexed reference_source"
    assert node_class.VALIDATE_INPUTS(
        {"truth": "truth.vcf", "query": "query.vcf", "reference_source": "history"}
    ) == "history_item is required for history reference_source"
    assert node_class.VALIDATE_INPUTS(
        {
            "truth": "truth.vcf",
            "query": "query.vcf",
            "reference_source": "history",
            "history_item": "reference.fa",
            "program_select": "hap.py",
        }
    ) is True


def test_snippy_exposes_galaxy_metadata_inputs_outputs_and_citation_url() -> None:
    node_info = shared_builtin_registry().object_info()["snippy"]

    assert node_info["display_name"] == "Snippy"
    assert node_info["category"] == "variant"
    assert node_info["description"] == (
        "Call SNPs and indels between a haploid reference genome and reads or contigs with Snippy."
    )
    assert node_info["output"] == ["VCF", "GFF", "TSV", "TSV", "TXT", "FASTA", "FASTA", "BAM", "ZIP"]
    assert node_info["output_name"] == [
        "snpvcf",
        "snpgff",
        "snptab",
        "snpsum",
        "snplog",
        "snpalign",
        "snpconsensus",
        "snpsbam",
        "outdir",
    ]
    assert node_info["required_executables"] == ["snippy", "tar"]
    assert node_info["required_conda_packages"] == ["snippy", "tar"]
    assert node_info["documentation_url"] == "https://github.com/tseemann/snippy"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/tseemann/snippy"]
    assert "fast bacterial variant calling from NGS reads" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "haploid variant calling" in node_info["search_aliases"]
    assert node_info["input"]["required"]["reference_source_selector"][1]["default"] == "history"
    assert node_info["input"]["required"]["reference_source_selector"][1]["options"] == ["history", "cached"]
    assert node_info["input"]["required"]["fastq_input_selector"][1]["default"] == "paired"
    assert node_info["input"]["required"]["fastq_input_selector"][1]["options"] == [
        "paired",
        "single",
        "paired_collection",
        "paired_iv",
        "contigs",
    ]
    assert node_info["input"]["optional"]["outputs"][1]["default"] == ["outvcf", "outtab", "outzip"]
    assert node_info["input"]["optional"]["minfrac"][1]["default"] == 0.9
    assert node_info["input"]["optional"]["rename_cons"][1]["default"] is False


def test_snippy_renders_paired_and_contigs_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("snippy")

    assert node_class.render_command(
        {
            "reference_source_selector": "history",
            "ref_file": "reference genome.fasta",
            "ref_type": "fasta",
            "fastq_input_selector": "paired",
            "fastq_input1": "reads R1.fastq.gz",
            "fastq_input2": "reads R2.fastq.gz",
            "fastq_input1_label": "Sample A R1.fastq.gz",
            "output": "/work/snippy",
        }
    ) == (
        "ln -sf 'reference genome.fasta' ref.fna && "
        "snippy --outdir Sample_A_R1.fastq.gz --cpus ${GALAXY_SLOTS:-1} "
        "--ram $((${GALAXY_MEMORY_MB:-4096}/1024)) --ref ref.fna --mapqual 60 --mincov 10 "
        "--minfrac 0.9 --minqual 100.0 --R1 'reads R1.fastq.gz' --R2 'reads R2.fastq.gz' && "
        "cp -r Sample_A_R1.fastq.gz /work/snippy/out && tar -czf /work/snippy/out.tgz Sample_A_R1.fastq.gz"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "snippy" / "out" / "snps.vcf",
        tmp_path / "snippy" / "out" / "snps.tab",
        tmp_path / "snippy" / "out.tgz",
    ]

    assert node_class.render_command(
        {
            "reference_source_selector": "history",
            "ref_file": "NC_000962.gbk",
            "ref_type": "genbank",
            "fastq_input_selector": "contigs",
            "fasta_input": "assembly contigs.fasta",
            "fasta_input_label": "assembly contigs",
            "mapqual": 30,
            "mincov": 2,
            "minfrac": 0.75,
            "minqual": 60,
            "rgid": "MTB-01",
            "bwaopt": "-x pacbio",
            "rename_cons": True,
            "outputs": ["outgff", "outsum", "outcon", "outbam", "outlog"],
            "output": "/work/snippy",
        }
    ) == (
        "ln -sf NC_000962.gbk ref.gbk && "
        "snippy --outdir assembly_contigs --cpus ${GALAXY_SLOTS:-1} "
        "--ram $((${GALAXY_MEMORY_MB:-4096}/1024)) --ref ref.gbk --mapqual 30 --mincov 2 "
        "--minfrac 0.75 --minqual 60 --rgid MTB-01 --bwaopt '-x pacbio' --ctgs 'assembly contigs.fasta' && "
        "sed 's/>.*/>assembly_contigs/' assembly_contigs/snps.consensus.fa > assembly_contigs/snps.consensus.renamed.fa && "
        "mv assembly_contigs/snps.consensus.renamed.fa assembly_contigs/snps.consensus.fa && "
        "cp -r assembly_contigs /work/snippy/out && tar -czf /work/snippy/out.tgz assembly_contigs"
    )
    assert node_class.PLAN_OUTPUTS(
        {"outputs": ["outgff", "outsum", "outcon", "outbam", "outlog"]},
        tmp_path,
    ) == [
        tmp_path / "snippy" / "out" / "snps.gff",
        tmp_path / "snippy" / "out" / "snps.txt",
        tmp_path / "snippy" / "out" / "snps.log",
        tmp_path / "snippy" / "out" / "snps.consensus.fa",
        tmp_path / "snippy" / "out" / "snps.bam",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "ref_file is required"
    assert node_class.VALIDATE_INPUTS({"ref_file": "ref.fa", "fastq_input_selector": "paired", "fastq_input1": "R1.fq"}) == (
        "fastq_input2 is required for paired input"
    )
    assert node_class.VALIDATE_INPUTS({"ref_file": "ref.fa", "fastq_input_selector": "paired_collection"}) == (
        "fastq_input collection with forward and reverse reads is required"
    )
    assert node_class.VALIDATE_INPUTS({"ref_file": "ref.fa", "fastq_input_selector": "contigs"}) == (
        "fasta_input is required for contigs input"
    )
    assert node_class.VALIDATE_INPUTS({"ref_file": "ref.fa", "fastq_input_selector": "single", "fastq_input_single": "reads.fq", "minfrac": 1.2}) == (
        "minfrac must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"ref_file": "ref.fa", "fastq_input_selector": "single", "fastq_input_single": "reads.fq", "outputs": ["bad"]}) == (
        "outputs values must be one of: outvcf, outgff, outtab, outsum, outlog, outaln, outcon, outbam, outzip"
    )
    assert node_class.VALIDATE_INPUTS({"ref_file": "ref.fa", "fastq_input_selector": "single", "fastq_input_single": "reads.fq"}) is True


def test_snippy_core_exposes_galaxy_metadata_inputs_outputs_and_citation_url() -> None:
    node_info = shared_builtin_registry().object_info()["snippy_core"]

    assert node_info["display_name"] == "snippy-core"
    assert node_info["category"] == "variant"
    assert node_info["description"] == "Combine multiple Snippy outputs into a core SNP alignment."
    assert node_info["output"] == ["FASTA", "FASTA", "TSV", "TXT"]
    assert node_info["output_name"] == [
        "alignment_fasta",
        "full_alignment_fasta",
        "alignment_table",
        "alignment_summary",
    ]
    assert node_info["required_executables"] == ["snippy-core", "tar"]
    assert node_info["required_conda_packages"] == ["snippy", "tar"]
    assert node_info["documentation_url"] == "https://github.com/tseemann/snippy"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/tseemann/snippy"]
    assert "fast bacterial variant calling from NGS reads" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "core SNP alignment" in node_info["search_aliases"]
    assert node_info["input"]["required"]["indirs"][0] == "FILE"
    assert node_info["input"]["required"]["indirs"][1]["multiple"] is True
    assert node_info["input"]["required"]["reference_source_selector"][1]["default"] == "history"
    assert node_info["input"]["required"]["reference_source_selector"][1]["options"] == ["history", "cached"]
    assert node_info["input"]["required"]["ref_file"][0] == "FILE"
    assert node_info["input"]["optional"]["ref_type"][1]["default"] == "fasta"
    assert node_info["input"]["optional"]["ref_type"][1]["options"] == ["fasta", "genbank"]
    assert node_info["input"]["optional"]["outputs"][1]["default"] == ["outaln"]
    assert node_info["input"]["optional"]["outputs"][1]["options"] == ["outaln", "outfull", "outtab", "outtxt"]
    assert node_info["input"]["optional"]["outputs"][1]["multiple"] is True


def test_snippy_core_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("snippy_core")

    assert node_class.render_command(
        {
            "indirs": ["sample A.tgz", "sample-B.tgz", "sample_C.tgz"],
            "reference_source_selector": "history",
            "ref_file": "reference genome.fasta",
            "ref_type": "fasta",
            "outputs": ["outaln", "outtab", "outtxt"],
            "output": "/work/snippy-core",
        }
    ) == (
        "ln -sf 'reference genome.fasta' ref.fna && mkdir snippy_dirs && "
        "tar -xf 'sample A.tgz' -C snippy_dirs && tar -xf sample-B.tgz -C snippy_dirs && "
        "tar -xf sample_C.tgz -C snippy_dirs && snippy-core --ref ref.fna snippy_dirs/* && "
        "mkdir -p /work/snippy-core && cp core.aln /work/snippy-core/core.aln && "
        "cp core.tab /work/snippy-core/core.tab && cp core.txt /work/snippy-core/core.txt"
    )
    assert node_class.PLAN_OUTPUTS({"outputs": ["outaln", "outtab", "outtxt"]}, tmp_path) == [
        tmp_path / "snippy_core" / "core.aln",
        tmp_path / "snippy_core" / "core.tab",
        tmp_path / "snippy_core" / "core.txt",
    ]

    assert node_class.render_command(
        {
            "indirs": ["a.tgz", "b.tgz"],
            "reference_source_selector": "history",
            "ref_file": "NC_000962.gbk",
            "ref_type": "genbank",
            "outputs": ["outfull"],
            "output": "/work/snippy-core",
        }
    ) == (
        "ln -sf NC_000962.gbk ref.gbk && mkdir snippy_dirs && tar -xf a.tgz -C snippy_dirs && "
        "tar -xf b.tgz -C snippy_dirs && snippy-core --ref ref.gbk snippy_dirs/* && "
        "mkdir -p /work/snippy-core && cp core.full.aln /work/snippy-core/core.full.aln"
    )

    assert node_class.render_command(
        {
            "indirs": ["a.tgz", "b.tgz"],
            "reference_source_selector": "cached",
            "ref_file": "/data/tables/all_fasta/ecoli.fa",
            "output": "/work/snippy-core",
        }
    ) == (
        "ln -sf /data/tables/all_fasta/ecoli.fa ref.fna && mkdir snippy_dirs && "
        "tar -xf a.tgz -C snippy_dirs && tar -xf b.tgz -C snippy_dirs && "
        "snippy-core --ref ref.fna snippy_dirs/* && mkdir -p /work/snippy-core && "
        "cp core.aln /work/snippy-core/core.aln"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "snippy_core" / "core.aln"]

    assert node_class.VALIDATE_INPUTS({}) == "at least two indirs are required"
    assert node_class.VALIDATE_INPUTS({"indirs": ["a.tgz", ""]}) == "at least two indirs are required"
    assert node_class.VALIDATE_INPUTS({"indirs": ["a.tgz", "b.tgz"]}) == "ref_file is required"
    assert node_class.VALIDATE_INPUTS({"indirs": ["a.tgz", "b.tgz"], "ref_file": "ref.fa", "ref_type": "bad"}) == (
        "ref_type must be one of: fasta, genbank"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "indirs": ["a.tgz", "b.tgz"],
            "ref_file": "ref.fa",
            "reference_source_selector": "bad",
        }
    ) == "reference_source_selector must be one of: history, cached"
    assert node_class.VALIDATE_INPUTS({"indirs": ["a.tgz", "b.tgz"], "ref_file": "ref.fa", "outputs": ["bad"]}) == (
        "outputs values must be one of: outaln, outfull, outtab, outtxt"
    )
    assert node_class.VALIDATE_INPUTS({"indirs": ["a.tgz", "b.tgz"], "ref_file": "ref.fa"}) is True


def test_snippy_clean_full_aln_exposes_galaxy_metadata_inputs_outputs_and_citation_url() -> None:
    node_info = shared_builtin_registry().object_info()["snippy_clean_full_aln"]

    assert node_info["display_name"] == "snippy-clean_full_aln"
    assert node_info["category"] == "variant"
    assert node_info["description"] == (
        "Replace non-standard sequence characters in a Snippy core.full.aln alignment."
    )
    assert node_info["output"] == ["FASTA"]
    assert node_info["output_name"] == ["clean_full_aln"]
    assert node_info["required_executables"] == ["snippy-clean_full_aln"]
    assert node_info["required_conda_packages"] == ["snippy", "tar"]
    assert node_info["documentation_url"] == "https://github.com/tseemann/snippy"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/tseemann/snippy"]
    assert "fast bacterial variant calling from NGS reads" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "core.full.aln" in node_info["search_aliases"]
    assert node_info["input"]["required"]["full_aln"][0] == "FASTA"
    assert node_info["input"]["optional"]["custom_char_selector"][1]["default"] is False
    assert node_info["input"]["optional"]["to_char"][1]["default"] == "N"


def test_snippy_clean_full_aln_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("snippy_clean_full_aln")

    assert node_class.render_command(
        {
            "full_aln": "core.full.aln",
            "output": "/work/snippy-clean",
        }
    ) == "snippy-clean_full_aln core.full.aln > /work/snippy-clean/clean.full.aln"
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "snippy_clean_full_aln" / "clean.full.aln",
    ]

    assert node_class.render_command(
        {
            "full_aln": "core full nonclean.aln",
            "custom_char_selector": True,
            "to_char": "X",
            "output": "/work/snippy-clean",
        }
    ) == "snippy-clean_full_aln 'core full nonclean.aln' --to X > /work/snippy-clean/clean.full.aln"

    assert node_class.VALIDATE_INPUTS({}) == "full_aln is required"
    assert node_class.VALIDATE_INPUTS({"full_aln": "core.full.aln", "custom_char_selector": True, "to_char": ""}) == (
        "to_char is required when custom_char_selector is true"
    )
    assert node_class.VALIDATE_INPUTS({"full_aln": "core.full.aln", "custom_char_selector": True, "to_char": "XX"}) == (
        "to_char must be a single replacement character"
    )
    assert node_class.VALIDATE_INPUTS({"full_aln": "core.full.aln", "custom_char_selector": True, "to_char": "'"}) == (
        "to_char must not contain a single quote"
    )
    assert node_class.VALIDATE_INPUTS({"full_aln": "core.full.aln", "custom_char_selector": True, "to_char": "X"}) is True
    assert node_class.VALIDATE_INPUTS({"full_aln": "core.full.aln"}) is True


def test_amplican_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["amplican"]

    assert info["display_name"] == "AmpliCan"
    assert info["category"] == "crispr"
    assert info["description"].startswith("Analyze CRISPR and other genome editing amplicon sequencing")
    assert info["input"]["required"]["config_file"][0] == "TXT"
    assert info["input"]["required"]["fastq_files"][0] == "FASTQ_LIST"
    assert info["input"]["required"]["fastq_files"][1]["multiple"] is True
    assert info["input"]["optional"]["outputs"][1]["multiple"] is True
    assert info["input"]["optional"]["outputs"][1]["default"] == [
        "config_summary",
        "barcode_reads",
        "knit_reports",
        "alignments_rds",
        "events_filtered_shifted",
        "events_filtered_shifted_normalized",
        "raw_events",
        "unassigned_reads",
    ]
    assert info["input"]["optional"]["write_alignment_format"][1]["options"] == ["None", "txt", "fasta"]
    assert info["output"] == ["CSV", "TSV", "HTML_REPORT", "TXT", "FILE", "FASTA", "TXT", "CSV", "CSV", "CSV", "CSV"]
    assert info["output_name"] == [
        "config_summary",
        "barcode_reads",
        "output_html",
        "parameters",
        "alignments_rds",
        "alignments_fasta",
        "alignments_txt",
        "events_filtered_shifted",
        "events_filtered_shifted_normalized",
        "raw_events",
        "unassigned_reads",
    ]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["bioconductor-amplican"]
    assert info["documentation_url"] == "https://bioconductor.org/packages/amplican"
    assert info["citation_dois"] == ["10.1101/gr.244293.118"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.244293.118"]
    assert "Accurate analysis of genuine CRISPR editing events with ampliCan" in info["citation_text"]
    assert "Genome Research" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "CRISPR editing analysis" in info["search_aliases"]


def test_amplican_renders_pipeline_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("amplican")

    inputs = {
        "config_file": "config.csv",
        "fastq_files": ["R1_001.fastq", "R2_001.fastq"],
        "fastq_identifiers": ["R1_001.fastq", "R2_001.fastq"],
        "average_quality": 5,
        "min_quality": 25,
        "gap_opening": 20,
        "gap_extension": 1,
        "primer_mismatch": 2,
        "donor_mismatch": 4,
        "match_scoring": 6,
        "mismatch_scoring": -3,
        "base_only": False,
        "scoring_type": "RNA",
        "fastq_use": "0.5",
        "primer_dimer": 25,
        "event_filter": False,
        "cut_buffer": 6,
        "promiscuous_consensus": False,
        "write_alignment_format": "txt",
        "outputs": ["config_summary", "knit_reports", "alignments_rds", "raw_events"],
        "output": "/work/amplican",
    }
    command = node_class.render_command(inputs)
    script = node_class.build_script(inputs)
    assert command.startswith("mkdir -p /work/amplican/fastq_folder /work/amplican/output_folder && ")
    assert "ln -s R1_001.fastq /work/amplican/fastq_folder/R1_001.fastq" in command
    assert "ln -s R2_001.fastq /work/amplican/fastq_folder/R2_001.fastq" in command
    assert "amplicanPipeline(" in script
    assert '  "config.csv",' in script
    assert '  "/work/amplican/fastq_folder",' in script
    assert "write_alignments_format = \"txt\"" in script
    assert "average_quality = 5" in script
    assert "min_quality = 25" in script
    assert "match = 6" in script
    assert "mismatch = -3" in script
    assert "baseOnly = FALSE" in script
    assert "type = \"RNA\"" in script
    assert "fastqfiles = 0.5" in script
    assert "primer_mismatch = 2" in script
    assert "donor_mismatch = 4" in script
    assert "event_filter = FALSE" in script
    assert "cut_buffer = 6" in script
    assert "promiscuous_consensus = FALSE" in script
    assert "Rscript /work/amplican/amplican_script.R" in command
    assert "mv /work/amplican/output_folder/reports/amplicon_report.html /work/amplican/output_html_extra_files" in command

    assert node_class.PLAN_OUTPUTS(
        {
            "outputs": ["config_summary", "knit_reports", "alignments_rds", "raw_events"],
            "write_alignment_format": "txt",
        },
        tmp_path,
    ) == [
        tmp_path / "amplican" / "output_folder" / "config_summary.csv",
        tmp_path / "amplican" / "output_folder" / "reports" / "index.html",
        tmp_path / "amplican" / "output_folder" / "alignments" / "AlignmentsExperimentSet.rds",
        tmp_path / "amplican" / "output_folder" / "alignments" / "raw_events.csv",
        tmp_path / "amplican" / "output_folder" / "alignments" / "alignments.txt",
    ]


def test_amplican_reduced_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("amplican")

    assert node_class.PLAN_OUTPUTS({"outputs": ["config_summary"], "write_alignment_format": "fasta"}, tmp_path) == [
        tmp_path / "amplican" / "output_folder" / "config_summary.csv",
        tmp_path / "amplican" / "output_folder" / "alignments" / "alignments.fasta",
    ]
    assert node_class.PLAN_OUTPUTS({"outputs": ["config_summary"], "write_alignment_format": "None"}, tmp_path) == [
        tmp_path / "amplican" / "output_folder" / "config_summary.csv",
    ]
    assert node_class.VALIDATE_INPUTS({"config_file": "", "fastq_files": ["reads.fastq"]}) == (
        "config_file is required"
    )
    assert node_class.VALIDATE_INPUTS({"config_file": "config.csv", "fastq_files": []}) == (
        "at least one FASTQ file is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"config_file": "config.csv", "fastq_files": ["reads.fastq"], "fastq_identifiers": ["bad name.fastq"]}
    ) == "fastq_identifiers may contain only letters, numbers, underscores, hyphens, and dots"
    assert node_class.VALIDATE_INPUTS({"config_file": "config.csv", "fastq_files": ["reads.fastq"], "min_quality": 94}) == (
        "min_quality must be between 0 and 93"
    )
    assert node_class.VALIDATE_INPUTS(
        {"config_file": "config.csv", "fastq_files": ["reads.fastq"], "write_alignment_format": "bad"}
    ) == "write_alignment_format must be one of: None, txt, fasta"
    assert node_class.VALIDATE_INPUTS(
        {"config_file": "config.csv", "fastq_files": ["reads.fastq"], "outputs": ["bad"]}
    ) == "outputs contains unsupported values: bad"
    assert node_class.VALIDATE_INPUTS({"config_file": "config.csv", "fastq_files": ["reads.fastq"]}) is True


def test_beagle_renders_phasing_imputation_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beagle")
    info = shared_builtin_registry().object_info()["beagle"]

    assert info["output"] == ["VCF", "TXT"]
    assert info["output_name"] == ["vcf_file", "log_file"]
    assert "10.1016/j.ajhg.2018.07.015" in info["citation_dois"]
    assert "10.1086/521987" in info["citation_dois"]
    assert node_class.render_command(
        {
            "gt": "target genotypes.vcf.gz",
            "gt_ext": "vcf_bgzip",
            "ref": "reference panel.vcf.gz",
            "ref_ext": "vcf_bgzip",
            "map": "plink genetic.map",
            "chrom": "22:100-",
            "excludesamples": "excluded samples.txt",
            "excludemarkers": "excluded markers.txt",
            "ne": 500000,
            "window": 30.0,
            "overlap": 3.0,
            "seed": 42,
            "err": 0.02,
            "burnin": 4,
            "iterations": 10,
            "phase_states": 250,
            "impute": False,
            "imp_states": 1200,
            "imp_segment": 5.0,
            "imp_step": 0.2,
            "cluster": 0.01,
            "ap": True,
            "gp": True,
            "out_format": "vcf",
            "threads": 8,
            "output": "/work/beagle",
        }
    ) == [
        "ln",
        "-s",
        "reference panel.vcf.gz",
        "/work/beagle/ref.vcf.gz",
        "&&",
        "ln",
        "-s",
        "target genotypes.vcf.gz",
        "/work/beagle/tmp.gz",
        "&&",
        "beagle",
        "gt=/work/beagle/tmp.gz",
        "ref=/work/beagle/ref.vcf.gz",
        "map=plink genetic.map",
        "chrom=22:100-",
        "excludesamples=excluded samples.txt",
        "excludemarkers=excluded markers.txt",
        "ne=500000",
        "window=30.0",
        "overlap=3.0",
        "seed=42",
        "err=0.02",
        "burnin=4",
        "iterations=10",
        "phase-states=250",
        "impute=false",
        "imp-states=1200",
        "imp-segment=5.0",
        "imp-step=0.2",
        "cluster=0.01",
        "ap=true",
        "gp=true",
        "out=/work/beagle/out",
        "nthreads=8",
        "&&",
        "gunzip",
        "/work/beagle/out.vcf.gz",
        "&&",
        "mv",
        "/work/beagle/out.vcf",
        "/work/beagle/phased_imputed.vcf",
    ]

    assert node_class.render_command(
        {
            "gt": "study.vcf",
            "out_format": "vcf_bgzip",
            "threads": 2,
            "output": "/work/beagle",
        }
    ) == [
        "beagle",
        "gt=study.vcf",
        "ne=1000000",
        "window=40.0",
        "overlap=2.0",
        "burnin=3",
        "iterations=12",
        "phase-states=280",
        "impute=true",
        "imp-states=1600",
        "imp-segment=6.0",
        "imp-step=0.1",
        "cluster=0.005",
        "ap=false",
        "gp=false",
        "out=/work/beagle/out",
        "nthreads=2",
        "&&",
        "mv",
        "/work/beagle/out.vcf.gz",
        "/work/beagle/phased_imputed.vcf.gz",
    ]

    # An uncompressed panel keeps its name, whatever an older workflow stored for its format.
    for chosen in ("vcf", "vcf_bgzip"):
        plain = node_class.render_command({"gt": "study.vcf", "ref": "panel.vcf", "ref_ext": chosen, "output": "/work/beagle"})
        assert "ref=/work/beagle/ref.vcf" in plain

    assert node_class.PLAN_OUTPUTS({"out_format": "vcf_bgzip", "output_log": True}, tmp_path) == [
        tmp_path / "beagle" / "phased_imputed.vcf.gz",
        tmp_path / "beagle" / "out.log",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beagle" / "phased_imputed.vcf",
    ]
    assert node_class.VALIDATE_INPUTS({"gt": ""}) == "VCF genotype input is required"
    assert node_class.VALIDATE_INPUTS({"gt": "study.vcf", "window": 2.0, "overlap": 2.0}) == (
        "window must be at least 1.1 times overlap"
    )
    assert node_class.VALIDATE_INPUTS({"gt": "study.vcf", "err": 1.2}) == "err must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"gt": "study.vcf"}) is True


def test_breseq_renders_detect_annotate_commands_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("breseq")
    info = shared_builtin_registry().object_info()["breseq"]

    assert info["output"] == ["HTML_REPORT", "HTML_REPORT", "TSV", "TSV", "ZIP", "TXT", "TSV", "PHYLIP", "JSON"]
    assert info["output_name"] == [
        "report",
        "annreport",
        "output",
        "genomediff",
        "zip_output",
        "log",
        "tabdelim",
        "phylipout",
        "jsonout",
    ]
    assert "10.1007/978-1-4939-0554-6_12" in info["citation_dois"]
    assert node_class.render_command(
        {
            "mode": "detect",
            "references": ["lambda.gbk", "mobile element.gb"],
            "fastqs": ["reads R1.fastq.gz", "reads R2.fastq.gz"],
            "name": "smallest",
            "polymorphism_prediction": True,
            "predict_junctions": False,
            "formats": ["html", "log", "gd", "zip"],
            "threads": 6,
            "output": "/work/breseq",
        }
    ) == [
        "breseq",
        "--num-processors",
        "6",
        "-o",
        "/work/breseq/results",
        "--reference",
        "lambda.gbk",
        "--reference",
        "mobile element.gb",
        "reads R1.fastq.gz",
        "reads R2.fastq.gz",
        "--name",
        "smallest",
        "--polymorphism-prediction",
        "--no-junction-prediction",
        "&&",
        "cp",
        "/work/breseq/results/output/output.gd",
        "/work/breseq/output.gd",
        "&&",
        "mkdir",
        "-p",
        "/work/breseq/report",
        "&&",
        "cp",
        "-R",
        "/work/breseq/results/output/.",
        "/work/breseq/report",
        "&&",
        "tar",
        "-zcf",
        "/work/breseq/results.tar.gz",
        "/work/breseq/results",
        "&&",
        "cp",
        "/work/breseq/results/output/log.txt",
        "/work/breseq/log.txt",
    ]

    assert node_class.render_command(
        {
            "mode": "annotate",
            "references": ["lambda.gbk"],
            "gds": ["sample A.gd", "sample B.gd"],
            "formats": ["html", "gd", "tsv", "json"],
            "output": "/work/breseq",
        }
    ) == [
        "gdtools",
        "ANNOTATE",
        "--format",
        "html",
        "-o",
        "/work/breseq/annotated_report.html",
        "--reference",
        "lambda.gbk",
        "sample A.gd",
        "sample B.gd",
        "&&",
        "gdtools",
        "ANNOTATE",
        "--format",
        "gd",
        "-o",
        "/work/breseq/annotated.gd",
        "--reference",
        "lambda.gbk",
        "sample A.gd",
        "sample B.gd",
        "&&",
        "gdtools",
        "ANNOTATE",
        "--format",
        "tsv",
        "-o",
        "/work/breseq/annotated.tsv",
        "--reference",
        "lambda.gbk",
        "sample A.gd",
        "sample B.gd",
        "&&",
        "gdtools",
        "ANNOTATE",
        "--format",
        "json",
        "-o",
        "/work/breseq/annotated.json",
        "--reference",
        "lambda.gbk",
        "sample A.gd",
        "sample B.gd",
    ]

    assert node_class.PLAN_OUTPUTS({"mode": "detect", "formats": ["html", "log", "gd", "zip"]}, tmp_path) == [
        tmp_path / "breseq" / "report" / "index.html",
        tmp_path / "breseq" / "output.gd",
        tmp_path / "breseq" / "results.tar.gz",
        tmp_path / "breseq" / "log.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"mode": "annotate", "formats": ["html", "gd", "tsv", "json"]}, tmp_path) == [
        tmp_path / "breseq" / "annotated_report.html",
        tmp_path / "breseq" / "annotated.gd",
        tmp_path / "breseq" / "annotated.tsv",
        tmp_path / "breseq" / "annotated.json",
    ]
    assert node_class.VALIDATE_INPUTS({"mode": "detect", "fastqs": ["reads.fq"]}) == (
        "at least one reference genome is required"
    )
    assert node_class.VALIDATE_INPUTS({"mode": "detect", "references": ["lambda.gbk"]}) == (
        "at least one FASTQ read file is required for detect mode"
    )
    assert node_class.VALIDATE_INPUTS({"mode": "compare", "references": ["lambda.gbk"], "gds": ["a.gd"]}) == (
        "compare mode requires at least two GenomeDiff inputs"
    )
    assert node_class.VALIDATE_INPUTS({"mode": "annotate", "references": ["lambda.gbk"], "gds": ["a.gd"]}) is True


def test_cnvkit_access_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["cnvkit_access"]

    assert info["display_name"] == "CNVkit Access"
    assert info["category"] == "variant"
    assert info["description"] == "Calculate sequence-accessible reference genome coordinates for CNVkit."
    assert info["input"]["required"]["fa_fname"][0] == "FASTA"
    assert info["input"]["optional"]["min_gap_size"][1]["default"] == 5000
    assert info["input"]["optional"]["min_gap_size"][1]["min"] == 0
    assert info["input"]["optional"]["exclude"][0] == "BED"
    assert info["input"]["optional"]["exclude"][1]["multiple"] is True
    assert info["output"] == ["BED"]
    assert info["output_name"] == ["out_sample_access"]
    assert info["required_executables"] == ["cnvkit.py"]
    assert info["required_conda_packages"] == ["cnvkit"]
    assert info["documentation_url"] == "https://cnvkit.readthedocs.io/en/stable/pipeline.html#access"
    assert info["citation_dois"] == ["10.1371/journal.pcbi.1004873"]
    assert info["citation_urls"] == ["https://doi.org/10.1371/journal.pcbi.1004873"]
    assert "Genome-Wide Copy Number Detection and Visualization" in info["citation_text"]
    assert "sequence-accessible coordinates" in info["search_aliases"]
    assert info["version"] == "0.9.12"


def test_cnvkit_access_renders_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("cnvkit_access")

    command = node_class.render_command(
        {
            "fa_fname": "reference genome.fa",
            "min_gap_size": 2500,
            "exclude": [
                {"element_identifier": "centromeres and telomeres", "path": "excluded regions.bed"},
                {"element_identifier": "blacklist", "path": "blacklist.bed"},
            ],
            "output": "/work/cnvkit_access",
        }
    )
    assert posix(command) == [
        "cnvkit.py",
        "access",
        "reference genome.fa",
        "--exclude",
        "excluded regions.bed",
        "--exclude",
        "blacklist.bed",
        "--min-gap-size",
        "2500",
        "--output",
        "/work/cnvkit_access/access-excludes.bed",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "cnvkit_access" / "access-excludes.bed"]
    assert node_class.VALIDATE_INPUTS({}) == "fa_fname is required"
    assert node_class.VALIDATE_INPUTS({"fa_fname": "genome.fa", "min_gap_size": -1}) == (
        "min_gap_size must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"fa_fname": "genome.fa", "exclude": [{"name": "missing path"}]}) == (
        "each exclude BED requires a path"
    )
    assert node_class.VALIDATE_INPUTS({"fa_fname": "genome.fa", "exclude": ["excludes.bed"]}) is True


def test_cnvkit_antitarget_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["cnvkit_antitarget"]

    assert info["display_name"] == "CNVkit Antitarget"
    assert info["category"] == "variant"
    assert info["description"] == "Derive CNVkit antitarget BED intervals from targeted resequencing regions."
    assert info["input"]["required"]["targets_file"][0] == "BED"
    assert info["input"]["optional"]["access"][0] == "BED"
    assert info["input"]["optional"]["avg_size"][1]["default"] == 150000
    assert info["input"]["optional"]["avg_size"][1]["min"] == 1
    assert info["input"]["optional"]["min_size"][1]["default"] == ""
    assert info["input"]["optional"]["min_size"][1]["min"] == 1
    assert info["output"] == ["BED"]
    assert info["output_name"] == ["out_capture_antitarget"]
    assert info["required_executables"] == ["cnvkit.py"]
    assert info["required_conda_packages"] == ["cnvkit"]
    assert info["documentation_url"] == "https://cnvkit.readthedocs.io/en/stable/pipeline.html#antitarget"
    assert info["citation_dois"] == ["10.1371/journal.pcbi.1004873"]
    assert info["citation_urls"] == ["https://doi.org/10.1371/journal.pcbi.1004873"]
    assert "Genome-Wide Copy Number Detection and Visualization" in info["citation_text"]
    assert "antitarget regions" in info["search_aliases"]
    assert info["version"] == "0.9.12"


def test_cnvkit_antitarget_renders_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("cnvkit_antitarget")

    command = node_class.render_command(
        {
            "targets_file": "capture targets.bed",
            "access": "access excludes.bed",
            "avg_size": 120000,
            "min_size": 20000,
            "output": "/work/cnvkit_antitarget",
        }
    )
    assert posix(command) == [
        "cnvkit.py",
        "antitarget",
        "capture targets.bed",
        "--access",
        "access excludes.bed",
        "--avg-size",
        "120000",
        "--min-size",
        "20000",
        "--output",
        "/work/cnvkit_antitarget/capture.antitarget.bed",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "cnvkit_antitarget" / "capture.antitarget.bed"]
    assert node_class.VALIDATE_INPUTS({}) == "targets_file is required"
    assert node_class.VALIDATE_INPUTS({"targets_file": "capture.bed", "avg_size": 0}) == (
        "avg_size must be at least 1"
    )
    assert node_class.VALIDATE_INPUTS({"targets_file": "capture.bed", "min_size": 0}) == (
        "min_size must be at least 1"
    )
    assert node_class.VALIDATE_INPUTS({"targets_file": "capture.bed"}) is True


def test_cnvkit_target_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["cnvkit_target"]

    assert info["display_name"] == "CNVkit Target"
    assert info["category"] == "variant"
    assert info["description"] == "Prepare CNVkit target BED intervals from capture bait regions."
    assert info["input"]["required"]["input_file"][0] == "BED"
    assert info["input"]["optional"]["annotate"][0] == "FILE"
    assert info["input"]["optional"]["short_names"][0] == "BOOLEAN"
    assert info["input"]["optional"]["short_names"][1]["default"] is False
    assert info["input"]["optional"]["split"][0] == "BOOLEAN"
    assert info["input"]["optional"]["split"][1]["default"] is False
    assert info["input"]["optional"]["avg_size"][1]["default"] == ""
    assert info["input"]["optional"]["avg_size"][1]["min"] == 1
    assert info["output"] == ["BED"]
    assert info["output_name"] == ["out_capture_target"]
    assert info["required_executables"] == ["cnvkit.py"]
    assert info["required_conda_packages"] == ["cnvkit"]
    assert info["documentation_url"] == "https://cnvkit.readthedocs.io/en/stable/pipeline.html#target"
    assert info["citation_dois"] == ["10.1371/journal.pcbi.1004873"]
    assert info["citation_urls"] == ["https://doi.org/10.1371/journal.pcbi.1004873"]
    assert "Genome-Wide Copy Number Detection and Visualization" in info["citation_text"]
    assert "baited regions" in info["search_aliases"]
    assert info["version"] == "0.9.12"


def test_cnvkit_target_renders_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("cnvkit_target")

    command = node_class.render_command(
        {
            "input_file": "capture targets.bed",
            "annotate": "gene models.refFlat",
            "short_names": True,
            "split": True,
            "avg_size": 400,
            "output": "/work/cnvkit_target",
        }
    )
    assert posix(command) == [
        "cnvkit.py",
        "target",
        "capture targets.bed",
        "--output",
        "/work/cnvkit_target/capture.split.bed",
        "--annotate",
        "gene models.refFlat",
        "--short-names",
        "--split",
        "--avg-size",
        "400",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "cnvkit_target" / "capture.split.bed"]
    assert node_class.VALIDATE_INPUTS({}) == "input_file is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "capture.bed", "avg_size": 0}) == "avg_size must be at least 1"
    assert node_class.VALIDATE_INPUTS({"input_file": "capture.bed", "avg_size": "bad"}) == (
        "avg_size must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "capture.bed"}) is True


def test_snippy_finds_its_files_where_the_command_copies_the_run_folder(tmp_path: Path) -> None:
    node_class = _node_class("snippy")
    run_folder = tmp_path / "Sample_R1.fq.gz"
    run_folder.mkdir()
    for name in ("snps.vcf", "snps.tab"):
        (run_folder / name).write_text(name, encoding="utf-8")

    planned = node_class.PLAN_OUTPUTS({}, tmp_path)
    # What "cp -r <run folder> <step>/out" does: into "out" when it is there already, else as "out".
    target = tmp_path / "snippy" / "out"
    shutil.copytree(run_folder, target / run_folder.name if target.exists() else target)
    (tmp_path / "snippy" / "out.tgz").write_bytes(b"")

    assert [path for path in planned if not path.exists()] == []
