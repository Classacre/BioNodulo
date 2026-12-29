from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

import pytest

from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry
from bionodulo.execution.posix_shell import posix_shell_program
from bionodulo.workflow.validation import validate_workflow
from tests.support.paths import posix


def test_cemitool_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    node_info = shared_builtin_registry().object_info()["cemitool"]

    assert node_info["display_name"] == "CEMiTool"
    assert node_info["category"] == "rna_seq"
    assert node_info["description"] == "Run gene co-expression network analyses with CEMiTool."
    assert node_info["output"] == [
        "DIRECTORY",
        "TSV",
        "TSV",
        "TSV",
        "TXT",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "HTML_REPORT",
    ]
    assert node_info["output_name"] == [
        "plots",
        "module",
        "modules_genes",
        "parameters",
        "selected_genes",
        "summary_eigengene",
        "summary_mean",
        "summary_median",
        "interactions_output",
        "output_html",
    ]
    assert node_info["required_executables"] == ["Rscript"]
    assert node_info["required_conda_packages"] == [
        "bioconductor-cemitool",
        "r-ggplot2",
        "r-getopt",
    ]
    assert node_info["documentation_url"] == "https://bioconductor.org/packages/CEMiTool"
    assert node_info["citation_dois"] == ["10.1186/s12859-018-2053-1", "10.18129/B9.bioc.CEMiTool"]
    assert node_info["citation_urls"] == [
        "https://doi.org/10.1186/s12859-018-2053-1",
        "https://doi.org/10.18129/B9.bioc.CEMiTool",
    ]
    assert "co-expression modules" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "Gene Set Enrichment Analysis" in node_info["search_aliases"]
    assert node_info["version"] == "1.34.0+galaxy0"
    assert node_info["input"]["required"]["expression_matrix"][0] == "TSV"
    assert node_info["input"]["optional"]["outputs"][1]["default"] == ["report"]
    assert node_info["input"]["optional"]["outputs"][1]["options"] == ["report", "tables", "plots"]
    assert node_info["input"]["optional"]["filter"][1]["default"] is True
    assert node_info["input"]["optional"]["filter_pval"][1] == {
        "default": 0.1,
        "min": 0,
        "max": 1,
        "description": "Has no effect: genes are picked by n_genes, which the script always sets",
    }
    assert node_info["input"]["optional"]["cor_method"][1]["options"] == ["pearson", "spearman"]
    assert node_info["input"]["optional"]["cor_function"][1]["options"] == ["cor", "bicor"]
    assert node_info["input"]["optional"]["network_type"][1]["options"] == ["signed", "unsigned"]
    assert node_info["input"]["optional"]["tom_type"][1]["options"] == ["signed", "unsigned"]


def test_cemitool_renders_minimal_report_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("cemitool")
    inputs = {
        "expression_matrix": "expression matrix.tab",
        "outputs": ["report"],
        "network_type": "signed",
        "tom_type": "signed",
        "output": "/work/cemitool",
    }

    with pytest.raises(ValueError, match="needs the helper script CEMiTool.R"):
        node_class.render_command(inputs)
    helper = _galaxy_helper(tmp_path, "CEMiTool.R") / "CEMiTool.R"
    assert node_class.render_command({**inputs, "cemitool_script": str(helper)}) == (
        "mkdir -p /work/cemitool && cd /work/cemitool && "
        f"Rscript {shlex.quote(str(helper))} -M 'expression matrix.tab' -f TRUE -i 0.1 -a FALSE -n 1000 -e 0.1 "
        "-c pearson -y cor -x signed -t signed -m FALSE -r mean -g 30 -d 0.8 -h mean -o 0.05 "
        "-l TRUE -w 15 -z 1000 -v SampleName"
    )
    assert node_class.PLAN_OUTPUTS({"outputs": ["report"]}, tmp_path) == [
        tmp_path / "cemitool" / "Reports" / "Report" / "report.html",
    ]


def test_cemitool_renders_full_inputs_tables_plots_command_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("cemitool")
    helper = _galaxy_helper(tmp_path, "CEMiTool.R") / "CEMiTool.R"

    assert node_class.render_command(
        {
            "expression_matrix": "expression_matrix.tab",
            "annotation": "sample_annotation.tab",
            "pathways": "pathways.gmt",
            "interactions": "interactions.tab",
            "beta": 6,
            "outputs": ["report", "tables", "plots"],
            "cemitool_script": str(helper),
            "filter": False,
            "filter_pval": 0.2,
            "apply_vst": True,
            "n_genes": 2000,
            "eps": 0.1,
            "cor_method": "spearman",
            "cor_function": "bicor",
            "network_type": "unsigned",
            "tom_type": "unsigned",
            "merge_similar": True,
            "rank_method": "median",
            "min_ngen": 35,
            "diss_thresh": 0.7,
            "center_func": "median",
            "ora_pval": 0.07,
            "gsea_scale": False,
            "gsea_min_size": 10,
            "gsea_max_size": 1100,
            "sample_column_name": "Sample-Name:1",
            "output": "/work/cemitool",
        }
    ) == (
        "mkdir -p /work/cemitool && cd /work/cemitool && "
        f"Rscript {shlex.quote(str(helper))} -M expression_matrix.tab -A sample_annotation.tab "
        "-P pathways.gmt -I interactions.tab -B 6 -f FALSE -i 0.2 -a TRUE -n 2000 -e 0.1 "
        "-c spearman -y bicor -x unsigned -t unsigned -m TRUE -r median -g 35 -d 0.7 "
        "-h median -o 0.07 -l FALSE -w 10 -z 1100 -v Sample-Name:1 && mkdir -p Plots"
    )
    assert node_class.PLAN_OUTPUTS(
        {"outputs": ["report", "tables", "plots"], "interactions": "interactions.tab"},
        tmp_path,
    ) == [
        tmp_path / "cemitool" / "Plots",
        tmp_path / "cemitool" / "Tables" / "module.tsv",
        tmp_path / "cemitool" / "Tables" / "modules_genes.gmt",
        tmp_path / "cemitool" / "Tables" / "parameters.tsv",
        tmp_path / "cemitool" / "Tables" / "selected_genes.txt",
        tmp_path / "cemitool" / "Tables" / "summary_eigengene.tsv",
        tmp_path / "cemitool" / "Tables" / "summary_mean.tsv",
        tmp_path / "cemitool" / "Tables" / "summary_median.tsv",
        tmp_path / "cemitool" / "Tables" / "interactions.tsv",
        tmp_path / "cemitool" / "Reports" / "Report" / "report.html",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "expression_matrix is required"
    assert node_class.VALIDATE_INPUTS({"expression_matrix": "expression.tab", "outputs": ["bad"]}) == (
        "outputs values must be one or more of: report, tables, plots"
    )
    assert node_class.VALIDATE_INPUTS({"expression_matrix": "expression.tab", "beta": -1}) == (
        "beta must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"expression_matrix": "expression.tab", "filter_pval": 1.5}) == (
        "filter_pval must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"expression_matrix": "expression.tab", "cor_method": "kendall"}) == (
        "cor_method must be one of: pearson, spearman"
    )
    assert node_class.VALIDATE_INPUTS({"expression_matrix": "expression.tab", "cor_function": "bad"}) == (
        "cor_function must be one of: cor, bicor"
    )
    assert node_class.VALIDATE_INPUTS({"expression_matrix": "expression.tab", "network_type": "bad"}) == (
        "network_type must be one of: signed, unsigned"
    )
    assert node_class.VALIDATE_INPUTS({"expression_matrix": "expression.tab", "tom_type": "bad"}) == (
        "tom_type must be one of: signed, unsigned"
    )
    assert node_class.VALIDATE_INPUTS({"expression_matrix": "expression.tab", "rank_method": "bad"}) == (
        "rank_method must be one of: mean, median"
    )
    assert node_class.VALIDATE_INPUTS({"expression_matrix": "expression.tab", "center_func": "bad"}) == (
        "center_func must be one of: mean, median"
    )
    assert node_class.VALIDATE_INPUTS({"expression_matrix": "expression.tab", "n_genes": -1}) == (
        "n_genes must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"expression_matrix": "expression.tab", "sample_column_name": "Sample Name"}) == (
        "sample_column_name must match [0-9a-zA-Z:_-]+"
    )
    assert node_class.VALIDATE_INPUTS({"expression_matrix": "expression.tab"}) is True


def test_cemitool_leaves_the_report_folder_for_the_script_to_make(tmp_path: Path) -> None:
    # generate_report() stops when its folder is already there.
    planned = _node_class("cemitool").PLAN_OUTPUTS({"outputs": ["report"]}, tmp_path)
    assert planned == [tmp_path / "cemitool" / "Reports" / "Report" / "report.html"]
    assert not planned[0].parent.exists()


def test_cemitool_says_which_settings_change_nothing() -> None:
    optional = _node_class("cemitool").INPUT_TYPES()["optional"]
    for name in ("filter_pval", "eps", "ora_pval"):
        assert optional[name][1]["description"].startswith("Has no effect"), name


def test_htseq_count_renders_counting_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("htseq_count")

    cmd = node_class.render_command(
        {
            "samfile": "aligned.bam",
            "gfffile": "genes.gtf",
            "mode": "intersection-nonempty",
            "stranded": "reverse",
            "minaqual": 10,
            "featuretype": "exon",
            "idattr": "gene_id",
            "nonunique": "fraction",
            "secondary_alignments": "ignore",
            "supplementary_alignments": "score",
            "order": "name",
            "sort_bam": True,
            "output": "/work/htseq_count",
        }
    )

    assert cmd == [
        "samtools",
        "sort",
        "-n",
        "-o",
        "/work/htseq_count/name_sorted.bam",
        "aligned.bam",
        "&&",
        "htseq-count",
        "--format=bam",
        "--mode=intersection-nonempty",
        "--stranded=reverse",
        "--minaqual=10",
        "--type=exon",
        "--idattr=gene_id",
        "--nonunique=fraction",
        "--secondary-alignments=ignore",
        "--supplementary-alignments=score",
        "--order=name",
        "/work/htseq_count/name_sorted.bam",
        "genes.gtf",
        ">",
        "/work/htseq_count/counts.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "htseq_count" / "counts.tsv"]


def test_featurecounts_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["featurecounts"]

    assert node_info["display_name"] == "featureCounts"
    assert node_info["category"] == "rna_seq"
    assert node_info["description"] == (
        "Measure gene expression by counting SAM/BAM reads assigned to genomic features with featureCounts."
    )
    assert node_info["output"] == ["COUNTS", "TSV", "TSV", "BAM", "TSV"]
    assert node_info["output_name"] == [
        "counts",
        "summary",
        "feature_lengths",
        "annotated_bam",
        "junction_counts",
    ]
    assert node_info["required_executables"] == ["featureCounts", "samtools"]
    assert node_info["required_conda_packages"] == ["subread", "samtools"]
    assert node_info["documentation_url"] == "https://subread.sourceforge.net/SubreadUsersGuide.pdf"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btt656"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btt656"]
    assert "assigning sequence reads to genomic features" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "subread" in node_info["search_aliases"]
    assert "featureCounts gene counts" in node_info["search_aliases"]
    assert "RNA-seq read counting" in node_info["search_aliases"]
    assert node_info["input"]["required"]["alignment"][0] == "SAM|BAM"
    assert "options" not in node_info["input"]["required"]["alignment"][1]
    assert node_info["input"]["optional"]["anno_select"][1]["default"] == "history"
    assert node_info["input"]["optional"]["anno_select"][1]["options"] == ["builtin", "cached", "history"]
    assert node_info["input"]["optional"]["reference_gene_sets"][0] == "GFF_GTF"
    assert node_info["input"]["optional"]["format"][1]["options"] == [
        "tabdel_short",
        "tabdel_medium",
        "tabdel_full",
    ]
    assert node_info["input"]["optional"]["strand_specificity"][1]["options"] == ["0", "1", "2"]
    assert node_info["input"]["optional"]["include_feature_length_file"][0] == "BOOLEAN"
    assert node_info["input"]["optional"]["R"][0] == "BOOLEAN"


def test_featurecounts_renders_history_annotation_medium_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("featurecounts")

    cmd = node_class.render_command(
        {
            "alignment": "featureCounts_input1.bam",
            "anno_select": "history",
            "reference_gene_sets": "genes.gtf",
            "format": "tabdel_medium",
            "include_feature_length_file": True,
            "strand_specificity": "1",
            "mapping_quality": 10,
            "gff_feature_type": "exon",
            "gff_feature_attribute": "gene_id",
            "summarization_level": True,
            "output": "/work/featurecounts",
        }
    )

    assert cmd == (
        "export FC_PATH=$(command -v featureCounts | sed 's@/bin/featureCounts$@@') && "
        "featureCounts -a genes.gtf -F GTF -o output -T 1 -s 1 -Q 10 "
        "-t exon -g gene_id -f --minOverlap 1 --fracOverlap 0 --fracOverlapFeature 0 "
        "featureCounts_input1.bam && "
        "grep -v '^#' output | sed -e 's|featureCounts_input1.bam|featureCounts_input1.bam|g' > body.txt && "
        "cut -f 1,7- body.txt > expression_matrix.txt && "
        "cut -f 6 body.txt > gene_lengths.txt && "
        "paste expression_matrix.txt gene_lengths.txt > expression_matrix.txt.bak && "
        "mv -f expression_matrix.txt.bak /work/featurecounts/counts.tsv && "
        "cut -f 1,6 body.txt > /work/featurecounts/feature_lengths.tsv && "
        "sed -e 's|featureCounts_input1.bam|featureCounts_input1.bam|g' output.summary > "
        "/work/featurecounts/summary.tsv"
    )
    assert node_class.PLAN_OUTPUTS({"format": "tabdel_medium", "include_feature_length_file": True}, tmp_path) == [
        tmp_path / "featurecounts" / "counts.tsv",
        tmp_path / "featurecounts" / "summary.tsv",
        tmp_path / "featurecounts" / "feature_lengths.tsv",
    ]


def test_featurecounts_renders_builtin_fragment_bam_and_junction_command(tmp_path: Path) -> None:
    node_class = _node_class("featurecounts")

    cmd = node_class.render_command(
        {
            "alignment": "paired reads.bam",
            "anno_select": "builtin",
            "bgenome": "hg19",
            "format": "tabdel_short",
            "paired_end_status": "PE_fragments",
            "check_distance": True,
            "only_both_ends": True,
            "exclude_chimerics": True,
            "R": True,
            "multifeat": "-O -M",
            "fraction": True,
            "count_exon_exon_junction_reads": "-J",
            "genome": "ref genome.fa",
            "output": "/work/featurecounts",
        }
    )

    assert posix(cmd) == (
        "export FC_PATH=$(command -v featureCounts | sed 's@/bin/featureCounts$@@') && "
        "featureCounts -a ${FC_PATH}/annotation/hg19_RefSeq_exon.txt -F SAF -o output "
        "-T 1 -s 0 -Q 0 -O -M --fraction -J -G 'ref genome.fa' "
        "--minOverlap 1 --fracOverlap 0 --fracOverlapFeature 0 -R BAM --Rpath /work/featurecounts -p --countReadPairs "
        "-P -d 50 -D 600 -B -C 'paired reads.bam' && "
        "grep -v '^#' output | sed -e 's|paired reads.bam|paired reads.bam|g' > body.txt && "
        "cut -f 1,7- body.txt > /work/featurecounts/counts.tsv && "
        "sed -e 's|paired reads.bam|paired reads.bam|g' output.jcounts > "
        "/work/featurecounts/junction_counts.tsv && "
        "samtools sort --no-PG -o /work/featurecounts/annotated.bam -@ 1 "
        "-T \"${TMPDIR:-.}\" '/work/featurecounts/paired reads.bam.featureCounts.bam' && "
        "sed -e 's|paired reads.bam|paired reads.bam|g' output.summary > /work/featurecounts/summary.tsv"
    )
    assert node_class.PLAN_OUTPUTS(
        {
            "R": True,
            "count_exon_exon_junction_reads": "-J",
        },
        tmp_path,
    ) == [
        tmp_path / "featurecounts" / "counts.tsv",
        tmp_path / "featurecounts" / "summary.tsv",
        tmp_path / "featurecounts" / "annotated.bam",
        tmp_path / "featurecounts" / "junction_counts.tsv",
    ]


def test_featurecounts_validates_required_conditional_and_range_inputs(tmp_path: Path) -> None:
    node_class = _node_class("featurecounts")

    assert node_class.VALIDATE_INPUTS({}) == "alignment is required"
    assert node_class.VALIDATE_INPUTS({"alignment": "reads.bam", "anno_select": "history"}) == (
        "reference_gene_sets is required for history anno_select"
    )
    assert node_class.VALIDATE_INPUTS({"alignment": "reads.bam", "anno_select": "cached"}) == (
        "reference_gene_sets_cached is required for cached anno_select"
    )
    assert node_class.VALIDATE_INPUTS({"alignment": "reads.bam", "anno_select": "bad"}) == (
        "anno_select must be one of: builtin, cached, history"
    )
    assert node_class.VALIDATE_INPUTS({"alignment": "reads.bam", "anno_select": "builtin", "format": "bad"}) == (
        "format must be one of: tabdel_short, tabdel_medium, tabdel_full"
    )
    assert node_class.VALIDATE_INPUTS(
        {"alignment": "reads.bam", "anno_select": "builtin", "strand_specificity": "bad"}
    ) == (
        "strand_specificity must be one of: 0 = Unstranded, 1 = Forward stranded, 2 = Reversely stranded"
    )
    assert node_class.VALIDATE_INPUTS(
        {"alignment": "reads.bam", "anno_select": "builtin", "paired_end_status": "bad"}
    ) == "paired_end_status must be one of: single_end, PE_individual, PE_fragments"
    assert node_class.VALIDATE_INPUTS({"alignment": "reads.bam", "anno_select": "builtin", "multifeat": "-X"}) == (
        "multifeat must be one of: , -M, -O, -O -M"
    )
    assert node_class.VALIDATE_INPUTS(
        {"alignment": "reads.bam", "anno_select": "builtin", "count_exon_exon_junction_reads": "-X"}
    ) == "count_exon_exon_junction_reads must be one of: , -J"
    assert node_class.VALIDATE_INPUTS({"alignment": "reads.bam", "anno_select": "builtin", "mapping_quality": -1}) == (
        "mapping_quality must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"alignment": "reads.bam", "anno_select": "builtin", "frac_overlap": 1.5}) == (
        "frac_overlap must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "alignment": "reads.bam",
            "anno_select": "builtin",
            "paired_end_status": "PE_fragments",
            "minimum_fragment_length": 800,
            "maximum_fragment_length": 600,
        }
    ) == "maximum_fragment_length must be >= minimum_fragment_length"
    alignment = tmp_path / "reads.bam"
    alignment.write_bytes(b"BAM")
    assert node_class.VALIDATE_INPUTS(
        {"alignment": str(alignment), "anno_select": "builtin"}
    ) is True


