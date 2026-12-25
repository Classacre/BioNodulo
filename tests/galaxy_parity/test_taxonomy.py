from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.inputs import without_empty_numbers
from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_kaiju_renders_galaxy_aligned_taxonomy_and_best_sequence_modes(tmp_path: Path) -> None:
    node_class = _node_class("kaiju")
    info = shared_builtin_registry().object_info()["kaiju"]

    assert info["output"] == ["TSV", "TSV"]
    assert info["output_name"] == ["taxonomic_classification", "best_matching_sequences"]
    assert info["citation_dois"] == ["10.1038/ncomms11257"]
    assert info["citation_text"] == "Fast and sensitive taxonomic classification for metagenomics with Kaiju."
    assert info["input"]["required"]["input_type"][1]["options"] == ["single", "paired"]
    assert info["input"]["optional"]["reads"][0] == "FASTQ"
    assert info["input"]["required"]["reference_database"][0] == "DIRECTORY"
    assert info["input"]["optional"]["task"][1]["options"] == ["tax", "best_sequence"]
    assert info["input"]["optional"]["mode"][1]["default"] == "greedy"
    assert info["input"]["optional"]["low_complexity"][1]["default"] is True

    assert node_class.render_command(
        {
            "input_type": "paired",
            "reads_1": "sample_R1.fastq.gz",
            "reads_2": "sample_R2.fastq.gz",
            "reference_database": "/db/kaiju/nr",
            "task": "tax",
            "protein": False,
            "low_complexity": True,
            "mode": "greedy",
            "mismatches": 5,
            "match_length": 13,
            "match_score": 75,
            "evalue": 0.001,
            "verbose": True,
            "threads": 12,
            "output": "/work/kaiju",
        }
    ) == [
        "kaiju",
        "-t",
        "/db/kaiju/nr/nodes.dmp",
        "-o",
        "/work/kaiju/kaiju_taxonomy.tsv",
        "-f",
        "/db/kaiju/nr/database.fmi",
        "-i",
        "sample_R1.fastq.gz",
        "-j",
        "sample_R2.fastq.gz",
        "-z",
        "12",
        "-x",
        "-a",
        "greedy",
        "-e",
        "5",
        "-m",
        "13",
        "-s",
        "75",
        "-E",
        "0.001",
        "-v",
    ]

    assert node_class.render_command(
        {
            "input_type": "single",
            "reads": "proteins.faa",
            "reference_database": "/db/kaiju/refseq",
            "task": "best_sequence",
            "protein": True,
            "low_complexity": True,
            "mode": "mem",
            "threads": 4,
            "output": "/work/kaiju",
        }
    ) == [
        "kaijup",
        "-o",
        "/work/kaiju/kaiju_best_sequences.tsv",
        "-f",
        "/db/kaiju/refseq/database.fmi",
        "-i",
        "proteins.faa",
        "-z",
        "4",
        "-x",
        "-a",
        "mem",
        "-m",
        "11",
    ]

    assert node_class.render_command(
        {
            "input_type": "single",
            "reads": "reads.fastq",
            "reference_database": "/db/kaiju/refseq",
            "task": "best_sequence",
            "protein": False,
            "low_complexity": True,
            "output": "/work/kaiju",
        }
    )[0] == "kaijux"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "kaiju" / "kaiju_taxonomy.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"task": "best_sequence"}, tmp_path) == [
        tmp_path / "kaiju" / "kaiju_best_sequences.tsv",
    ]


