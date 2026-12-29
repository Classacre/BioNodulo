from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from bionodulo.nodes.builtin.checkm_family.adapter import _COLLECT_SCRIPT as COLLECT_SCRIPT
from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def _collected(node_id: str, output_name: str, filename: str, ending: str) -> list[str]:
    """The step that copies one kind of per-bin file from CheckM's folders to the folder of an output."""
    folder = f"/work/{node_id}/{output_name}"
    return [
        "&&", "mkdir", "-p", folder,
        "&&", "find", f"/work/{node_id}/output/bins", "-mindepth", "2", "-maxdepth", "2", "-name", filename,
        "-exec", "sh", "-c", COLLECT_SCRIPT, "sh", folder, ending, "{}", "+",
    ]


def test_checkm2_exposes_quality_and_discovered_output_collections() -> None:
    info = shared_builtin_registry().object_info()["checkm2"]

    assert info["output"] == ["TSV", "FASTA_LIST", "TSV_LIST"]
    assert info["output_name"] == ["quality", "protein_files", "diamond_files"]


def test_checkm2_renders_protein_all_models_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("checkm2")

    assert node_class.render_command(
        {
            "input": ["test1.faa", "test2.faa"],
            "database_path": "/db/checkm2/uniref100.KO.1.dmnd",
            "model": "--allmodels",
            "genes": True,
            "ttable": "13",
            "threads": 12,
            "output": "/work/checkm2",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm2/input_dir",
        "/work/checkm2/output",
        "&&",
        "ln",
        "-sf",
        "test1.faa",
        "/work/checkm2/input_dir/test1.faa.dat",
        "&&",
        "ln",
        "-sf",
        "test2.faa",
        "/work/checkm2/input_dir/test2.faa.dat",
        "&&",
        "checkm2",
        "predict",
        "--input",
        "/work/checkm2/input_dir",
        "--allmodels",
        "--genes",
        "--ttable",
        "13",
        "-x",
        ".dat",
        "--threads",
        "12",
        "--database_path",
        "/db/checkm2/uniref100.KO.1.dmnd",
        "--output-directory",
        "/work/checkm2/output",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "checkm2" / "output" / "quality_report.tsv",
        tmp_path / "checkm2" / "output" / "protein_files",
        tmp_path / "checkm2" / "output" / "diamond_output",
    ]


def test_checkm2_renders_specific_model_command_with_safe_input_names() -> None:
    node_class = _node_class("checkm2")

    assert node_class.render_command(
        {
            "input": ["MAG 01.fna", "bin#2.fa.gz"],
            "database_path": "/db/checkm2/current.dmnd",
            "model": "--specific",
            "genes": False,
            "threads": 4,
            "output": "/work/checkm2",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm2/input_dir",
        "/work/checkm2/output",
        "&&",
        "ln",
        "-sf",
        "MAG 01.fna",
        "/work/checkm2/input_dir/MAG_01.fna.dat",
        "&&",
        "ln",
        "-sf",
        "bin#2.fa.gz",
        "/work/checkm2/input_dir/bin_2.fa.gz.dat",
        "&&",
        "checkm2",
        "predict",
        "--input",
        "/work/checkm2/input_dir",
        "--specific",
        "-x",
        ".dat",
        "--threads",
        "4",
        "--database_path",
        "/db/checkm2/current.dmnd",
        "--output-directory",
        "/work/checkm2/output",
    ]


def test_checkm_lineage_wf_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["checkm_lineage_wf"]

    assert info["display_name"] == "CheckM lineage_wf"
    assert info["category"] == "metagenomics"
    assert info["description"] == (
        "Assess genome-bin completeness and contamination using lineage-specific marker sets."
    )
    assert info["output"] == [
        "TSV",
        "FILE",
        "TSV",
        "DIRECTORY",
        "FASTA",
        "PHYLOXML",
        "DIRECTORY",
        "JSON",
        "DIRECTORY",
        "DIRECTORY",
        "DIRECTORY",
        "TSV",
        "DIRECTORY",
        "TSV",
        "FILE",
        "DIRECTORY",
        "TSV",
        "TSV",
    ]
    assert info["output_name"] == [
        "results",
        "phylo_hmm_info",
        "bin_stats_tree",
        "hmmer_tree",
        "concatenated_fasta",
        "concatenated_tre",
        "hmmer_tree_ali",
        "concatenated_pplacer_json",
        "genes_fna",
        "genes_faa",
        "genes_gff",
        "marker_file",
        "hmmer_analyze",
        "bin_stats_analyze",
        "checkm_hmm_info",
        "hmmer_analyze_ali",
        "bin_stats_ext",
        "marker_gene_stats",
    ]
    assert info["required_executables"] == ["checkm"]
    assert info["required_conda_packages"] == ["checkm-genome"]
    assert info["documentation_url"] == "https://github.com/Ecogenomics/CheckM"
    assert info["citation_dois"] == ["10.1101/gr.186072.114"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.186072.114"]
    assert "lineage-specific marker sets" in info["citation_text"]
    assert info["version"] == "1.2.5+galaxy0"
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "lineage-specific marker sets" in info["search_aliases"]
    assert info["input"]["required"]["bins"][0] == "FASTA_LIST"
    assert info["input"]["optional"]["input_mode"][1]["options"] == ["individual", "collection"]
    assert info["input"]["optional"]["unique"][1]["default"] == 10
    assert info["input"]["optional"]["aai_strain"][1]["default"] == 0.9
    assert "marker_gene_stats" in info["input"]["optional"]["extra_outputs"][1]["options"]


def test_checkm_lineage_wf_renders_individual_bins_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("checkm_lineage_wf")

    assert node_class.render_command(
        {
            "bins": ["bin one.fna", "bin#2.fa"],
            "input_mode": "individual",
            "reduced_tree": True,
            "ali": True,
            "nt": True,
            "genes": False,
            "force_domain": True,
            "no_refinement": True,
            "individual_markers": True,
            "skip_adj_correction": True,
            "skip_pseudogene_correction": True,
            "ignore_thresholds": True,
            "unique": 12,
            "multi": 7,
            "aai_strain": 0.95,
            "e_value": "1e-20",
            "length": 0.6,
            "threads": 8,
            "output": "/work/checkm_lineage_wf",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_lineage_wf/bins",
        "/work/checkm_lineage_wf/output",
        "&&",
        "ln",
        "-sf",
        "bin one.fna",
        "/work/checkm_lineage_wf/bins/bin_one.fna.fasta",
        "&&",
        "ln",
        "-sf",
        "bin#2.fa",
        "/work/checkm_lineage_wf/bins/bin_2.fa.fasta",
        "&&",
        "checkm",
        "lineage_wf",
        "/work/checkm_lineage_wf/bins",
        "/work/checkm_lineage_wf/output",
        "--reduced_tree",
        "--ali",
        "--nt",
        "--unique",
        "12",
        "--multi",
        "7",
        "--force_domain",
        "--no_refinement",
        "--individual_markers",
        "--skip_adj_correction",
        "--skip_pseudogene_correction",
        "--aai_strain",
        "0.95",
        "--ignore_thresholds",
        "--e_value",
        "1e-20",
        "--length",
        "0.6",
        "--file",
        "/work/checkm_lineage_wf/results.tsv",
        "--tab_table",
        "--extension",
        "fasta",
        "--threads",
        "8",
        "--pplacer_threads",
        "8",
    ]
    assert node_class.PLAN_OUTPUTS(
        {
            "extra_outputs": [
                "phylo_hmm_info",
                "bin_stats_tree",
                "hmmer_tree",
                "concatenated_fasta",
                "concatenated_tre",
                "hmmer_tree_ali",
                "concatenate_pplacer_json",
                "genes_fna",
                "genes_faa",
                "genes_gff",
                "marker_file",
                "hmmer_analyze",
                "bin_stats_analyze",
                "checkm_hmm_info",
                "hmmer_analyze_ali",
                "bin_stats_ext",
                "marker_gene_stats",
            ],
            "ali": True,
            "nt": True,
            "genes": False,
        },
        tmp_path,
    ) == [
        tmp_path / "checkm_lineage_wf" / "results.tsv",
        tmp_path / "checkm_lineage_wf" / "output" / "storage" / "phylo_hmm_info.pkl.gz",
        tmp_path / "checkm_lineage_wf" / "output" / "storage" / "bin_stats.tree.tsv",
        tmp_path / "checkm_lineage_wf" / "hmmer_tree",
        tmp_path / "checkm_lineage_wf" / "output" / "storage" / "tree" / "concatenated.fasta",
        tmp_path / "checkm_lineage_wf" / "output" / "storage" / "tree" / "concatenated.tre",
        tmp_path / "checkm_lineage_wf" / "hmmer_tree_ali",
        tmp_path / "checkm_lineage_wf" / "output" / "storage" / "tree" / "concatenated.pplacer.json",
        tmp_path / "checkm_lineage_wf" / "genes_fna",
        tmp_path / "checkm_lineage_wf" / "genes_faa",
        tmp_path / "checkm_lineage_wf" / "genes_gff",
        tmp_path / "checkm_lineage_wf" / "output" / "lineage.ms",
        tmp_path / "checkm_lineage_wf" / "hmmer_analyze",
        tmp_path / "checkm_lineage_wf" / "output" / "storage" / "bin_stats.analyze.tsv",
        tmp_path / "checkm_lineage_wf" / "output" / "storage" / "checkm_hmm_info.pkl.gz",
        tmp_path / "checkm_lineage_wf" / "hmmer_analyze_ali",
        tmp_path / "checkm_lineage_wf" / "output" / "storage" / "bin_stats_ext.tsv",
        tmp_path / "checkm_lineage_wf" / "output" / "storage" / "marker_gene_stats.tsv",
    ]


def test_checkm_lineage_wf_renders_collection_command_with_identifiers_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("checkm_lineage_wf")

    assert node_class.render_command(
        {
            "bins": ["sample A.fasta", "sample B.fasta"],
            "input_mode": "collection",
            "element_identifiers": ["bin/A", "bin B"],
            "genes": True,
            "threads": 4,
            "output": "/work/checkm_lineage_wf",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_lineage_wf/bins",
        "/work/checkm_lineage_wf/output",
        "&&",
        "ln",
        "-sf",
        "sample A.fasta",
        "/work/checkm_lineage_wf/bins/bin_A.fasta",
        "&&",
        "ln",
        "-sf",
        "sample B.fasta",
        "/work/checkm_lineage_wf/bins/bin_B.fasta",
        "&&",
        "checkm",
        "lineage_wf",
        "/work/checkm_lineage_wf/bins",
        "/work/checkm_lineage_wf/output",
        "--genes",
        "--unique",
        "10",
        "--multi",
        "10",
        "--aai_strain",
        "0.9",
        "--e_value",
        "1e-10",
        "--length",
        "0.7",
        "--file",
        "/work/checkm_lineage_wf/results.tsv",
        "--tab_table",
        "--extension",
        "fasta",
        "--threads",
        "4",
        "--pplacer_threads",
        "4",
    ]
    assert node_class.PLAN_OUTPUTS(
        {"extra_outputs": ["hmmer_tree_ali", "genes_fna", "genes_gff", "marker_gene_stats"], "genes": True},
        tmp_path,
    ) == [
        tmp_path / "checkm_lineage_wf" / "results.tsv",
        tmp_path / "checkm_lineage_wf" / "output" / "storage" / "marker_gene_stats.tsv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "at least one bins value is required"
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "input_mode": "bad"}) == (
        "input_mode must be one of: individual, collection"
    )
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "unique": -1}) == "unique must be >= 0"
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "aai_strain": 1.5}) == (
        "aai_strain must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "extra_outputs": ["bad"]}) == (
        "extra_outputs values must be one of: phylo_hmm_info, bin_stats_tree, hmmer_tree, concatenated_tre, concatenated_fasta, hmmer_tree_ali, concatenate_pplacer_json, genes_fna, genes_faa, genes_gff, marker_file, hmmer_analyze, bin_stats_analyze, checkm_hmm_info, hmmer_analyze_ali, bin_stats_ext, marker_gene_stats"
    )
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"]}) is True