def test_bctools_convert_to_binary_barcode_exposes_galaxy_metadata_and_doi() -> None:
    info = shared_builtin_registry().object_info()["bctools_convert_to_binary_barcode"]

    assert info["display_name"] == "Create binary barcodes"
    assert info["category"] == "sequence"
    assert info["description"] == "Convert FASTQ barcode reads from nucleotide bases into binary R/Y barcode codes."
    assert info["input"]["required"]["barcodes"][0] == "FASTQ"
    assert "Has no effect" in info["input"]["optional"]["script_path"][1]["description"]
    assert info["output"] == ["FASTQ"]
    assert info["output_name"] == ["barcodes_ry"]
    assert info["required_executables"] == ["awk"]
    assert info["required_conda_packages"] == ["gawk"]
    assert info["documentation_url"] == "https://github.com/dmaticzka/bctools"
    assert info["citation_dois"] == ["10.1016/j.molcel.2013.07.001"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1016/j.molcel.2013.07.001",
        "https://github.com/dmaticzka/bctools",
    ]
    assert "binary RY-space barcodes" in info["citation_text"]
    assert "uvCLAP" in info["search_aliases"]


def test_bctools_convert_to_binary_barcode_renders_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("bctools_convert_to_binary_barcode")

    command = node_class.render_command(
        {
            "barcodes": "extracted_bcs.fastq",
            "output": "/work/bctools_convert_to_binary_barcode",
        }
    )

    assert command.startswith("awk ")
    assert command.endswith(
        "extracted_bcs.fastq > /work/bctools_convert_to_binary_barcode/barcodes_ry.fastq"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bctools_convert_to_binary_barcode" / "barcodes_ry.fastq",
    ]


def _translate(tmp_path: Path, text: str) -> subprocess.CompletedProcess[str]:
    """Run the step's own command on *text* and return what the shell made of it."""
    reads = tmp_path / "extracted_bcs.fastq"
    reads.write_text(text, encoding="ascii", newline="\n")
    step = tmp_path / "step"
    step.mkdir(exist_ok=True)
    command = _node_class("bctools_convert_to_binary_barcode").render_command(
        {"barcodes": reads.as_posix(), "output": step.as_posix()}
    )
    return subprocess.run(
        [posix_shell_program(), "-c", command], capture_output=True, text=True, timeout=60
    )


def test_bctools_binary_barcodes_are_translated_as_the_wrappers_script_translated_them(tmp_path: Path) -> None:
    """A and G become R, C, T and U become Y; everything else, the quality line included, stays."""
    ran = _translate(
        tmp_path,
        "@read1 first\nACGUTNacgt\n+\nIIIIIIIIII\n@read2\nGGCC\n+read2\n!!!!\n",
    )

    assert ran.returncode == 0, ran.stderr
    assert (tmp_path / "step" / "barcodes_ry.fastq").read_text(encoding="ascii") == (
        "@read1 first\nRYRYYNacgt\n+\nIIIIIIIIII\n@read2\nRRYY\n+read2\n!!!!\n"
    )


@pytest.mark.parametrize(
    "text",
    [
        "@read1\nACGT\n+\nIIII\n@read2\nACGT\n",
        "@read1\nACGT\nnot a plus line\nIIII\n",
        "read1 without an at sign\nACGT\n+\nIIII\n",
    ],
    ids=["half a record", "no plus line", "no at sign"],
)
def test_bctools_binary_barcodes_refuse_a_file_that_is_no_four_line_fastq(tmp_path: Path, text: str) -> None:
    ran = _translate(tmp_path, text)

    assert ran.returncode != 0
    assert "barcodes" in ran.stderr


def test_bctools_convert_to_binary_barcode_quotes_paths_and_validates_required_input() -> None:
    node_class = _node_class("bctools_convert_to_binary_barcode")

    command = node_class.render_command(
        {
            "barcodes": "barcode reads.fastq",
            "output": "/work/bctools_convert_to_binary_barcode",
        }
    )

    assert f"{shlex.quote('barcode reads.fastq')} >" in command
    assert node_class.VALIDATE_INPUTS({}) == "barcodes is required"
    assert node_class.VALIDATE_INPUTS({"barcodes": "extracted_bcs.fastq"}) is True