def test_kaiju_add_taxon_names_renders_annotation_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("kaiju_add_taxon_names")
    info = shared_builtin_registry().object_info()["kaiju_add_taxon_names"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["taxon_names_table"]
    assert info["citation_dois"] == ["10.1038/ncomms11257"]
    assert info["citation_text"] == "Fast and sensitive taxonomic classification for metagenomics with Kaiju."
    assert info["input"]["required"]["kaiju_table"][0] == "TSV"
    assert info["input"]["required"]["reference_database"][0] == "DIRECTORY"
    assert info["input"]["optional"]["rank"][1]["options"] == [
        "",
        "phylum",
        "class",
        "order",
        "family",
        "genus",
        "species",
    ]
    assert info["input"]["optional"]["print_full_taxon_path"][1]["default"] is False

    assert node_class.render_command(
        {
            "kaiju_table": "kaiju.out",
            "reference_database": "/db/kaiju/nr",
            "exclude_unclassified": True,
            "rank": "family",
            "print_full_taxon_path": False,
            "output": "/work/kaiju_taxnames",
        }
    ) == [
        "kaiju-addTaxonNames",
        "-t",
        "/db/kaiju/nr/nodes.dmp",
        "-n",
        "/db/kaiju/nr/names.dmp",
        "-i",
        "kaiju.out",
        "-o",
        "/work/kaiju_taxnames/kaiju_taxon_names.tsv",
        "-u",
        "-r",
        "family",
    ]

    assert node_class.render_command(
        {
            "kaiju_table": "kaiju.out",
            "reference_database": "/db/kaiju/refseq",
            "rank": "",
            "print_full_taxon_path": True,
            "output": "/work/kaiju_taxnames",
        }
    ) == [
        "kaiju-addTaxonNames",
        "-t",
        "/db/kaiju/refseq/nodes.dmp",
        "-n",
        "/db/kaiju/refseq/names.dmp",
        "-i",
        "kaiju.out",
        "-o",
        "/work/kaiju_taxnames/kaiju_taxon_names.tsv",
        "-p",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "kaiju_add_taxon_names" / "kaiju_taxon_names.tsv",
    ]


def test_kaiju2krona_renders_krona_import_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("kaiju2krona")
    info = shared_builtin_registry().object_info()["kaiju2krona"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["krona_import_tsv"]
    assert info["citation_dois"] == ["10.1038/ncomms11257"]
    assert info["citation_text"] == "Fast and sensitive taxonomic classification for metagenomics with Kaiju."
    assert info["input"]["required"]["kaiju_table"][0] == "TSV"
    assert info["input"]["required"]["reference_database"][0] == "DIRECTORY"
    assert info["input"]["optional"]["include_unclassified"][1]["default"] is False
    assert info["input"]["optional"]["selected_ranks"][1]["default"] == []

    assert node_class.render_command(
        {
            "kaiju_table": "kaiju.out",
            "reference_database": "/db/kaiju/nr",
            "include_unclassified": True,
            "selected_ranks": ["superkingdom", "phylum", "genus"],
            "output": "/work/kaiju2krona",
        }
    ) == [
        "kaiju2krona",
        "-t",
        "/db/kaiju/nr/nodes.dmp",
        "-n",
        "/db/kaiju/nr/names.dmp",
        "-i",
        "kaiju.out",
        "-o",
        "/work/kaiju2krona/kaiju_krona.tsv",
        "-u",
        "-l",
        "superkingdom,phylum,genus",
    ]

    assert node_class.render_command(
        {
            "kaiju_table": "kaiju_taxnames.out",
            "reference_database": "/db/kaiju/refseq",
            "include_unclassified": False,
            "selected_ranks": [],
            "output": "/work/kaiju2krona",
        }
    ) == [
        "kaiju2krona",
        "-t",
        "/db/kaiju/refseq/nodes.dmp",
        "-n",
        "/db/kaiju/refseq/names.dmp",
        "-i",
        "kaiju_taxnames.out",
        "-o",
        "/work/kaiju2krona/kaiju_krona.tsv",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "kaiju2krona" / "kaiju_krona.tsv",
    ]


def test_kaiju_merge_outputs_renders_sorted_merge_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("kaiju_merge_outputs")
    info = shared_builtin_registry().object_info()["kaiju_merge_outputs"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["merged_classification"]
    assert info["citation_dois"] == ["10.1038/ncomms11257"]
    assert info["citation_text"] == "Fast and sensitive taxonomic classification for metagenomics with Kaiju."
    assert info["input"]["required"]["kaiju_table"][0] == "TSV"
    assert info["input"]["required"]["kraken_table"][0] == "TSV"
    assert info["input"]["optional"]["reference_database"][0] == "DIRECTORY"
    assert info["input"]["optional"]["conflict_mode"][1]["default"] == "lca"
    assert info["input"]["optional"]["conflict_mode"][1]["options"] == ["1", "2", "lca", "lowest"]
    assert info["input"]["optional"]["use_score"][1]["default"] is False

    assert node_class.render_command(
        {
            "kaiju_table": "kaiju calls.tsv",
            "kraken_table": "kraken.out",
            "reference_database": "/db/kaiju/nr",
            "conflict_mode": "lca",
            "use_score": True,
            "output": "/work/kaiju_merge",
        }
    ) == (
        "sort -k2,2 'kaiju calls.tsv' > kaiju.out.sort && "
        "sort -k2,2 kraken.out > kraken.out.sort && "
        "kaiju-mergeOutputs -i kaiju.out.sort -j kraken.out.sort "
        "-o /work/kaiju_merge/kaiju_merged_outputs.tsv -c lca "
        "-t /db/kaiju/nr/nodes.dmp -s -v"
    )

    assert node_class.render_command(
        {
            "kaiju_table": "kaiju.out",
            "kraken_table": "other.tsv",
            "conflict_mode": "1",
            "use_score": False,
            "output": "/work/kaiju_merge",
        }
    ) == (
        "sort -k2,2 kaiju.out > kaiju.out.sort && "
        "sort -k2,2 other.tsv > kraken.out.sort && "
        "kaiju-mergeOutputs -i kaiju.out.sort -j kraken.out.sort "
        "-o /work/kaiju_merge/kaiju_merged_outputs.tsv -c 1 -v"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "kaiju_merge_outputs" / "kaiju_merged_outputs.tsv",
    ]


def test_kaiju2table_renders_summary_table_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("kaiju2table")
    info = shared_builtin_registry().object_info()["kaiju2table"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["summary_table"]
    assert info["citation_dois"] == ["10.1038/ncomms11257"]
    assert info["citation_text"] == "Fast and sensitive taxonomic classification for metagenomics with Kaiju."
    assert info["input"]["required"]["kaiju_tables"][0] == "TSV"
    assert info["input"]["required"]["reference_database"][0] == "DIRECTORY"
    assert info["input"]["required"]["rank"][1]["options"] == [
        "phylum",
        "class",
        "order",
        "family",
        "genus",
        "species",
    ]
    assert info["input"]["optional"]["tax_path_report"][1]["options"] == ["", "full", "partial"]
    assert info["input"]["optional"]["selected_ranks"][1]["default"] == []

    assert node_class.render_command(
        {
            "kaiju_tables": ["sample A.tsv", "kaiju-taxnames.out"],
            "element_identifiers": ["sample A", "kaiju-taxnames.out"],
            "reference_database": "/db/kaiju/nr",
            "rank": "genus",
            "minimum_percentage": 1.5,
            "minimum_reads": "",
            "expand_viruses": True,
            "exclude_unclassified": True,
            "tax_path_report": "partial",
            "selected_ranks": ["superkingdom", "phylum", "genus"],
            "output": "/work/kaiju2table",
        }
    ) == (
        "ln -sf 'sample A.tsv' sample_A && "
        "ln -sf kaiju-taxnames.out kaiju-taxnames.out && "
        "kaiju2table -t /db/kaiju/nr/nodes.dmp -n /db/kaiju/nr/names.dmp -r genus "
        "-o /work/kaiju2table/kaiju_summary.tsv -m 1.5 -e -u -l superkingdom,phylum,genus "
        "sample_A kaiju-taxnames.out"
    )

    assert node_class.render_command(
        {
            "kaiju_tables": "single.tsv",
            "reference_database": "/db/kaiju/refseq",
            "rank": "species",
            "minimum_percentage": "",
            "minimum_reads": 12,
            "tax_path_report": "full",
            "output": "/work/kaiju2table",
        }
    ) == (
        "ln -sf single.tsv single.tsv && "
        "kaiju2table -t /db/kaiju/refseq/nodes.dmp -n /db/kaiju/refseq/names.dmp -r species "
        "-o /work/kaiju2table/kaiju_summary.tsv -c 12 -p single.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "kaiju2table" / "kaiju_summary.tsv",
    ]


@pytest.mark.parametrize(
    ("percentage", "reads", "accepted"),
    [
        (1.0, 5, False),
        (0.01, 1, False),
        (0, 5, True),
        (0.0, 5, True),
        (1.0, None, True),
        ("", 5, True),
        ("", "", True),
        (None, None, True),
    ],
)
def test_kaiju2table_refuses_its_two_filters_together(percentage: Any, reads: Any, accepted: bool) -> None:
    """kaiju2table.cpp 1.10.1 stops when -m and -c are both above 0; a percentage of 0 is no filter to it."""
    node_class = _node_class("kaiju2table")
    given = {
        "kaiju_tables": ["a.tsv"], "reference_database": "/db", "rank": "phylum",
        "minimum_percentage": percentage, "minimum_reads": reads,
    }
    answer = node_class.VALIDATE_INPUTS(without_empty_numbers(node_class, given))
    if accepted:
        assert answer is True
    else:
        assert answer.startswith("minimum_percentage and minimum_reads cannot be used together")


def test_bracken_est_abundance_exposes_galaxy_metadata_and_doi() -> None:
    info = shared_builtin_registry().object_info()["est_abundance"]

    assert info["display_name"] == "Bracken"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Re-estimate taxonomic abundance from a Kraken report with Bracken."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "Bracken",
        "est_abundance",
        "est_abundance.py",
        "Kraken report",
        "taxonomy abundance",
        "Kraken-style Bracken report",
        "Bayesian abundance",
    ]
    assert info["output"] == ["TSV", "TSV", "TXT"]
    assert info["output_name"] == ["report", "kraken_report", "logfile"]
    assert info["required_executables"] == ["est_abundance.py"]
    assert info["required_conda_packages"] == ["bracken"]
    assert info["documentation_url"] == "https://github.com/jenniferlu717/Bracken"
    assert info["citation_dois"] == ["10.7717/peerj-cs.104"]
    assert info["citation_urls"] == ["https://doi.org/10.7717/peerj-cs.104"]
    assert info["citation_text"] == "Bracken: estimating species abundance in metagenomics data."
    assert info["version"] == "3.1+galaxy0"
    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["required"]["kmer_distr"][0] == "FILE"
    assert info["input"]["optional"]["level"][1]["default"] == "S"
    assert info["input"]["optional"]["level"][1]["options"] == ["S2", "S1", "S", "G", "F", "O", "C", "P", "D"]
    assert info["input"]["optional"]["threshold"][1]["default"] == 10
    assert info["input"]["optional"]["threshold"][1]["min"] == 0
    assert info["input"]["optional"]["out_report"][1]["default"] is False
    assert info["input"]["optional"]["logfile_output"][1]["default"] is False


def test_bracken_est_abundance_renders_default_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("est_abundance")

    assert node_class.render_command(
        {
            "input": "sample kraken report.tsv",
            "kmer_distr": "/db/bracken/database100mers.kmer_distrib",
            "output": "/work/est_abundance",
        }
    ) == (
        "set -o pipefail && est_abundance.py -i 'sample kraken report.tsv' "
        "-k /db/bracken/database100mers.kmer_distrib -l S -t 10 "
        "-o /work/est_abundance/report.tsv --out-report /work/est_abundance/kraken_report.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "est_abundance" / "report.tsv",
    ]


def test_bracken_est_abundance_renders_optional_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("est_abundance")

    assert node_class.render_command(
        {
            "input": "kraken.report",
            "kmer_distr": "/db/bracken/kmer distribution.txt",
            "level": "G",
            "threshold": 4,
            "out_report": True,
            "logfile_output": True,
            "output": "/work/est_abundance",
        }
    ) == (
        "set -o pipefail && est_abundance.py -i kraken.report "
        "-k '/db/bracken/kmer distribution.txt' -l G -t 4 "
        "-o /work/est_abundance/report.tsv --out-report /work/est_abundance/kraken_report.tsv "
        "| tee /work/est_abundance/logfile.txt"
    )
    assert node_class.PLAN_OUTPUTS({"out_report": True, "logfile_output": True}, tmp_path) == [
        tmp_path / "est_abundance" / "report.tsv",
        tmp_path / "est_abundance" / "kraken_report.tsv",
        tmp_path / "est_abundance" / "logfile.txt",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "kraken.report"}) == "kmer_distr is required"
    assert node_class.VALIDATE_INPUTS({"input": "kraken.report", "kmer_distr": "kmers.txt", "level": "X"}) == (
        "level must be one of: S2, S1, S, G, F, O, C, P, D"
    )
    assert node_class.VALIDATE_INPUTS({"input": "kraken.report", "kmer_distr": "kmers.txt", "threshold": "bad"}) == (
        "threshold must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"input": "kraken.report", "kmer_distr": "kmers.txt", "threshold": -1}) == (
        "threshold must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"input": "kraken.report", "kmer_distr": "kmers.txt"}) is True


def test_magicblast_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["magicblast"]

    assert info["display_name"] == "Magic-BLAST"
    assert info["category"] == "alignment"
    assert info["description"] == "Map large RNA or DNA sequencing reads against a whole genome or transcriptome."
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "Magic-BLAST" in info["search_aliases"]
    assert "RNA-seq aligner" in info["search_aliases"]
    assert info["output"] == ["BAM", "FILE"]
    assert info["output_name"] == ["output", "output_unaligned"]
    assert info["required_executables"] == ["magicblast", "samtools", "gunzip"]
    assert info["required_conda_packages"] == ["magicblast", "samtools"]
    assert info["documentation_url"] == "https://ncbi.github.io/magicblast/"
    assert info["citation_dois"] == ["10.1186/s12859-019-2996-x"]
    assert info["citation_urls"] == ["https://doi.org/10.1186/s12859-019-2996-x"]
    assert "accurate RNA-seq aligner for long and short reads" in info["citation_text"]
    assert info["version"] == "1.7.0+galaxy2"
    assert info["input"]["required"]["query"][0] == "FASTQ"
    assert info["input"]["optional"]["db_opts_selector"][1]["default"] == "histdb"
    assert info["input"]["optional"]["db_opts_selector"][1]["options"] == ["histdb", "db", "file"]
    assert info["input"]["optional"]["word_size"][1]["default"] == 18
    assert info["input"]["optional"]["report_unaligned"][1]["default"] == "yes"
    assert info["input"]["optional"]["outfmt"][1]["default"] == "bam"
    assert info["input"]["optional"]["output_sort"][1]["options"] == ["coordinate", "name", "unsorted"]


def test_magicblast_renders_subject_file_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("magicblast")

    assert node_class.render_command(
        {
            "query": "query1.fasta.gz",
            "query_type": "fasta.gz",
            "db_opts_selector": "file",
            "subject": "subject1.fasta.gz",
            "word_size": 20,
            "gapopen": 1,
            "gapextend": 2,
            "penalty": -3,
            "max_intron_length": 100000,
            "validate_seqs": False,
            "limit_lookup": False,
            "max_db_word_count": 25,
            "lookup_stride": 2,
            "score": 10,
            "max_edit_dist": 4,
            "splice": False,
            "reftype": "transcriptome",
            "report_unaligned": "no",
            "outfmt": "tabular",
            "no_discordant": True,
            "threads": 12,
            "output": "/work/magicblast",
        }
    ) == (
        "magicblast -num_threads ${GALAXY_SLOTS:-12} -query <(gunzip -c query1.fasta.gz) "
        "-subject <(gunzip -c subject1.fasta.gz) -word_size 20 -gapopen 1 -gapextend 2 -penalty -3 "
        "-max_intron_length 100000 -validate_seqs false -limit_lookup false -max_db_word_count 25 "
        "-lookup_stride 2 -score 10 -max_edit_dist 4 -splice false -reftype transcriptome "
        "-no_unaligned -no_discordant -out /work/magicblast/output.tabular -outfmt tabular"
    )
    assert node_class.PLAN_OUTPUTS({"outfmt": "tabular"}, tmp_path) == [
        tmp_path / "magicblast" / "output.tabular",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "query is required"
    assert node_class.VALIDATE_INPUTS({"query": "reads.fq", "db_opts_selector": "file"}) == (
        "subject is required when db_opts_selector is file"
    )
    assert node_class.VALIDATE_INPUTS({"query": "reads.fq", "db_opts_selector": "db"}) == (
        "database is required when db_opts_selector is db"
    )
    assert node_class.VALIDATE_INPUTS({"query": "reads.fq", "db_opts_selector": "bad"}) == (
        "db_opts_selector must be one of: histdb, db, file"
    )
    assert node_class.VALIDATE_INPUTS({"query": "reads.fq", "histdb": "blastdb", "outfmt": "xml"}) == (
        "outfmt must be one of: bam, tabular"
    )
    assert node_class.VALIDATE_INPUTS({"query": "reads.fq", "histdb": "blastdb", "outfmt": "bam"}) is True


def test_magicblast_renders_paired_fastq_bam_and_unaligned_bam_command(tmp_path: Path) -> None:
    node_class = _node_class("magicblast")

    assert node_class.render_command(
        {
            "query": "reads R1.fastq.gz",
            "query_type": "fastqsanger.gz",
            "query_mate": "reads R2.fastq.gz",
            "db_opts_selector": "db",
            "database": "/indexes/phiX174/blastdb",
            "taxids": "10847,10848",
            "score": 5,
            "outfmt": "bam",
            "output_sort": "name",
            "md_tag": True,
            "no_query_id_trim": True,
            "report_unaligned": "yes",
            "report_unaligned_separately": "yes",
            "unaligned_fmt": "bam",
            "unaligned_output_sort": "unsorted",
            "threads": 8,
            "output": "/work/magicblast",
        }
    ) == (
        "magicblast -num_threads ${GALAXY_SLOTS:-8} -query <(gunzip -c 'reads R1.fastq.gz') "
        "-paired -query_mate <(gunzip -c 'reads R2.fastq.gz') -infmt fastq -db /indexes/phiX174/blastdb "
        "-word_size 18 -gapopen 0 -gapextend 4 -penalty -4 -max_intron_length 500000 -validate_seqs true "
        "-limit_lookup true -max_db_word_count 30 -lookup_stride 0 -taxids 10847,10848 "
        "-score 5 -splice true -reftype genome -out_unaligned out_unaligned -unaligned_fmt sam "
        "-md_tag -no_query_id_trim -out output.sam && "
        "samtools sort -n -@${GALAXY_SLOTS:-4} -O bam output.sam > /work/magicblast/output.bam && "
        "samtools view -@${GALAXY_SLOTS:-4} -bS out_unaligned > /work/magicblast/output_unaligned.bam"
    )
    assert node_class.PLAN_OUTPUTS(
        {
            "outfmt": "bam",
            "report_unaligned": "yes",
            "report_unaligned_separately": "yes",
            "unaligned_fmt": "bam",
        },
        tmp_path,
    ) == [
        tmp_path / "magicblast" / "output.bam",
        tmp_path / "magicblast" / "output_unaligned.bam",
    ]


def test_bmtagger_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["bmtagger"]

    assert info["display_name"] == "bmtagger"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Filter contaminant sequences from input FASTA or FASTQ reads."
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "BMTagger" in info["search_aliases"]
    assert "contaminant reads" in info["search_aliases"]
    assert info["output"] == ["FASTQ", "FASTQ"]
    assert info["output_name"] == ["out_single", "out_pair"]
    assert info["required_executables"] == ["bmtagger.sh", "extract_fullseq", "bmtool", "srprism", "makeblastdb", "gunzip"]
    assert info["required_conda_packages"] == ["bmtagger"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/bmtagger"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/galaxyproject/tools-iuc/tree/main/tools/bmtagger"]
    assert "Best Match Tagger for removing human reads from metagenomics datasets" in info["citation_text"]
    assert info["version"] == "3.101+galaxy0"
    assert info["input"]["required"]["reads"][0] == "FASTQ"
    assert info["input"]["optional"]["sequence_type"][1]["default"] == "single"
    assert info["input"]["optional"]["sequence_type"][1]["options"] == ["single", "paired"]
    assert info["input"]["optional"]["host_source"][1]["default"] == "cached"
    assert info["input"]["optional"]["host_source"][1]["options"] == ["cached", "history"]
    assert info["input"]["optional"]["reads_ext"][1]["options"] == [
        "",
        "fasta",
        "fasta.gz",
        "fastqsanger",
        "fastqsanger.gz",
        "fastqillumina",
        "fastqillumina.gz",
    ]


def test_bmtagger_renders_single_history_reference_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("bmtagger")

    assert node_class.render_command(
        {
            "sequence_type": "single",
            "reads": "sample reads.fq.gz",
            "reads_ext": "fastqsanger.gz",
            "host_source": "history",
            "host_sequence": "host genome.fa.gz",
            "host_sequence_ext": "fasta.gz",
            "test": True,
            "output": "/work/bmtagger",
        }
    ) == (
        "set -eo pipefail; gunzip -c 'sample reads.fq.gz' > forward && gunzip -c 'host genome.fa.gz' > "
        "reference.fa && bmtool -d reference.fa -o reference.bitmask -w 10 && srprism mkindex -i reference.fa -o "
        "reference.srprism && makeblastdb -in reference.fa -dbtype nucl && bmtagger.sh -q 1 -1 forward "
        "-b reference.bitmask -x reference.srprism -d reference -o host_ids && extract_fullseq host_ids -remove "
        "-fastq -single forward | gzip -c > /work/bmtagger/out_single.fastq.gz"
    )
    assert node_class.PLAN_OUTPUTS({"sequence_type": "single", "reads_ext": "fastqsanger.gz"}, tmp_path) == [
        tmp_path / "bmtagger" / "out_single.fastq.gz",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "reads is required"
    assert node_class.VALIDATE_INPUTS({"reads": "reads.fq", "sequence_type": "bad"}) == (
        "sequence_type must be one of: single, paired"
    )
    assert node_class.VALIDATE_INPUTS({"reads": "reads.fq", "host_source": "history"}) == (
        "host_sequence is required when host_source is history"
    )
    assert node_class.VALIDATE_INPUTS({"reads": "reads.fq", "host_source": "cached"}) == (
        "reference is required when host_source is cached"
    )


def test_bmtagger_renders_paired_cached_reference_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("bmtagger")

    assert node_class.render_command(
        {
            "sequence_type": "paired",
            "reads": "reads_R1.fq",
            "reads_reverse": "reads R2.fq",
            "reads_ext": "fastqsanger",
            "host_source": "cached",
            "reference": "/indexes/human/hg38",
            "test": True,
            "output": "/work/bmtagger",
        }
    ) == (
        "set -eo pipefail; ln -s reads_R1.fq forward && ln -s 'reads R2.fq' reverse && srprism mkindex -i "
        "/indexes/human/hg38.fa -o reference.srprism && bmtagger.sh -q 1 -1 forward -2 reverse -b "
        "/indexes/human/hg38.bitmask -x reference.srprism -d /indexes/human/hg38 -o host_ids && extract_fullseq "
        "host_ids -remove -fastq -mate1 forward > /work/bmtagger/forward.fastq && extract_fullseq host_ids -remove "
        "-fastq -mate2 reverse > /work/bmtagger/reverse.fastq"
    )
    assert node_class.PLAN_OUTPUTS({"sequence_type": "paired", "reads_ext": "fastqsanger"}, tmp_path) == [
        tmp_path / "bmtagger" / "forward.fastq",
        tmp_path / "bmtagger" / "reverse.fastq",
    ]

    assert node_class.VALIDATE_INPUTS(
        {
            "sequence_type": "paired",
            "reads": "reads_R1.fq",
            "reads_reverse": "reads_R2.fq",
            "host_source": "cached",
            "reference": "/indexes/human/hg38",
        }
    ) is True
    assert node_class.VALIDATE_INPUTS(
        {"sequence_type": "paired", "reads": "reads_R1.fq", "host_source": "cached", "reference": "host"}
    ) == "reads_reverse is required for paired sequence_type"


def test_taxpasta_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["taxpasta"]

    assert info["display_name"] == "Taxpasta"
    assert info["category"] == "taxonomy"
    assert info["description"] == "Standardise and merge taxonomic profiles from common metagenomic profilers."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "taxpasta",
        "taxonomic profile standardisation",
        "taxonomy aggregation",
        "BIOM",
        "Kraken2 report",
        "MetaPhlAn",
        "DIAMOND taxonomy",
    ]
    assert info["version"] == "0.7.0"
    assert info["output"] == ["TSV", "BIOM"]
    assert info["output_name"] == ["tabular_output", "biom_output"]
    assert info["required_executables"] == ["taxpasta"]
    assert info["required_conda_packages"] == ["taxpasta"]
    assert info["documentation_url"] == "https://taxpasta.readthedocs.io/en/latest/"
    assert info["citation_dois"] == ["10.21105/joss.05627"]
    assert info["citation_text"] == "TAXPASTA: TAXonomic Profile Aggregation and STAndardisation."

    assert info["input"]["required"]["action"][1]["options"] == ["standardise", "merge"]
    assert info["input"]["required"]["profiler"][1]["options"] == [
        "bracken",
        "Centrifuge",
        "diamond",
        "ganon",
        "kaiju",
        "kraken2",
        "krakenuniq",
        "megan6",
        "metaphlan",
        "motus",
    ]
    assert info["input"]["required"]["infile"][0] == "TSV"
    assert info["input"]["required"]["infile"][1]["multiple"] is True
    assert info["input"]["required"]["taxonomy"][0] == "DIRECTORY"
    assert info["input"]["optional"]["output_format"][1]["options"] == ["TSV", "BIOM"]
    assert info["input"]["optional"]["wide"][1]["default"] is True
    assert info["input"]["optional"]["wide"][1]["displayOptions"] == {
        "show": {"action": ["merge"], "output_format": ["TSV"]},
    }
    assert info["input"]["optional"]["add_name"][1]["default"] is True
    assert info["input"]["optional"]["add_rank_lineage"][1]["default"] is False


def test_taxpasta_renders_standardise_and_merge_tsv_commands_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("taxpasta")

    assert node_class.render_command(
        {
            "action": "standardise",
            "profiler": "kraken2",
            "infile": "sample report.tsv",
            "taxonomy": "/db/ncbi taxonomy",
            "add_name": True,
            "add_rank": True,
            "add_lineage": True,
            "add_id_lineage": True,
            "add_rank_lineage": True,
            "output": "/work/taxpasta",
        }
    ) == (
        "taxpasta standardise --profiler kraken2 --taxonomy '/db/ncbi taxonomy' "
        "--output-format TSV --output /work/taxpasta/tabular_output.tsv "
        "--add-name --add-rank --add-lineage --add-id-lineage --add-rank-lineage "
        "'sample report.tsv'"
    )

    assert node_class.render_command(
        {
            "action": "merge",
            "profiler": "metaphlan",
            "infile": ["ERR7569997.txt", "ERR7569998.txt"],
            "taxonomy": "/db/taxonomy",
            "output_format": "TSV",
            "wide": False,
            "add_name": True,
            "add_rank": False,
            "add_lineage": False,
            "add_id_lineage": False,
            "add_rank_lineage": False,
            "output": "/work/taxpasta",
        }
    ) == (
        "taxpasta merge --profiler metaphlan --taxonomy /db/taxonomy "
        "--output-format TSV --output /work/taxpasta/tabular_output.tsv --long "
        "--add-name ERR7569997.txt ERR7569998.txt"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "taxpasta" / "tabular_output.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"action": "merge", "output_format": "TSV"}, tmp_path) == [
        tmp_path / "taxpasta" / "tabular_output.tsv",
    ]


def test_taxpasta_renders_merge_biom_command_and_validates_wrapper_inputs(tmp_path: Path) -> None:
    node_class = _node_class("taxpasta")

    assert node_class.render_command(
        {
            "action": "merge",
            "profiler": "kraken2",
            "infile": [
                "2612_pe-ERR5766176-db1.kraken2.report.txt",
                "2611_se-ERR5766174-db1.kraken2.report.txt",
            ],
            "taxonomy": "/db/taxonomy",
            "output_format": "BIOM",
            "add_name": True,
            "add_rank": False,
            "add_lineage": False,
            "add_id_lineage": False,
            "add_rank_lineage": False,
            "output": "/work/taxpasta",
        }
    ) == (
        "taxpasta merge --profiler kraken2 --taxonomy /db/taxonomy "
        "--output-format BIOM --output /work/taxpasta/biom_output.biom "
        "--add-name 2612_pe-ERR5766176-db1.kraken2.report.txt 2611_se-ERR5766174-db1.kraken2.report.txt"
    )

    assert node_class.PLAN_OUTPUTS({"action": "merge", "output_format": "BIOM"}, tmp_path) == [
        tmp_path / "taxpasta" / "biom_output.biom",
    ]
    assert node_class.VALIDATE_INPUTS({"profiler": "kraken2", "taxonomy": "/db/taxonomy"}) == (
        "At least one Taxpasta input report is required"
    )
    assert node_class.VALIDATE_INPUTS({"infile": ["report.tsv"], "taxonomy": "/db/taxonomy"}) == (
        "Taxpasta profiler is required"
    )
    assert node_class.VALIDATE_INPUTS({"infile": ["report.tsv"], "profiler": "kraken2"}) == (
        "NCBI taxonomy directory is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"infile": ["report.tsv"], "profiler": "kraken2", "taxonomy": "/db/taxonomy", "output_format": "JSON"}
    ) == "Unsupported Taxpasta output format: JSON"
    assert node_class.VALIDATE_INPUTS({"infile": ["report.tsv"], "profiler": "kraken2", "taxonomy": "/db/taxonomy"}) is True


def test_merge_metaphlan_tables_renders_join_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("merge_metaphlan_tables")
    info = shared_builtin_registry().object_info()["merge_metaphlan_tables"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["merged_abundance_table"]
    assert info["citation_dois"] == ["10.1038/s41587-023-01688-w"]
    assert info["citation_text"] == "Extending and improving metagenomic taxonomic profiling with uncharacterized species using MetaPhlAn 4."
    assert info["input"]["required"]["abundance_tables"][0] == "TSV"
    assert info["input"]["required"]["abundance_tables"][1]["multiple"] is True
    assert info["input"]["optional"]["element_identifiers"][1]["multiple"] is True
    assert info["input"]["optional"]["gtdb_profiles"][1]["default"] is False

    assert node_class.render_command(
        {
            "abundance_tables": ["Sample A_profile.tsv", "sample-B.txt"],
            "element_identifiers": ["SRS014464-Anterior_nares", "sample B"],
            "output": "/work/merge_metaphlan",
        }
    ) == (
        "ln -s 'Sample A_profile.tsv' SRS014464-Anterior_nares && "
        "ln -s sample-B.txt sample_B && "
        "merge_metaphlan_tables.py SRS014464-Anterior_nares sample_B "
        "> /work/merge_metaphlan/merged_metaphlan_tables.tsv"
    )

    assert node_class.render_command(
        {
            "inputs": ["gtdb1.tsv", "gtdb2.tsv"],
            "gtdb_profiles": True,
            "output": "/work/merge_metaphlan",
        }
    ) == (
        "ln -s gtdb1.tsv gtdb1.tsv && "
        "ln -s gtdb2.tsv gtdb2.tsv && "
        "merge_metaphlan_tables.py --gtdb_profiles gtdb1.tsv gtdb2.tsv "
        "> /work/merge_metaphlan/merged_metaphlan_tables.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "merge_metaphlan_tables" / "merged_metaphlan_tables.tsv",
    ]


def test_extract_metaphlan_database_renders_database_export_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("extract_metaphlan_database")
    info = shared_builtin_registry().object_info()["extract_metaphlan_database"]

    assert info["output"] == ["FASTA", "JSON"]
    assert info["output_name"] == ["marker_sequences", "marker_metadata"]
    assert info["citation_dois"] == ["10.1038/s41587-023-01688-w"]
    assert info["citation_text"] == "Extending and improving metagenomic taxonomic profiling with uncharacterized species using MetaPhlAn 4."
    assert info["input"]["required"]["database_path"][0] == "DIRECTORY"
    assert info["input"]["required"]["database_key"][0] == "STRING"
    assert info["input"]["optional"]["customizemetadata_script"][0] == "FILE"
    assert info["input"]["optional"]["customizemetadata_script"][1]["default"] == "customizemetadata.py"

    default_inputs = {
        "database_path": "/db/metaphlan",
        "database_key": "mpa_vJun23_CHOCOPhlAnSGB_202403",
        "output": "/work/extract_metaphlan_database",
    }
    with pytest.raises(ValueError, match="needs the helper script customizemetadata.py"):
        node_class.render_command(default_inputs)
    helper = _galaxy_helper(tmp_path, "customizemetadata.py") / "customizemetadata.py"
    assert node_class.render_command({**default_inputs, "customizemetadata_script": str(helper)}) == (
        "bowtie2-inspect /db/metaphlan/mpa_vJun23_CHOCOPhlAnSGB_202403 "
        "> /work/extract_metaphlan_database/marker_sequences.fasta && "
        f"python {shlex.quote(str(helper))} transform_pkl_to_json "
        "--pkl /db/metaphlan/mpa_vJun23_CHOCOPhlAnSGB_202403.pkl "
        "--json /work/extract_metaphlan_database/marker_metadata.json"
    )

    assert node_class.render_command(
        {
            "database_path": "/db/metaphlan",
            "database_key": "mpa_vJun23_CHOCOPhlAnSGB_202403",
            "customizemetadata_script": str(helper),
            "output": "/work/extract_metaphlan_database",
        }
    ) == (
        "bowtie2-inspect /db/metaphlan/mpa_vJun23_CHOCOPhlAnSGB_202403 "
        "> /work/extract_metaphlan_database/marker_sequences.fasta && "
        f"python {shlex.quote(str(helper))} transform_pkl_to_json "
        "--pkl /db/metaphlan/mpa_vJun23_CHOCOPhlAnSGB_202403.pkl "
        "--json /work/extract_metaphlan_database/marker_metadata.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "extract_metaphlan_database" / "marker_sequences.fasta",
        tmp_path / "extract_metaphlan_database" / "marker_metadata.json",
    ]


def test_customize_metaphlan_database_renders_add_remove_keep_commands_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("customize_metaphlan_database")
    info = shared_builtin_registry().object_info()["customize_metaphlan_database"]

    assert info["output"] == ["FASTA", "JSON"]
    assert info["output_name"] == ["out_fasta", "out_json"]
    assert info["citation_dois"] == ["10.1038/s41587-023-01688-w"]
    assert info["input"]["required"]["marker_sequences"][0] == "FASTA"
    assert info["input"]["required"]["marker_metadata"][0] == "JSON"
    assert info["input"]["optional"]["operation"][1]["options"] == ["add_marker", "remove_markers", "keep_markers"]
    assert info["input"]["optional"]["genome_lengths"][1]["multiple"] is True
    assert info["input"]["optional"]["customizemetadata_script"][1]["default"] == "customizemetadata.py"

    helper = _galaxy_helper(tmp_path, "customizemetadata.py") / "customizemetadata.py"
    quoted = shlex.quote(str(helper))
    with pytest.raises(ValueError, match="needs the helper script customizemetadata.py"):
        node_class.render_command(
            {
                "marker_sequences": "test-db.fasta",
                "marker_metadata": "test-db.json",
                "operation": "remove_markers",
                "markers": "marker.txt",
                "output": "/work/customize_metaphlan_database",
            }
        )
    assert node_class.render_command(
        {
            "marker_sequences": "test-db-without-one-marker.fasta",
            "marker_metadata": "test-db-without-one-marker.json",
            "operation": "add_marker",
            "new_marker_sequences": "marker_sequence.fasta",
            "marker_name": "13076__A0A2I1PE66__CYJ72_10760",
            "marker_length": 540,
            "genome_lengths": [2411251],
            "genbank_accessions": ["GCA_002847845"],
            "kingdom_names": ["Bacteria"],
            "kingdom_ids": [2],
            "phylum_names": ["Bacilli"],
            "phylum_ids": [1239],
            "class_names": ["Negativicutes"],
            "class_ids": [91061],
            "order_names": ["Lactobacillales"],
            "order_ids": [186826],
            "family_names": ["Aerococcaceae"],
            "family_ids": [186827],
            "genus_names": ["Globicatella"],
            "genus_ids": [13075],
            "species_names": ["Globicatella_sanguinis"],
            "species_ids": [13076],
            "strain_names": ["GCA_002847845"],
            "customizemetadata_script": str(helper),
            "output": "/work/customize_metaphlan_database",
        }
    ) == (
        f"python {quoted} add_marker --in_json test-db-without-one-marker.json "
        "--out_json /work/customize_metaphlan_database/custom_marker_metadata.json "
        "--name 13076__A0A2I1PE66__CYJ72_10760 --m_length 540 "
        "--g_length 2411251 --gca GCA_002847845 --k_name Bacteria --k_id 2 "
        "--p_name Bacilli --p_id 1239 --c_name Negativicutes --c_id 91061 "
        "--o_name Lactobacillales --o_id 186826 --f_name Aerococcaceae --f_id 186827 "
        "--g_name Globicatella --g_id 13075 --s_name Globicatella_sanguinis --s_id 13076 "
        "--t_name GCA_002847845 && "
        "cat test-db-without-one-marker.fasta marker_sequence.fasta "
        "> /work/customize_metaphlan_database/custom_marker_sequences.fasta"
    )

    assert node_class.render_command(
        {
            "marker_sequences": "test-db.fasta",
            "marker_metadata": "test-db.json",
            "operation": "remove_markers",
            "markers": "marker.txt",
            "customizemetadata_script": str(helper),
            "output": "/work/customize_metaphlan_database",
        }
    ) == (
        f"python {quoted} remove_markers --in_json test-db.json --markers marker.txt "
        "--out_json /work/customize_metaphlan_database/custom_marker_metadata.json "
        "--kept_markers kept_markers.txt && "
        "seqtk subseq test-db.fasta kept_markers.txt "
        "> /work/customize_metaphlan_database/custom_marker_sequences.fasta"
    )

    assert node_class.render_command(
        {
            "marker_sequences": "test-db.fasta",
            "marker_metadata": "test-db.json",
            "operation": "keep_markers",
            "markers": "marker.txt",
            "customizemetadata_script": str(helper),
            "output": "/work/customize_metaphlan_database",
        }
    ) == (
        f"python {quoted} keep_markers --in_json test-db.json "
        "--markers marker.txt --out_json /work/customize_metaphlan_database/custom_marker_metadata.json && "
        "seqtk subseq test-db.fasta marker.txt "
        "> /work/customize_metaphlan_database/custom_marker_sequences.fasta"
    )

    assert node_class.VALIDATE_INPUTS(
        {
            "marker_sequences": "test-db.fasta",
            "marker_metadata": "test-db.json",
            "operation": "add_marker",
            "new_marker_sequences": "marker_sequence.fasta",
            "marker_name": "marker",
            "marker_length": 540,
            "genome_lengths": [2411251],
            "genbank_accessions": [],
        }
    ) == "Add-marker taxonomy fields must have the same number of values as genome_lengths"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "customize_metaphlan_database" / "custom_marker_sequences.fasta",
        tmp_path / "customize_metaphlan_database" / "custom_marker_metadata.json",
    ]


def test_recentrifuge_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["recentrifuge"]

    assert info["display_name"] == "Recentrifuge"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Robust comparative analysis and contamination removal for metagenomics."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "Recentrifuge",
        "robust contamination removal",
        "comparative analysis",
        "metagenomics",
        "Centrifuge",
        "Kraken",
        "CLARK",
        "LMAT",
        "generic classifier",
    ]
    assert info["version"] == "1.16.1"
    assert info["output"] == ["HTML_REPORT", "TEXT", "TSV", "TSV", "FILE"]
    assert info["output_name"] == ["html_report", "logfile", "data_table", "stat_table", "xlsx_report"]
    assert info["required_executables"] == ["rcf"]
    assert info["required_conda_packages"] == ["recentrifuge"]
    assert info["documentation_url"] == "https://github.com/khyox/recentrifuge"
    assert info["citation_dois"] == ["10.1371/journal.pcbi.1006967"]
    assert info["citation_urls"] == ["https://doi.org/10.1371/journal.pcbi.1006967"]
    assert info["citation_text"] == "Recentrifuge: Robust comparative analysis and contamination removal for metagenomics."

    assert info["input"]["required"]["input_file"][0] == "TSV"
    assert info["input"]["required"]["input_file"][1]["multiple"] is True
    assert info["input"]["required"]["filetype"][1]["options"] == ["centrifuge", "clark", "generic", "lmat", "kraken"]
    assert info["input"]["required"]["database_name"][0] == "DIRECTORY"
    assert info["input"]["optional"]["format"][1]["displayOptions"] == {"show": {"filetype": ["generic"]}}
    assert info["input"]["optional"]["extra"][1]["default"] == "CSV"
    assert info["input"]["optional"]["extra"][1]["options"] == ["CSV", "DYNOMICS", "FULL", "TSV"]
    assert info["input"]["optional"]["nohtml"][1]["default"] is False
    assert info["input"]["optional"]["no_logfile"][1]["default"] is False
    assert info["input"]["optional"]["scoring"][1]["options"] == [
        "",
        "SHEL",
        "LENGTH",
        "LOGLENGTH",
        "NORMA",
        "LMAT",
        "CLARK_C",
        "CLARK_G",
        "KRAKEN",
        "GENERIC",
    ]
    assert info["input"]["optional"]["summary"][1]["default"] == "ADD"
    assert info["input"]["optional"]["summary"][1]["options"] == ["ADD", "ONLY", "AVOID"]


def test_recentrifuge_renders_kraken_csv_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("recentrifuge")

    assert node_class.render_command(
        {
            "input_file": ["kraken sample.out", "control.kraken"],
            "element_identifiers": ["Tumor sample#1", "negative.control"],
            "filetype": "kraken",
            "database_name": "/db/ncbi_taxonomy",
            "extra": "CSV",
            "output": "/work/recentrifuge",
        }
    ) == (
        "mkdir -p input_dir && "
        "ln -s 'kraken sample.out' 'input_dir/Tumor sample_1.krk' && "
        "ln -s control.kraken input_dir/negative_control.krk && "
        "rcf -n /db/ncbi_taxonomy -k 'input_dir/Tumor sample_1.krk' -k input_dir/negative_control.krk "
        "-e CSV -o /work/recentrifuge/output --scoring KRAKEN "
        "--summary ADD | tee /work/recentrifuge/logfile.txt"
    )

    assert node_class.PLAN_OUTPUTS({"extra": "CSV"}, tmp_path) == [
        tmp_path / "recentrifuge" / "output.rcf.html",
        tmp_path / "recentrifuge" / "logfile.txt",
        tmp_path / "recentrifuge" / "output.rcf.data.csv",
        tmp_path / "recentrifuge" / "output.rcf.stat.csv",
    ]


def test_recentrifuge_renders_centrifuge_tsv_command_and_suppressed_reports(tmp_path: Path) -> None:
    node_class = _node_class("recentrifuge")

    assert node_class.render_command(
        {
            "input_file": ["centrifuge.out", "centrifuge 2.out"],
            "filetype": "centrifuge",
            "database_name": "/db/ncbi_taxonomy",
            "extra": "TSV",
            "nohtml": True,
            "no_logfile": True,
            "scoring": "LENGTH",
            "summary": "ONLY",
            "strain": True,
            "output": "/work/recentrifuge",
        }
    ) == (
        "mkdir -p input_dir && "
        "ln -s centrifuge.out input_dir/centrifuge_out.out && "
        "ln -s 'centrifuge 2.out' 'input_dir/centrifuge 2_out.out' && "
        "rcf -n /db/ncbi_taxonomy -f input_dir/centrifuge_out.out -f 'input_dir/centrifuge 2_out.out' "
        "-e TSV -o /work/recentrifuge/output --nohtml "
        "--scoring LENGTH --summary ONLY --strain > /work/recentrifuge/logfile.txt"
    )

    assert node_class.PLAN_OUTPUTS({"extra": "TSV", "nohtml": True, "no_logfile": True}, tmp_path) == [
        tmp_path / "recentrifuge" / "output.rcf.data.tsv",
        tmp_path / "recentrifuge" / "output.rcf.stat.tsv",
    ]


def test_recentrifuge_renders_generic_full_command_with_advanced_options(tmp_path: Path) -> None:
    node_class = _node_class("recentrifuge")

    assert node_class.render_command(
        {
            "input_file": ["generic calls.tsv"],
            "element_identifiers": ["generic sample.tsv"],
            "filetype": "generic",
            "format": "TYP:csv,TID:1,LEN:3,SCO:6,UNC:0",
            "database_name": "/db/ncbi taxonomy",
            "extra": "FULL",
            "controls": 2,
            "scoring": "NORMA",
            "minscore_value": 5,
            "mintaxa": 3,
            "exclude_taxa_name": "9606,10090",
            "include_taxa_name": "2,2157",
            "ctrlminscore": 7,
            "ctrlmintaxa": 4,
            "summary": "AVOID",
            "takeoutroot": True,
            "nokollapse": True,
            "sequential": True,
            "output": "/work/recentrifuge",
        }
    ) == (
        "mkdir -p input_dir && "
        "ln -s 'generic calls.tsv' 'input_dir/generic sample_tsv' && "
        "rcf -n '/db/ncbi taxonomy' -g 'input_dir/generic sample_tsv' "
        "--format TYP:csv,TID:1,LEN:3,SCO:6,UNC:0 -e FULL -o /work/recentrifuge/output "
        "--controls 2 --scoring NORMA --minscore 5 --mintaxa 3 "
        "--exclude 9606 --exclude 10090 --include 2 --include 2157 "
        "--ctrlminscore 7 --ctrlmintaxa 4 --summary AVOID --takeoutroot "
        "--nokollapse --sequential | tee /work/recentrifuge/logfile.txt"
    )

    assert node_class.PLAN_OUTPUTS({"extra": "FULL", "nohtml": False, "no_logfile": False}, tmp_path) == [
        tmp_path / "recentrifuge" / "output.rcf.html",
        tmp_path / "recentrifuge" / "logfile.txt",
        tmp_path / "recentrifuge" / "output.rcf.xlsx",
    ]
    assert node_class.PLAN_OUTPUTS({"extra": "DYNOMICS", "nohtml": True}, tmp_path) == [
        tmp_path / "recentrifuge" / "logfile.txt",
        tmp_path / "recentrifuge" / "output.rcf.xlsx",
    ]


def test_recentrifuge_validates_required_wrapper_inputs() -> None:
    node_class = _node_class("recentrifuge")

    assert node_class.VALIDATE_INPUTS({"database_name": "/db/ncbi_taxonomy", "filetype": "kraken"}) == (
        "At least one taxonomy input file is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": ["calls.tsv"], "filetype": "kraken"}) == (
        "NCBI taxonomy database is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_file": ["calls.tsv"], "database_name": "/db/ncbi_taxonomy", "filetype": "generic"}
    ) == "Generic input mode requires a format string"
    assert (
        node_class.VALIDATE_INPUTS(
            {"input_file": ["calls.tsv"], "database_name": "/db/ncbi_taxonomy", "filetype": "kraken"}
        )
        is True
    )


def test_centrifuge_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["centrifuge"]

    assert info["display_name"] == "Centrifuge"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Read-based metagenome characterization with Centrifuge."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "Centrifuge",
        "metagenomic classification",
        "taxonomic classification",
        "read-based metagenomics",
        "FM index",
    ]
    assert info["version"] == "1.0.4_beta"
    assert info["output"] == ["TSV", "SAM", "TSV"]
    assert info["output_name"] == ["tabular_output", "sam_output", "report"]
    assert info["required_executables"] == ["centrifuge"]
    assert info["required_conda_packages"] == ["centrifuge"]
    assert info["documentation_url"] == "https://ccb.jhu.edu/software/centrifuge/"
    assert info["citation_dois"] == ["10.1101/gr.210641.116"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.210641.116"]
    assert info["citation_text"] == "Centrifuge: rapid and sensitive classification of metagenomic sequences."

    assert info["input"]["required"]["db"][0] == "DIRECTORY"
    assert info["input"]["required"]["db"][1]["description"] == "Centrifuge index filename prefix or database directory"
    assert info["input"]["optional"]["unpaired_reads"][0] == "FASTQ"
    assert info["input"]["optional"]["unpaired_reads"][1]["multiple"] is True
    assert info["input"]["optional"]["paired_reads"][0] == "FASTQ_LIST"
    assert info["input"]["optional"]["paired_reads"][1]["multiple"] is True
    assert info["input"]["optional"]["sra"][0] == "STRING"
    assert info["input"]["optional"]["out_fmt"][1]["default"] == "tab"
    assert info["input"]["optional"]["out_fmt"][1]["options"] == ["tab", "sam"]
    assert (
        info["input"]["optional"]["tab_fmt_cols"][1]["default"]
        == "readID,seqID,taxID,score,2ndBestScore,hitLength,queryLength,numMatches"
    )
    assert info["input"]["optional"]["min_hitlen"][1]["default"] == 22
    assert info["input"]["optional"]["min_hitlen"][1]["min"] == 16
    assert info["input"]["optional"]["host_taxids"][1]["advanced"] is True
    assert info["input"]["optional"]["exclude_taxids"][1]["advanced"] is True


def test_centrifuge_renders_unpaired_tab_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("centrifuge")

    assert node_class.render_command(
        {
            "db": "/indexes/p_compressed+h+v",
            "unpaired_reads": ["sample A.fq", "sample_B.fastq"],
            "skip": 3,
            "upto": 6,
            "trim5": 10,
            "trim3": 5,
            "ignore_quals": True,
            "norc": True,
            "seed": 123,
            "min_hitlen": 83,
            "min_totallen": 100,
            "host_taxids": "9606,10090",
            "exclude_taxids": "9913",
            "threads": 8,
            "output": "/work/centrifuge",
        }
    ) == (
        "centrifuge --out-fmt tab --tab-fmt-cols "
        "readID,seqID,taxID,score,2ndBestScore,hitLength,queryLength,numMatches "
        "--threads 8 --skip 3 --upto 6 --trim5 10 --trim3 5 --ignore-quals --norc --seed 123 "
        "--min-hitlen 83 --min-totallen 100 --host-taxids 9606,10090 --exclude-taxids 9913 "
        "-x /indexes/p_compressed+h+v -U 'sample A.fq' -U sample_B.fastq "
        "-S /work/centrifuge/centrifuge_output.tsv --report-file /work/centrifuge/centrifuge_report.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "centrifuge" / "centrifuge_output.tsv",
        tmp_path / "centrifuge" / "centrifuge_report.tsv",
    ]


def test_centrifuge_renders_paired_sam_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("centrifuge")

    assert node_class.render_command(
        {
            "db": "/indexes/bacteria",
            "paired_reads": [
                {"forward": "reads R1.fq", "reverse": "reads R2.fq"},
                ("lane2_R1.fq", "lane2_R2.fq"),
            ],
            "out_fmt": "sam",
            "tab_fmt_cols": "readID,taxID,score",
            "nofw": True,
            "non_deterministic": True,
            "threads": 4,
            "output": "/work/centrifuge",
        }
    ) == (
        "centrifuge --out-fmt sam --threads 4 "
        "--nofw --non-deterministic --min-hitlen 22 -x /indexes/bacteria "
        "-1 'reads R1.fq' -2 'reads R2.fq' -1 lane2_R1.fq -2 lane2_R2.fq "
        "-S /work/centrifuge/centrifuge_output.sam --report-file /work/centrifuge/centrifuge_report.tsv"
    )

    assert node_class.PLAN_OUTPUTS({"out_fmt": "sam"}, tmp_path) == [
        tmp_path / "centrifuge" / "centrifuge_output.sam",
        tmp_path / "centrifuge" / "centrifuge_report.tsv",
    ]


def test_centrifuge_refuses_sra_and_validates_wrapper_inputs(tmp_path: Path) -> None:
    node_class = _node_class("centrifuge")

    assert node_class.VALIDATE_INPUTS({"unpaired_reads": ["sample.fq"]}) == "Centrifuge database is required"
    assert node_class.VALIDATE_INPUTS({"db": "/indexes/refseq"}) == (
        "At least one unpaired read or paired read collection is required"
    )
    assert node_class.VALIDATE_INPUTS({"db": "/indexes/refseq", "unpaired_reads": ["sample.fq"], "norc": True, "nofw": True}) == (
        "Centrifuge cannot disable both forward and reverse-complement mapping"
    )
    assert node_class.VALIDATE_INPUTS({"db": "/indexes/refseq", "unpaired_reads": ["sample.fq"], "min_hitlen": 15}) == (
        "Minimum hit length must be at least 16"
    )
    assert node_class.VALIDATE_INPUTS(
        {"db": "/indexes/refseq", "unpaired_reads": ["sample.fq"], "tab_fmt_cols": "FooBar"}
    ) == "Unsupported Centrifuge tabular output column: FooBar"
    assert "SRA Download" in node_class.VALIDATE_INPUTS({"db": "/indexes/refseq", "sra": "SRR353653,SRR353654"})
    assert node_class.VALIDATE_INPUTS({"db": "/indexes/refseq", "unpaired_reads": ["sample.fq"]}) is True

    assert node_class.PLAN_OUTPUTS({"out_fmt": "tab"}, tmp_path) == [
        tmp_path / "centrifuge" / "centrifuge_output.tsv",
        tmp_path / "centrifuge" / "centrifuge_report.tsv",
    ]


def test_taxonkit_name2taxid_renders_taxonomy_setup_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("taxonkit_name2taxid")
    info = shared_builtin_registry().object_info()["taxonkit_name2taxid"]

    assert info["display_name"] == "Name2taxid"
    assert info["description"] == "Convert NCBI taxon names in a tabular column to taxids with TaxonKit."
    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["required"]["name_field"][0] == "INT"
    assert info["input"]["required"]["data_source"][1]["options"] == ["cached", "history"]
    assert info["input"]["optional"]["sci_name"][1]["default"] is False
    assert info["input"]["optional"]["show_rank"][1]["default"] is False
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert "10.1016/j.jgg.2021.03.006" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input": "names table.tsv",
            "name_field": 2,
            "data_source": "history",
            "taxdump": "taxdump.tar.gz",
            "sci_name": True,
            "show_rank": True,
            "output": "/work/name2taxid",
        }
    ) == (
        "mkdir -p /work/name2taxid .taxonkit && ln -s taxdump.tar.gz taxdump.tar.gz && "
        "tar -xf taxdump.tar.gz -C . && taxonkit name2taxid --data-dir . --name-field 2 "
        "--sci-name --show-rank 'names table.tsv' > /work/name2taxid/names2taxid.tsv"
    )
    assert node_class.render_command(
        {
            "input": "names.tsv",
            "name_field": 1,
            "data_source": "cached",
            "taxonomy_dir": "/ref/ncbi_taxonomy",
            "output": "/work/name2taxid",
        }
    ) == (
        "mkdir -p /work/name2taxid .taxonkit && ln -s /ref/ncbi_taxonomy/names.dmp names.dmp && "
        "ln -s /ref/ncbi_taxonomy/merged.dmp merged.dmp && ln -s /ref/ncbi_taxonomy/nodes.dmp nodes.dmp && "
        "ln -s /ref/ncbi_taxonomy/delnodes.dmp delnodes.dmp && taxonkit name2taxid --data-dir . "
        "--name-field 1 names.tsv > /work/name2taxid/names2taxid.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "taxonkit_name2taxid" / "names2taxid.tsv"]
    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "names.tsv"}) == "name_field is required"
    assert node_class.VALIDATE_INPUTS({"input": "names.tsv", "name_field": 0}) == "name_field must be >= 1"
    assert node_class.VALIDATE_INPUTS({"input": "names.tsv", "name_field": 1, "data_source": "history"}) == (
        "taxdump is required when data_source is history"
    )
    assert node_class.VALIDATE_INPUTS({"input": "names.tsv", "name_field": 1, "data_source": "cached"}) == (
        "taxonomy_dir is required when data_source is cached"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input": "names.tsv", "name_field": 1, "data_source": "cached", "taxonomy_dir": "/ref/taxonomy"}
    ) is True