def test_checkm_tree_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["checkm_tree"]

    assert info["display_name"] == "CheckM tree"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Place genome bins in the CheckM reference genome tree."
    assert info["output"] == [
        "FILE",
        "TSV",
        "DIRECTORY",
        "FASTA",
        "PHYLOXML",
        "DIRECTORY",
        "JSON",
        "DIRECTORY",
        "DIRECTORY",
        "DIRECTORY",
    ]
    assert info["output_name"] == [
        "phylo_hmm_info",
        "bin_stats_tree",
        "hmmer_tree",
        "concatenated_fasta",
        "concatenated_tre",
        "hmmer_tree_ali",
        "concatenated_pplacer_json",
        "genes_fna",
        "genes_faa",
        "genes_gff",
    ]
    assert info["required_executables"] == ["checkm"]
    assert info["required_conda_packages"] == ["checkm-genome"]
    assert info["documentation_url"] == "https://github.com/Ecogenomics/CheckM"
    assert info["citation_dois"] == ["10.1101/gr.186072.114"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.186072.114"]
    assert "lineage-specific marker sets" in info["citation_text"]
    assert info["version"] == "1.2.5+galaxy0"
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "checkm tree" in info["search_aliases"]
    assert info["input"]["required"]["bins"][0] == "FASTA_LIST"
    assert info["input"]["optional"]["input_mode"][1]["options"] == ["individual", "collection"]
    assert info["input"]["optional"]["reduced_tree"][1]["default"] is False
    assert info["input"]["optional"]["extra_outputs"][1]["options"] == [
        "hmmer_tree_ali",
        "concatenate_pplacer_json",
        "genes_fna",
        "genes_faa",
        "genes_gff",
    ]


def test_checkm_tree_renders_collection_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("checkm_tree")

    assert node_class.render_command(
        {
            "bins": ["sample A.fasta", "sample B.fasta"],
            "input_mode": "collection",
            "element_identifiers": ["bin/A", "bin B"],
            "reduced_tree": True,
            "ali": True,
            "nt": True,
            "genes": False,
            "threads": 4,
            "extra_outputs": [
                "hmmer_tree_ali",
                "concatenate_pplacer_json",
                "genes_fna",
                "genes_faa",
                "genes_gff",
            ],
            "output": "/work/checkm_tree",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_tree/bins",
        "/work/checkm_tree/output",
        "&&",
        "ln",
        "-sf",
        "sample A.fasta",
        "/work/checkm_tree/bins/bin_A.fasta",
        "&&",
        "ln",
        "-sf",
        "sample B.fasta",
        "/work/checkm_tree/bins/bin_B.fasta",
        "&&",
        "checkm",
        "tree",
        "/work/checkm_tree/bins",
        "/work/checkm_tree/output",
        "--reduced_tree",
        "--ali",
        "--nt",
        "--extension",
        "fasta",
        "--threads",
        "4",
        "--pplacer_threads",
        "4",
        *_collected("checkm_tree", "hmmer_tree", "hmmer.tree.txt", ".hmmer.tree.txt"),
        *_collected("checkm_tree", "hmmer_tree_ali", "hmmer.tree.ali.txt", ".hmmer.tree.ali.txt"),
        *_collected("checkm_tree", "genes_fna", "genes.fna", ".fna"),
        *_collected("checkm_tree", "genes_faa", "genes.faa", ".faa"),
        *_collected("checkm_tree", "genes_gff", "genes.gff", ".gff"),
    ]
    assert node_class.PLAN_OUTPUTS(
        {
            "ali": True,
            "nt": True,
            "genes": False,
            "extra_outputs": [
                "hmmer_tree_ali",
                "concatenate_pplacer_json",
                "genes_fna",
                "genes_faa",
                "genes_gff",
            ],
        },
        tmp_path,
    ) == [
        tmp_path / "checkm_tree" / "output" / "storage" / "phylo_hmm_info.pkl.gz",
        tmp_path / "checkm_tree" / "output" / "storage" / "bin_stats.tree.tsv",
        tmp_path / "checkm_tree" / "hmmer_tree",
        tmp_path / "checkm_tree" / "output" / "storage" / "tree" / "concatenated.fasta",
        tmp_path / "checkm_tree" / "output" / "storage" / "tree" / "concatenated.tre",
        tmp_path / "checkm_tree" / "hmmer_tree_ali",
        tmp_path / "checkm_tree" / "output" / "storage" / "tree" / "concatenated.pplacer.json",
        tmp_path / "checkm_tree" / "genes_fna",
        tmp_path / "checkm_tree" / "genes_faa",
        tmp_path / "checkm_tree" / "genes_gff",
    ]


def test_checkm_tree_renders_individual_gene_bins_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("checkm_tree")

    assert node_class.render_command(
        {
            "bins": ["bin one.faa", "bin#2.faa"],
            "input_mode": "individual",
            "reduced_tree": False,
            "ali": False,
            "nt": False,
            "genes": True,
            "threads": 2,
            "output": "/work/checkm_tree",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_tree/bins",
        "/work/checkm_tree/output",
        "&&",
        "ln",
        "-sf",
        "bin one.faa",
        "/work/checkm_tree/bins/bin_one.faa.fasta",
        "&&",
        "ln",
        "-sf",
        "bin#2.faa",
        "/work/checkm_tree/bins/bin_2.faa.fasta",
        "&&",
        "checkm",
        "tree",
        "/work/checkm_tree/bins",
        "/work/checkm_tree/output",
        "--genes",
        "--extension",
        "fasta",
        "--threads",
        "2",
        "--pplacer_threads",
        "2",
        *_collected("checkm_tree", "hmmer_tree", "hmmer.tree.txt", ".hmmer.tree.txt"),
    ]
    assert node_class.PLAN_OUTPUTS(
        {"ali": False, "nt": True, "genes": True, "extra_outputs": ["hmmer_tree_ali", "genes_fna", "genes_gff"]},
        tmp_path,
    ) == [
        tmp_path / "checkm_tree" / "output" / "storage" / "phylo_hmm_info.pkl.gz",
        tmp_path / "checkm_tree" / "output" / "storage" / "bin_stats.tree.tsv",
        tmp_path / "checkm_tree" / "hmmer_tree",
        tmp_path / "checkm_tree" / "output" / "storage" / "tree" / "concatenated.fasta",
        tmp_path / "checkm_tree" / "output" / "storage" / "tree" / "concatenated.tre",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "at least one bins value is required"
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "input_mode": "bad"}) == (
        "input_mode must be one of: individual, collection"
    )
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "threads": 0}) == "threads must be >= 1"
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "extra_outputs": ["bad"]}) == (
        "extra_outputs values must be one of: hmmer_tree_ali, concatenate_pplacer_json, genes_fna, genes_faa, genes_gff"
    )
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"]}) is True


