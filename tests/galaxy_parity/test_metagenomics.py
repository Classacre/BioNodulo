from __future__ import annotations

import asyncio
from pathlib import Path

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_das_tool_exposes_galaxy_aligned_outputs() -> None:
    info = shared_builtin_registry().object_info()["das_tool"]

    assert info["output"] == ["TSV", "TSV", "TEXT", "TSV", "FASTA_LIST", "FASTA", "FASTA"]
    assert info["output_name"] == [
        "summary",
        "contigs2bin",
        "log",
        "eval",
        "bins",
        "unbinned_contigs",
        "proteins",
    ]


def test_das_tool_renders_command_with_proteins_and_binning_labels(tmp_path: Path) -> None:
    node_class = _node_class("das_tool")

    assert node_class.render_command(
        {
            "contigs": "assembly.fasta",
            "bins": ["metabat.tabular", "MaxBin bins.tsv"],
            "labels": ["", "max bin!"],
            "proteins": "predicted proteins.faa",
            "search_engine": "blastp",
            "score_threshold": 0.6,
            "duplicate_penalty": 0.7,
            "megabin_penalty": 0.2,
            "max_iter_post_threshold": 12,
            "write_bin_evals": True,
            "write_bins": "",
            "write_unbinned": True,
            "debug": True,
            "threads": 8,
            "output": "/work/das_tool",
        }
    ) == [
        "ln",
        "-sf",
        "predicted proteins.faa",
        "/work/das_tool/proteins",
        "&&",
        "DAS_Tool",
        "--contigs",
        "assembly.fasta",
        "--outputbasename",
        "/work/das_tool/outputs",
        "--bins",
        "metabat.tabular,MaxBin bins.tsv",
        "--labels",
        "metabat.tabular,max_bin_",
        "--search_engine",
        "blastp",
        "--proteins",
        "/work/das_tool/proteins",
        "--score_threshold",
        "0.6",
        "--duplicate_penalty",
        "0.7",
        "--megabin_penalty",
        "0.2",
        "--max_iter_post_threshold",
        "12",
        "--write_bin_evals",
        "--debug",
        "--threads",
        "8",
    ]
    assert node_class.PLAN_OUTPUTS({"write_bin_evals": True, "write_bins": ""}, tmp_path) == [
        tmp_path / "das_tool" / "outputs_DASTool_summary.tsv",
        tmp_path / "das_tool" / "outputs_DASTool_contig2bin.tsv",
        tmp_path / "das_tool" / "outputs_DASTool.log",
        tmp_path / "das_tool" / "outputs_allBins.eval",
    ]


def test_das_tool_plans_optional_bins_unbinned_and_proteins_outputs(tmp_path: Path) -> None:
    node_class = _node_class("das_tool")

    assert node_class.render_command(
        {
            "contigs": "assembly.fasta",
            "binning": [
                {"bins": "metabat.tabular", "labels": "metabat"},
                {"bins": "concoct table.tsv", "labels": "concoct"},
            ],
            "search_engine": "diamond",
            "score_threshold": 0.5,
            "duplicate_penalty": 0.6,
            "megabin_penalty": 0.5,
            "max_iter_post_threshold": 10,
            "output_proteins": True,
            "write_bins": "--write_bins",
            "write_unbinned": True,
            "threads": 4,
            "output": "/work/das_tool",
        }
    ) == [
        "DAS_Tool",
        "--contigs",
        "assembly.fasta",
        "--outputbasename",
        "/work/das_tool/outputs",
        "--bins",
        "metabat.tabular,concoct table.tsv",
        "--labels",
        "metabat,concoct",
        "--search_engine",
        "diamond",
        "--score_threshold",
        "0.5",
        "--duplicate_penalty",
        "0.6",
        "--megabin_penalty",
        "0.5",
        "--max_iter_post_threshold",
        "10",
        "--write_bins",
        "--write_unbinned",
        "--threads",
        "4",
    ]
    assert node_class.PLAN_OUTPUTS(
        {"output_proteins": True, "write_bins": "--write_bins", "write_unbinned": True},
        tmp_path,
    ) == [
        tmp_path / "das_tool" / "outputs_DASTool_summary.tsv",
        tmp_path / "das_tool" / "outputs_DASTool_contig2bin.tsv",
        tmp_path / "das_tool" / "outputs_DASTool.log",
        tmp_path / "das_tool" / "outputs_DASTool_bins",
        tmp_path / "das_tool" / "outputs_DASTool_bins" / "unbinned.fa",
        tmp_path / "das_tool" / "outputs_proteins.faa",
    ]