def test_taxonkit_profile2cami_renders_conversion_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("taxonkit_profile2cami")
    info = shared_builtin_registry().object_info()["taxonkit_profile2cami"]

    assert info["display_name"] == "Profile2CAMI"
    assert info["description"] == "Convert metagenomic taxonomic profile tables to CAMI format with TaxonKit."
    assert info["input"]["required"]["input_file"][0] == "TSV"
    assert info["input"]["required"]["taxonomy"][0] == "DIRECTORY"
    assert info["input"]["optional"]["abundance_field"][1]["default"] == 2
    assert info["input"]["optional"]["taxid_field"][1]["default"] == 1
    assert info["input"]["optional"]["ranks"][1]["multiple"] is True
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["cami_output"]
    assert "10.1016/j.jgg.2021.03.006" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input_file": "abundance.tsv",
            "taxonomy": "/ref/ncbi_taxonomy",
            "output": "/work/profile2cami",
        }
    ) == (
        "taxonkit profile2cami --data-dir /ref/ncbi_taxonomy --abundance-field 2 --taxid-field 1 "
        "abundance.tsv > /work/profile2cami/cami_profile.tsv"
    )
    assert node_class.render_command(
        {
            "input_file": "profile table.tsv",
            "taxonomy": "/ref/ncbi taxonomy",
            "abundance_field": 4,
            "taxid_field": 2,
            "percentage": True,
            "recompute_abd": True,
            "keep_zero": True,
            "no_sum_up": True,
            "sample_id": "sample A",
            "taxonomy_id": "NCBI 2024",
            "ranks": ["superkingdom", "phylum", "species"],
            "output": "/work/profile2cami",
        }
    ) == (
        "taxonkit profile2cami --data-dir '/ref/ncbi taxonomy' --abundance-field 4 --taxid-field 2 "
        "-p -R -0 -S -s 'sample A' -t 'NCBI 2024' --show-rank superkingdom,phylum,species "
        "'profile table.tsv' > /work/profile2cami/cami_profile.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "taxonkit_profile2cami" / "cami_profile.tsv"]
    assert node_class.VALIDATE_INPUTS({}) == "input_file is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "profile.tsv"}) == "taxonomy is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "profile.tsv", "taxonomy": "/ref/taxonomy", "abundance_field": 0}) == (
        "abundance_field must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "profile.tsv", "taxonomy": "/ref/taxonomy", "taxid_field": "x"}) == (
        "taxid_field must be an integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "profile.tsv", "taxonomy": "/ref/taxonomy", "ranks": ["species", "bad_rank"]}
    ) == "ranks contains unsupported values: bad_rank"
    assert node_class.VALIDATE_INPUTS({"input_file": "profile.tsv", "taxonomy": "/ref/taxonomy"}) is True