def test_bctools_remaining_wrappers_expose_galaxy_metadata_and_doi() -> None:
    object_info = shared_builtin_registry().object_info()

    expected = {
        "bctools_extract_crosslinked_nucleotides": (
            "Get crosslinked nucleotides",
            "Calculate crosslinked nucleotide BED coordinates from aligned-read BED intervals.",
            ["BED"],
            ["crosslinking_coordinates"],
            {"alignment_coordinates": "BED"},
            ["coords2clnt.py"],
            ["bctools"],
        ),
        "bctools_extract_alignment_ends": (
            "Extract alignment ends",
            "Extract outer alignment-end coordinates from paired SAM or BAM alignments into BED.",
            ["BED"],
            ["alignment_ends"],
            {"alignments": "FILE"},
            ["extract_aln_ends.py"],
            ["bctools"],
        ),
        "bctools_extract_barcodes": (
            "Extract barcodes",
            "Extract barcode nucleotides from FASTQ reads according to an X/N pattern.",
            ["FASTQ", "FASTQ"],
            ["reads_cleaned", "extracted_barcodes"],
            {"reads": "FASTQ"},
            ["extract_bcs.py"],
            ["bctools"],
        ),
        "bctools_merge_pcr_duplicates": (
            "Merge PCR duplicates",
            "Merge PCR duplicates from BED alignments according to FASTQ unique molecular identifiers.",
            ["BED"],
            ["events"],
            {"alignments_bed": "BED", "barcode_library": "FASTQ"},
            ["merge_pcr_duplicates.py"],
            ["bctools", "coreutils"],
        ),
        "bctools_remove_tail": (
            "Remove 3'-end nts",
            "Remove a fixed number of nucleotides from the 3-prime tails of FASTQ reads.",
            ["FASTQ"],
            ["default"],
            {"reads_fastq": "FASTQ"},
            ["remove_tail.py"],
            ["bctools"],
        ),
        "bctools_remove_spurious_events": (
            "Remove spurious",
            "Remove spurious crosslinking events caused by UMI errors from BED intervals.",
            ["BED"],
            ["events_filtered"],
            {"events": "BED"},
            ["rm_spurious_events.py"],
            ["bctools", "coreutils"],
        ),
    }

    for node_id, (
        display_name,
        description,
        outputs,
        output_names,
        required_inputs,
        executables,
        packages,
    ) in expected.items():
        info = object_info[node_id]
        assert info["display_name"] == display_name
        assert info["category"] == "sequence"
        assert info["description"] == description
        assert info["output"] == outputs
        assert info["output_name"] == output_names
        assert info["required_executables"] == executables
        assert info["required_conda_packages"] == packages
        assert info["documentation_url"] == "https://github.com/dmaticzka/bctools"
        assert info["citation_dois"] == ["10.1016/j.molcel.2013.07.001"]
        assert info["citation_urls"] == [
            "https://doi.org/10.1016/j.molcel.2013.07.001",
            "https://github.com/dmaticzka/bctools",
        ]
        assert "barcodes and UMIs" in info["citation_text"]
        assert "bctools" in info["search_aliases"]
        for input_name, input_type in required_inputs.items():
            assert info["input"]["required"][input_name][0] == input_type
        assert info["input"]["optional"]["script_path"][1]["default"] == executables[0]

    assert object_info["bctools_extract_crosslinked_nucleotides"]["input"]["optional"]["threeprime"][1][
        "default"
    ] is False
    assert object_info["bctools_extract_barcodes"]["input"]["optional"]["barcode_pattern"][1]["default"] == ""
    assert object_info["bctools_extract_barcodes"]["input"]["optional"]["barcode_pattern"][1]["pattern"] == "^N*X[XN]*$"
    # Without a default: one would be part of the cache key of every stored workflow.
    remove_tail = object_info["bctools_remove_tail"]["input"]
    assert "length" not in remove_tail["optional"]
    assert "default" not in remove_tail["required"]["length"][1] and remove_tail["required"]["length"][1]["min"] == 1
    assert object_info["bctools_remove_spurious_events"]["input"]["optional"]["threshold"][1]["default"] == 0.1
    assert object_info["bctools_remove_spurious_events"]["input"]["optional"]["threshold"][1]["min"] == 0
    assert object_info["bctools_remove_spurious_events"]["input"]["optional"]["threshold"][1]["max"] == 1


def test_bctools_remove_tail_says_that_it_needs_a_length() -> None:
    node_class = _node_class("bctools_remove_tail")
    for missing in ({}, {"length": None}, {"length": ""}):
        assert node_class.VALIDATE_INPUTS({"reads_fastq": "reads.fastq", **missing}) == (
            "length is required: give the number of 3-prime bases to remove"
        )
    assert node_class.VALIDATE_INPUTS({"reads_fastq": "reads.fastq", "length": 3}) is True

    # The editor marks the step before a run is started.
    step = {"id": "tail", "type": "bctools_remove_tail", "params": {"reads_fastq": "reads.fastq"}}
    report = validate_workflow({"nodes": [step], "edges": []}, shared_builtin_registry())
    assert [(issue["code"], issue["input"]) for issue in report.node_errors["tail"]] == [
        ("missing_required_value", "length")
    ]


def test_bctools_remaining_wrappers_render_commands_and_outputs(tmp_path: Path) -> None:
    coords2clnt = _galaxy_helper(tmp_path, "coords2clnt.py") / "coords2clnt.py"
    crosslinked = _node_class("bctools_extract_crosslinked_nucleotides")
    assert crosslinked.render_command(
        {
            "alignment_coordinates": "merged pcr dupes.bed",
            "threeprime": True,
            "script_path": str(coords2clnt),
            "output": "/work/bctools_extract_crosslinked_nucleotides",
        }
    ) == (
        f"{shlex.quote(str(coords2clnt))} --threeprime 'merged pcr dupes.bed' "
        "> /work/bctools_extract_crosslinked_nucleotides/crosslinking_coordinates.bed"
    )
    assert crosslinked.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bctools_extract_crosslinked_nucleotides" / "crosslinking_coordinates.bed",
    ]

    alignment_ends = _node_class("bctools_extract_alignment_ends")
    assert alignment_ends.render_command(
        {
            "alignments": "two mates.sam",
            "output": "/work/bctools_extract_alignment_ends",
        }
    ) == "extract_aln_ends.py 'two mates.sam' > /work/bctools_extract_alignment_ends/alignment_ends.bed"
    assert alignment_ends.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bctools_extract_alignment_ends" / "alignment_ends.bed",
    ]

    extract_barcodes = _node_class("bctools_extract_barcodes")
    assert extract_barcodes.render_command(
        {
            "reads": "reads.fastq",
            "barcode_pattern": "XXXNNXXX",
            "output": "/work/bctools_extract_barcodes",
        }
    ) == (
        "extract_bcs.py reads.fastq XXXNNXXX --bcs "
        "/work/bctools_extract_barcodes/extracted_barcodes.fastq "
        "> /work/bctools_extract_barcodes/reads_cleaned.fastq"
    )
    assert extract_barcodes.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bctools_extract_barcodes" / "reads_cleaned.fastq",
        tmp_path / "bctools_extract_barcodes" / "extracted_barcodes.fastq",
    ]
    assert extract_barcodes.VALIDATE_INPUTS({"reads": "reads.fastq", "barcode_pattern": ""}) == (
        "barcode_pattern is required, for example XXXNNXXX"
    )

    merge_pcr = _node_class("bctools_merge_pcr_duplicates")
    assert merge_pcr.render_command(
        {
            "alignments_bed": "pcr dupes.bed",
            "barcode_library": "barcodes.fastq",
            "output": "/work/bctools_merge_pcr_duplicates",
        }
    ) == (
        "merge_pcr_duplicates.py 'pcr dupes.bed' barcodes.fastq "
        "--outfile /work/bctools_merge_pcr_duplicates/events.bed"
    )
    assert merge_pcr.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bctools_merge_pcr_duplicates" / "events.bed",
    ]

    remove_tail = _node_class("bctools_remove_tail")
    assert remove_tail.render_command(
        {
            "reads_fastq": "reads with tail.fastq",
            "length": 7,
            "output": "/work/bctools_remove_tail",
        }
    ) == "remove_tail.py 'reads with tail.fastq' 7 > /work/bctools_remove_tail/default.fastq"
    assert remove_tail.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bctools_remove_tail" / "default.fastq",
    ]

    remove_spurious = _node_class("bctools_remove_spurious_events")
    assert remove_spurious.render_command(
        {
            "events": "merged pcr dupes spurious.bed",
            "threshold": 0.5,
            "output": "/work/bctools_remove_spurious_events",
        }
    ) == (
        "rm_spurious_events.py 'merged pcr dupes spurious.bed' --threshold 0.5 "
        "--outfile /work/bctools_remove_spurious_events/events_filtered.bed"
    )
    assert remove_spurious.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bctools_remove_spurious_events" / "events_filtered.bed",
    ]


def test_bctools_remaining_wrappers_validate_required_inputs_and_options() -> None:
    crosslinked = _node_class("bctools_extract_crosslinked_nucleotides")
    assert crosslinked.VALIDATE_INPUTS({}) == "alignment_coordinates is required"
    assert crosslinked.VALIDATE_INPUTS({"alignment_coordinates": "alignments.bed", "threeprime": True}) is True

    alignment_ends = _node_class("bctools_extract_alignment_ends")
    assert alignment_ends.VALIDATE_INPUTS({}) == "alignments is required"
    assert alignment_ends.VALIDATE_INPUTS({"alignments": "twomates.sam"}) is True

    extract_barcodes = _node_class("bctools_extract_barcodes")
    assert extract_barcodes.VALIDATE_INPUTS({}) == "reads is required"
    assert extract_barcodes.VALIDATE_INPUTS({"reads": "reads.fastq", "barcode_pattern": "XXAB"}) == (
        "barcode_pattern must contain only X and N"
    )
    assert extract_barcodes.VALIDATE_INPUTS({"reads": "reads.fastq", "barcode_pattern": "XXXNNXXX"}) is True

    merge_pcr = _node_class("bctools_merge_pcr_duplicates")
    assert merge_pcr.VALIDATE_INPUTS({}) == "alignments_bed is required"
    assert merge_pcr.VALIDATE_INPUTS({"alignments_bed": "alignments.bed"}) == "barcode_library is required"
    assert merge_pcr.VALIDATE_INPUTS({"alignments_bed": "alignments.bed", "barcode_library": "barcodes.fastq"}) is True

    remove_tail = _node_class("bctools_remove_tail")
    assert remove_tail.VALIDATE_INPUTS({}) == "reads_fastq is required"
    assert remove_tail.VALIDATE_INPUTS({"reads_fastq": "reads.fastq", "length": "bad"}) == (
        "length must be an integer"
    )
    assert remove_tail.VALIDATE_INPUTS({"reads_fastq": "reads.fastq", "length": -1}).startswith("length must be >= 1, not -1")
    assert remove_tail.VALIDATE_INPUTS({"reads_fastq": "reads.fastq", "length": 0}).startswith("length must be >= 1, not 0")
    assert remove_tail.VALIDATE_INPUTS({"reads_fastq": "reads.fastq", "length": 1}) is True

    remove_spurious = _node_class("bctools_remove_spurious_events")
    assert remove_spurious.VALIDATE_INPUTS({}) == "events is required"
    assert remove_spurious.VALIDATE_INPUTS({"events": "events.bed", "threshold": "bad"}) == (
        "threshold must be a number"
    )
    assert remove_spurious.VALIDATE_INPUTS({"events": "events.bed", "threshold": -0.1}) == (
        "threshold must be >= 0"
    )
    assert remove_spurious.VALIDATE_INPUTS({"events": "events.bed", "threshold": 0.1}) is True