def test_fasta_to_contig2bin_exposes_single_tabular_output() -> None:
    info = shared_builtin_registry().object_info()["fasta_to_contig2bin"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["contigs2bin"]


def test_fasta_to_contig2bin_renders_galaxy_helper_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("fasta_to_contig2bin")

    assert node_class.render_command(
        {
            "inputs": ["maxbin2.001.fa", "bin set/002.fa"],
            "element_identifiers": ["001", "bin/set 002"],
            "output": "/work/fasta_to_contig2bin",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/fasta_to_contig2bin/inputs",
        "&&",
        "ln",
        "-sf",
        "maxbin2.001.fa",
        "/work/fasta_to_contig2bin/inputs/001.fasta",
        "&&",
        "ln",
        "-sf",
        "bin set/002.fa",
        "/work/fasta_to_contig2bin/inputs/bin_set_002.fasta",
        "&&",
        "Fasta_to_Contig2Bin.sh",
        "--extension",
        "fasta",
        "--input_folder",
        "/work/fasta_to_contig2bin/inputs",
        ">",
        "/work/fasta_to_contig2bin/contigs2bin.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "fasta_to_contig2bin" / "contigs2bin.tsv",
    ]


def test_eukrep_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["eukrep"]

    assert node_info["display_name"] == "EukRep"
    assert node_info["category"] == "metagenomics"
    assert node_info["description"].startswith("Classify eukaryotic and prokaryotic")
    assert node_info["output"] == ["FASTA", "FASTA", "STATS_FILE", "STATS_FILE"]
    assert node_info["output_name"] == [
        "eukaryote_sequences",
        "prokaryote_sequences",
        "eukaryote_names",
        "prokaryote_names",
    ]
    assert node_info["required_executables"] == ["EukRep"]
    assert node_info["required_conda_packages"] == ["eukrep", "setuptools"]
    assert node_info["documentation_url"] == "https://github.com/patrickwest/EukRep"
    assert node_info["citation_dois"] == ["10.1101/gr.228429.117"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1101/gr.228429.117"]
    assert "Genome-reconstruction for eukaryotes" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "metagenomic eukaryotes" in node_info["search_aliases"]


def test_eukrep_renders_fasta_and_names_commands_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("eukrep")

    assert node_class.render_command(
        {
            "input": "metagenome scaffolds.fa.gz",
            "min": 5000,
            "kmer_len": 4,
            "prokarya": True,
            "seq_names": False,
            "stringency": "strict",
            "tie": "skip",
            "output": "/work/eukrep",
        }
    ) == (
        "gunzip -c 'metagenome scaffolds.fa.gz' > input.fa && "
        "EukRep -i input.fa -o /work/eukrep/output.fa --min 5000 --kmer_len 4 "
        "--prokarya /work/eukrep/output_prokarya.fa -m strict --tie skip"
    )
    assert node_class.PLAN_OUTPUTS({"prokarya": True, "seq_names": False}, tmp_path) == [
        tmp_path / "eukrep" / "output.fa",
        tmp_path / "eukrep" / "output_prokarya.fa",
    ]
    assert node_class.render_command(
        {
            "input": "contigs.fasta",
            "min": 3000,
            "kmer_len": 5,
            "prokarya": True,
            "seq_names": True,
            "stringency": "balanced",
            "tie": "euk",
            "output": "/work/eukrep",
        }
    ) == (
        "ln -s contigs.fasta input.fasta && "
        "EukRep -i input.fasta -o /work/eukrep/eukaryote_names.txt --min 3000 --kmer_len 5 "
        "--prokarya /work/eukrep/prokaryote_names.txt --seq_names -m balanced --tie euk"
    )
    assert node_class.PLAN_OUTPUTS({"prokarya": True, "seq_names": True}, tmp_path) == [
        tmp_path / "eukrep" / "eukaryote_names.txt",
        tmp_path / "eukrep" / "prokaryote_names.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"prokarya": False, "seq_names": True}, tmp_path) == [
        tmp_path / "eukrep" / "eukaryote_names.txt",
    ]
    assert node_class.VALIDATE_INPUTS({"input": ""}) == "input FASTA is required"
    assert node_class.VALIDATE_INPUTS({"input": "contigs.fa", "kmer_len": 2}) == "kmer_len must be between 3 and 6"
    assert node_class.VALIDATE_INPUTS({"input": "contigs.fa", "min": -1}) == (
        "min -1 does not work: EukRep cuts sequences into pieces of 5000 bases, use between 1 and 5000"
    )
    assert node_class.VALIDATE_INPUTS({"input": "contigs.fa", "stringency": "bad"}) == (
        "stringency must be one of: strict, balanced, lenient"
    )
    assert node_class.VALIDATE_INPUTS({"input": "contigs.fa", "tie": "bad"}) == "tie must be one of: euk, prok, rand, skip"
    assert node_class.VALIDATE_INPUTS({"input": "contigs.fa", "kmer_len": 5, "min": 1}) is True


def test_nonpareil_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["nonpareil"]

    assert node_info["display_name"] == "Nonpareil"
    assert node_info["category"] == "metagenomics"
    assert node_info["description"].startswith("Estimate metagenomic coverage")
    assert node_info["output"] == ["TSV", "TSV", "STATS_FILE", "JSON", "TSV"]
    assert node_info["output_name"] == [
        "summary",
        "all_data_output",
        "log",
        "json_output",
        "mating_vector_output",
    ]
    assert node_info["required_executables"] == ["nonpareil", "NonpareilCurves.R"]
    assert node_info["required_conda_packages"] == ["nonpareil"]
    assert node_info["documentation_url"] == "https://nonpareil.readthedocs.io/"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btt584"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btt584"]
    assert "redundancy-based approach" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "metagenomic coverage" in node_info["search_aliases"]


def test_nonpareil_renders_coverage_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("nonpareil")

    assert node_class.render_command(
        {
            "input": "reads sample.fasta",
            "input_format": "fasta",
            "summary_label": "reads sample.fasta",
            "algo": "alignment",
            "subsampling": 0.7,
            "subsample_per_point": 1024,
            "min_overlapping": 50,
            "max_query_reads": 1000,
            "use_portion_in_output": True,
            "min_sampling_portion": 0,
            "max_sampling_portion": 1,
            "sampling_portion_interval": 0.01,
            "use_rev_comp": True,
            "n_as_mismatches": True,
            "sim_thres": 0.95,
            "kmer_size": 24,
            "proba": 0.5,
            "seed": 1000,
            "threads": 6,
            "max_memory": 2048,
            "log_test": True,
            "json_object": True,
            "output": "/work/nonpareil",
        }
    ) == (
        "ln -s 'reads sample.fasta' /work/nonpareil/input && "
        "nonpareil -s /work/nonpareil/input -T alignment -f fasta -d 0.7 -n 1024 -L 50 -X 1000 "
        "-R ${NONPAREIL_MAX_MEMORY:-2048} -t ${GALAXY_SLOTS:-6} -b /work/nonpareil/output "
        "-a /work/nonpareil/all_data_output.tsv -C /work/nonpareil/mating_vector_output.tsv "
        "-l /work/nonpareil/nonpareil.log -o /work/nonpareil/reads_sample.fasta -F -m 0 -M 1 -i 0.01 "
        "-c -N -S 0.95 -k 24 -x 0.5 -r 1000 && "
        "cp /work/nonpareil/reads_sample.fasta /work/nonpareil/summary.tsv && "
        "NonpareilCurves.R --json /work/nonpareil/curves.json /work/nonpareil/reads_sample.fasta"
    )
    assert node_class.render_command(
        {
            "input": "reads.fastq",
            "input_format": "fastq",
            "output": "/work/nonpareil",
        }
    ) == (
        "ln -s reads.fastq /work/nonpareil/input && "
        "nonpareil -s /work/nonpareil/input -T kmer -f fastq -d 0.7 -n 1024 -L 50 -X 1000 "
        "-R ${NONPAREIL_MAX_MEMORY:-1024} -t ${GALAXY_SLOTS:-2} -b /work/nonpareil/output "
        "-a /work/nonpareil/all_data_output.tsv -C /work/nonpareil/mating_vector_output.tsv "
        "-o /work/nonpareil/reads.fastq -m 0 -M 1 -i 0.01 -k 24 -r 1000 && "
        "cp /work/nonpareil/reads.fastq /work/nonpareil/summary.tsv"
    )
    assert node_class.PLAN_OUTPUTS({"log_test": True, "json_object": True}, tmp_path) == [
        tmp_path / "nonpareil" / "summary.tsv",
        tmp_path / "nonpareil" / "all_data_output.tsv",
        tmp_path / "nonpareil" / "nonpareil.log",
        tmp_path / "nonpareil" / "curves.json",
        tmp_path / "nonpareil" / "mating_vector_output.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"log_test": False, "json_object": False}, tmp_path) == [
        tmp_path / "nonpareil" / "summary.tsv",
        tmp_path / "nonpareil" / "all_data_output.tsv",
        tmp_path / "nonpareil" / "mating_vector_output.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"input": ""}) == "input sequences are required"
    assert node_class.VALIDATE_INPUTS({"input": "reads.fastq", "algo": "bad"}) == "algo must be one of: alignment, kmer"
    assert node_class.VALIDATE_INPUTS({"input": "reads.fastq", "input_format": "bad"}) == (
        "input_format must be one of: fasta, fastq"
    )
    assert node_class.VALIDATE_INPUTS({"input": "reads.fastq", "min_overlapping": 101}) == (
        "min_overlapping must be between 1 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"input": "reads.fastq", "threads": 0}) == "threads must be >= 1"
    assert node_class.VALIDATE_INPUTS({"input": "reads.fastq", "algo": "kmer", "input_format": "fastq"}) is True


def test_plasclass_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["plasclass"]

    assert node_info["display_name"] == "PlasClass"
    assert node_info["category"] == "metagenomics"
    assert node_info["description"].startswith("Classify plasmid and chromosome")
    assert node_info["output"] == ["TSV"]
    assert node_info["output_name"] == ["classification_scores"]
    assert node_info["required_executables"] == ["classify_fasta.py"]
    assert node_info["required_conda_packages"] == ["plasclass"]
    assert node_info["documentation_url"] == "https://github.com/Shamir-Lab/PlasClass"
    assert node_info["citation_dois"] == ["10.1371/journal.pcbi.1007781"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1371/journal.pcbi.1007781"]
    assert "PlasClass improves plasmid sequence classification" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "plasmid sequence classification" in node_info["search_aliases"]


def test_plasclass_renders_classification_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("plasclass")

    assert node_class.render_command(
        {
            "fasta": "assembly contigs.fa",
            "threads": 8,
            "output": "/work/plasclass",
        }
    ) == [
        "classify_fasta.py",
        "--fasta",
        "assembly contigs.fa",
        "--outfile",
        "/work/plasclass/classification_scores.tsv",
        "--num_processes",
        "8",
    ]
    assert node_class.render_command(
        {
            "fasta": "contigs.fa",
            "output": "/work/plasclass",
        }
    )[-2:] == ["--num_processes", "1"]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "plasclass" / "classification_scores.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"fasta": ""}) == "input FASTA is required"
    assert node_class.VALIDATE_INPUTS({"fasta": "contigs.fa", "threads": 0}) == "threads must be >= 1"
    assert node_class.VALIDATE_INPUTS({"fasta": "contigs.fa", "threads": 1}) is True


def test_plasflow_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["plasflow"]

    assert node_info["display_name"] == "PlasFlow"
    assert node_info["category"] == "metagenomics"
    assert node_info["description"].startswith("Predict plasmid sequences")
    assert node_info["output"] == ["TSV", "FASTA", "FASTA", "FASTA"]
    assert node_info["output_name"] == ["probability_table", "chromosomes", "plasmids", "unclassified"]
    assert node_info["required_executables"] == ["PlasFlow.py"]
    assert node_info["required_conda_packages"] == ["plasflow"]
    assert node_info["documentation_url"] == "https://github.com/smaegol/PlasFlow"
    assert node_info["citation_dois"] == ["10.1093/nar/gkx1321"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/nar/gkx1321"]
    assert "genome signatures" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "plasmid prediction" in node_info["search_aliases"]


def test_plasflow_renders_galaxy_staging_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("plasflow")

    assert node_class.render_command(
        {
            "read_file": "metagenome contigs.fasta.gz",
            "threshold": 0.85,
            "output": "/work/plasflow",
        }
    ) == (
        "gunzip -c 'metagenome contigs.fasta.gz' > reads.fasta && "
        "PlasFlow.py --input reads.fasta --output /work/plasflow/output --threshold 0.85"
    )
    assert node_class.render_command(
        {
            "read_file": "contigs.fasta",
            "output": "/work/plasflow",
        }
    ) == (
        "ln -s contigs.fasta reads.fasta && "
        "PlasFlow.py --input reads.fasta --output /work/plasflow/output --threshold 0.7"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "plasflow" / "output",
        tmp_path / "plasflow" / "output_chromosomes.fasta",
        tmp_path / "plasflow" / "output_plasmids.fasta",
        tmp_path / "plasflow" / "output_unclassified.fasta",
    ]
    assert node_class.VALIDATE_INPUTS({"read_file": ""}) == "contig FASTA is required"
    assert node_class.VALIDATE_INPUTS({"read_file": "contigs.fasta", "threshold": -0.1}) == (
        "threshold must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"read_file": "contigs.fasta", "threshold": 1.1}) == (
        "threshold must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"read_file": "contigs.fasta", "threshold": 0.7}) is True


def test_vsearch_search_and_cluster_render_commands_and_outputs(tmp_path: Path) -> None:
    search_class = _node_class("vsearch_search")
    cluster_class = _node_class("vsearch_cluster")

    search_inputs = {
        "query": "queries.fasta",
        "database": "db.fasta",
        "search_mode": "usearch_global",
        "identity": 0.97,
        "strand": "both",
        "maxaccepts": 10,
        "maxrejects": 32,
        "threads": 6,
        "outputs": ["blast6out", "alnout", "notmatched"],
        "advanced": True,
        "output": "/work/vsearch_search",
    }
    assert search_class.render_command(search_inputs) == [
        "vsearch",
        "--threads",
        "6",
        "--notrunclabels",
        "--db",
        "db.fasta",
        "--dbmask",
        "none",
        "--id",
        "0.97",
        "--iddef",
        "2",
        "--qmask",
        "dust",
        "--strand",
        "both",
        "--usearch_global",
        "queries.fasta",
        "--blast6out",
        "/work/vsearch_search/matches.tsv",
        "--alnout",
        "/work/vsearch_search/alignments.txt",
        "--notmatched",
        "/work/vsearch_search/unmatched.fasta",
        "--mismatch",
        "-4",
        "--maxrejects",
        "32",
        "--maxaccepts",
        "10",
        "--match",
        "2",
        "--wordlength",
        "8",
    ]
    assert search_class.PLAN_OUTPUTS(search_inputs, tmp_path) == [
        tmp_path / "vsearch_search" / "matches.tsv",
        tmp_path / "vsearch_search" / "alignments.txt",
        tmp_path / "vsearch_search" / "unmatched.fasta",
    ]

    cluster_inputs = {
        "sequences": "amplicons.fasta",
        "cluster_mode": "cluster_fast",
        "identity": 0.99,
        "strand": "plus",
        "sizein": True,
        "sizeout": True,
        "threads": 4,
        "outputs": ["centroids"],
        "uc": True,
        "output": "/work/vsearch_cluster",
    }
    assert cluster_class.render_command(cluster_inputs) == [
        "vsearch",
        "--threads",
        "4",
        "--notrunclabels",
        "--cluster_fast",
        "amplicons.fasta",
        "--maxrejects",
        "32",
        "--maxaccepts",
        "1",
        "--id",
        "0.99",
        "--iddef",
        "2",
        "--centroids",
        "/work/vsearch_cluster/centroids.fasta",
        "--qmask",
        "dust",
        "--sizein",
        "--sizeout",
        "--strand",
        "plus",
        "--uc",
        "/work/vsearch_cluster/clusters.uc",
    ]
    assert cluster_class.PLAN_OUTPUTS(cluster_inputs, tmp_path) == [
        tmp_path / "vsearch_cluster" / "centroids.fasta",
        tmp_path / "vsearch_cluster" / "clusters.uc",
    ]


def test_vsearch_dereplication_renders_abundance_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("vsearch_dereplication")
    info = shared_builtin_registry().object_info()["vsearch_dereplication"]

    assert info["output"] == ["FASTA", "TSV"]
    assert info["output_name"] == ["dereplicated_sequences", "uclust_output"]
    assert node_class.render_command(
        {
            "infile": "amplicons.fasta",
            "threads": 6,
            "minuniquesize": 2,
            "maxuniquesize": 100000,
            "sizein": True,
            "sizeout": True,
            "strand": "both",
            "topn": 10000,
            "uc": True,
            "output": "/work/vsearch_dereplication",
        }
    ) == [
        "vsearch",
        "--threads",
        "6",
        "--notrunclabels",
        "--derep_fulllength",
        "amplicons.fasta",
        "--maxuniquesize",
        "100000",
        "--minuniquesize",
        "2",
        "--output",
        "/work/vsearch_dereplication/dereplicated.fasta",
        "--sizein",
        "--sizeout",
        "--strand",
        "both",
        "--topn",
        "10000",
        "--uc",
        "/work/vsearch_dereplication/dereplication.uc",
    ]

    assert node_class.PLAN_OUTPUTS({"uc": True}, tmp_path) == [
        tmp_path / "vsearch_dereplication" / "dereplicated.fasta",
        tmp_path / "vsearch_dereplication" / "dereplication.uc",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "vsearch_dereplication" / "dereplicated.fasta",
    ]


def test_vsearch_masking_renders_maskfasta_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("vsearch_masking")
    info = shared_builtin_registry().object_info()["vsearch_masking"]

    assert info["output"] == ["FASTA"]
    assert info["output_name"] == ["masked_sequences"]
    assert node_class.render_command(
        {
            "infile": "db.fasta",
            "threads": 6,
            "qmask": "dust",
            "hardmask": True,
            "output": "/work/vsearch_masking",
        }
    ) == [
        "vsearch",
        "--threads",
        "6",
        "--notrunclabels",
        "--qmask",
        "dust",
        "--hardmask",
        "--maskfasta",
        "db.fasta",
        "--output",
        "/work/vsearch_masking/masked.fasta",
    ]
    assert node_class.render_command(
        {
            "infile": "db.fasta",
            "threads": 2,
            "qmask": "none",
            "hardmask": False,
            "output": "/work/vsearch_masking",
        }
    ) == [
        "vsearch",
        "--threads",
        "2",
        "--notrunclabels",
        "--qmask",
        "none",
        "--maskfasta",
        "db.fasta",
        "--output",
        "/work/vsearch_masking/masked.fasta",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "vsearch_masking" / "masked.fasta",
    ]


def test_vsearch_shuffling_renders_shuffle_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("vsearch_shuffling")
    info = shared_builtin_registry().object_info()["vsearch_shuffling"]

    assert info["output"] == ["FASTA"]
    assert info["output_name"] == ["shuffled_sequences"]
    assert node_class.render_command(
        {
            "infile": "db.fasta",
            "threads": 6,
            "randseed": 1,
            "topn": 5,
            "output": "/work/vsearch_shuffling",
        }
    ) == [
        "vsearch",
        "--threads",
        "6",
        "--notrunclabels",
        "--output",
        "/work/vsearch_shuffling/shuffled.fasta",
        "--randseed",
        "1",
        "--shuffle",
        "db.fasta",
        "--topn",
        "5",
    ]
    assert node_class.render_command(
        {
            "infile": "db.fasta",
            "threads": 2,
            "randseed": 0,
            "topn": "",
            "output": "/work/vsearch_shuffling",
        }
    ) == [
        "vsearch",
        "--threads",
        "2",
        "--notrunclabels",
        "--output",
        "/work/vsearch_shuffling/shuffled.fasta",
        "--randseed",
        "0",
        "--shuffle",
        "db.fasta",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "vsearch_shuffling" / "shuffled.fasta",
    ]


def test_vsearch_sorting_renders_length_and_abundance_commands(tmp_path: Path) -> None:
    node_class = _node_class("vsearch_sorting")
    info = shared_builtin_registry().object_info()["vsearch_sorting"]

    assert info["output"] == ["FASTA"]
    assert info["output_name"] == ["sorted_sequences"]
    assert node_class.render_command(
        {
            "infile": "db.fasta",
            "threads": 6,
            "sorting_mode": "sortbylength",
            "relabel": "With spaces",
            "sizeout": True,
            "topn": 5,
            "output": "/work/vsearch_sorting",
        }
    ) == [
        "vsearch",
        "--threads",
        "6",
        "--notrunclabels",
        "--sortbylength",
        "db.fasta",
        "--output",
        "/work/vsearch_sorting/sorted.fasta",
        "--relabel",
        "With spaces",
        "--sizeout",
        "--topn",
        "5",
    ]
    assert node_class.render_command(
        {
            "infile": "db.fasta",
            "threads": 2,
            "sorting_mode": "sortbyabundance",
            "minsize": 2,
            "maxsize": 500,
            "sizeout": False,
            "topn": "",
            "output": "/work/vsearch_sorting",
        }
    ) == [
        "vsearch",
        "--threads",
        "2",
        "--notrunclabels",
        "--sortbysize",
        "db.fasta",
        "--minsize",
        "2",
        "--maxsize",
        "500",
        "--output",
        "/work/vsearch_sorting/sorted.fasta",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "vsearch_sorting" / "sorted.fasta",
    ]


def test_vsearch_alignment_renders_allpairs_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("vsearch_alignment")
    info = shared_builtin_registry().object_info()["vsearch_alignment"]

    assert info["output"] == ["STATS_FILE", "TSV"]
    assert info["output_name"] == ["alignments", "userfields"]
    assert node_class.render_command(
        {
            "infile": "reads.fasta",
            "threads": 6,
            "acceptall": True,
            "id": 0.97,
            "iddef": 2,
            "query_cov": 0.95,
            "userfields_output_select": "yes",
            "userfields": ["query", "target"],
            "output": "/work/vsearch_alignment",
        }
    ) == [
        "vsearch",
        "--threads",
        "6",
        "--notrunclabels",
        "--acceptall",
        "--id",
        "0.97",
        "--iddef",
        "2",
        "--allpairs_global",
        "reads.fasta",
        "--alnout",
        "/work/vsearch_alignment/alignments.txt",
        "--query_cov",
        "0.95",
        "--userfields",
        "query+target",
        "--userout",
        "/work/vsearch_alignment/userfields.tsv",
    ]
    assert node_class.PLAN_OUTPUTS(
        {"userfields_output_select": "yes", "userfields": ["query", "target"]},
        tmp_path,
    ) == [
        tmp_path / "vsearch_alignment" / "alignments.txt",
        tmp_path / "vsearch_alignment" / "userfields.tsv",
    ]
    assert node_class.render_command(
        {
            "infile": "reads.fasta",
            "userfields_output_select": "no",
            "userfields": ["query", "target"],
            "output": "/work/vsearch_alignment",
        }
    ) == [
        "vsearch",
        "--threads",
        "4",
        "--notrunclabels",
        "--id",
        "0.97",
        "--iddef",
        "2",
        "--allpairs_global",
        "reads.fasta",
        "--alnout",
        "/work/vsearch_alignment/alignments.txt",
    ]
    assert node_class.PLAN_OUTPUTS(
        {"userfields_output_select": "no", "userfields": ["query", "target"]},
        tmp_path,
    ) == [
        tmp_path / "vsearch_alignment" / "alignments.txt",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "vsearch_alignment" / "alignments.txt",
    ]


def test_vsearch_chimera_detection_renders_uchime_commands_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("vsearch_chimera_detection")
    info = shared_builtin_registry().object_info()["vsearch_chimera_detection"]

    assert info["output"] == ["FASTA", "FASTA", "STATS_FILE", "TSV"]
    assert info["output_name"] == ["chimeras", "nonchimeras", "uchime_alignments", "uchimeout"]
    assert node_class.render_command(
        {
            "detection_mode": "denovo",
            "infile_denovo": "amplicons.fasta",
            "threads": 6,
            "abskew": 2.0,
            "dn": 1.4,
            "mindiffs": 3,
            "mindiv": 0.8,
            "minh": 0.28,
            "xn": 8.0,
            "outputs": ["nonchimeras", "uchimealns", "uchimeout"],
            "output": "/work/vsearch_chimera_detection",
        }
    ) == [
        "vsearch",
        "--threads",
        "6",
        "--notrunclabels",
        "--abskew",
        "2.0",
        "--chimeras",
        "/work/vsearch_chimera_detection/chimeras.fasta",
        "--dn",
        "1.4",
        "--mindiffs",
        "3",
        "--mindiv",
        "0.8",
        "--minh",
        "0.28",
        "--xn",
        "8.0",
        "--uchime_denovo",
        "amplicons.fasta",
        "--nonchimeras",
        "/work/vsearch_chimera_detection/nonchimeras.fasta",
        "--uchimealns",
        "/work/vsearch_chimera_detection/uchime_alignments.txt",
        "--uchimeout",
        "/work/vsearch_chimera_detection/uchimeout.tsv",
    ]
    assert node_class.render_command(
        {
            "detection_mode": "reference",
            "infile_reference": "queries.fasta",
            "db": "gold.fasta",
            "self_param": True,
            "selfid_param": True,
            "outputs": ["uchimeout"],
            "output": "/work/vsearch_chimera_detection",
        }
    ) == [
        "vsearch",
        "--threads",
        "4",
        "--notrunclabels",
        "--abskew",
        "2.0",
        "--chimeras",
        "/work/vsearch_chimera_detection/chimeras.fasta",
        "--dn",
        "1.4",
        "--mindiffs",
        "3",
        "--mindiv",
        "0.8",
        "--minh",
        "0.28",
        "--xn",
        "8.0",
        "--self",
        "--selfid",
        "--uchime_ref",
        "queries.fasta",
        "--db",
        "gold.fasta",
        "--uchimeout",
        "/work/vsearch_chimera_detection/uchimeout.tsv",
    ]

    assert node_class.PLAN_OUTPUTS(
        {"outputs": ["nonchimeras", "uchimealns", "uchimeout"]},
        tmp_path,
    ) == [
        tmp_path / "vsearch_chimera_detection" / "chimeras.fasta",
        tmp_path / "vsearch_chimera_detection" / "nonchimeras.fasta",
        tmp_path / "vsearch_chimera_detection" / "uchime_alignments.txt",
        tmp_path / "vsearch_chimera_detection" / "uchimeout.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "vsearch_chimera_detection" / "chimeras.fasta",
    ]


def test_binette_renders_binning_refinement_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("binette")
    info = shared_builtin_registry().object_info()["binette"]

    assert info["output"] == ["DIRECTORY", "DIRECTORY", "TSV"]
    assert info["output_name"] == ["bins", "quality_reports", "final_quality_report"]
    assert info["input"]["required"]["contig2bin_tables"][1]["multiple"] is True
    assert info["input"]["required"]["contig2bin_tables"][1]["min_items"] == 2
    assert "10.21105/joss.06782" in info["citation_dois"]
    assert node_class.render_command(
        {
            "contig2bin_tables": ["A bins.tsv", "B bins.tsv", "C bins.tsv"],
            "contigs": "all contigs.fasta.gz",
            "proteins": "predicted proteins.faa.gz",
            "min_completeness": 5,
            "contamination_weight": 0,
            "database_type": "his",
            "checkm2_db": "checkm2 tiny database.dmnd",
            "threads": 6,
            "output": "/work/binette",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/binette/input",
        "/work/binette/output",
        "&&",
        "ln",
        "-s",
        "A bins.tsv",
        "/work/binette/input/bin_table_0.tsv",
        "&&",
        "ln",
        "-s",
        "B bins.tsv",
        "/work/binette/input/bin_table_1.tsv",
        "&&",
        "ln",
        "-s",
        "C bins.tsv",
        "/work/binette/input/bin_table_2.tsv",
        "&&",
        "ln",
        "-s",
        "all contigs.fasta.gz",
        "/work/binette/input_contigs.fasta",
        "&&",
        "ln",
        "-s",
        "checkm2 tiny database.dmnd",
        "/work/binette/input_database.dmnd",
        "&&",
        "ln",
        "-s",
        "predicted proteins.faa.gz",
        "/work/binette/input_proteins.fasta",
        "&&",
        "binette",
        "-b",
        "/work/binette/input/bin_table_0.tsv",
        "/work/binette/input/bin_table_1.tsv",
        "/work/binette/input/bin_table_2.tsv",
        "-c",
        "/work/binette/input_contigs.fasta",
        "-p",
        "/work/binette/input_proteins.fasta",
        "--min_completeness",
        "5",
        "-t",
        "6",
        "-o",
        "/work/binette/output/",
        "-w",
        "0",
        "--checkm2_db",
        "/work/binette/input_database.dmnd",
    ]

    assert node_class.render_command(
        {
            "contig2bin_tables": ["A.tsv", "B.tsv"],
            "contigs": "assembly.fa",
            "min_completeness": 40,
            "contamination_weight": 2,
            "database_type": "cached",
            "checkm2_db_path": "/db/checkm2/current.dmnd",
            "threads": 2,
            "output": "/work/binette",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/binette/input",
        "/work/binette/output",
        "&&",
        "ln",
        "-s",
        "A.tsv",
        "/work/binette/input/bin_table_0.tsv",
        "&&",
        "ln",
        "-s",
        "B.tsv",
        "/work/binette/input/bin_table_1.tsv",
        "&&",
        "ln",
        "-s",
        "assembly.fa",
        "/work/binette/input_contigs.fasta",
        "&&",
        "binette",
        "-b",
        "/work/binette/input/bin_table_0.tsv",
        "/work/binette/input/bin_table_1.tsv",
        "-c",
        "/work/binette/input_contigs.fasta",
        "--min_completeness",
        "40",
        "-t",
        "2",
        "-o",
        "/work/binette/output/",
        "-w",
        "2",
        "--checkm2_db",
        "/db/checkm2/current.dmnd",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "binette" / "output" / "final_bins",
        tmp_path / "binette" / "output" / "input_bins_quality_reports",
        tmp_path / "binette" / "output" / "final_bins_quality_reports.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"contig2bin_tables": ["A.tsv"], "contigs": "assembly.fa"}) == (
        "at least two contig-to-bin tables are required"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "contig2bin_tables": ["A.tsv", "B.tsv"],
            "contigs": "assembly.fa",
            "database_type": "his",
            "checkm2_db": "",
        }
    ) == "CheckM2 DIAMOND database is required for history database mode"
    assert node_class.VALIDATE_INPUTS(
        {
            "contig2bin_tables": ["A.tsv", "B.tsv"],
            "contigs": "assembly.fa",
            "database_type": "cached",
            "checkm2_db_path": "/db/checkm2/current.dmnd",
        }
    ) is True


def test_bin_refiner_renders_refinement_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("bin_refiner")
    info = shared_builtin_registry().object_info()["bin_refiner"]

    assert info["output"] == ["DIRECTORY", "TSV", "TSV"]
    assert info["output_name"] == ["refined_bins", "refined_contigs", "sources_and_length"]
    assert info["input"]["required"]["input_bins"][1]["multiple"] is True
    assert "10.1093/bioinformatics/btx086" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input_bins": ["MetaBAT 17.fa.gz"],
            "input_bins_2": ["Concoct/bin 1.fasta"],
            "input_bins_3": ["MaxBin#2.fa"],
            "element_identifiers": ["MetaBAT 17", "Concoct/bin 1", ""],
            "input_exts": ["fasta.gz", "fasta", "fasta"],
            "m": 256,
            "output": "/work/bin_refiner",
        }
    ) == (
        "mkdir -p /work/bin_refiner/input_bin_dir/bins_1 /work/bin_refiner/input_bin_dir/bins_2 "
        "/work/bin_refiner/input_bin_dir/bins_3 && "
        "gunzip -c 'MetaBAT 17.fa.gz' > /work/bin_refiner/input_bin_dir/bins_1/MetaBAT_17.fasta && "
        "ln -s 'Concoct/bin 1.fasta' /work/bin_refiner/input_bin_dir/bins_2/Concoct_bin_1.fasta && "
        "ln -s 'MaxBin#2.fa' /work/bin_refiner/input_bin_dir/bins_3/MaxBin_2.fasta && "
        "Binning_refiner -i /work/bin_refiner/input_bin_dir -p refined -m 256 && "
        "mv /work/bin_refiner/refined_Binning_refiner_outputs/refined_contigs.txt "
        "/work/bin_refiner/refined_contigs.tsv && "
        "mv /work/bin_refiner/refined_Binning_refiner_outputs/refined_sources_and_length.txt "
        "/work/bin_refiner/sources_and_length.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bin_refiner" / "refined_Binning_refiner_outputs" / "refined_refined_bins",
        tmp_path / "bin_refiner" / "refined_contigs.tsv",
        tmp_path / "bin_refiner" / "sources_and_length.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"input_bins": []}) == "at least one binned FASTA is required"
    assert node_class.VALIDATE_INPUTS({"input_bins": ["bin.fa"], "input_bins_2": ["bin.fa"], "m": 0}) == "minimum refined bin size must be >= 1 Kbp"
    assert node_class.VALIDATE_INPUTS({"input_bins": ["bin.fa"], "input_bins_2": ["bin.fa"], "m": 1}) is True
    assert "bin.fasta" in str(
        node_class.VALIDATE_INPUTS({"input_bins": ["a/bin.fa", "b/bin.fasta"], "input_bins_2": ["bin.fa"]})
    )


def test_bin_refiner_runs_where_its_results_are_expected(tmp_path: Path) -> None:
    """Binning_refiner writes its result folder into the working folder."""
    node_class = _node_class("bin_refiner")
    bins = tmp_path / "bin.fa"
    bins.write_text(">c\nA\n", encoding="utf-8")

    class Context:
        node_dir = tmp_path / "run"

        async def run_command(self, cmd: str, *, cwd: str, **_kwargs: object) -> dict[str, object]:
            assert Path(cwd) == self.node_dir / "bin_refiner"
            for name in ("refined_contigs.tsv", "sources_and_length.tsv"):
                (Path(cwd) / name).write_text("", encoding="utf-8")
            return {"returncode": 0}

    result = asyncio.run(node_class().run(input_bins=[str(bins)], input_bins_2=[str(bins)], context=Context()))
    assert Path(result[0]).name == "refined_refined_bins"


def test_eukrep_returns_name_lists_on_the_name_outputs(tmp_path: Path) -> None:
    node_class = _node_class("eukrep")
    contigs = tmp_path / "c.fa"
    contigs.write_text(">c\nA\n", encoding="utf-8")

    class Context:
        node_dir = tmp_path / "run"

        async def run_command(self, cmd: str, **_kwargs: object) -> dict[str, object]:
            for name in ("output.fa", "output_prokarya.fa", "eukaryote_names.txt", "prokaryote_names.txt"):
                if name in cmd:
                    (self.node_dir / "eukrep" / name).write_text("", encoding="utf-8")
            return {"returncode": 0}

    def ports(**inputs: object) -> dict[str, str]:
        result = asyncio.run(node_class().run(input=str(contigs), context=Context(), **inputs))
        return {name: Path(path).name for name, path in result["outputs"].items()}

    assert ports(prokarya=True, seq_names=True) == {
        "eukaryote_names": "eukaryote_names.txt",
        "prokaryote_names": "prokaryote_names.txt",
    }
    assert ports(prokarya=True) == {
        "eukaryote_sequences": "output.fa",
        "prokaryote_sequences": "output_prokarya.fa",
    }


def test_biobox_add_taxid_renders_taxid_annotation_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("biobox_add_taxid")
    info = shared_builtin_registry().object_info()["biobox_add_taxid"]

    assert info["display_name"] == "Biobox add taxid"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Add taxid output from BAT or GTDB to biobox binning data."
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["input"]["required"]["biobox_file"][0] == "TSV"
    assert info["input"]["required"]["input_mode"][1]["options"] == ["contig", "bin"]
    assert info["input"]["optional"]["contig2taxid"][0] == "TSV"
    assert info["input"]["optional"]["binid2taxid"][0] == "TSV"
    assert info["required_executables"] == ["biobox_add_taxid.py"]
    assert info["required_conda_packages"] == ["biobox_add_taxid"]
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/SantaMcCloud/biobox_add_taxid/tree/release-1.0"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "biobox_add_taxid.py" in info["search_aliases"]
    assert info["version"] == "1.2+galaxy0"
    assert node_class.render_command(
        {
            "biobox_file": "biobox file.tsv",
            "input_mode": "contig",
            "contig2taxid": "kraken2.tsv",
            "key_col": 2,
            "taxid_col": 3,
            "output": "/work/biobox_add_taxid",
        }
    ) == (
        "mkdir -p /work/biobox_add_taxid && ln -s 'biobox file.tsv' biobox.tsv && ln -s kraken2.tsv contig.tsv && "
        "biobox_add_taxid.py biobox.tsv -c contig.tsv -k_c 2 -t_c 3 && "
        "cp modified_biobox_file.tsv /work/biobox_add_taxid/modified_biobox_file.tsv"
    )
    assert node_class.render_command(
        {
            "biobox_file": "biobox.tsv",
            "input_mode": "bin",
            "binid2taxid": "binid2taxid.tsv",
            "key_col": 1,
            "taxid_col": 2,
            "output": "/work/biobox_add_taxid",
        }
    ) == (
        "mkdir -p /work/biobox_add_taxid && ln -s biobox.tsv biobox.tsv && ln -s binid2taxid.tsv bin.tsv && "
        "biobox_add_taxid.py biobox.tsv -b bin.tsv -k_c 1 -t_c 2 && "
        "cp modified_biobox_file.tsv /work/biobox_add_taxid/modified_biobox_file.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "biobox_add_taxid" / "modified_biobox_file.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "biobox_file is required"
    assert node_class.VALIDATE_INPUTS({"biobox_file": "biobox.tsv", "input_mode": "bad"}) == "input_mode must be one of: contig, bin"
    assert node_class.VALIDATE_INPUTS({"biobox_file": "biobox.tsv", "input_mode": "contig"}) == (
        "contig2taxid is required when input_mode is contig"
    )
    assert node_class.VALIDATE_INPUTS({"biobox_file": "biobox.tsv", "input_mode": "bin"}) == (
        "binid2taxid is required when input_mode is bin"
    )
    assert node_class.VALIDATE_INPUTS({"biobox_file": "biobox.tsv", "input_mode": "bin", "binid2taxid": "bin.tsv"}) == (
        "key_col is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"biobox_file": "biobox.tsv", "input_mode": "bin", "binid2taxid": "bin.tsv", "key_col": "x", "taxid_col": 2}
    ) == "key_col must be an integer"
    assert node_class.VALIDATE_INPUTS(
        {"biobox_file": "biobox.tsv", "input_mode": "bin", "binid2taxid": "bin.tsv", "key_col": 0, "taxid_col": 2}
    ) == "key_col must be >= 1"
    assert node_class.VALIDATE_INPUTS(
        {"biobox_file": "biobox.tsv", "input_mode": "bin", "binid2taxid": "bin.tsv", "key_col": 1, "taxid_col": 2}
    ) is True