def test_gtdbtk_classify_wf_renders_classification_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("gtdbtk_classify_wf")

    assert node_class.render_command(
        {
            "input": ["G1.fna.gz", "G2.fna.gz"],
            "extension": "fna.gz",
            "gtdbtk_data_path": "/db/gtdbtk",
            "threads": 8,
            "min_perc_aa": 15,
            "force": True,
            "min_af": 0.7,
            "full_tree": True,
            "skip_ani_screen": True,
            "output_process_log": True,
            "output": "/work/gtdbtk",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/gtdbtk/input_dir",
        "/work/gtdbtk/output_dir",
        "&&",
        "ln",
        "-sf",
        "G1.fna.gz",
        "/work/gtdbtk/input_dir/G1.fna.gz",
        "&&",
        "ln",
        "-sf",
        "G2.fna.gz",
        "/work/gtdbtk/input_dir/G2.fna.gz",
        "&&",
        "printf",
        "%s\\t%s\\n",
        "/work/gtdbtk/input_dir/G1.fna.gz",
        "G1",
        "/work/gtdbtk/input_dir/G2.fna.gz",
        "G2",
        ">",
        "/work/gtdbtk/batchfile.tsv",
        "&&",
        "export",
        "GTDBTK_DATA_PATH=/db/gtdbtk",
        "&&",
        "gtdbtk",
        "classify_wf",
        "--batchfile",
        "/work/gtdbtk/batchfile.tsv",
        "--out_dir",
        "/work/gtdbtk/output_dir",
        "--cpus",
        "8",
        "--min_perc_aa",
        "15",
        "--force",
        "--min_af",
        "0.7",
        "--full_tree",
        "&&",
        "cat",
        "/work/gtdbtk/output_dir/gtdbtk.warnings.log",
        "/work/gtdbtk/output_dir/gtdbtk.log",
        ">",
        "/work/gtdbtk/process.log",
    ]

    assert node_class.PLAN_OUTPUTS({"output_process_log": True}, tmp_path) == [
        tmp_path / "gtdbtk_classify_wf" / "output_dir" / "align",
        tmp_path / "gtdbtk_classify_wf" / "output_dir" / "identify",
        tmp_path / "gtdbtk_classify_wf" / "output_dir" / "classify",
        tmp_path / "gtdbtk_classify_wf" / "output_dir",
        tmp_path / "gtdbtk_classify_wf" / "process.log",
    ]


def test_gtdbtk_classify_wf_does_not_ask_for_folders_the_ani_screen_skips(tmp_path: Path) -> None:
    node_class = _node_class("gtdbtk_classify_wf")
    planned = node_class.PLAN_OUTPUTS({"output_process_log": True}, tmp_path)

    required = node_class.REQUIRED_OUTPUT_PATHS({"output_process_log": True}, planned)

    assert [path.name for path in required] == ["classify", "output_dir", "process.log"]


def test_recentrifuge_scores_take_fractions_and_have_no_default() -> None:
    optional = _node_class("recentrifuge").INPUT_TYPES()["optional"]

    for name in ("minscore_value", "ctrlminscore"):
        assert optional[name][0] == "FLOAT"
        assert "default" not in optional[name][1]
    for name in ("mintaxa", "ctrlmintaxa"):
        assert "default" not in optional[name][1]