def test_arriba_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["arriba"]

    assert info["display_name"] == "Arriba"
    assert info["category"] == "rna_seq"
    assert info["description"] == "Detect gene fusions from STAR aligned RNA-Seq data with Arriba."
    assert info["input"]["required"]["input"][0] == "BAM"
    assert info["input"]["required"]["genome_assembly"][0] == "FASTA"
    assert info["input"]["required"]["annotation"][0] == "GTF"
    assert info["input"]["optional"]["chimeric"][0] == "BAM"
    assert info["input"]["optional"]["filters"][1]["multiple"] is True
    assert info["input"]["optional"]["filters"][1]["options"] == [
        "top_expressed_viral_contigs",
        "viral_contigs",
        "low_coverage_viral_contigs",
        "uninteresting_contigs",
        "no_genomic_support",
        "short_anchor",
        "select_best",
        "many_spliced",
        "long_gap",
        "merge_adjacent",
        "hairpin",
        "small_insert_size",
        "same_gene",
        "genomic_support",
        "read_through",
        "no_coverage",
        "mismatches",
        "homopolymer",
        "low_entropy",
        "multimappers",
        "inconsistently_clipped",
        "duplicates",
        "homologs",
        "blacklist",
        "mismappers",
        "spliced",
        "relative_support",
        "min_support",
        "known_fusions",
        "end_to_end",
        "non_coding_neighbors",
        "isoforms",
        "intronic",
        "in_vitro",
        "intragenic_exonic",
        "internal_tandem_duplication",
        "marginal_read_through",
    ]
    assert info["input"]["optional"]["strandedness"][1]["options"] == ["auto", "yes", "no", "reverse"]
    assert info["input"]["optional"]["output_fusions_discarded"][1]["default"] is True
    assert info["input"]["optional"]["output_fusions_vcf"][1]["default"] is True
    assert info["output"] == ["TSV", "TSV", "VCF", "DIRECTORY", "PDF"]
    assert info["output_name"] == [
        "fusions_tsv",
        "discarded_fusions_tsv",
        "fusions_vcf",
        "fusion_bams",
        "fusions_pdf",
    ]
    assert info["required_executables"] == [
        "arriba",
        "samtools",
        "convert_fusions_to_vcf.sh",
        "extract_fusion-supporting_alignments.sh",
        "draw_fusions.R",
    ]
    assert info["required_conda_packages"] == ["arriba"]
    assert info["documentation_url"] == "https://github.com/suhrig/arriba/wiki"
    assert info["citation_dois"] == ["10.1101/gr.257246.119"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.257246.119"]
    assert "Arriba" in info["citation_text"]
    assert "gene fusions" in info["search_aliases"]


def test_arriba_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("arriba")

    assert node_class.render_command(
        {
            "input": "Aligned.out.bam",
            "genome_assembly": "GRCh38.fa",
            "annotation": "gencode.gtf",
            "output": "/work/arriba",
        }
    ) == (
        "ln -sf GRCh38.fa genome.fa && "
        "ln -sf gencode.gtf genome.gtf && "
        "arriba -x Aligned.out.bam -a genome.fa -g genome.gtf -f blacklist "
        "-o /work/arriba/fusions.tsv -O /work/arriba/fusions.discarded.tsv && "
        "convert_fusions_to_vcf.sh genome.fa /work/arriba/fusions.tsv /work/arriba/fusions.vcf"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "arriba" / "fusions.tsv",
        tmp_path / "arriba" / "fusions.discarded.tsv",
        tmp_path / "arriba" / "fusions.vcf",
    ]

    assert node_class.render_command(
        {
            "input": "Aligned sorted.out.bam",
            "chimeric": "Chimeric.out.sam",
            "genome_assembly": "GRCh38 primary.fa",
            "annotation": "gencode v38.gtf",
            "blacklist": "blacklist hg38.tsv.gz",
            "protein_domains": "protein domains.gff3",
            "known_fusions": "known fusions.tsv.gz",
            "tags": "known tags.tsv",
            "use_wgs": "yes",
            "wgs": "sv calls.vcf",
            "max_genomic_breakpoint_distance": 50000,
            "filters": ["same_gene", "read_through"],
            "strandedness": "reverse",
            "gtf_features": "gene_name=gene_name gene_id=gene_id",
            "genome_contigs": "1,2,X,Y",
            "viral_contigs": "AC_*,NC_*",
            "max_evalue": 0.2,
            "min_supporting_reads": 3,
            "duplicate_marking": True,
            "fill_discarded_columns": True,
            "fill_the_gaps": True,
            "output_fusion_bams": True,
            "do_viz": "yes",
            "cytobands": "cytobands.tsv",
            "sample_name": "Tumor 01",
            "transcript_selection": "coverage",
            "squish_introns": "FALSE",
            "show_intergenic_vicinity": "closestGene",
            "min_confidence_for_circos_plot": "high",
            "pdf_width": 12.5,
            "plot_panels": True,
            "output": "/work/arriba",
        }
    ) == (
        "ln -sf 'GRCh38 primary.fa' genome.fa && "
        "ln -sf 'gencode v38.gtf' genome.gtf && "
        "ln -sf 'blacklist hg38.tsv.gz' blacklist.tsv.gz && "
        "ln -sf 'known fusions.tsv.gz' known_fusions.tsv.gz && "
        "arriba -x 'Aligned sorted.out.bam' -c Chimeric.out.sam -a genome.fa -g genome.gtf "
        "-b blacklist.tsv.gz -f same_gene,read_through -p 'protein domains.gff3' "
        "-k known_fusions.tsv.gz -t 'known tags.tsv' -d 'sv calls.vcf' -D 50000 "
        "-o /work/arriba/fusions.tsv -O /work/arriba/fusions.discarded.tsv "
        "-G 'gene_name=gene_name gene_id=gene_id' -s reverse -i 1,2,X,Y -v 'AC_*,NC_*' "
        "-E 0.2 -S 3 -u -X -I && "
        "samtools sort -@ 1 -m 4096M -T tmp -O bam 'Aligned sorted.out.bam' "
        "> /work/arriba/Aligned.sortedByCoord.out.bam && "
        "samtools index /work/arriba/Aligned.sortedByCoord.out.bam && "
        "convert_fusions_to_vcf.sh genome.fa /work/arriba/fusions.tsv /work/arriba/fusions.vcf && "
        "mkdir -p /work/arriba/fusion_bams && "
        "extract_fusion-supporting_alignments.sh /work/arriba/fusions.tsv "
        "/work/arriba/Aligned.sortedByCoord.out.bam /work/arriba/fusion_bams/fusion && "
        "draw_fusions.R --fusions=/work/arriba/fusions.tsv "
        "--alignments=/work/arriba/Aligned.sortedByCoord.out.bam --annotation=genome.gtf "
        "--output=/work/arriba/fusions.pdf --cytobands=cytobands.tsv "
        "--proteinDomains='protein domains.gff3' --transcriptSelection=coverage "
        "--minConfidenceForCircosPlot=high --squishIntrons=FALSE --showIntergenicVicinity=closestGene "
        "--sampleName='Tumor 01' --pdfWidth=12.5"
    )
    assert node_class.PLAN_OUTPUTS({"output_fusion_bams": True, "do_viz": "yes"}, tmp_path) == [
        tmp_path / "arriba" / "fusions.tsv",
        tmp_path / "arriba" / "fusions.discarded.tsv",
        tmp_path / "arriba" / "fusions.vcf",
        tmp_path / "arriba" / "fusion_bams",
        tmp_path / "arriba" / "fusions.pdf",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "Aligned.out.bam"}) == "genome_assembly is required"
    assert node_class.VALIDATE_INPUTS({"input": "Aligned.out.bam", "genome_assembly": "genome.fa"}) == (
        "annotation is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input": "Aligned.out.bam", "genome_assembly": "genome.fa", "annotation": "genes.gtf", "filters": ["bad"]}
    ) == "filters values must be one of the supported Arriba filter names"
    assert node_class.VALIDATE_INPUTS(
        {"input": "Aligned.out.bam", "genome_assembly": "genome.fa", "annotation": "genes.gtf", "strandedness": "bad"}
    ) == "strandedness must be one of: auto, yes, no, reverse"
    assert node_class.VALIDATE_INPUTS(
        {
            "input": "Aligned.out.bam",
            "genome_assembly": "genome.fa",
            "annotation": "genes.gtf",
            "use_wgs": "yes",
        }
    ) == "wgs is required when use_wgs is yes"
    assert node_class.VALIDATE_INPUTS(
        {"input": "Aligned.out.bam", "genome_assembly": "genome.fa", "annotation": "genes.gtf", "do_viz": "bad"}
    ) == "do_viz must be one of: yes, no"
    assert (
        node_class.VALIDATE_INPUTS({"input": "Aligned.out.bam", "genome_assembly": "genome.fa", "annotation": "genes.gtf"})
        is True
    )