def test_checkm_tree_qa_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["checkm_tree_qa"]

    assert info["display_name"] == "CheckM tree_qa"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Assess phylogenetic markers and placements in the CheckM genome tree."
    assert info["output"] == ["TSV", "TSV", "PHYLOGENY_TREE", "PHYLOGENY_TREE", "ALIGNMENT"]
    assert info["output_name"] == ["output_f1", "output_f2", "output_f3", "output_f4", "output_f5"]
    assert info["required_executables"] == ["checkm"]
    assert info["required_conda_packages"] == ["checkm-genome"]
    assert info["documentation_url"] == "https://github.com/Ecogenomics/CheckM"
    assert info["citation_dois"] == ["10.1101/gr.186072.114"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.186072.114"]
    assert "lineage-specific marker sets" in info["citation_text"]
    assert info["version"] == "1.2.5+galaxy0"
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "checkm tree_qa" in info["search_aliases"]
    assert info["input"]["required"]["phylo_hmm_info"][0] == "FILE"
    assert info["input"]["required"]["bin_stats_tree"][0] == "TSV"
    assert info["input"]["required"]["hmmer_tree"][0] == "TXT"
    assert info["input"]["optional"]["out_format"][1]["options"] == ["1", "2", "3", "4", "5"]
    assert info["input"]["optional"]["concatenated_tre"][0] == "PHYLOGENY_TREE"
    assert info["input"]["optional"]["concatenated_fasta"][0] == "FASTA"


def test_checkm_tree_qa_renders_tree_report_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("checkm_tree_qa")

    assert node_class.render_command(
        {
            "phylo_hmm_info": "phylo_hmm_info.pkl.gz",
            "bin_stats_tree": "bin_stats.tree.tsv",
            "hmmer_tree": ["637000110 hmmer.txt", "bin#2 hmmer.txt"],
            "element_identifiers": ["637000110", "bin#2"],
            "concatenated_tre": "concatenated.tre",
            "out_format": "3",
            "output": "/work/checkm_tree_qa",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_tree_qa/inputs/storage",
        "&&",
        "ln",
        "-sf",
        "phylo_hmm_info.pkl.gz",
        "/work/checkm_tree_qa/inputs/storage/phylo_hmm_info.pkl.gz",
        "&&",
        "ln",
        "-sf",
        "bin_stats.tree.tsv",
        "/work/checkm_tree_qa/inputs/storage/bin_stats.tree.tsv",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_tree_qa/inputs/bins/637000110",
        "&&",
        "ln",
        "-sf",
        "637000110 hmmer.txt",
        "/work/checkm_tree_qa/inputs/bins/637000110/hmmer.tree.txt",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_tree_qa/inputs/bins/bin_2",
        "&&",
        "ln",
        "-sf",
        "bin#2 hmmer.txt",
        "/work/checkm_tree_qa/inputs/bins/bin_2/hmmer.tree.txt",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_tree_qa/inputs/storage/tree",
        "&&",
        "ln",
        "-sf",
        "concatenated.tre",
        "/work/checkm_tree_qa/inputs/storage/tree/concatenated.tre",
        "&&",
        "checkm",
        "tree_qa",
        "/work/checkm_tree_qa/inputs",
        "--out_format",
        "3",
        "--tab_table",
        "--file",
        "/work/checkm_tree_qa/output_f3.nwk",
    ]
    assert node_class.PLAN_OUTPUTS({"out_format": "3"}, tmp_path) == [
        tmp_path / "checkm_tree_qa" / "output_f3.nwk",
    ]


def test_checkm_tree_qa_renders_alignment_command_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("checkm_tree_qa")

    assert node_class.render_command(
        {
            "phylo_hmm_info": "phylo_hmm_info.pkl.gz",
            "bin_stats_tree": "bin_stats.tree.tsv",
            "hmmer_tree": ["hmmer.tree.txt"],
            "element_identifiers": ["bin/A"],
            "concatenated_fasta": "concatenated.fasta",
            "out_format": "5",
            "output": "/work/checkm_tree_qa",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_tree_qa/inputs/storage",
        "&&",
        "ln",
        "-sf",
        "phylo_hmm_info.pkl.gz",
        "/work/checkm_tree_qa/inputs/storage/phylo_hmm_info.pkl.gz",
        "&&",
        "ln",
        "-sf",
        "bin_stats.tree.tsv",
        "/work/checkm_tree_qa/inputs/storage/bin_stats.tree.tsv",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_tree_qa/inputs/bins/bin_A",
        "&&",
        "ln",
        "-sf",
        "hmmer.tree.txt",
        "/work/checkm_tree_qa/inputs/bins/bin_A/hmmer.tree.txt",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_tree_qa/inputs/storage/tree",
        "&&",
        "ln",
        "-sf",
        "concatenated.fasta",
        "/work/checkm_tree_qa/inputs/storage/tree/concatenated.fasta",
        "&&",
        "checkm",
        "tree_qa",
        "/work/checkm_tree_qa/inputs",
        "--out_format",
        "5",
        "--tab_table",
        "--file",
        "/work/checkm_tree_qa/output_f5.aln.fasta",
    ]
    assert node_class.PLAN_OUTPUTS({"out_format": "5"}, tmp_path) == [
        tmp_path / "checkm_tree_qa" / "output_f5.aln.fasta",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "phylo_hmm_info is required"
    assert node_class.VALIDATE_INPUTS({"phylo_hmm_info": "hmm.zip"}) == "bin_stats_tree is required"
    assert node_class.VALIDATE_INPUTS({"phylo_hmm_info": "hmm.zip", "bin_stats_tree": "stats.tsv"}) == (
        "at least one hmmer_tree value is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"phylo_hmm_info": "hmm.zip", "bin_stats_tree": "stats.tsv", "hmmer_tree": ["hmmer.txt"], "out_format": "6"}
    ) == "out_format must be one of: 1, 2, 3, 4, 5"
    assert node_class.VALIDATE_INPUTS(
        {"phylo_hmm_info": "hmm.zip", "bin_stats_tree": "stats.tsv", "hmmer_tree": ["hmmer.txt"]}
    ) == "concatenated_tre is required unless out_format is 5"
    assert node_class.VALIDATE_INPUTS(
        {
            "phylo_hmm_info": "hmm.zip",
            "bin_stats_tree": "stats.tsv",
            "hmmer_tree": ["hmmer.txt"],
            "out_format": "5",
        }
    ) == "concatenated_fasta is required when out_format is 5"
    assert node_class.VALIDATE_INPUTS(
        {
            "phylo_hmm_info": "hmm.zip",
            "bin_stats_tree": "stats.tsv",
            "hmmer_tree": ["hmmer.txt"],
            "concatenated_tre": "tree.nwk",
        }
    ) is True


def test_checkm_lineage_set_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["checkm_lineage_set"]

    assert info["display_name"] == "CheckM lineage_set"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Infer lineage-specific marker sets for each genome bin."
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["marker"]
    assert info["required_executables"] == ["checkm"]
    assert info["required_conda_packages"] == ["checkm-genome"]
    assert info["documentation_url"] == "https://github.com/Ecogenomics/CheckM"
    assert info["citation_dois"] == ["10.1101/gr.186072.114"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.186072.114"]
    assert "lineage-specific marker sets" in info["citation_text"]
    assert info["version"] == "1.2.5+galaxy0"
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "checkm lineage_set" in info["search_aliases"]
    assert info["input"]["required"]["phylo_hmm_info"][0] == "FILE"
    assert info["input"]["required"]["bin_stats_tree"][0] == "TSV"
    assert info["input"]["required"]["hmmer_tree"][0] == "TXT"
    assert info["input"]["required"]["concatenated_tre"][0] == "PHYLOGENY_TREE"
    assert info["input"]["optional"]["unique"][1]["default"] == 10
    assert info["input"]["optional"]["multi"][1]["default"] == 10
    assert info["input"]["optional"]["force_domain"][1]["default"] is False
    assert info["input"]["optional"]["no_refinement"][1]["default"] is False


def test_checkm_lineage_set_renders_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("checkm_lineage_set")

    assert node_class.render_command(
        {
            "phylo_hmm_info": "phylo_hmm_info.pkl.gz",
            "bin_stats_tree": "bin_stats.tree.tsv",
            "hmmer_tree": ["637000110 hmmer.txt", "bin#2 hmmer.txt"],
            "element_identifiers": ["637000110", "bin#2"],
            "concatenated_tre": "concatenated.tre",
            "unique": 12,
            "multi": 8,
            "force_domain": True,
            "no_refinement": True,
            "output": "/work/checkm_lineage_set",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_lineage_set/inputs/storage",
        "&&",
        "ln",
        "-sf",
        "phylo_hmm_info.pkl.gz",
        "/work/checkm_lineage_set/inputs/storage/phylo_hmm_info.pkl.gz",
        "&&",
        "ln",
        "-sf",
        "bin_stats.tree.tsv",
        "/work/checkm_lineage_set/inputs/storage/bin_stats.tree.tsv",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_lineage_set/inputs/bins/637000110",
        "&&",
        "ln",
        "-sf",
        "637000110 hmmer.txt",
        "/work/checkm_lineage_set/inputs/bins/637000110/hmmer.tree.txt",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_lineage_set/inputs/bins/bin_2",
        "&&",
        "ln",
        "-sf",
        "bin#2 hmmer.txt",
        "/work/checkm_lineage_set/inputs/bins/bin_2/hmmer.tree.txt",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_lineage_set/inputs/storage/tree",
        "&&",
        "ln",
        "-sf",
        "concatenated.tre",
        "/work/checkm_lineage_set/inputs/storage/tree/concatenated.tre",
        "&&",
        "checkm",
        "lineage_set",
        "/work/checkm_lineage_set/inputs",
        "/work/checkm_lineage_set/marker.tsv",
        "--unique",
        "12",
        "--multi",
        "8",
        "--force_domain",
        "--no_refinement",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "checkm_lineage_set" / "marker.tsv",
    ]


def test_checkm_lineage_set_validates_required_inputs_and_thresholds() -> None:
    node_class = _node_class("checkm_lineage_set")

    assert node_class.VALIDATE_INPUTS({}) == "phylo_hmm_info is required"
    assert node_class.VALIDATE_INPUTS({"phylo_hmm_info": "hmm.zip"}) == "bin_stats_tree is required"
    assert node_class.VALIDATE_INPUTS({"phylo_hmm_info": "hmm.zip", "bin_stats_tree": "stats.tsv"}) == (
        "at least one hmmer_tree value is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"phylo_hmm_info": "hmm.zip", "bin_stats_tree": "stats.tsv", "hmmer_tree": ["hmmer.txt"]}
    ) == "concatenated_tre is required"
    assert node_class.VALIDATE_INPUTS(
        {
            "phylo_hmm_info": "hmm.zip",
            "bin_stats_tree": "stats.tsv",
            "hmmer_tree": ["hmmer.txt"],
            "concatenated_tre": "tree.nwk",
            "unique": -1,
        }
    ) == "unique must be >= 0"
    assert node_class.VALIDATE_INPUTS(
        {
            "phylo_hmm_info": "hmm.zip",
            "bin_stats_tree": "stats.tsv",
            "hmmer_tree": ["hmmer.txt"],
            "concatenated_tre": "tree.nwk",
            "multi": "bad",
        }
    ) == "multi must be an integer"
    assert node_class.VALIDATE_INPUTS(
        {
            "phylo_hmm_info": "hmm.zip",
            "bin_stats_tree": "stats.tsv",
            "hmmer_tree": ["hmmer.txt"],
            "concatenated_tre": "tree.nwk",
        }
    ) is True


def test_checkm_taxon_set_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["checkm_taxon_set"]

    assert info["display_name"] == "CheckM taxon_set"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Generate a taxonomic-specific CheckM marker set."
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["marker"]
    assert info["required_executables"] == ["checkm"]
    assert info["required_conda_packages"] == ["checkm-genome"]
    assert info["documentation_url"] == "https://github.com/Ecogenomics/CheckM"
    assert info["citation_dois"] == ["10.1101/gr.186072.114"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.186072.114"]
    assert "lineage-specific marker sets" in info["citation_text"]
    assert info["version"] == "1.2.5+galaxy0"
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "checkm taxon_set" in info["search_aliases"]
    assert info["input"]["required"]["rank"][0] == "STRING"
    assert info["input"]["required"]["rank"][1]["options"] == [
        "life",
        "domain",
        "phylum",
        "class",
        "order",
        "family",
        "genus",
        "species",
    ]
    assert info["input"]["required"]["taxon"][0] == "STRING"
    assert info["input"]["required"]["taxon"][1]["default"] == "Prokaryote"


def test_checkm_taxon_set_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("checkm_taxon_set")

    assert node_class.render_command(
        {"rank": "life", "taxon": "Prokaryote", "output": "/work/checkm_taxon_set"}
    ) == [
        "checkm",
        "taxon_set",
        "life",
        "Prokaryote",
        "/work/checkm_taxon_set/marker.tsv",
    ]
    assert node_class.render_command(
        {"rank": "domain", "taxon": "Bacteria", "output": "/work/checkm_taxon_set"}
    ) == [
        "checkm",
        "taxon_set",
        "domain",
        "Bacteria",
        "/work/checkm_taxon_set/marker.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "checkm_taxon_set" / "marker.tsv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "rank is required"
    assert node_class.VALIDATE_INPUTS({"rank": "bad", "taxon": "Prokaryote"}) == (
        "rank must be one of: life, domain, phylum, class, order, family, genus, species"
    )
    assert node_class.VALIDATE_INPUTS({"rank": "life"}) == "taxon is required"
    assert node_class.VALIDATE_INPUTS({"rank": "life", "taxon": "Bacteria"}) == (
        "taxon for rank life must be Prokaryote"
    )
    assert node_class.VALIDATE_INPUTS({"rank": "domain", "taxon": "Eukaryota"}) == (
        "taxon for rank domain must be one of: Archaea, Bacteria"
    )
    assert node_class.VALIDATE_INPUTS({"rank": "genus", "taxon": "Streptococcus"}) is True


def test_checkm_taxonomy_wf_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["checkm_taxonomy_wf"]

    assert info["display_name"] == "CheckM taxonomy_wf"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Analyze genome bins with a shared taxonomic-specific marker set."
    assert info["output"] == ["TSV", "TSV", "DIRECTORY", "TSV", "FILE", "DIRECTORY", "TSV", "TSV"]
    assert info["output_name"] == [
        "results",
        "marker_file",
        "hmmer_analyze",
        "bin_stats_analyze",
        "checkm_hmm_info",
        "hmmer_analyze_ali",
        "bin_stats_ext",
        "marker_gene_stats",
    ]
    assert info["required_executables"] == ["checkm"]
    assert info["required_conda_packages"] == ["checkm-genome"]
    assert info["documentation_url"] == "https://github.com/Ecogenomics/CheckM"
    assert info["citation_dois"] == ["10.1101/gr.186072.114"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.186072.114"]
    assert "lineage-specific marker sets" in info["citation_text"]
    assert info["version"] == "1.2.5+galaxy0"
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "checkm taxonomy_wf" in info["search_aliases"]
    assert info["input"]["required"]["rank"][0] == "STRING"
    assert info["input"]["required"]["rank"][1]["options"] == [
        "life",
        "domain",
        "phylum",
        "class",
        "order",
        "family",
        "genus",
        "species",
    ]
    assert info["input"]["required"]["taxon"][0] == "STRING"
    assert info["input"]["required"]["bins"][0] == "FASTA_LIST"
    assert info["input"]["optional"]["input_mode"][1]["options"] == ["individual", "collection"]
    assert info["input"]["optional"]["ali"][1]["default"] is False
    assert info["input"]["optional"]["aai_strain"][1]["default"] == 0.9
    assert info["input"]["optional"]["extra_outputs"][1]["options"] == [
        "marker_file",
        "hmmer_analyze",
        "bin_stats_analyze",
        "checkm_hmm_info",
        "hmmer_analyze_ali",
        "bin_stats_ext",
        "marker_gene_stats",
    ]


def test_checkm_taxonomy_wf_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("checkm_taxonomy_wf")

    assert node_class.render_command(
        {
            "rank": "domain",
            "taxon": "Bacteria",
            "bins": ["sample A.fasta", "sample B.fasta"],
            "input_mode": "collection",
            "element_identifiers": ["bin/A", "bin B"],
            "ali": True,
            "nt": True,
            "genes": False,
            "individual_markers": True,
            "skip_adj_correction": True,
            "skip_pseudogene_correction": True,
            "aai_strain": 0.95,
            "ignore_thresholds": True,
            "e_value": "1e-20",
            "length": 0.65,
            "threads": 6,
            "output": "/work/checkm_taxonomy_wf",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_taxonomy_wf/bins",
        "/work/checkm_taxonomy_wf/output",
        "&&",
        "ln",
        "-sf",
        "sample A.fasta",
        "/work/checkm_taxonomy_wf/bins/bin_A.fasta",
        "&&",
        "ln",
        "-sf",
        "sample B.fasta",
        "/work/checkm_taxonomy_wf/bins/bin_B.fasta",
        "&&",
        "checkm",
        "taxonomy_wf",
        "domain",
        "Bacteria",
        "/work/checkm_taxonomy_wf/bins",
        "/work/checkm_taxonomy_wf/output",
        "--ali",
        "--nt",
        "--individual_markers",
        "--skip_adj_correction",
        "--skip_pseudogene_correction",
        "--aai_strain",
        "0.95",
        "--ignore_thresholds",
        "--e_value",
        "1e-20",
        "--length",
        "0.65",
        "--file",
        "/work/checkm_taxonomy_wf/results.tsv",
        "--tab_table",
        "--extension",
        "fasta",
        "--threads",
        "6",
    ]
    assert node_class.PLAN_OUTPUTS(
        {
            "taxon": "Bacteria",
            "ali": True,
            "extra_outputs": [
                "marker_file",
                "hmmer_analyze",
                "bin_stats_analyze",
                "checkm_hmm_info",
                "hmmer_analyze_ali",
                "bin_stats_ext",
                "marker_gene_stats",
            ],
        },
        tmp_path,
    ) == [
        tmp_path / "checkm_taxonomy_wf" / "results.tsv",
        tmp_path / "checkm_taxonomy_wf" / "output" / "Bacteria.ms",
        tmp_path / "checkm_taxonomy_wf" / "hmmer_analyze",
        tmp_path / "checkm_taxonomy_wf" / "output" / "storage" / "bin_stats.analyze.tsv",
        tmp_path / "checkm_taxonomy_wf" / "output" / "storage" / "checkm_hmm_info.pkl.gz",
        tmp_path / "checkm_taxonomy_wf" / "hmmer_analyze_ali",
        tmp_path / "checkm_taxonomy_wf" / "output" / "storage" / "bin_stats_ext.tsv",
        tmp_path / "checkm_taxonomy_wf" / "output" / "storage" / "marker_gene_stats.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"ali": False, "extra_outputs": ["hmmer_analyze_ali"]}, tmp_path) == [
        tmp_path / "checkm_taxonomy_wf" / "results.tsv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "rank is required"
    assert node_class.VALIDATE_INPUTS({"rank": "bad", "taxon": "Prokaryote", "bins": ["bin.fna"]}) == (
        "rank must be one of: life, domain, phylum, class, order, family, genus, species"
    )
    assert node_class.VALIDATE_INPUTS({"rank": "life", "bins": ["bin.fna"]}) == "taxon is required"
    assert node_class.VALIDATE_INPUTS({"rank": "life", "taxon": "Bacteria", "bins": ["bin.fna"]}) == (
        "taxon for rank life must be Prokaryote"
    )
    assert node_class.VALIDATE_INPUTS({"rank": "domain", "taxon": "Eukaryota", "bins": ["bin.fna"]}) == (
        "taxon for rank domain must be one of: Archaea, Bacteria"
    )
    assert node_class.VALIDATE_INPUTS({"rank": "domain", "taxon": "Bacteria"}) == (
        "at least one bins value is required"
    )
    assert node_class.VALIDATE_INPUTS({"rank": "domain", "taxon": "Bacteria", "bins": ["bin.fna"], "threads": 0}) == (
        "threads must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS(
        {"rank": "domain", "taxon": "Bacteria", "bins": ["bin.fna"], "aai_strain": 1.2}
    ) == "aai_strain must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS(
        {"rank": "domain", "taxon": "Bacteria", "bins": ["bin.fna"], "extra_outputs": ["bad"]}
    ) == (
        "extra_outputs values must be one of: marker_file, hmmer_analyze, bin_stats_analyze, checkm_hmm_info, hmmer_analyze_ali, bin_stats_ext, marker_gene_stats"
    )
    assert node_class.VALIDATE_INPUTS({"rank": "domain", "taxon": "Bacteria", "bins": ["bin.fna"]}) is True


def test_checkm_tetra_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["checkm_tetra"]

    assert info["display_name"] == "CheckM tetra"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Calculate tetranucleotide signatures for FASTA sequences."
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["tetra_profile"]
    assert info["required_executables"] == ["checkm"]
    assert info["required_conda_packages"] == ["checkm-genome"]
    assert info["documentation_url"] == "https://github.com/Ecogenomics/CheckM"
    assert info["citation_dois"] == ["10.1101/gr.186072.114"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.186072.114"]
    assert "lineage-specific marker sets" in info["citation_text"]
    assert info["version"] == "1.2.5+galaxy0"
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "checkm tetra" in info["search_aliases"]
    assert info["input"]["required"]["seq_file"][0] == "FASTA"
    assert info["input"]["optional"]["threads"][1]["default"] == 1


def test_checkm_tetra_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("checkm_tetra")

    assert node_class.render_command(
        {"seq_file": "637000110.fna", "threads": 4, "output": "/work/checkm_tetra"}
    ) == [
        "checkm",
        "tetra",
        "637000110.fna",
        "/work/checkm_tetra/tetra_profile.tsv",
        "--threads",
        "4",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "checkm_tetra" / "tetra_profile.tsv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "seq_file is required"
    assert node_class.VALIDATE_INPUTS({"seq_file": "seqs.fna", "threads": "bad"}) == "threads must be an integer"
    assert node_class.VALIDATE_INPUTS({"seq_file": "seqs.fna", "threads": 0}) == "threads must be >= 1"
    assert node_class.VALIDATE_INPUTS({"seq_file": "seqs.fna"}) is True


def test_checkm_plot_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["checkm_plot"]

    assert info["display_name"] == "CheckM plot"
    assert info["category"] == "visualization"
    assert info["description"] == "Generate CheckM genome-bin quality assessment plots."
    assert info["output"] == ["DIRECTORY"] * 7
    assert info["output_name"] == [
        "gc_plot",
        "coding_plot",
        "tetra_plot",
        "dist_plot",
        "nx_plot",
        "len_hist",
        "marker_plot",
    ]
    assert info["required_executables"] == ["checkm"]
    assert info["required_conda_packages"] == ["checkm-genome"]
    assert info["documentation_url"] == "https://github.com/Ecogenomics/CheckM"
    assert info["citation_dois"] == ["10.1101/gr.186072.114"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.186072.114"]
    assert "lineage-specific marker sets" in info["citation_text"]
    assert info["version"] == "1.2.5+galaxy0"
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "checkm plot" in info["search_aliases"]
    assert info["input"]["required"]["bins"][0] == "FASTA_LIST"
    assert info["input"]["required"]["plot_command"][1]["options"] == [
        "gc_plot",
        "coding_plot",
        "tetra_plot",
        "dist_plot",
        "nx_plot",
        "len_hist",
        "marker_plot",
    ]
    assert info["input"]["optional"]["image_type"][1]["options"] == ["eps", "pdf", "png", "svg"]
    assert info["input"]["optional"]["dist_value"][1]["default"] == 95
    assert info["input"]["optional"]["gff"][0] == "GFF_LIST"
    assert info["input"]["optional"]["tetra_profile"][0] == "TSV"
    assert info["input"]["optional"]["marker_gene_stats"][0] == "TSV"


def test_checkm_plot_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("checkm_plot")

    assert node_class.render_command(
        {
            "bins": ["sample A.fasta", "sample B.fasta"],
            "input_mode": "collection",
            "element_identifiers": ["bin/A", "bin B"],
            "plot_command": "gc_plot",
            "dist_value": 95,
            "image_type": "eps",
            "dpi": 300,
            "font_size": 10,
            "width": 7.5,
            "height": 4.5,
            "output": "/work/checkm_plot",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_plot/bins",
        "/work/checkm_plot/gc_plot",
        "&&",
        "ln",
        "-sf",
        "sample A.fasta",
        "/work/checkm_plot/bins/bin_A.fasta",
        "&&",
        "ln",
        "-sf",
        "sample B.fasta",
        "/work/checkm_plot/bins/bin_B.fasta",
        "&&",
        "checkm",
        "gc_plot",
        "/work/checkm_plot/bins",
        "/work/checkm_plot/gc_plot",
        "95",
        "--extension",
        "fasta",
        "--image_type",
        "eps",
        "--dpi",
        "300",
        "--font_size",
        "10",
        "--width",
        "7.5",
        "--height",
        "4.5",
    ]
    assert node_class.PLAN_OUTPUTS({"plot_command": "gc_plot"}, tmp_path) == [
        tmp_path / "checkm_plot" / "gc_plot",
    ]

    assert node_class.render_command(
        {
            "bins": ["bin one.fna"],
            "input_mode": "individual",
            "plot_command": "marker_plot",
            "genes_fna": ["genes A.fna", "genes#2.fna"],
            "genes_element_identifiers": ["bin/A", "bin 2"],
            "marker_gene_stats": "marker stats.tsv",
            "bin_stats_ext": "bin stats ext.tsv",
            "image_type": "png",
            "dpi": 600,
            "font_size": 8,
            "width": 6.5,
            "height": 3.5,
            "fig_padding": 0.3,
            "output": "/work/checkm_plot",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_plot/bins",
        "/work/checkm_plot/marker_plot",
        "&&",
        "ln",
        "-sf",
        "bin one.fna",
        "/work/checkm_plot/bins/bin_one.fna.fasta",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_plot/inputs/storage",
        "&&",
        "cp",
        "marker stats.tsv",
        "/work/checkm_plot/inputs/storage/marker_gene_stats.tsv",
        "&&",
        "cp",
        "bin stats ext.tsv",
        "/work/checkm_plot/inputs/storage/bin_stats_ext.tsv",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_plot/inputs/bins/bin_A",
        "&&",
        "cp",
        "genes A.fna",
        "/work/checkm_plot/inputs/bins/bin_A/genes.faa",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_plot/inputs/bins/bin_2",
        "&&",
        "cp",
        "genes#2.fna",
        "/work/checkm_plot/inputs/bins/bin_2/genes.faa",
        "&&",
        "checkm",
        "marker_plot",
        "/work/checkm_plot/inputs",
        "/work/checkm_plot/bins",
        "/work/checkm_plot/marker_plot",
        "--extension",
        "fasta",
        "--image_type",
        "png",
        "--dpi",
        "600",
        "--font_size",
        "8",
        "--width",
        "6.5",
        "--height",
        "3.5",
        "--fig_padding",
        "0.3",
    ]
    assert node_class.PLAN_OUTPUTS({"plot_command": "marker_plot"}, tmp_path) == [
        tmp_path / "checkm_plot" / "marker_plot",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "at least one bins value is required"
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "plot_command": "bad"}) == (
        "plot_command must be one of: gc_plot, coding_plot, tetra_plot, dist_plot, nx_plot, len_hist, marker_plot"
    )
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "input_mode": "bad"}) == (
        "input_mode must be one of: individual, collection"
    )
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "plot_command": "coding_plot"}) == (
        "at least one gff value is required for coding_plot"
    )
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "plot_command": "tetra_plot"}) == (
        "tetra_profile is required for tetra_plot"
    )
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "plot_command": "marker_plot"}) == (
        "at least one genes_fna value is required for marker_plot"
    )
    assert node_class.VALIDATE_INPUTS(
        {"bins": ["bin.fna"], "plot_command": "marker_plot", "genes_fna": ["genes.fna"]}
    ) == "marker_gene_stats is required for marker_plot"
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "plot_command": "gc_plot", "image_type": "jpg"}) == (
        "image_type must be one of: eps, pdf, png, svg"
    )
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "plot_command": "gc_plot", "dpi": -1}) == "dpi must be >= 0"
    assert node_class.VALIDATE_INPUTS({"bins": ["bin.fna"], "plot_command": "gc_plot"}) is True


def test_checkm_analyze_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["checkm_analyze"]

    assert info["display_name"] == "CheckM analyze"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Identify marker genes in genome bins and calculate genome statistics."
    assert info["output"] == ["DIRECTORY", "TSV", "FILE", "DIRECTORY", "DIRECTORY"]
    assert info["output_name"] == [
        "hmmer_analyze",
        "bin_stats_analyze",
        "checkm_hmm_info",
        "hmmer_analyze_ali",
        "aai_qa",
    ]
    assert info["required_executables"] == ["checkm"]
    assert info["required_conda_packages"] == ["checkm-genome"]
    assert info["documentation_url"] == "https://github.com/Ecogenomics/CheckM"
    assert info["citation_dois"] == ["10.1101/gr.186072.114"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.186072.114"]
    assert "lineage-specific marker sets" in info["citation_text"]
    assert info["version"] == "1.2.5+galaxy0"
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "checkm analyze" in info["search_aliases"]
    assert info["input"]["required"]["bins"][0] == "FASTA_LIST"
    assert info["input"]["required"]["marker_file"][0] == "TSV"
    assert info["input"]["optional"]["input_mode"][1]["options"] == ["individual", "collection"]
    assert info["input"]["optional"]["ali"][1]["default"] is False
    assert info["input"]["optional"]["extra_outputs"][1]["options"] == ["hmmer_analyze_ali"]


def test_checkm_analyze_renders_collection_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("checkm_analyze")

    assert node_class.render_command(
        {
            "marker_file": "lineage marker set.tsv",
            "bins": ["sample A.fasta", "sample B.fasta"],
            "input_mode": "collection",
            "element_identifiers": ["bin/A", "bin B"],
            "ali": True,
            "nt": True,
            "genes": False,
            "threads": 6,
            "output": "/work/checkm_analyze",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_analyze/bins",
        "/work/checkm_analyze/output",
        "&&",
        "ln",
        "-sf",
        "sample A.fasta",
        "/work/checkm_analyze/bins/bin_A.fasta",
        "&&",
        "ln",
        "-sf",
        "sample B.fasta",
        "/work/checkm_analyze/bins/bin_B.fasta",
        "&&",
        "checkm",
        "analyze",
        "lineage marker set.tsv",
        "/work/checkm_analyze/bins",
        "/work/checkm_analyze/output",
        "--ali",
        "--nt",
        "--extension",
        "fasta",
        "--threads",
        "6",
        *_collected("checkm_analyze", "hmmer_analyze", "hmmer.analyze.txt", ".hmmer.analyze.txt"),
    ]
    assert node_class.PLAN_OUTPUTS({"extra_outputs": ["hmmer_analyze_ali"], "ali": True}, tmp_path) == [
        tmp_path / "checkm_analyze" / "hmmer_analyze",
        tmp_path / "checkm_analyze" / "output" / "storage" / "bin_stats.analyze.tsv",
        tmp_path / "checkm_analyze" / "output" / "storage" / "checkm_hmm_info.pkl.gz",
        tmp_path / "checkm_analyze" / "hmmer_analyze_ali",
        tmp_path / "checkm_analyze" / "output" / "storage" / "aai_qa",
    ]


def test_checkm_analyze_renders_individual_gene_bins_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("checkm_analyze")

    assert node_class.render_command(
        {
            "marker_file": "lineage_marker_set.tsv",
            "bins": ["bin one.faa", "bin#2.faa"],
            "input_mode": "individual",
            "ali": False,
            "nt": False,
            "genes": True,
            "threads": 2,
            "output": "/work/checkm_analyze",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_analyze/bins",
        "/work/checkm_analyze/output",
        "&&",
        "ln",
        "-sf",
        "bin one.faa",
        "/work/checkm_analyze/bins/bin_one.faa.fasta",
        "&&",
        "ln",
        "-sf",
        "bin#2.faa",
        "/work/checkm_analyze/bins/bin_2.faa.fasta",
        "&&",
        "checkm",
        "analyze",
        "lineage_marker_set.tsv",
        "/work/checkm_analyze/bins",
        "/work/checkm_analyze/output",
        "--genes",
        "--extension",
        "fasta",
        "--threads",
        "2",
        *_collected("checkm_analyze", "hmmer_analyze", "hmmer.analyze.txt", ".hmmer.analyze.txt"),
    ]
    assert node_class.PLAN_OUTPUTS({"extra_outputs": ["hmmer_analyze_ali"], "ali": False}, tmp_path) == [
        tmp_path / "checkm_analyze" / "hmmer_analyze",
        tmp_path / "checkm_analyze" / "output" / "storage" / "bin_stats.analyze.tsv",
        tmp_path / "checkm_analyze" / "output" / "storage" / "checkm_hmm_info.pkl.gz",
        tmp_path / "checkm_analyze" / "output" / "storage" / "aai_qa",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "marker_file is required"
    assert node_class.VALIDATE_INPUTS({"marker_file": "markers.tsv"}) == "at least one bins value is required"
    assert node_class.VALIDATE_INPUTS({"marker_file": "markers.tsv", "bins": ["bin.fna"], "input_mode": "bad"}) == (
        "input_mode must be one of: individual, collection"
    )
    assert node_class.VALIDATE_INPUTS({"marker_file": "markers.tsv", "bins": ["bin.fna"], "threads": 0}) == (
        "threads must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS(
        {"marker_file": "markers.tsv", "bins": ["bin.fna"], "extra_outputs": ["bad"]}
    ) == "extra_outputs values must be one of: hmmer_analyze_ali"
    assert node_class.VALIDATE_INPUTS({"marker_file": "markers.tsv", "bins": ["bin.fna"]}) is True


def test_checkm_qa_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["checkm_qa"]

    assert info["display_name"] == "CheckM qa"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Assess genome bins for completeness and contamination from CheckM analyze outputs."
    assert info["output"] == ["TSV", "TSV", "TSV"]
    assert info["output_name"] == ["output", "bin_stats_ext", "marker_gene_stats"]
    assert info["required_executables"] == ["checkm"]
    assert info["required_conda_packages"] == ["checkm-genome"]
    assert info["documentation_url"] == "https://github.com/Ecogenomics/CheckM"
    assert info["citation_dois"] == ["10.1101/gr.186072.114"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.186072.114"]
    assert "lineage-specific marker sets" in info["citation_text"]
    assert info["version"] == "1.2.5+galaxy0"
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "checkm qa" in info["search_aliases"]
    assert info["input"]["required"]["marker_file"][0] == "TSV"
    assert info["input"]["required"]["checkm_hmm_info"][0] == "FILE"
    assert info["input"]["required"]["bin_stats_analyze"][0] == "TSV"
    assert info["input"]["required"]["hmmer_analyze"][0] == "TXT"
    assert info["input"]["optional"]["out_format"][1]["options"] == ["1", "2", "3", "4", "5", "6", "7", "8", "9"]
    assert info["input"]["optional"]["aai_strain"][1]["default"] == 0.9
    assert info["input"]["optional"]["extra_outputs"][1]["options"] == ["marker_gene_stats"]


def test_checkm_qa_renders_summary_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("checkm_qa")

    assert node_class.render_command(
        {
            "marker_file": "lineage marker set.tsv",
            "checkm_hmm_info": "checkm_hmm_info.pkl.gz",
            "bin_stats_analyze": "bin_stats.analyze.tsv",
            "hmmer_analyze": ["637000110 hmmer.txt", "bin#2 hmmer.txt"],
            "element_identifiers": ["637000110", "bin#2"],
            "out_format": "1",
            "exclude_markers": "exclude markers.txt",
            "individual_markers": True,
            "skip_adj_correction": True,
            "skip_pseudogene_correction": True,
            "aai_strain": 0.95,
            "ignore_thresholds": True,
            "e_value": "1e-20",
            "length": 0.65,
            "coverage": "coverage.tsv",
            "threads": 5,
            "extra_outputs": ["marker_gene_stats"],
            "output": "/work/checkm_qa",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_qa/output/storage",
        "&&",
        "cp",
        "checkm_hmm_info.pkl.gz",
        "/work/checkm_qa/output/storage/checkm_hmm_info.pkl.gz",
        "&&",
        "cp",
        "bin_stats.analyze.tsv",
        "/work/checkm_qa/output/storage/bin_stats.analyze.tsv",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_qa/output/bins/637000110",
        "&&",
        "cp",
        "637000110 hmmer.txt",
        "/work/checkm_qa/output/bins/637000110/hmmer.analyze.txt",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_qa/output/bins/bin_2",
        "&&",
        "cp",
        "bin#2 hmmer.txt",
        "/work/checkm_qa/output/bins/bin_2/hmmer.analyze.txt",
        "&&",
        "checkm",
        "qa",
        "lineage marker set.tsv",
        "/work/checkm_qa/output",
        "--out_format",
        "1",
        "--tab_table",
        "--file",
        "/work/checkm_qa/output.tsv",
        "--exclude_markers",
        "exclude markers.txt",
        "--individual_markers",
        "--skip_adj_correction",
        "--skip_pseudogene_correction",
        "--aai_strain",
        "0.95",
        "--ignore_thresholds",
        "--e_value",
        "1e-20",
        "--length",
        "0.65",
        "--coverage_file",
        "coverage.tsv",
        "--threads",
        "5",
    ]
    assert node_class.PLAN_OUTPUTS({"extra_outputs": ["marker_gene_stats"]}, tmp_path) == [
        tmp_path / "checkm_qa" / "output.tsv",
        tmp_path / "checkm_qa" / "output" / "storage" / "bin_stats_ext.tsv",
        tmp_path / "checkm_qa" / "output" / "storage" / "marker_gene_stats.tsv",
    ]


def test_checkm_qa_renders_sequence_output_command_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("checkm_qa")

    assert node_class.render_command(
        {
            "marker_file": "lineage_marker_set.tsv",
            "checkm_hmm_info": "checkm_hmm_info.pkl.gz",
            "bin_stats_analyze": "bin_stats.analyze.tsv",
            "hmmer_analyze": ["hmmer.analyze.txt"],
            "element_identifiers": ["bin/A"],
            "out_format": "9",
            "genes_faa": ["genes.faa"],
            "genes_element_identifiers": ["bin/A"],
            "individual_markers": False,
            "skip_adj_correction": False,
            "skip_pseudogene_correction": False,
            "aai_strain": 0.9,
            "ignore_thresholds": False,
            "e_value": "1e-10",
            "length": 0.7,
            "threads": 2,
            "output": "/work/checkm_qa",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/checkm_qa/output/storage",
        "&&",
        "cp",
        "checkm_hmm_info.pkl.gz",
        "/work/checkm_qa/output/storage/checkm_hmm_info.pkl.gz",
        "&&",
        "cp",
        "bin_stats.analyze.tsv",
        "/work/checkm_qa/output/storage/bin_stats.analyze.tsv",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_qa/output/bins/bin_A",
        "&&",
        "cp",
        "hmmer.analyze.txt",
        "/work/checkm_qa/output/bins/bin_A/hmmer.analyze.txt",
        "&&",
        "mkdir",
        "-p",
        "/work/checkm_qa/output/bins/bin_A",
        "&&",
        "cp",
        "genes.faa",
        "/work/checkm_qa/output/bins/bin_A/genes.faa",
        "&&",
        "checkm",
        "qa",
        "lineage_marker_set.tsv",
        "/work/checkm_qa/output",
        "--out_format",
        "9",
        "--tab_table",
        "--file",
        "/work/checkm_qa/output.tsv",
        "--aai_strain",
        "0.9",
        "--e_value",
        "1e-10",
        "--length",
        "0.7",
        "--threads",
        "2",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "checkm_qa" / "output.tsv",
        tmp_path / "checkm_qa" / "output" / "storage" / "bin_stats_ext.tsv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "marker_file is required"
    assert node_class.VALIDATE_INPUTS({"marker_file": "markers.tsv"}) == "checkm_hmm_info is required"
    assert node_class.VALIDATE_INPUTS({"marker_file": "markers.tsv", "checkm_hmm_info": "hmm.zip"}) == (
        "bin_stats_analyze is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"marker_file": "markers.tsv", "checkm_hmm_info": "hmm.zip", "bin_stats_analyze": "stats.tsv"}
    ) == "at least one hmmer_analyze value is required"
    assert node_class.VALIDATE_INPUTS(
        {
            "marker_file": "markers.tsv",
            "checkm_hmm_info": "hmm.zip",
            "bin_stats_analyze": "stats.tsv",
            "hmmer_analyze": ["hmmer.txt"],
            "out_format": "10",
        }
    ) == "out_format must be one of: 1, 2, 3, 4, 5, 6, 7, 8, 9"
    assert node_class.VALIDATE_INPUTS(
        {
            "marker_file": "markers.tsv",
            "checkm_hmm_info": "hmm.zip",
            "bin_stats_analyze": "stats.tsv",
            "hmmer_analyze": ["hmmer.txt"],
            "out_format": "9",
        }
    ) == "genes_faa is required when out_format is 9"
    assert node_class.VALIDATE_INPUTS(
        {
            "marker_file": "markers.tsv",
            "checkm_hmm_info": "hmm.zip",
            "bin_stats_analyze": "stats.tsv",
            "hmmer_analyze": ["hmmer.txt"],
            "aai_strain": 1.2,
        }
    ) == "aai_strain must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS(
        {
            "marker_file": "markers.tsv",
            "checkm_hmm_info": "hmm.zip",
            "bin_stats_analyze": "stats.tsv",
            "hmmer_analyze": ["hmmer.txt"],
            "extra_outputs": ["bad"],
        }
    ) == "extra_outputs values must be one of: marker_gene_stats"
    assert node_class.VALIDATE_INPUTS(
        {
            "marker_file": "markers.tsv",
            "checkm_hmm_info": "hmm.zip",
            "bin_stats_analyze": "stats.tsv",
            "hmmer_analyze": ["hmmer.txt"],
        }
    ) is True


def test_checkm_nodes_name_the_output_a_file_belongs_to(tmp_path: Path) -> None:
    def named(node_id: str, inputs: dict[str, object]) -> dict[str, str]:
        node_class = _node_class(node_id)
        mapped = node_class.MAP_PLANNED_OUTPUTS(node_class.PLAN_OUTPUTS(inputs, tmp_path))
        assert set(mapped) <= set(node_class.RETURN_NAMES)
        return {name: path.name for name, path in mapped.items()}

    assert named("checkm_tree_qa", {"out_format": "3"}) == {"output_f3": "output_f3.nwk"}
    assert named("checkm_tree_qa", {"out_format": "5"}) == {"output_f5": "output_f5.aln.fasta"}
    assert named("checkm_plot", {"plot_command": "nx_plot"}) == {"nx_plot": "nx_plot"}
    assert named("checkm_analyze", {}) == {
        "hmmer_analyze": "hmmer_analyze",
        "bin_stats_analyze": "bin_stats.analyze.tsv",
        "checkm_hmm_info": "checkm_hmm_info.pkl.gz",
        "aai_qa": "aai_qa",
    }


def test_checkm2_leaves_its_output_folder_to_the_tool(tmp_path: Path) -> None:
    _node_class("checkm2").PLAN_OUTPUTS({}, tmp_path)

    assert list((tmp_path / "checkm2").iterdir()) == []


def test_checkm_makes_no_folder_that_looks_like_a_bin(tmp_path: Path) -> None:
    for node_id in ("checkm_lineage_wf", "checkm_tree", "checkm_analyze", "checkm_taxonomy_wf"):
        node_class = _node_class(node_id)
        node_class.PLAN_OUTPUTS(
            {"taxon": "Bacteria", "ali": True, "nt": True, "extra_outputs": node_class.EXTRA_OUTPUT_OPTIONS}, tmp_path
        )
        assert not (tmp_path / node_id / "output" / "bins").exists()


def test_checkm_hits_carry_the_name_of_their_bin(tmp_path: Path) -> None:
    node_class = _node_class("checkm_qa")
    hits = tmp_path / "hmmer_analyze"
    hits.mkdir()
    for name in ("bin.1", "bin.2.fa"):
        (hits / f"{name}.hmmer.analyze.txt").write_text("", encoding="utf-8")
    stats = tmp_path / "bin_stats.analyze.tsv"
    stats.write_text("bin.1\t{}\nbin.2.fa\t{}\n", encoding="utf-8")
    inputs = {
        "marker_file": "markers.tsv",
        "checkm_hmm_info": "info.pkl.gz",
        "bin_stats_analyze": str(stats),
        "hmmer_analyze": str(hits),
    }

    assert node_class.VALIDATE_INPUTS(inputs) is True
    files = node_class._hmmer_analyze(inputs)
    assert node_class._element_identifiers(inputs, files, "hmmer.analyze.txt") == ["bin.1", "bin.2.fa"]
    assert "cannot be combined with a folder" in str(
        node_class.VALIDATE_INPUTS({**inputs, "element_identifiers": ["a", "b"]})
    )
    (hits / "bin.1.hmmer.analyze.txt").unlink()
    assert "no file for the bins bin.1" in str(node_class.VALIDATE_INPUTS(inputs))
    (hits / "bin.2.fa.hmmer.analyze.txt").unlink()
    assert "there is no hmmer.analyze.txt file" in str(node_class.VALIDATE_INPUTS(inputs))
    assert "would both be named bin" in str(
        node_class.VALIDATE_INPUTS({**inputs, "hmmer_analyze": ["a/bin.txt", "b/bin.txt"]})
    )


@pytest.mark.skipif(os.name == "nt", reason="runs the POSIX find and sh")
def test_the_collect_step_names_each_file_after_its_bin(tmp_path: Path) -> None:
    node_class = _node_class("checkm_tree")
    for name in ("bin 1", "bin.2"):
        folder = tmp_path / "output" / "bins" / name
        folder.mkdir(parents=True)
        (folder / "genes.faa").write_text(name, encoding="utf-8")
    command: list[str] = []
    node_class._collect_per_bin_files(command, str(tmp_path), "genes_faa")
    find = command[command.index("find") :]
    (tmp_path / "genes_faa").mkdir()

    assert shutil.which("find")
    subprocess.run(find, check=True)

    collected = {path.name: path.read_text(encoding="utf-8") for path in (tmp_path / "genes_faa").iterdir()}
    assert collected == {"bin 1.faa": "bin 1", "bin.2.faa": "bin.2"}