def test_arriba_draw_fusions_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["arriba_draw_fusions"]

    assert info["display_name"] == "Arriba Draw Fusions"
    assert info["category"] == "visualization"
    assert info["description"] == "Render Arriba fusion predictions as transcript visualization PDFs."
    assert info["input"]["required"]["fusions"][0] == "TSV"
    assert info["input"]["required"]["alignments"][0] == "BAM"
    assert info["input"]["required"]["annotation"][0] == "GTF"
    assert info["input"]["optional"]["genome_assembly"][0] == "FASTA"
    assert info["input"]["optional"]["alignments_format"][1]["options"] == ["", "bam", "sam"]
    assert info["input"]["optional"]["transcript_selection"][1]["options"] == ["coverage", "provided", "canonical"]
    assert info["input"]["optional"]["plot_panels"][1]["default"] is False
    assert info["output"] == ["PDF"]
    assert info["output_name"] == ["fusions_pdf"]
    assert info["required_executables"] == ["draw_fusions.R", "samtools"]
    assert info["required_conda_packages"] == ["arriba"]
    assert info["documentation_url"] == "https://github.com/suhrig/arriba/wiki/06-Visualization"
    assert info["citation_dois"] == ["10.1101/gr.257246.119"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.257246.119"]
    assert "Arriba" in info["citation_text"]
    assert "draw_fusions.R" in info["search_aliases"]


def test_arriba_draw_fusions_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("arriba_draw_fusions")

    assert node_class.render_command(
        {
            "fusions": "fusions.tsv",
            "alignments": "Aligned.out.sam",
            "alignments_format": "sam",
            "genome_assembly": "genome.fa",
            "annotation": "genes.gtf",
            "protein_domains": "protein domains.gff3",
            "cytobands": "cytobands.tsv",
            "output": "/work/arriba_draw_fusions",
        }
    ) == (
        "ln -sf genome.fa genome.fa && "
        "samtools faidx genome.fa && "
        "samtools view -b -@ 1 -t genome.fa.fai Aligned.out.sam | "
        "samtools sort -O bam -@ 1 -T ${TMPDIR:-.} "
        "-o /work/arriba_draw_fusions/Aligned.sortedByCoord.out.bam && "
        "samtools index /work/arriba_draw_fusions/Aligned.sortedByCoord.out.bam && "
        "draw_fusions.R --fusions=fusions.tsv "
        "--alignments=/work/arriba_draw_fusions/Aligned.sortedByCoord.out.bam --annotation=genes.gtf "
        "--output=/work/arriba_draw_fusions/fusions.pdf --cytobands=cytobands.tsv "
        "--proteinDomains='protein domains.gff3'"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "arriba_draw_fusions" / "fusions.pdf",
    ]

    assert node_class.render_command(
        {
            "fusions": "fusions.tsv",
            "alignments": "Aligned sorted.out.bam",
            "alignments_index": "Aligned sorted.out.bam.bai",
            "alignments_format": "bam",
            "annotation": "gencode v38.gtf",
            "sample_name": "Tumor 01",
            "transcript_selection": "canonical",
            "squish_introns": "FALSE",
            "show_intergenic_vicinity": "closestGene",
            "min_confidence_for_circos_plot": "medium",
            "pdf_width": 11.5,
            "plot_panels": True,
            "output": "/work/arriba_draw_fusions",
        }
    ) == (
        "ln -sf 'Aligned sorted.out.bam' /work/arriba_draw_fusions/Aligned.sortedByCoord.out.bam && "
        "ln -sf 'Aligned sorted.out.bam.bai' /work/arriba_draw_fusions/Aligned.sortedByCoord.out.bam.bai && "
        "draw_fusions.R --fusions=fusions.tsv "
        "--alignments=/work/arriba_draw_fusions/Aligned.sortedByCoord.out.bam --annotation='gencode v38.gtf' "
        "--output=/work/arriba_draw_fusions/fusions.pdf --transcriptSelection=canonical "
        "--minConfidenceForCircosPlot=medium --squishIntrons=FALSE --showIntergenicVicinity=closestGene "
        "--sampleName='Tumor 01' --pdfWidth=11.5"
    )

    assert node_class.VALIDATE_INPUTS({}) == "fusions is required"
    assert node_class.VALIDATE_INPUTS({"fusions": "fusions.tsv"}) == "alignments is required"
    assert node_class.VALIDATE_INPUTS({"fusions": "fusions.tsv", "alignments": "Aligned.out.bam"}) == (
        "annotation is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"fusions": "fusions.tsv", "alignments": "Aligned.out.sam", "annotation": "genes.gtf", "alignments_format": "sam"}
    ) == "genome_assembly is required when alignments_format is sam"
    assert node_class.VALIDATE_INPUTS(
        {
            "fusions": "fusions.tsv",
            "alignments": "Aligned.out.bam",
            "annotation": "genes.gtf",
            "alignments_format": "bad",
        }
    ) == "alignments_format must be one of: bam, sam"
    assert node_class.VALIDATE_INPUTS(
        {
            "fusions": "fusions.tsv",
            "alignments": "Aligned.out.bam",
            "annotation": "genes.gtf",
            "transcript_selection": "bad",
        }
    ) == "transcript_selection must be one of: coverage, provided, canonical"
    assert (
        node_class.VALIDATE_INPUTS(
            {"fusions": "fusions.tsv", "alignments": "Aligned.out.bam", "annotation": "genes.gtf"}
        )
        is True
    )


def test_arriba_get_filters_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["arriba_get_filters"]

    assert info["display_name"] == "Arriba Get Filters"
    assert info["category"] == "databases"
    assert info["description"] == "Copy bundled Arriba blacklist, known-fusion, protein-domain, and cytoband reference files."
    assert info["input"]["required"]["arriba_reference_name"][0] == "STRING"
    assert info["input"]["required"]["arriba_reference_name"][1]["default"] == "GRCh38"
    assert info["input"]["required"]["arriba_reference_name"][1]["options"] == [
        "GRCh38",
        "GRCh37",
        "hg38",
        "hg19",
        "GRCm39",
        "GRCm38",
        "mm39",
        "mm10",
    ]
    assert info["output"] == ["FILE", "FILE", "GFF", "TSV"]
    assert info["output_name"] == ["blacklist", "known_fusions", "protein_domains", "cytobands"]
    assert info["required_executables"] == ["arriba", "find", "grep", "cp"]
    assert info["required_conda_packages"] == ["arriba"]
    assert info["documentation_url"] == "https://github.com/suhrig/arriba/wiki/04-Input-files"
    assert info["citation_dois"] == ["10.1101/gr.257246.119"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.257246.119"]
    assert "Arriba" in info["citation_text"]
    assert "cytobands" in info["search_aliases"]


def test_arriba_get_filters_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("arriba_get_filters")

    assert node_class.render_command(
        {
            "arriba_reference_name": "GRCh38",
            "output": "/work/arriba_get_filters",
        }
    ) == (
        "BASE_DIR=$(dirname $(dirname $(which arriba))) && "
        "REF_SCRIPT=$(find $BASE_DIR -name download_references.sh) && "
        "REF_DIR=$(dirname $REF_SCRIPT) && "
        "REF_NAME=GRCh38 && "
        "echo $REF_NAME && "
        "cp $(find $REF_DIR -name 'blacklist_*' | grep -i $REF_NAME) /work/arriba_get_filters/blacklist.tsv.gz && "
        "cp $(find $REF_DIR -name 'known_fusions_*' | grep -i $REF_NAME) /work/arriba_get_filters/known_fusions.tsv.gz && "
        "cp $(find $REF_DIR -name 'protein_domains_*' | grep -i $REF_NAME) /work/arriba_get_filters/protein_domains.gff3 && "
        "cp $(find $REF_DIR -name 'cytobands_*' | grep -i $REF_NAME) /work/arriba_get_filters/cytobands.tsv"
    )
    assert node_class.render_command(
        {
            "arriba_reference_name": "viralGRCh38",
            "output": "/work/arriba_get_filters",
        }
    ) == (
        "BASE_DIR=$(dirname $(dirname $(which arriba))) && "
        "REF_SCRIPT=$(find $BASE_DIR -name download_references.sh) && "
        "REF_DIR=$(dirname $REF_SCRIPT) && "
        "REF_NAME=GRCh38 && "
        "echo $REF_NAME && "
        "cp $(find $REF_DIR -name 'blacklist_*' | grep -i $REF_NAME) /work/arriba_get_filters/blacklist.tsv.gz && "
        "cp $(find $REF_DIR -name 'known_fusions_*' | grep -i $REF_NAME) /work/arriba_get_filters/known_fusions.tsv.gz && "
        "cp $(find $REF_DIR -name 'protein_domains_*' | grep -i $REF_NAME) /work/arriba_get_filters/protein_domains.gff3 && "
        "cp $(find $REF_DIR -name 'cytobands_*' | grep -i $REF_NAME) /work/arriba_get_filters/cytobands.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "arriba_get_filters" / "blacklist.tsv.gz",
        tmp_path / "arriba_get_filters" / "known_fusions.tsv.gz",
        tmp_path / "arriba_get_filters" / "protein_domains.gff3",
        tmp_path / "arriba_get_filters" / "cytobands.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) is True
    assert node_class.VALIDATE_INPUTS({"arriba_reference_name": "bad"}) == (
        "arriba_reference_name must be one of: GRCh38, GRCh37, hg38, hg19, GRCm39, GRCm38, mm39, mm10"
    )
    assert node_class.VALIDATE_INPUTS({"arriba_reference_name": "GRCh38"}) is True


def test_cherri_eval_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["cherri_eval"]

    assert info["display_name"] == "Evaluation of RRIs using CheRRI"
    assert info["category"] == "rna_seq"
    assert info["description"] == "Evaluate RNA-RNA interaction sites with a trained CheRRI model."
    assert info["output"] == ["CSV"]
    assert info["output_name"] == ["eval_out"]
    assert info["required_executables"] == ["cherri", "tar"]
    assert info["required_conda_packages"] == ["cherri"]
    assert info["documentation_url"] == "https://github.com/BackofenLab/CheRRI"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/galaxyproject/tools-iuc/tree/main/tools/cherri"]
    assert "RNA-RNA interaction" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "cherri eval" in info["search_aliases"]
    assert info["version"] == "0.7"
    assert info["input"]["required"]["rris_table"][0] == "CSV"
    assert info["input"]["required"]["genome_fasta"][0] == "FASTA"
    assert info["input"]["required"]["chrom_len_file"][0] == "TSV"
    assert info["input"]["required"]["model_tar"][0] == "FILE"
    assert "context" not in info["input"]["optional"]
    assert info["input"]["optional"]["context_length"][1]["default"] == 150
    assert info["input"]["optional"]["use_structure"][1]["default"] is True
    assert info["input"]["optional"]["hand_feat"][1]["default"] is False


def test_cherri_eval_renders_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("cherri_eval")

    assert node_class.render_command(
        {
            "rris_table": "rris.csv",
            "genome_fasta": "genome.fa",
            "chrom_len_file": "genome.sizes",
            "model_tar": "model.tgz",
            "output": "/work/cherri_eval",
        }
    ) == (
        "mkdir -p /work/cherri_eval && cd /work/cherri_eval && export PYTHONHASHSEED=31337 && "
        "ln -s genome.fa genome.fa && mkdir model_dir && tar -C model_dir -xvf model.tgz > /dev/null && "
        "cherri eval -i1 rris.csv -g genome.fa -l genome.sizes -o . -on cherri_eval -c 150 -st on "
        "-hf off -m model_dir/final_full.model -mp model_dir/features.npz"
    )
    assert node_class.render_command(
        {
            "rris_table": "test interactions.csv",
            "genome_fasta": "reference genome.fa",
            "chrom_len_file": "genome lengths.tsv",
            "model_tar": "trained model.tgz",
            "context_length": 200,
            "use_structure": False,
            "hand_feat": False,
            "occupied_regions": "occupied.pkl",
            "intarna_param_file": "intarna params.txt",
            "output": "/work/cherri_eval",
        }
    ) == (
        "mkdir -p /work/cherri_eval && cd /work/cherri_eval && export PYTHONHASHSEED=31337 && "
        "ln -s 'reference genome.fa' genome.fa && mkdir model_dir && tar -C model_dir -xvf 'trained model.tgz' "
        "> /dev/null && cherri eval -i1 'test interactions.csv' -g genome.fa -l 'genome lengths.tsv' -o . "
        "-on cherri_eval -c 200 -st off -hf off -m model_dir/final_full.model -mp model_dir/features.npz "
        "-i2 occupied.pkl -p 'intarna params.txt'"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "cherri_eval" / "cherri_eval" / "evaluation" / "evaluation_results_eval_rri.csv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "rris_table is required"
    assert node_class.VALIDATE_INPUTS({"rris_table": "rris.csv"}) == "genome_fasta is required"
    assert node_class.VALIDATE_INPUTS({"rris_table": "rris.csv", "genome_fasta": "genome.fa"}) == (
        "chrom_len_file is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"rris_table": "rris.csv", "genome_fasta": "genome.fa", "chrom_len_file": "genome.sizes"}
    ) == "model_tar is required"
    assert node_class.VALIDATE_INPUTS(
        {
            "rris_table": "rris.csv",
            "genome_fasta": "genome.fa",
            "chrom_len_file": "genome.sizes",
            "model_tar": "model.tgz",
            "context_length": -1,
        }
    ) == "context_length must be greater than or equal to 0"
    assert (
        node_class.VALIDATE_INPUTS(
            {
                "rris_table": "rris.csv",
                "genome_fasta": "genome.fa",
                "chrom_len_file": "genome.sizes",
                "model_tar": "model.tgz",
            }
        )
        is True
    )


def test_cherri_train_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["cherri_train"]

    assert info["display_name"] == "Train a CheRRI model using RRIs"
    assert info["category"] == "rna_seq"
    assert info["description"] == "Train a CheRRI model from RNA-RNA interaction summary files."
    assert info["output"] == ["TGZ"]
    assert info["output_name"] == ["out_model"]
    assert info["required_executables"] == ["cherri", "tar"]
    assert info["required_conda_packages"] == ["cherri"]
    assert info["documentation_url"] == "https://github.com/BackofenLab/CheRRI"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/galaxyproject/tools-iuc/tree/main/tools/cherri"]
    assert "RNA-RNA interaction" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "cherri train" in info["search_aliases"]
    assert info["version"] == "0.7+galaxy0"
    assert info["input"]["optional"]["experiments"][0] == "JSON"
    assert info["input"]["optional"]["experiment_name"][1]["default"] == "myExperiment"
    assert info["input"]["optional"]["rep_samples"][0] == "TSV"
    assert info["input"]["optional"]["rep_samples"][1]["is_list"] is True
    assert "context" not in info["input"]["optional"]
    assert info["input"]["optional"]["context_length"][1]["default"] == 150
    assert info["input"]["optional"]["run_time"][1] == {"default": 43200, "min": 0}
    assert info["input"]["optional"]["use_structure"][1]["default"] is True
    assert info["input"]["optional"]["filter_hybrid"][1]["default"] is False


def test_cherri_train_renders_single_experiment_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("cherri_train")

    assert node_class.render_command(
        {
            "experiment_name": "myExperiment1",
            "genome_fasta": "train genome.fa",
            "chrom_len_file": "train lengths.tsv",
            "rep_samples": ["rep 1.tabular", "rep2.tabular"],
            "context_length": 150,
            "run_time": 60,
            "use_structure": True,
            "output": "/work/cherri_train",
        }
    ) == (
        "mkdir -p /work/cherri_train && cd /work/cherri_train && export PYTHONHASHSEED=31337 && "
        "mkdir myExperiment1 && mkdir myExperiment1/tmp && ln -s 'train genome.fa' myExperiment1/genome.fa && "
        "ln -s 'rep 1.tabular' myExperiment1/0.tabular && ln -s rep2.tabular myExperiment1/1.tabular && "
        "cherri train -i1 myExperiment1 -r 0.tabular 1.tabular -g myExperiment1/genome.fa -l 'train lengths.tsv' "
        "-n myExperiment1 -o . -on myExperiment1 -tp myExperiment1/tmp -c 150 -st on -t 60 "
        "-me ${GALAXY_MEMORY_MB_PER_SLOT:-8000} -j ${GALAXY_SLOTS:-1} && "
        "ln -s myExperiment1/model/optimized/full_myExperiment1_context_150.model final_full.model && "
        "ln -s myExperiment1/feature_files/training_data_myExperiment1_context_150.npz features.npz && "
        "tar -zhcvf model.tgz final_full.model features.npz"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "cherri_train" / "model.tgz"]

    assert node_class.VALIDATE_INPUTS({}) == "genome_fasta is required"
    assert node_class.VALIDATE_INPUTS({"genome_fasta": "genome.fa"}) == "chrom_len_file is required"
    assert node_class.VALIDATE_INPUTS({"genome_fasta": "genome.fa", "chrom_len_file": "lengths.tsv"}) == (
        "at least one rep_samples value is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"genome_fasta": "genome.fa", "chrom_len_file": "lengths.tsv", "rep_samples": ["rep.tabular"], "context_length": -1}
    ) == "context_length must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS(
        {"genome_fasta": "genome.fa", "chrom_len_file": "lengths.tsv", "rep_samples": ["rep.tabular"], "run_time": -1}
    ) == "run_time must be greater than or equal to 0"
    assert (
        node_class.VALIDATE_INPUTS(
            {"genome_fasta": "genome.fa", "chrom_len_file": "lengths.tsv", "rep_samples": ["rep.tabular"]}
        )
        is True
    )


def test_cherri_train_renders_mixed_model_command_with_options() -> None:
    node_class = _node_class("cherri_train")

    assert node_class.render_command(
        {
            "experiments": [
                {
                    "exp_name": "exp one",
                    "genome_fasta": "train_1.fa",
                    "chrom_len_file": "train_1_len.tabular",
                    "rep_samples": ["train_1_pos.tabular"],
                    "occupied_regions": "occupied 1.bed",
                },
                {
                    "exp_name": "Exp-2",
                    "genome_fasta": "train_2.fa",
                    "chrom_len_file": "train_2_len.tabular",
                    "rep_samples": ["train_2_pos.tabular", "train_2_second.tabular"],
                },
            ],
            "context_length": 100,
            "intarna_param_file": "intarna params.txt",
            "use_structure": False,
            "run_time": 60,
            "output": "/work/cherri_train",
        }
    ) == (
        "mkdir -p /work/cherri_train && cd /work/cherri_train && export PYTHONHASHSEED=31337 && "
        "mkdir exp_one && mkdir exp_one/tmp && ln -s train_1.fa exp_one/genome.fa && "
        "ln -s train_1_pos.tabular exp_one/0.tabular && cherri train -i1 exp_one -r 0.tabular "
        "-g exp_one/genome.fa -l train_1_len.tabular -n exp_one -i2 'occupied 1.bed' -o . -on exp_one "
        "-tp exp_one/tmp -p 'intarna params.txt' -c 100 -st off -t 60 -me ${GALAXY_MEMORY_MB_PER_SLOT:-8000} "
        "-j ${GALAXY_SLOTS:-1} && mkdir -p mixed_model && ln -s ../exp_one mixed_model/exp_one && "
        "mkdir Exp_2 && mkdir Exp_2/tmp && ln -s train_2.fa Exp_2/genome.fa && "
        "ln -s train_2_pos.tabular Exp_2/0.tabular && ln -s train_2_second.tabular Exp_2/1.tabular && "
        "cherri train -i1 Exp_2 -r 0.tabular 1.tabular -g Exp_2/genome.fa -l train_2_len.tabular "
        "-n Exp_2 -o . -on Exp_2 -tp Exp_2/tmp -p 'intarna params.txt' -c 100 -st off -t 60 "
        "-me ${GALAXY_MEMORY_MB_PER_SLOT:-8000} -j ${GALAXY_SLOTS:-1} && mkdir -p mixed_model && "
        "ln -s ../Exp_2 mixed_model/Exp_2 && mkdir mixed_model/tmp && cherri train -mi on -i1 mixed_model "
        "-r exp_one Exp_2 -g /not/needed/ -l /not/needed/ -n mixed -o . -on mixed_model -tp mixed_model/tmp "
        "-p 'intarna params.txt' -c 100 -st off -t 60 -me ${GALAXY_MEMORY_MB_PER_SLOT:-8000} "
        "-j ${GALAXY_SLOTS:-1} && ln -s mixed_model/mixed/model/optimized/full_mixed_context_100.model "
        "final_full.model && ln -s mixed_model/mixed/model/features/mixed_context_100.npz features.npz && "
        "tar -zhcvf model.tgz final_full.model features.npz"
    )
    assert node_class.VALIDATE_INPUTS({"experiments": [{"exp_name": "bad"}]}) == (
        "experiments[0].genome_fasta is required"
    )


def test_chira_collapse_renders_deduplication_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chira_collapse")
    info = shared_builtin_registry().object_info()["chira_collapse"]

    assert info["display_name"] == "ChiRA collapse"
    assert info["category"] == "rna_seq"
    assert info["description"] == "Deduplicate FASTQ reads and write unique sequences with UMI and read counts."
    assert info["input"]["required"]["input_fastq"][0] == "FASTQ"
    assert info["input"]["optional"]["umi_len"][1]["default"] == 0
    assert info["input"]["optional"]["umi_len"][1]["min"] == 0
    assert info["output"] == ["FASTA"]
    assert info["output_name"] == ["collapsed_fasta"]
    assert info["required_executables"] == ["chira_collapse.py", "gunzip"]
    assert info["required_conda_packages"] == ["chira"]
    assert info["documentation_url"] == "https://github.com/pavanvidem/chira"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa158"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/gigascience/giaa158"]
    assert "ChiRA: an integrated framework for chimeric read analysis" in info["citation_text"]
    assert "ChiRA collapse" in info["search_aliases"]
    assert "chira_collapse.py" in info["search_aliases"]
    assert info["version"] == "1.4.3+galaxy1"

    assert node_class.render_command(
        {
            "input_fastq": "reads.fastq.gz",
            "umi_len": 8,
            "output": "/work/chira_collapse",
        }
    ) == (
        "mkdir -p /work/chira_collapse && "
        "chira_collapse.py -i <(gunzip -c reads.fastq.gz) -u 8 -o /work/chira_collapse/collapsed.fasta"
    )
    assert node_class.render_command(
        {
            "input_fastq": "trimmed reads.fastq",
            "umi_len": 0,
            "output": "/work/chira_collapse",
        }
    ) == (
        "mkdir -p /work/chira_collapse && "
        "chira_collapse.py -i 'trimmed reads.fastq' -u 0 -o /work/chira_collapse/collapsed.fasta"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "chira_collapse" / "collapsed.fasta"]
    assert node_class.VALIDATE_INPUTS({}) == "input_fastq is required"
    assert node_class.VALIDATE_INPUTS({"input_fastq": "reads.fastq", "umi_len": -1}) == "umi_len must be >= 0"
    assert node_class.VALIDATE_INPUTS({"input_fastq": "reads.fastq", "umi_len": "x"}) == "umi_len must be an integer"
    assert node_class.VALIDATE_INPUTS({"input_fastq": "reads.fastq", "umi_len": 0}) is True


def test_chira_map_renders_alignment_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chira_map")
    info = shared_builtin_registry().object_info()["chira_map"]

    assert info["display_name"] == "ChiRA map"
    assert info["category"] == "rna_seq"
    assert info["description"] == "Map collapsed ChiRA reads to single or split transcriptome references."
    assert info["input"]["required"]["query"][0] == "FASTA"
    assert info["input"]["required"]["ref_type"][1]["options"] == ["split", "single"]
    assert info["input"]["required"]["aligner"][1]["options"] == ["bwa", "clan"]
    assert info["input"]["optional"]["stranded"][1]["options"] == ["fw", "rc", "both"]
    assert info["output"] == ["BED", "FASTA"]
    assert info["output_name"] == ["mapped_bed", "unmapped_fasta"]
    assert info["required_executables"] == ["chira_map.py"]
    assert info["required_conda_packages"] == ["chira"]
    assert info["documentation_url"] == "https://github.com/pavanvidem/chira"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa158"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/gigascience/giaa158"]
    assert "ChiRA map" in info["search_aliases"]
    assert "chira_map.py" in info["search_aliases"]
    assert info["version"] == "1.4.3+galaxy0"

    assert node_class.render_command(
        {
            "query": "reads.fasta",
            "ref_type": "split",
            "ref_fasta1": "mirna ref.fa",
            "ref_fasta2": "transcripts.fa",
            "aligner": "bwa",
            "stranded": "both",
            "seed_length1": 12,
            "seed_length2": 6,
            "align_score1": 18,
            "align_score2": 10,
            "match1": 1,
            "mismatch1": 4,
            "match2": 1,
            "mismatch2": 6,
            "gapo1": 6,
            "gape1": 1,
            "gapo2": 100,
            "gape2": 100,
            "nhits1": 50,
            "nhits2": 100,
            "threads": 8,
            "output": "/work/chira_map",
        }
    ) == (
        "mkdir -p /work/chira_map && cd /work/chira_map && chira_map.py -b -a bwa -i reads.fasta -s both "
        "-l1 12 -l2 6 -s1 18 -s2 10 -ma1 1 -mm1 4 -ma2 1 -mm2 6 -go1 6 -ge1 1 -go2 100 "
        "-ge2 100 -h1 50 -h2 100 -f1 'mirna ref.fa' -f2 transcripts.fa -p ${GALAXY_SLOTS:-8} -o ./"
    )
    assert node_class.render_command(
        {
            "query": "reads.fasta",
            "ref_type": "single",
            "ref_fasta": "transcripts.fa",
            "aligner": "clan",
            "align_score": 10,
            "chimeric_overlap": 2,
            "output": "/work/chira_map",
        }
    ) == (
        "mkdir -p /work/chira_map && cd /work/chira_map && "
        "chira_map.py -b -a clan -i reads.fasta -s2 10 -co 2 -h2 100 -f1 transcripts.fa -p ${GALAXY_SLOTS:-4} -o ./"
    )
    assert node_class.PLAN_OUTPUTS({"aligner": "bwa"}, tmp_path) == [
        tmp_path / "chira_map" / "sorted.bed",
        tmp_path / "chira_map" / "unmapped.fasta",
    ]
    assert node_class.PLAN_OUTPUTS({"aligner": "clan"}, tmp_path) == [tmp_path / "chira_map" / "sorted.bed"]
    assert node_class.VALIDATE_INPUTS({}) == "query is required"
    assert node_class.VALIDATE_INPUTS({"query": "reads.fa", "ref_type": "bad", "aligner": "bwa"}) == (
        "ref_type must be one of: split, single"
    )
    assert node_class.VALIDATE_INPUTS({"query": "reads.fa", "ref_type": "single", "aligner": "bad"}) == (
        "aligner must be one of: bwa, clan"
    )
    assert node_class.VALIDATE_INPUTS({"query": "reads.fa", "ref_type": "single", "aligner": "bwa"}) == (
        "ref_fasta is required when ref_type is single"
    )
    assert node_class.VALIDATE_INPUTS({"query": "reads.fa", "ref_type": "split", "aligner": "bwa", "ref_fasta1": "a.fa"}) == (
        "ref_fasta2 is required when ref_type is split"
    )
    assert node_class.VALIDATE_INPUTS(
        {"query": "reads.fa", "ref_type": "single", "ref_fasta": "ref.fa", "aligner": "bwa", "seed_length1": 0}
    ) == "seed_length1 must be >= 1"
    assert node_class.VALIDATE_INPUTS(
        {"query": "reads.fa", "ref_type": "single", "ref_fasta": "ref.fa", "aligner": "bwa", "stranded": "bad"}
    ) == "stranded must be one of: fw, rc, both"
    assert node_class.VALIDATE_INPUTS(
        {"query": "reads.fa", "ref_type": "single", "ref_fasta": "ref.fa", "aligner": "bwa"}
    ) is True


def test_chira_merge_renders_locus_merging_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chira_merge")
    info = shared_builtin_registry().object_info()["chira_merge"]

    assert info["display_name"] == "ChiRA merge"
    assert info["category"] == "rna_seq"
    assert info["description"] == "Merge overlapping ChiRA read alignments into read-concentrated loci."
    assert info["input"]["required"]["alignments"][0] == "BED"
    assert info["input"]["required"]["annotation_choice"][1]["options"] == ["yes", "no"]
    assert info["input"]["required"]["merge_mode"][1]["options"] == ["overlap", "blockbuster"]
    assert info["input"]["required"]["ref_type"][1]["options"] == ["single", "split"]
    assert info["output"] == ["BED", "TSV"]
    assert info["output_name"] == ["segments_bed", "merged_bed"]
    assert info["required_executables"] == ["chira_merge.py"]
    assert info["required_conda_packages"] == ["chira"]
    assert info["documentation_url"] == "https://github.com/pavanvidem/chira"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa158"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/gigascience/giaa158"]
    assert "ChiRA merge" in info["search_aliases"]
    assert "chira_merge.py" in info["search_aliases"]
    assert info["version"] == "1.4.3+galaxy0"

    assert node_class.render_command(
        {
            "alignments": "alignments.bed",
            "annotation_choice": "yes",
            "gtf": "annotation.gtf",
            "segment_overlap": 0.7,
            "length_threshold": 0.9,
            "alignment_overlap": 0.7,
            "merge_mode": "blockbuster",
            "distance": 30,
            "min_cluster_height": 0,
            "min_block_height": 1,
            "scale": 0.1,
            "ref_type": "split",
            "ref_fasta1": "ref 1.fasta",
            "ref_fasta2": "ref2.fasta",
            "chimeric_only": True,
            "output": "/work/chira_merge",
        }
    ) == (
        "mkdir -p /work/chira_merge && cd /work/chira_merge && chira_merge.py -b alignments.bed -g annotation.gtf "
        "-so 0.7 -lt 0.9 -ao 0.7 -bb -d 30 -mc 0 -mb 1 -sc 0.1 -f1 'ref 1.fasta' -f2 ref2.fasta -c -o ./"
    )
    assert node_class.render_command(
        {
            "alignments": "alignments with spaces.bed",
            "annotation_choice": "no",
            "merge_mode": "overlap",
            "min_locus_size": 5,
            "ref_type": "single",
            "output": "/work/chira_merge",
        }
    ) == (
        "mkdir -p /work/chira_merge && cd /work/chira_merge && "
        "chira_merge.py -b 'alignments with spaces.bed' -so 0.7 -lt 0.9 -ao 0.7 -ls 5 -o ./"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "chira_merge" / "segments.bed",
        tmp_path / "chira_merge" / "merged.bed",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "alignments is required"
    assert node_class.VALIDATE_INPUTS({"alignments": "a.bed", "annotation_choice": "bad"}) == (
        "annotation_choice must be one of: yes, no"
    )
    assert node_class.VALIDATE_INPUTS({"alignments": "a.bed", "annotation_choice": "yes"}) == (
        "gtf is required when annotation_choice is yes"
    )
    assert node_class.VALIDATE_INPUTS({"alignments": "a.bed", "merge_mode": "bad"}) == (
        "merge_mode must be one of: overlap, blockbuster"
    )
    assert node_class.VALIDATE_INPUTS({"alignments": "a.bed", "ref_type": "bad"}) == (
        "ref_type must be one of: single, split"
    )
    assert node_class.VALIDATE_INPUTS({"alignments": "a.bed", "ref_type": "split", "ref_fasta1": "r1.fa"}) == (
        "ref_fasta2 is required when ref_type is split"
    )
    assert node_class.VALIDATE_INPUTS({"alignments": "a.bed", "segment_overlap": 1.2}) == (
        "segment_overlap must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"alignments": "a.bed", "merge_mode": "overlap", "min_locus_size": 0}) == (
        "min_locus_size must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"alignments": "a.bed", "merge_mode": "blockbuster", "scale": 1.2}) == (
        "scale must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"alignments": "a.bed"}) is True


def test_chira_quantify_renders_locus_quantification_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chira_quantify")
    info = shared_builtin_registry().object_info()["chira_quantify"]

    assert info["display_name"] == "ChiRA quantify"
    assert info["category"] == "rna_seq"
    assert info["description"] == "Create and quantify ChiRA read-concentrated loci from merged alignments."
    assert info["input"]["required"]["segments"][0] == "BED"
    assert info["input"]["required"]["merged"][0] == "TSV"
    assert info["input"]["optional"]["crl_share"][1]["default"] == 0.7
    assert info["input"]["optional"]["crl_share"][1]["min"] == 0
    assert info["input"]["optional"]["crl_share"][1]["max"] == 1
    assert info["input"]["optional"]["min_locus_size"][1]["default"] == 10
    assert info["input"]["optional"]["min_locus_size"][1]["min"] == 1
    assert info["input"]["optional"]["em_threshold"][1]["default"] == 0.00001
    assert info["input"]["optional"]["em_threshold"][1]["min"] == 0
    assert info["input"]["optional"]["crl"][1]["default"] is True
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["loci"]
    assert info["required_executables"] == ["chira_quantify.py"]
    assert info["required_conda_packages"] == ["chira"]
    assert info["documentation_url"] == "https://github.com/pavanvidem/chira"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa158"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/gigascience/giaa158"]
    assert "ChiRA quantify" in info["search_aliases"]
    assert "chira_quantify.py" in info["search_aliases"]
    assert "CRL TPM" in info["search_aliases"]
    assert "TPM" in info["search_aliases"]
    assert info["version"] == "1.4.3+galaxy0"

    assert node_class.render_command(
        {
            "segments": "segments.bed",
            "merged": "merged.bed",
            "crl_share": 0.8,
            "min_locus_size": 5,
            "em_threshold": 1,
            "crl": True,
            "output": "/work/chira_quantify",
        }
    ) == (
        "mkdir -p /work/chira_quantify && cd /work/chira_quantify && "
        "chira_quantify.py -b segments.bed -m merged.bed -cs 0.8 -ls 5 -e 1 -crl -o ./"
    )
    assert node_class.render_command(
        {
            "segments": "segments file.bed",
            "merged": "merged loci.tsv",
            "crl": False,
            "output": "/work/chira_quantify",
        }
    ) == (
        "mkdir -p /work/chira_quantify && cd /work/chira_quantify && "
        "chira_quantify.py -b 'segments file.bed' -m 'merged loci.tsv' -cs 0.7 -ls 10 -e 1e-05 -o ./"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "chira_quantify" / "loci.counts"]
    assert node_class.VALIDATE_INPUTS({}) == "segments is required"
    assert node_class.VALIDATE_INPUTS({"segments": "segments.bed"}) == "merged is required"
    assert node_class.VALIDATE_INPUTS({"segments": "segments.bed", "merged": "merged.bed", "crl_share": 1.2}) == (
        "crl_share must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"segments": "segments.bed", "merged": "merged.bed", "min_locus_size": 0}) == (
        "min_locus_size must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"segments": "segments.bed", "merged": "merged.bed", "em_threshold": -1}) == (
        "em_threshold must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"segments": "segments.bed", "merged": "merged.bed"}) is True


def test_chira_extract_renders_chimera_extraction_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chira_extract")
    info = shared_builtin_registry().object_info()["chira_extract"]

    assert info["display_name"] == "ChiRA extract"
    assert info["category"] == "rna_seq"
    assert info["description"] == "Extract best ChiRA chimeric alignments and optionally summarize interactions."
    assert info["input"]["required"]["loci"][0] == "TSV"
    assert info["input"]["required"]["annot_choice"][1]["options"] == ["yes", "no"]
    assert info["input"]["required"]["ref_type"][1]["options"] == ["split", "single"]
    assert info["input"]["optional"]["fasta_source_selector"][1]["options"] == ["history", "preloaded"]
    assert info["input"]["optional"]["tpm_cutoff"][1]["default"] == 0
    assert info["input"]["optional"]["tpm_cutoff"][1]["min"] == 0
    assert info["input"]["optional"]["tpm_cutoff"][1]["max"] == 1
    assert info["input"]["optional"]["score_cutoff"][1]["max"] == 1
    assert info["input"]["optional"]["hybridize"][1]["default"] is False
    assert info["input"]["optional"]["intarna_mode"][1]["options"] == ["H", "M", "S"]
    assert info["input"]["optional"]["seed_interaction"][1]["default"] is True
    assert info["input"]["optional"]["seed_bp"][1]["min"] == 2
    assert info["input"]["optional"]["seed_bp"][1]["max"] == 19
    assert info["input"]["optional"]["accessibility"][1]["default"] is False
    assert info["input"]["optional"]["threads"][1]["default"] == 2
    assert info["output"] == ["TSV", "TSV"]
    assert info["output_name"] == ["chimeras", "interactions"]
    assert info["required_executables"] == ["chira_extract.py"]
    assert info["required_conda_packages"] == ["chira"]
    assert info["documentation_url"] == "https://github.com/pavanvidem/chira"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa158"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/gigascience/giaa158"]
    assert "ChiRA extract" in info["search_aliases"]
    assert "chira_extract.py" in info["search_aliases"]
    assert "IntaRNA" in info["search_aliases"]
    assert info["version"] == "1.4.3+galaxy1"

    assert node_class.render_command(
        {
            "loci": "loci.counts",
            "annot_choice": "no",
            "tpm_cutoff": 0.1,
            "score_cutoff": 0.8,
            "chimeric_overlap": 3,
            "ref_type": "split",
            "ref_fasta1": "ref1.fa",
            "ref_fasta2": "ref 2.fa",
            "hybridize": True,
            "intarna_mode": "M",
            "seed_interaction": True,
            "seed_bp": 6,
            "seed_min_pu": 0.2,
            "accessibility": True,
            "acc_width": 120,
            "temperature": 25,
            "summarize": True,
            "threads": 6,
            "output": "/work/chira_extract",
        }
    ) == (
        "mkdir -p /work/chira_extract && cd /work/chira_extract && "
        "chira_extract.py --loci loci.counts --tpm_cutoff 0.1 --score_cutoff 0.8 --chimeric_overlap 3 "
        "-f1 ref1.fa -f2 'ref 2.fa' -r --seed_bp 6 --seed_min_pu 0.2 --accessibility C --acc_width 120 "
        "--intarna_mode M --temperature 25 -s --processes ${GALAXY_SLOTS:-6} --out ./"
    )
    assert node_class.render_command(
        {
            "loci": "loci file.counts",
            "annot_choice": "yes",
            "gtf": "annotation.gtf",
            "fasta_source_selector": "history",
            "genomic_fasta": "genome file.fa",
            "ref_type": "single",
            "ref_fasta": "transcripts.fa",
            "hybridize": True,
            "seed_interaction": False,
            "output": "/work/chira_extract",
        }
    ) == (
        "mkdir -p /work/chira_extract && cd /work/chira_extract && ln -s 'genome file.fa' genome.fa && "
        "chira_extract.py --loci 'loci file.counts' --gtf annotation.gtf --ref genome.fa --tpm_cutoff 0 "
        "--score_cutoff 0 --chimeric_overlap 2 -f1 transcripts.fa -r --no_seed --seed_bp 5 --seed_min_pu 0 "
        "--accessibility N --acc_width 150 --intarna_mode H --temperature 37 --processes ${GALAXY_SLOTS:-2} --out ./"
    )
    assert node_class.PLAN_OUTPUTS({"summarize": False}, tmp_path) == [tmp_path / "chira_extract" / "chimeras"]
    assert node_class.PLAN_OUTPUTS({"summarize": True}, tmp_path) == [
        tmp_path / "chira_extract" / "chimeras",
        tmp_path / "chira_extract" / "interactions",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "loci is required"
    assert node_class.VALIDATE_INPUTS({"loci": "loci.counts", "annot_choice": "bad"}) == (
        "annot_choice must be one of: yes, no"
    )
    assert node_class.VALIDATE_INPUTS({"loci": "loci.counts", "annot_choice": "yes"}) == (
        "gtf is required when annot_choice is yes"
    )
    assert node_class.VALIDATE_INPUTS(
        {"loci": "loci.counts", "annot_choice": "yes", "gtf": "annotation.gtf", "hybridize": True}
    ) == "genomic_fasta is required when annot_choice is yes, hybridize is true, and fasta_source_selector is history"
    assert node_class.VALIDATE_INPUTS({"loci": "loci.counts", "ref_type": "single"}) == (
        "ref_fasta is required when ref_type is single"
    )
    assert node_class.VALIDATE_INPUTS({"loci": "loci.counts", "ref_type": "split", "ref_fasta1": "r1.fa"}) == (
        "ref_fasta2 is required when ref_type is split"
    )
    assert node_class.VALIDATE_INPUTS({"loci": "loci.counts", "ref_type": "split", "tpm_cutoff": 1.2}) == (
        "tpm_cutoff must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"loci": "loci.counts", "ref_type": "split", "score_cutoff": 2.2}) == (
        "score_cutoff must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS(
        {"loci": "loci.counts", "ref_type": "split", "ref_fasta1": "r1.fa", "ref_fasta2": "r2.fa", "seed_bp": 1}
    ) == "seed_bp must be between 2 and 19"
    assert node_class.VALIDATE_INPUTS(
        {"loci": "loci.counts", "ref_type": "split", "ref_fasta1": "r1.fa", "ref_fasta2": "r2.fa"}
    ) is True


def test_circexplorer2_renders_module_commands_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("circexplorer2")
    info = shared_builtin_registry().object_info()["circexplorer2"]

    assert info["display_name"] == "CIRCexplorer2"
    assert info["category"] == "rna_seq"
    assert info["description"] == "Circular RNA analysis with CIRCexplorer2 modules."
    assert info["input"]["required"]["mode"][1]["options"] == ["align", "parse", "annotate", "assemble", "denovo"]
    assert info["input"]["optional"]["aligner"][1]["options"] == ["TopHat-Fusion", "STAR", "MapSplice", "BWA", "segemehl"]
    assert info["input"]["optional"]["type_mapping"][1]["options"] == ["-m", "-n"]
    assert info["output"] == [
        "TGZ",
        "BIGWIG",
        "BED",
        "TSV",
        "TSV",
        "TGZ",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
    ]
    assert info["output_name"] == [
        "alignment",
        "fusion_junction_bw",
        "parse",
        "annotate",
        "annotate_low",
        "assemble",
        "denovo_combined",
        "denovo_circularRNA",
        "denovo_annotated",
        "denovo_novel",
        "denovo_abs5",
        "denovo_abs3",
        "denovo_all_exon",
        "denovo_all_intron",
        "denovo_a5ss",
        "denovo_a3ss",
    ]
    assert info["required_executables"] == ["CIRCexplorer2"]
    assert info["required_conda_packages"] == ["circexplorer2"]
    assert info["documentation_url"] == "https://circexplorer2.readthedocs.io/en/latest/"
    assert info["citation_dois"] == ["10.1101/gr.202895.115"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.202895.115"]
    assert "Diverse alternative back-splicing and alternative splicing landscape" in info["citation_text"]
    assert "circRNA" in info["search_aliases"]
    assert info["version"] == "2.3.8+galaxy0"

    assert node_class.render_command(
        {
            "mode": "align",
            "gtf": "annotation.gtf",
            "genome": "ref genome.fa",
            "fastq": ["reads 1.fastq", "reads2.fastq.gz"],
            "bw": True,
            "scale": True,
            "skip_tophat_fusion": True,
            "threads": 4,
            "output": "/work/circexplorer2",
        }
    ) == (
        "mkdir -p /work/circexplorer2 && cd /work/circexplorer2 && mkdir -p reads && "
        "ln -s 'reads 1.fastq' reads/file0.fastq && ln -s reads2.fastq.gz reads/file1.fastq.gz && "
        "CIRCexplorer2 align --thread=${GALAXY_SLOTS:-4} --gtf annotation.gtf -g 'ref genome.fa' "
        "--fastq reads/file0.fastq,reads/file1.fastq.gz --bw --scale --skip-tophat-fusion && "
        "tar -zcvf alignment.tgz ./alignment"
    )
    assert node_class.render_command(
        {
            "mode": "parse",
            "aligner": "TopHat-Fusion",
            "fusion_file": "accepted hits.bam",
            "pe": True,
            "f": True,
            "output": "/work/circexplorer2",
        }
    ) == (
        "mkdir -p /work/circexplorer2 && cd /work/circexplorer2 && "
        "CIRCexplorer2 parse -t TopHat-Fusion 'accepted hits.bam' --pe -f"
    )
    assert node_class.render_command(
        {
            "mode": "annotate",
            "ref": "ref genes.txt",
            "genome": "genome.fa",
            "bed": "junctions.bed",
            "no_fix": True,
            "low_confidence": True,
            "output": "/work/circexplorer2",
        }
    ) == (
        "mkdir -p /work/circexplorer2 && cd /work/circexplorer2 && ln -s genome.fa reference_genome.fa && "
        "CIRCexplorer2 annotate -r 'ref genes.txt' -g reference_genome.fa -b junctions.bed --no-fix --low-confidence"
    )
    assert node_class.render_command(
        {
            "mode": "assemble",
            "ref": "ref.txt",
            "tophat": "alignment.tgz",
            "remove_rRNA": True,
            "threads": 12,
            "output": "/work/circexplorer2",
        }
    ) == (
        "mkdir -p /work/circexplorer2 && cd /work/circexplorer2 && tar -zxf alignment.tgz && "
        "CIRCexplorer2 assemble --thread=${GALAXY_SLOTS:-12} -r ref.txt -m ./alignment/tophat --remove-rRNA && "
        "tar -zcvf assemble.tgz ./assemble"
    )
    assert node_class.render_command(
        {
            "mode": "denovo",
            "ref": "ref.txt",
            "bed": "junctions.bed",
            "genome": "genome.fa",
            "assemble_file": "assemble archive.tar",
            "abs": True,
            "as_option": "enabled",
            "tophat": "alignment.tgz",
            "type_mapping": "-n",
            "no_fix": True,
            "rpkm": True,
            "output": "/work/circexplorer2",
        }
    ) == (
        "mkdir -p /work/circexplorer2 && cd /work/circexplorer2 && ln -s genome.fa reference_genome.fa && "
        "tar -xf 'assemble archive.tar' && tar -zxf alignment.tgz && CIRCexplorer2 denovo -d ./assemble "
        "-r ref.txt -b junctions.bed -g reference_genome.fa --abs abs --as as -n ./alignment --no-fix --rpkm"
    )

    assert node_class.PLAN_OUTPUTS({"mode": "align", "bw": True}, tmp_path) == [
        tmp_path / "circexplorer2" / "alignment.tgz",
        tmp_path / "circexplorer2" / "alignment" / "tophat" / "accepted_hits.bw",
    ]
    assert node_class.PLAN_OUTPUTS({"mode": "parse"}, tmp_path) == [
        tmp_path / "circexplorer2" / "back_spliced_junction.bed"
    ]
    assert node_class.PLAN_OUTPUTS({"mode": "annotate", "low_confidence": True}, tmp_path) == [
        tmp_path / "circexplorer2" / "circularRNA_known.txt",
        tmp_path / "circexplorer2" / "low_conf_circularRNA_known.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"mode": "assemble"}, tmp_path) == [tmp_path / "circexplorer2" / "assemble.tgz"]
    # The program writes into its default folder denovo and into the folders named behind --abs and --as.
    assert node_class.PLAN_OUTPUTS({"mode": "denovo", "abs": True, "as_option": "enabled"}, tmp_path) == [
        tmp_path / "circexplorer2" / "denovo" / "combined_ref.txt",
        tmp_path / "circexplorer2" / "denovo" / "circularRNA_full.txt",
        tmp_path / "circexplorer2" / "denovo" / "annotated_circ.txt",
        tmp_path / "circexplorer2" / "denovo" / "novel_circ.txt",
        tmp_path / "circexplorer2" / "abs" / "a5bs.txt",
        tmp_path / "circexplorer2" / "abs" / "a3bs.txt",
        tmp_path / "circexplorer2" / "as" / "all_exon_info.txt",
        tmp_path / "circexplorer2" / "as" / "all_intron_info.txt",
        tmp_path / "circexplorer2" / "as" / "all_A5SS_info.txt",
        tmp_path / "circexplorer2" / "as" / "all_A3SS_info.txt",
    ]

    assert node_class.VALIDATE_INPUTS({"mode": "bad"}) == "mode must be one of: align, parse, annotate, assemble, denovo"
    assert node_class.VALIDATE_INPUTS({"mode": "align", "genome": "g.fa", "fastq": ["r.fq"]}) == (
        "gtf is required when mode is align"
    )
    assert node_class.VALIDATE_INPUTS({"mode": "align", "gtf": "a.gtf", "genome": "g.fa", "fastq": []}) == (
        "at least one fastq value is required when mode is align"
    )
    assert node_class.VALIDATE_INPUTS({"mode": "parse", "aligner": "bad", "fusion_file": "f.bam"}) == (
        "aligner must be one of: TopHat-Fusion, STAR, MapSplice, BWA, segemehl"
    )
    assert node_class.VALIDATE_INPUTS({"mode": "annotate", "ref": "r.txt", "bed": "b.bed"}) == (
        "genome is required when mode is annotate"
    )
    assert node_class.VALIDATE_INPUTS({"mode": "assemble", "ref": "r.txt"}) == (
        "tophat is required when mode is assemble"
    )
    assert node_class.VALIDATE_INPUTS({"mode": "denovo", "ref": "r.txt", "bed": "b.bed", "genome": "g.fa"}) == (
        "assemble_file is required when mode is denovo"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "mode": "denovo",
            "ref": "r.txt",
            "bed": "b.bed",
            "genome": "g.fa",
            "assemble_file": "a.tgz",
            "as_option": "enabled",
            "tophat": "t.tgz",
        }
    ).startswith("as_option cannot be enabled")
    assert node_class.VALIDATE_INPUTS(
        {
            "mode": "denovo",
            "ref": "r.txt",
            "bed": "b.bed",
            "genome": "g.fa",
            "assemble_file": "a.tgz",
        }
    ) is True


def test_eastr_renders_splice_junction_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("eastr")
    info = shared_builtin_registry().object_info()["eastr"]

    assert info["output"] == ["BED", "BAM", "BED", "BED", "TXT"]
    assert info["output_name"] == ["removed_junctions", "filtered_bam", "kept_junctions", "original_junctions", "log"]
    assert info["input"]["required"]["input_select"][1]["options"] == ["bam", "gtf", "bed"]
    assert "10.1038/s41467-023-43017-4" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input_select": "bam",
            "input": "aligned reads.bam",
            "bam_index": "aligned reads.bam.bai",
            "reference": "genome reference.fa",
            "optional_outputs": ["kept", "original"],
            "bt2_k": 12,
            "overhang": 60,
            "anchor": 9,
            "min_duplicate_exon_length": 31,
            "min_junc_score": 2,
            "match_score": 4,
            "mismatch_penalty": 5,
            "kmer": 4,
            "window": 3,
            "min_chain_score": 30,
            "trusted_bed": "trusted junctions.bed",
            "log": True,
            "threads": 7,
            "output": "/work/eastr",
        }
    ) == [
        "ln",
        "-s",
        "genome reference.fa",
        "/work/eastr/reference.fa",
        "&&",
        "ln",
        "-s",
        "aligned reads.bam",
        "/work/eastr/input.bam",
        "&&",
        "ln",
        "-s",
        "aligned reads.bam.bai",
        "/work/eastr/input.bam.bai",
        "&&",
        "eastr",
        "-r",
        "/work/eastr/reference.fa",
        "-p",
        "7",
        "--bam",
        "/work/eastr/input.bam",
        "--out_filtered_bam",
        "/work/eastr/filtered.bam",
        "--out_removed_junctions",
        "/work/eastr/removed_junctions.bed",
        "--out_kept_junctions",
        "/work/eastr/kept_junctions.bed",
        "--out_original_junctions",
        "/work/eastr/original_junctions.bed",
        "--bt2_k",
        "12",
        "-o",
        "60",
        "-a",
        "9",
        "--min_duplicate_exon_length",
        "31",
        "--min_junc_score",
        "2",
        "-A",
        "4",
        "-B",
        "5",
        "-k",
        "4",
        "-w",
        "3",
        "-m",
        "30",
        "--trusted_bed",
        "trusted junctions.bed",
        "--verbose",
        "2>",
        "/work/eastr/eastr.log",
    ]

    assert node_class.render_command(
        {
            "input_select": "gtf",
            "input": "annotation.gtf",
            "reference": "genome.fa",
            "optional_outputs": "kept,original",
            "output": "/work/eastr",
        }
    ) == [
        "ln",
        "-s",
        "genome.fa",
        "/work/eastr/reference.fa",
        "&&",
        "eastr",
        "-r",
        "/work/eastr/reference.fa",
        "-p",
        "1",
        "--gtf",
        "annotation.gtf",
        "--out_removed_junctions",
        "/work/eastr/removed_junctions.bed",
        "--out_kept_junctions",
        "/work/eastr/kept_junctions.bed",
        "--out_original_junctions",
        "/work/eastr/original_junctions.bed",
        "--bt2_k",
        "10",
        "-o",
        "50",
        "-a",
        "7",
        "--min_duplicate_exon_length",
        "27",
        "--min_junc_score",
        "1",
        "-A",
        "3",
        "-B",
        "4",
        "-k",
        "3",
        "-w",
        "2",
        "-m",
        "25",
    ]

    assert node_class.PLAN_OUTPUTS({"input_select": "bam", "optional_outputs": ["kept", "original"], "log": True}, tmp_path) == [
        tmp_path / "eastr" / "removed_junctions.bed",
        tmp_path / "eastr" / "filtered.bam",
        tmp_path / "eastr" / "kept_junctions.bed",
        tmp_path / "eastr" / "original_junctions.bed",
        tmp_path / "eastr" / "eastr.log",
    ]
    assert node_class.PLAN_OUTPUTS({"input_select": "bed"}, tmp_path) == [
        tmp_path / "eastr" / "removed_junctions.bed",
    ]
    assert node_class.VALIDATE_INPUTS({"input": "reads.bam", "reference": "reference.fa"}) == "input_select is required"
    assert node_class.VALIDATE_INPUTS({"input_select": "bam", "reference": "reference.fa"}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input_select": "bam", "input": "reads.bam"}) == "reference FASTA is required"
    assert node_class.VALIDATE_INPUTS({"input_select": "bam", "input": "reads.bam", "reference": "reference.fa", "bt2_k": 0}) == (
        "bt2_k must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_select": "vcf", "input": "input.vcf", "reference": "reference.fa"}) == (
        "input_select must be one of: bam, gtf, bed"
    )
    assert node_class.VALIDATE_INPUTS({"input_select": "bed", "input": "introns.bed", "reference": "reference.fa"}) is True
