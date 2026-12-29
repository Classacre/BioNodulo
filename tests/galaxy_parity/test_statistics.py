from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_clustering_from_distmat_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["clustering_from_distmat"]

    assert node_info["display_name"] == "Distance matrix-based hierarchical clustering"
    assert node_info["category"] == "clustering"
    assert node_info["description"] == "Cluster samples from a symmetric distance matrix with SciPy hierarchical clustering."
    assert node_info["input"]["required"]["distmat"][0] == "TSV"
    assert node_info["input"]["optional"]["method"][1]["default"] == "average"
    assert node_info["input"]["optional"]["method"][1]["options"] == [
        "single",
        "complete",
        "average",
        "weighted",
        "centroid",
        "median",
        "ward",
    ]
    assert node_info["input"]["optional"]["missing_names"][1]["default"] == ""
    assert node_info["input"]["optional"]["missing_names"][1]["options"] == ["", "--nr", "--nc"]
    assert node_info["input"]["optional"]["cluster_assignment"][1]["default"] == "dendrogram-only"
    assert node_info["input"]["optional"]["cluster_assignment"][1]["options"] == [
        "dendrogram-only",
        "n-cluster",
        "height",
    ]
    assert node_info["input"]["optional"]["n_cluster"][1]["default"] == 5
    assert node_info["input"]["optional"]["n_cluster"][1]["min"] == 1
    assert node_info["input"]["optional"]["height"][1]["default"] == 5.0
    assert node_info["input"]["optional"]["min_cluster_size"][1]["default"] == 2
    assert node_info["input"]["optional"]["generate_dendrogram"][1]["default"] is False
    assert node_info["input"]["optional"]["script_path"][1]["default"] == "clustering_from_distmat.py"
    assert node_info["output"] == ["PHYLOGENY_TREE", "TSV"]
    assert node_info["output_name"] == ["clustering_dendrogram", "clustering_assignment"]
    assert node_info["required_executables"] == ["python"]
    assert node_info["required_conda_packages"] == ["python", "scipy", "pandas"]
    assert node_info["documentation_url"] == "https://docs.scipy.org/doc/scipy/reference/cluster.hierarchy.html"
    assert node_info["citation_dois"] == ["10.1038/s41592-019-0686-2"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1038/s41592-019-0686-2"]
    assert "SciPy" in node_info["citation_text"]
    assert "distance matrix" in node_info["search_aliases"]
    assert "cut_tree" in node_info["search_aliases"]
    assert node_info["version"] == "1.1.2+galaxy0"


def test_clustering_from_distmat_renders_default_dendrogram_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("clustering_from_distmat")
    inputs = {
        "distmat": "sample distances.tsv",
        "output": "/work/clustering_from_distmat",
    }

    with pytest.raises(ValueError, match="needs the helper script clustering_from_distmat.py"):
        node_class.render_command(inputs)
    helper = _galaxy_helper(tmp_path, "clustering_from_distmat.py") / "clustering_from_distmat.py"
    assert node_class.render_command({**inputs, "script_path": str(helper)}) == (
        "mkdir -p /work/clustering_from_distmat && cd /work/clustering_from_distmat && "
        f"python {shlex.quote(str(helper))} 'sample distances.tsv' result --method average --newick && "
        "mv result.tree clustering_dendrogram.newick"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "clustering_from_distmat" / "clustering_dendrogram.newick",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "distmat is required"
    assert node_class.VALIDATE_INPUTS({"distmat": "dist.tsv", "method": "bad"}) == (
        "method must be one of: single, complete, average, weighted, centroid, median, ward"
    )
    assert node_class.VALIDATE_INPUTS({"distmat": "dist.tsv", "missing_names": "--bad"}) == (
        "missing_names must be one of: , --nr, --nc"
    )
    assert node_class.VALIDATE_INPUTS({"distmat": "dist.tsv", "cluster_assignment": "bad"}) == (
        "cluster_assignment must be one of: dendrogram-only, n-cluster, height"
    )
    assert node_class.VALIDATE_INPUTS({"distmat": "dist.tsv", "cluster_assignment": "n-cluster", "n_cluster": 0}) == (
        "n_cluster must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"distmat": "dist.tsv", "cluster_assignment": "height", "height": "bad"}) == (
        "height must be numeric"
    )
    assert node_class.VALIDATE_INPUTS({"distmat": "dist.tsv", "cluster_assignment": "height", "min_cluster_size": 0}) == (
        "min_cluster_size must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"distmat": "dist.tsv"}) is True


def test_clustering_from_distmat_renders_assignment_modes_and_optional_dendrogram(tmp_path: Path) -> None:
    node_class = _node_class("clustering_from_distmat")
    helper = _galaxy_helper(tmp_path, "clustering_from_distmat.py") / "clustering_from_distmat.py"

    assert node_class.render_command(
        {
            "distmat": "matrix_nr.tsv",
            "method": "complete",
            "missing_names": "--nr",
            "cluster_assignment": "n-cluster",
            "n_cluster": 4,
            "min_cluster_size": 1,
            "generate_dendrogram": True,
            "script_path": str(helper),
            "output": "/work/clustering_from_distmat",
        }
    ) == (
        "mkdir -p /work/clustering_from_distmat && cd /work/clustering_from_distmat && "
        f"python {shlex.quote(str(helper))} matrix_nr.tsv result --method complete --nr --newick "
        "--n-clusters 4 --min-cluster-size 1 && mv result.tree clustering_dendrogram.newick && "
        "mv result.cluster_assignments.tsv clustering_assignment.tsv"
    )
    assert node_class.render_command(
        {
            "distmat": "matrix_nc.tsv",
            "missing_names": "--nc",
            "cluster_assignment": "height",
            "height": 18,
            "script_path": str(helper),
            "output": "/work/clustering_from_distmat",
        }
    ) == (
        "mkdir -p /work/clustering_from_distmat && cd /work/clustering_from_distmat && "
        f"python {shlex.quote(str(helper))} matrix_nc.tsv result --method average --nc --newick --height 18 && "
        "mv result.cluster_assignments.tsv clustering_assignment.tsv"
    )
    assert node_class.PLAN_OUTPUTS({"cluster_assignment": "n-cluster"}, tmp_path) == [
        tmp_path / "clustering_from_distmat" / "clustering_assignment.tsv",
    ]
    assert node_class.PLAN_OUTPUTS(
        {"cluster_assignment": "n-cluster", "generate_dendrogram": True},
        tmp_path,
    ) == [
        tmp_path / "clustering_from_distmat" / "clustering_dendrogram.newick",
        tmp_path / "clustering_from_distmat" / "clustering_assignment.tsv",
    ]


def test_aldex2_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["aldex2"]

    assert info["display_name"] == "ALDEx2"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Differential abundance analysis with ALDEx2 compositional data methods."
    assert info["input"]["required"]["reads"][0] == "TSV"
    assert info["input"]["required"]["group_names"][1]["multiple"] is True
    assert info["input"]["required"]["num_cols"][1]["multiple"] is True
    assert info["input"]["optional"]["analysis_type"][1]["options"] == [
        "aldex",
        "aldex_corr",
        "aldex_effect",
        "aldex_expected_distance",
        "aldex_kw",
        "aldex_plot",
        "aldex_plot_feature",
        "aldex_ttest",
    ]
    assert info["input"]["optional"]["denom"][1]["options"] == ["all", "median", "iqlr", "zero", "lvha"]
    assert info["input"]["optional"]["group_nums"][1]["multiple"] is True
    assert info["output"] == ["TSV", "TSV", "TSV", "IMAGE", "TSV", "IMAGE", "IMAGE", "TSV", "PDF"]
    assert info["output_name"] == [
        "aldex",
        "aldex_corr",
        "aldex_effect",
        "aldex_expected_distance",
        "aldex_kw",
        "aldex_plot",
        "aldex_plot_feature",
        "aldex_ttest",
        "aldex_ttest_plot",
    ]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["bioconductor-aldex2", "r-data.table", "r-optparse", "r-qgraph"]
    assert info["documentation_url"] == "https://bioconductor.org/packages/ALDEx2"
    assert info["citation_dois"] == [
        "10.1371/journal.pone.0067019",
        "10.1186/2049-2618-2-15",
        "10.1080/10618600.2015.1131161",
    ]
    assert "ANOVA-Like Differential Expression (ALDEx) Analysis for Mixed Population RNA-Seq" in info["citation_text"]
    assert "Unifying the analysis of high-throughput sequencing datasets" in info["citation_text"]
    assert "Displaying Variation in Large Datasets" in info["citation_text"]
    assert "ALDEx2 differential abundance" in info["search_aliases"]


def test_aldex2_renders_mode_specific_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("aldex2")

    assert node_class.render_command(
        {
            "reads": "reads.tabular",
            "group_names": ["NS", "S"],
            "num_cols": [7, 7],
            "num_mc_samples": 256,
            "denom": "zero",
            "analysis_type": "aldex",
            "aldex_test": "kw",
            "effect": False,
            "include_sample_summary": True,
            "iterate": True,
            "script_path": "aldex2.R",
            "output": "/work/aldex2",
        }
    ) == (
        "Rscript aldex2.R --reads reads.tabular --group_names NS,S --num_cols 7,7 --num_mc_samples 256 "
        "--denom zero --analysis_type aldex --aldex_test kw --effect false --include_sample_summary true "
        "--iterate true --output /work/aldex2/output_aldex.tsv"
    )

    corr_command = node_class.render_command(
        {
            "reads": "reads.tabular",
            "group_names": ["NS", "S"],
            "num_cols": [7, 7],
            "analysis_type": "aldex_corr",
            "group_nums": [1, 2],
            "num_cols_in_groups": [7, 7],
            "script_path": "aldex2.R",
            "output": "/work/aldex2",
        }
    )
    assert "--analysis_type aldex_corr --group_nums 1,2 --num_cols_in_groups 7,7" in corr_command
    assert corr_command.endswith("--output /work/aldex2/output_aldex_corr.tsv")

    plot_command = node_class.render_command(
        {
            "reads": "reads.tabular",
            "group_names": ["Group A", "Group B"],
            "num_cols": [3, 3],
            "analysis_type": "aldex_plot",
            "plot_type": "MW",
            "plot_test": "wilcox",
            "cutoff_pval": 0.05,
            "cutoff_effect": 2,
            "xlab": "Effect size",
            "ylab": "Expected p",
            "script_path": "aldex2.R",
            "output": "/work/aldex2",
        }
    )
    assert "--group_names 'Group A,Group B'" in plot_command
    assert "--plot_type MW --plot_test wilcox --cutoff_pval 0.05 --cutoff_effect 2" in plot_command
    assert "--xlab 'Effect size' --ylab 'Expected p'" in plot_command
    assert plot_command.endswith("--output /work/aldex2/output_aldex_plot.png")

    ttest_command = node_class.render_command(
        {
            "reads": "reads.tabular",
            "group_names": ["NS", "S"],
            "num_cols": [7, 7],
            "analysis_type": "aldex_ttest",
            "paired_test": True,
            "hist_plot": True,
            "script_path": "aldex2.R",
            "output": "/work/aldex2",
        }
    )
    assert ttest_command.endswith(
        "--output /work/aldex2/output_aldex_ttest.tsv && mv Rplots.pdf /work/aldex2/output_aldex_ttest_plot.pdf"
    )
    ttest_without_hist_command = node_class.render_command(
        {
            "reads": "reads.tabular",
            "group_names": ["NS", "S"],
            "num_cols": [7, 7],
            "analysis_type": "aldex_ttest",
            "hist_plot": "false",
            "script_path": "aldex2.R",
            "output": "/work/aldex2",
        }
    )
    assert "mv Rplots.pdf" not in ttest_without_hist_command

    assert node_class.PLAN_OUTPUTS({"analysis_type": "aldex_effect"}, tmp_path) == [
        tmp_path / "aldex2" / "output_aldex_effect.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"analysis_type": "aldex_expected_distance"}, tmp_path) == [
        tmp_path / "aldex2" / "output_aldex_expected_distance.png",
    ]
    assert node_class.PLAN_OUTPUTS({"analysis_type": "aldex_ttest", "hist_plot": True}, tmp_path) == [
        tmp_path / "aldex2" / "output_aldex_ttest.tsv",
        tmp_path / "aldex2" / "output_aldex_ttest_plot.pdf",
    ]
    assert node_class.PLAN_OUTPUTS({"analysis_type": "aldex_ttest", "hist_plot": "false"}, tmp_path) == [
        tmp_path / "aldex2" / "output_aldex_ttest.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"reads": "", "group_names": ["NS"], "num_cols": [1]}) == "reads is required"
    assert node_class.VALIDATE_INPUTS({"reads": "reads.tsv", "group_names": [], "num_cols": []}) == (
        "at least one comparison group is required"
    )
    assert node_class.VALIDATE_INPUTS({"reads": "reads.tsv", "group_names": ["NS"], "num_cols": [1, 2]}) == (
        "group_names and num_cols must have the same length"
    )
    assert node_class.VALIDATE_INPUTS({"reads": "reads.tsv", "group_names": ["NS"], "num_cols": [0]}) == (
        "num_cols values must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"reads": "reads.tsv", "group_names": ["NS"], "num_cols": [1], "denom": "bad"}) == (
        "denom must be one of: all, median, iqlr, zero, lvha"
    )
    assert node_class.VALIDATE_INPUTS(
        {"reads": "reads.tsv", "group_names": ["NS"], "num_cols": [1], "analysis_type": "aldex_corr"}
    ) == "aldex_corr requires group_nums and num_cols_in_groups"
    assert node_class.VALIDATE_INPUTS(
        {
            "reads": "reads.tsv",
            "group_names": ["NS"],
            "num_cols": [1],
            "analysis_type": "aldex_plot_feature",
            "feature_name": "",
        }
    ) == "feature_name is required for aldex_plot_feature"
    assert node_class.VALIDATE_INPUTS({"reads": "reads.tsv", "group_names": ["NS"], "num_cols": [1]}) is True


def test_ancombc_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ancombc"]

    assert info["display_name"] == "ANCOM-BC"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Differential abundance analysis for microbiome compositions with bias correction."
    assert info["input"]["required"]["phyloseq"][0] == "FILE"
    assert info["input"]["required"]["formula"][0] == "STRING"
    assert info["input"]["optional"]["p_adj_method"][1]["options"] == [
        "holm",
        "hochberg",
        "hommel",
        "bonferroni",
        "BH",
        "BY",
        "fdr",
        "none",
    ]
    assert info["input"]["optional"]["zero_cut"][1]["default"] == 0.9
    assert info["input"]["optional"]["zero_cut"][1]["min"] == 0
    assert info["input"]["optional"]["zero_cut"][1]["max"] == 1
    assert info["input"]["optional"]["global_test"][0] == "BOOLEAN"
    assert info["output"] == ["FILE_LIST"]
    assert info["output_name"] == ["output_collection"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["bioconductor-ancombc", "r-data.table", "r-optparse"]
    assert info["documentation_url"] == "https://bioconductor.org/packages/ANCOMBC"
    assert info["citation_dois"] == ["10.1038/s41467-020-17041-7", "10.3402/mehd.v26.27663"]
    assert "Analysis of compositions of microbiomes with bias correction" in info["citation_text"]
    assert "Analysis of composition of microbiomes: a novel method" in info["citation_text"]
    assert "ANCOM-BC differential abundance" in info["search_aliases"]


def test_ancombc_renders_wrapper_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ancombc")

    assert node_class.render_command(
        {
            "phyloseq": "input data.phyloseq",
            "formula": "patient_status + batch",
            "p_adj_method": "fdr",
            "zero_cut": 0.9,
            "lib_cut": 10,
            "group": "patient_status",
            "struc_zero": True,
            "neg_lb": True,
            "tol": 0.00001,
            "max_iter": 200,
            "conserve": True,
            "alpha": 0.01,
            "global_test": True,
            "script_path": "/tools/ancombc/ancombc.R",
            "output": "/work/ancombc",
        }
    ) == (
        "mkdir -p /work/ancombc/output_collection && Rscript /tools/ancombc/ancombc.R "
        "--phyloseq 'input data.phyloseq' --formula 'patient_status + batch' --p_adj_method fdr "
        "--zero_cut 0.9 --lib_cut 10 --group patient_status --struc_zero true --neg_lb true --tol 1e-05 "
        "--max_iter 200 --conserve true --alpha 0.01 --global true --output_dir /work/ancombc/output_collection"
    )
    # A formula alone needs no group: the option is left out, not passed on empty.
    for group in ({}, {"group": ""}):
        command = node_class.render_command({"phyloseq": "input.phyloseq", "formula": "age", "output": "/work", **group})
        assert "--lib_cut 0 --struc_zero false" in command

    expected_output_files = [
        "feature_table.tabular",
        "zero_ind.tabular",
        "samp_frac.tabular",
        "resid.tabular",
        "delta_em.tabular",
        "delta_wls.tabular",
        "res_beta.tabular",
        "res_se.tabular",
        "res_W.tabular",
        "res_p_val.tabular",
        "res_q_val.tabular",
        "res_diff_abn.tabular",
        "res_global.tabular",
    ]
    assert node_class.expected_output_files() == expected_output_files
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ancombc" / "output_collection" / filename
        for filename in expected_output_files
    ]
    assert node_class.VALIDATE_INPUTS({"phyloseq": "", "formula": "patient_status"}) == "phyloseq is required"
    assert node_class.VALIDATE_INPUTS({"phyloseq": "input.phyloseq", "formula": ""}) == "formula is required"
    assert node_class.VALIDATE_INPUTS(
        {"phyloseq": "input.phyloseq", "formula": "patient_status", "p_adj_method": "bad"}
    ) == "p_adj_method must be one of: holm, hochberg, hommel, bonferroni, BH, BY, fdr, none"
    assert node_class.VALIDATE_INPUTS(
        {"phyloseq": "input.phyloseq", "formula": "patient_status", "zero_cut": 1.2}
    ) == "zero_cut must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS(
        {"phyloseq": "input.phyloseq", "formula": "patient_status", "lib_cut": -1}
    ) == "lib_cut must be >= 0"
    assert node_class.VALIDATE_INPUTS(
        {"phyloseq": "input.phyloseq", "formula": "patient_status", "max_iter": 0}
    ) == "max_iter must be >= 1"
    assert node_class.VALIDATE_INPUTS(
        {"phyloseq": "input.phyloseq", "formula": "patient_status", "tol": -0.1}
    ) == "tol must be >= 0"
    assert node_class.VALIDATE_INPUTS(
        {"phyloseq": "input.phyloseq", "formula": "patient_status", "alpha": -0.01}
    ) == "alpha must be >= 0"
    assert node_class.VALIDATE_INPUTS({"phyloseq": "input.phyloseq", "formula": "patient_status"}) is True


def test_fastspar_renders_correlation_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("fastspar")
    info = shared_builtin_registry().object_info()["fastspar"]

    assert info["output"] == ["TSV", "TSV"]
    assert info["output_name"] == ["correlation", "covariance"]
    assert info["input"]["required"]["otu_table"][0] == "TSV"
    assert info["input"]["optional"]["iterations"][1]["default"] == 50
    assert "10.1093/bioinformatics/bty734" in info["citation_dois"]
    assert "10.1371/journal.pcbi.1002687" in info["citation_dois"]
    assert node_class.render_command(
        {
            "otu_table": "absolute otu counts.tsv",
            "iterations": 100,
            "exclude_iterations": 20,
            "threshold": 0.2,
            "seed": 7,
            "threads": 8,
            "output": "/work/fastspar",
        }
    ) == (
        "mkdir -p /work/fastspar && fastspar --otu_table 'absolute otu counts.tsv' --iterations 100 "
        "--exclude_iterations 20 --threshold 0.2 --seed 7 --correlation /work/fastspar/median_correlation.tsv "
        "--covariance /work/fastspar/median_covariance.tsv --threads ${GALAXY_SLOTS:-8} --yes"
    )
    assert node_class.render_command(
        {
            "otu_table": "otu.tsv",
            "output": "/work/fastspar",
        }
    ) == (
        "mkdir -p /work/fastspar && fastspar --otu_table otu.tsv --iterations 50 --exclude_iterations 10 "
        "--threshold 0.1 --seed 1 --correlation /work/fastspar/median_correlation.tsv "
        "--covariance /work/fastspar/median_covariance.tsv --threads ${GALAXY_SLOTS:-1} --yes"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "fastspar" / "median_correlation.tsv",
        tmp_path / "fastspar" / "median_covariance.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "otu_table is required"
    assert node_class.VALIDATE_INPUTS({"otu_table": "otu.tsv", "iterations": 0}) == "iterations must be between 1 and 1000"
    assert node_class.VALIDATE_INPUTS({"otu_table": "otu.tsv", "exclude_iterations": 101}) == (
        "exclude_iterations must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"otu_table": "otu.tsv", "threshold": 1.5}) == "threshold must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"otu_table": "otu.tsv"}) is True


def test_fastspar_reduce_renders_sparse_filter_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("fastspar_reduce")
    info = shared_builtin_registry().object_info()["fastspar_reduce"]

    assert info["display_name"] == "FastSpar: Reduce correlation table"
    assert info["description"] == "Filter FastSpar correlation and p-value matrices into sparse tabular edge lists."
    assert info["input"]["required"]["correlation_table"][0] == "TSV"
    assert info["input"]["required"]["pvalue_table"][0] == "TSV"
    assert info["input"]["optional"]["correlation"][1]["default"] == 0.1
    assert info["input"]["optional"]["pvalue"][1]["default"] == 0.05
    assert info["output"] == ["TSV", "TSV"]
    assert info["output_name"] == ["correlations", "pvalues"]
    assert "10.1093/bioinformatics/bty734" in info["citation_dois"]
    assert "10.1371/journal.pcbi.1002687" in info["citation_dois"]
    assert node_class.render_command(
        {
            "correlation_table": "median correlation.tsv",
            "pvalue_table": "p values.tsv",
            "correlation": 0.2,
            "pvalue": 0.01,
            "output": "/work/fastspar_reduce",
        }
    ) == (
        "mkdir -p /work/fastspar_reduce && fastspar_reduce --correlation_table 'median correlation.tsv' "
        "--pvalue_table 'p values.tsv' --correlation 0.2 --pvalue 0.01 --output_prefix sparse && "
        "mv sparse_filtered_correlation.tsv /work/fastspar_reduce/filtered_correlations.tsv && "
        "mv sparse_filtered_pvalue.tsv /work/fastspar_reduce/filtered_pvalues.tsv"
    )
    assert node_class.render_command(
        {
            "correlation_table": "cor.tsv",
            "pvalue_table": "p.tsv",
            "output": "/work/fastspar_reduce",
        }
    ) == (
        "mkdir -p /work/fastspar_reduce && fastspar_reduce --correlation_table cor.tsv --pvalue_table p.tsv "
        "--correlation 0.1 --pvalue 0.05 --output_prefix sparse && "
        "mv sparse_filtered_correlation.tsv /work/fastspar_reduce/filtered_correlations.tsv && "
        "mv sparse_filtered_pvalue.tsv /work/fastspar_reduce/filtered_pvalues.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "fastspar_reduce" / "filtered_correlations.tsv",
        tmp_path / "fastspar_reduce" / "filtered_pvalues.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "correlation_table is required"
    assert node_class.VALIDATE_INPUTS({"correlation_table": "cor.tsv"}) == "pvalue_table is required"
    assert node_class.VALIDATE_INPUTS(
        {"correlation_table": "cor.tsv", "pvalue_table": "p.tsv", "correlation": 1.1}
    ) == "correlation must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS(
        {"correlation_table": "cor.tsv", "pvalue_table": "p.tsv", "pvalue": -0.01}
    ) == "pvalue must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"correlation_table": "cor.tsv", "pvalue_table": "p.tsv"}) is True


def test_fastspar_pvalues_publishes_the_p_values_as_p_values(tmp_path: Path) -> None:
    node_class = _node_class("fastspar_pvalues")

    def named(mode: str) -> dict[str, str]:
        planned = node_class.PLAN_OUTPUTS({"correlation_mode": mode}, tmp_path)
        return {name: path.name for name, path in node_class.MAP_PLANNED_OUTPUTS(planned).items()}

    assert named("original") == {"pvalues": "pvalues.tsv"}
    assert named("new") == {
        "correlation": "median_correlation.tsv",
        "covariance": "median_covariance.tsv",
        "pvalues": "pvalues.tsv",
    }


def test_fastspar_pvalues_renders_bootstrap_pipeline_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("fastspar_pvalues")
    info = shared_builtin_registry().object_info()["fastspar_pvalues"]

    assert info["display_name"] == "FastSpar: estimate p-values"
    assert info["description"] == "Estimate empirical p-values for FastSpar correlations with bootstrap resampling."
    assert info["input"]["required"]["otu_table"][0] == "TSV"
    assert info["input"]["optional"]["correlation_mode"][1]["default"] == "original"
    assert info["input"]["optional"]["correlation_mode"][1]["options"] == ["new", "original"]
    assert info["input"]["optional"]["number"][1]["default"] == 1000
    assert info["input"]["optional"]["pseudo"][1]["default"] is False
    assert info["output"] == ["TSV", "TSV", "TSV"]
    assert info["output_name"] == ["correlation", "covariance", "pvalues"]
    assert "10.1093/bioinformatics/bty734" in info["citation_dois"]
    assert "10.1371/journal.pcbi.1002687" in info["citation_dois"]

    assert node_class.render_command(
        {
            "otu_table": "absolute otu counts.tsv",
            "correlation_mode": "original",
            "correlation_file": "median correlation.tsv",
            "number": 10,
            "iterations": 100,
            "exclude_iterations": 20,
            "threshold": 0.2,
            "seed": 7,
            "pseudo": True,
            "threads": 8,
            "output": "/work/fastspar_pvalues",
        }
    ) == (
        "mkdir -p /work/fastspar_pvalues bootstrap_counts bootstrap_correlation && "
        "fastspar_bootstrap --otu_table 'absolute otu counts.tsv' --number 10 --prefix bootstrap_counts/data "
        "--seed 7 --threads ${GALAXY_SLOTS:-8} && "
        "parallel --max-procs ${GALAXY_SLOTS:-8} fastspar --otu_table {} --correlation "
        "bootstrap_correlation/cor_{/} --covariance bootstrap_correlation/cov_{/} --iterations 100 "
        "--exclude_iterations 20 --threshold 0.2 --seed 7 ::: bootstrap_counts/* && "
        "fastspar_pvalues --otu_table 'absolute otu counts.tsv' --correlation 'median correlation.tsv' "
        "--prefix bootstrap_correlation/cor_data_ --permutations 10 --pseudo --threads ${GALAXY_SLOTS:-8} "
        "--outfile /work/fastspar_pvalues/pvalues.tsv"
    )
    assert node_class.render_command(
        {
            "otu_table": "otu.tsv",
            "correlation_mode": "new",
            "number": 10,
            "output": "/work/fastspar_pvalues",
        }
    ) == (
        "mkdir -p /work/fastspar_pvalues bootstrap_counts bootstrap_correlation && "
        "fastspar --otu_table otu.tsv --iterations 50 --exclude_iterations 10 --threshold 0.1 --seed 1 "
        "--correlation /work/fastspar_pvalues/median_correlation.tsv --covariance "
        "/work/fastspar_pvalues/median_covariance.tsv --threads ${GALAXY_SLOTS:-1} --yes && "
        "fastspar_bootstrap --otu_table otu.tsv --number 10 --prefix bootstrap_counts/data --seed 1 "
        "--threads ${GALAXY_SLOTS:-1} && "
        "parallel --max-procs ${GALAXY_SLOTS:-1} fastspar --otu_table {} --correlation "
        "bootstrap_correlation/cor_{/} --covariance bootstrap_correlation/cov_{/} --iterations 50 "
        "--exclude_iterations 10 --threshold 0.1 --seed 1 ::: bootstrap_counts/* && "
        "fastspar_pvalues --otu_table otu.tsv --correlation /work/fastspar_pvalues/median_correlation.tsv "
        "--prefix bootstrap_correlation/cor_data_ --permutations 10 --threads ${GALAXY_SLOTS:-1} "
        "--outfile /work/fastspar_pvalues/pvalues.tsv"
    )
    assert node_class.PLAN_OUTPUTS({"correlation_mode": "original"}, tmp_path) == [
        tmp_path / "fastspar_pvalues" / "pvalues.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"correlation_mode": "new"}, tmp_path) == [
        tmp_path / "fastspar_pvalues" / "median_correlation.tsv",
        tmp_path / "fastspar_pvalues" / "median_covariance.tsv",
        tmp_path / "fastspar_pvalues" / "pvalues.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "otu_table is required"
    assert node_class.VALIDATE_INPUTS({"otu_table": "otu.tsv", "correlation_mode": "original"}) == (
        "correlation_file is required when correlation_mode is original"
    )
    assert node_class.VALIDATE_INPUTS({"otu_table": "otu.tsv", "correlation_mode": "new", "number": 9}) == (
        "number must be between 10 and 10000"
    )
    assert node_class.VALIDATE_INPUTS({"otu_table": "otu.tsv", "correlation_mode": "new", "threshold": -0.1}) == (
        "threshold must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"otu_table": "otu.tsv", "correlation_mode": "new", "number": 10}) is True


def test_heinz_visualization_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["heinz_visualization"]

    assert info["display_name"] == "Visualize Heinz subnetwork"
    assert info["category"] == "visualization"
    assert info["description"] == "Render a Heinz optimal scoring subnetwork DOT output as a PDF graph."
    assert info["output"] == ["PDF"]
    assert info["output_name"] == ["visualization"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["graphviz", "py-graphviz", "fonts-conda-ecosystem"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/heinz"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btn161", "10.1093/bioinformatics/btg148"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/bioinformatics/btn161",
        "https://doi.org/10.1093/bioinformatics/btg148",
    ]
    assert "Heinz" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "optimal scoring subnetwork" in info["search_aliases"]
    assert info["input"]["required"]["subnetwork"][0] == "FILE"
    assert info["input"]["optional"]["script_path"][1]["default"] == ""


def test_heinz_visualization_renders_python_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("heinz_visualization")

    assert node_class.render_command(
        {
            "subnetwork": "Heinz output.txt",
            "script_path": "/tools/heinz/visualization.py",
            "output": "/work/heinz_visualization",
        }
    ) == (
        "python /tools/heinz/visualization.py -i 'Heinz output.txt' "
        "-o /work/heinz_visualization/visualization.pdf"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "heinz_visualization" / "visualization.pdf",
    ]


def test_heinz_visualization_validates_required_input() -> None:
    node_class = _node_class("heinz_visualization")

    assert node_class.VALIDATE_INPUTS({}) == "subnetwork is required"
    assert node_class.VALIDATE_INPUTS({"subnetwork": "Heinz_output.txt"}) is True


def test_heinz_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["heinz"]

    assert info["display_name"] == "Identify optimal scoring subnetwork"
    assert info["category"] == "statistics"
    assert info["description"] == "Identify an optimal scoring subnetwork from Heinz score and edge files."
    assert info["output"] == ["TXT"]
    assert info["output_name"] == ["subnetwork"]
    assert info["required_executables"] == ["heinz"]
    assert info["required_conda_packages"] == ["heinz"]
    assert info["documentation_url"] == "https://github.com/ls-cwi/heinz"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btn161"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btn161"]
    assert "optimal scoring subnetworks" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "protein-protein interaction networks" in info["search_aliases"]
    assert info["version"] == "1.0"
    assert info["input"]["required"]["score"][0] == "TXT"
    assert info["input"]["required"]["edge"][0] == "TXT"
    assert info["input"]["optional"]["threads"][1]["default"] == 2


def test_heinz_renders_subnetwork_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("heinz")

    assert node_class.render_command(
        {
            "score": "Nodes PCST.txt",
            "edge": "Edges PCST.txt",
            "threads": 8,
            "output": "/work/heinz",
        }
    ) == "heinz -m 8 -n 'Nodes PCST.txt' -e 'Edges PCST.txt' > /work/heinz/subnetwork.txt"
    assert node_class.render_command(
        {
            "score": "NodesPCST.txt",
            "edge": "EdgesPCST.txt",
            "output": "/work/heinz",
        }
    ) == "heinz -m ${GALAXY_SLOTS:-2} -n NodesPCST.txt -e EdgesPCST.txt > /work/heinz/subnetwork.txt"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "heinz" / "subnetwork.txt",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "score is required"
    assert node_class.VALIDATE_INPUTS({"score": "scores.txt"}) == "edge is required"
    assert node_class.VALIDATE_INPUTS({"score": "scores.txt", "edge": "edges.txt", "threads": 0}) == (
        "threads must be greater than 0"
    )
    assert node_class.VALIDATE_INPUTS({"score": "scores.txt", "edge": "edges.txt", "threads": "bad"}) == (
        "threads must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"score": "scores.txt", "edge": "edges.txt"}) is True


def test_heinz_scoring_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["heinz_scoring"]

    assert info["display_name"] == "Calculate a Heinz score"
    assert info["category"] == "statistics"
    assert info["description"] == "Calculate Heinz node scores from p-values and BUM model parameters."
    assert info["output"] == ["TXT"]
    assert info["output_name"] == ["score"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["pandas", "numpy"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/heinz"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btn161", "10.1093/bioinformatics/btg148"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/bioinformatics/btn161",
        "https://doi.org/10.1093/bioinformatics/btg148",
    ]
    assert "Beta-Uniform Mixture" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "Heinz score" in info["search_aliases"]
    assert "BUM model" in info["search_aliases"]
    assert info["version"] == "1.0"
    assert info["input"]["required"]["node"][0] == "TXT"
    assert info["input"]["optional"]["FDR"][1]["default"] == 0.5
    assert info["input"]["optional"]["FDR"][1]["min"] == 0
    assert info["input"]["optional"]["FDR"][1]["max"] == 1
    assert info["input"]["optional"]["input_type_selector"][1]["default"] == "bum_output"
    assert info["input"]["optional"]["input_type_selector"][1]["options"] == ["bum_output", "bum_type"]
    assert info["input"]["optional"]["input_bum"][0] == "TXT"
    assert info["input"]["optional"]["lambda_param"][1]["default"] == 0.5
    assert info["input"]["optional"]["alpha"][1]["default"] == 0.5
    assert info["input"]["optional"]["script_path"][1]["default"] == ""


def test_heinz_scoring_renders_commands_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("heinz_scoring")

    assert node_class.render_command(
        {
            "node": "genes with p.tsv",
            "FDR": 0.001,
            "input_type_selector": "bum_type",
            "lambda_param": 0.546,
            "alpha": 0.453,
            "script_path": "/tools/heinz/heinz_scoring.py",
            "output": "/work/heinz_scoring",
        }
    ) == (
        "python /tools/heinz/heinz_scoring.py -n 'genes with p.tsv' -f 0.001 "
        "-o /work/heinz_scoring/score.txt -l 0.546 -a 0.453"
    )
    command = node_class.render_command(
        {
            "node": "genes.tsv",
            "input_bum": "BUM output.txt",
            "output": "/work/heinz_scoring",
        }
    )
    assert "heinz_scoring.py" in command
    assert command.endswith("-n genes.tsv -f 0.5 -o /work/heinz_scoring/score.txt -m 'BUM output.txt'")

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "heinz_scoring" / "score.txt",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "node is required"
    assert node_class.VALIDATE_INPUTS({"node": "genes.tsv", "FDR": "bad"}) == "FDR must be a number"
    assert node_class.VALIDATE_INPUTS({"node": "genes.tsv", "FDR": 0}) == (
        "FDR must be greater than 0 and less than 1"
    )
    assert node_class.VALIDATE_INPUTS({"node": "genes.tsv", "FDR": 1}) == (
        "FDR must be greater than 0 and less than 1"
    )
    assert node_class.VALIDATE_INPUTS({"node": "genes.tsv", "input_type_selector": "other"}) == (
        "input_type_selector must be one of: bum_output, bum_type"
    )
    assert node_class.VALIDATE_INPUTS({"node": "genes.tsv"}) == (
        "input_bum is required when input_type_selector is bum_output"
    )
    assert node_class.VALIDATE_INPUTS(
        {"node": "genes.tsv", "input_type_selector": "bum_type", "lambda_param": "bad"}
    ) == "lambda_param must be a number"
    assert node_class.VALIDATE_INPUTS(
        {"node": "genes.tsv", "input_type_selector": "bum_type", "lambda_param": -0.1}
    ) == "lambda_param must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"node": "genes.tsv", "input_type_selector": "bum_type", "alpha": "bad"}) == (
        "alpha must be a number"
    )
    assert node_class.VALIDATE_INPUTS({"node": "genes.tsv", "input_type_selector": "bum_type", "alpha": 1}) == (
        "alpha must be greater than or equal to 0 and less than 1"
    )
    assert node_class.VALIDATE_INPUTS({"node": "genes.tsv", "input_bum": "BUM_output.txt"}) is True
    assert node_class.VALIDATE_INPUTS({"node": "genes.tsv", "input_type_selector": "bum_type"}) is True


def test_heinz_bum_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["heinz_bum"]

    assert info["display_name"] == "Fit a BUM model"
    assert info["category"] == "statistics"
    assert info["description"] == "Fit a Beta-Uniform Mixture model to a one-column p-value distribution."
    assert info["output"] == ["TXT"]
    assert info["output_name"] == ["dist_params"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["bioconductor-bionet", "r-getopt"]
    assert info["documentation_url"] == "https://bioconductor.org/packages/BioNet"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btq089", "10.1093/bioinformatics/btn161"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/bioinformatics/btq089",
        "https://doi.org/10.1093/bioinformatics/btn161",
    ]
    assert "Beta-Uniform Mixture" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "BioNet" in info["search_aliases"]
    assert info["input"]["required"]["p_values"][0] == "FILE"
    assert info["input"]["optional"]["script_path"][1]["default"] == ""


def test_heinz_bum_renders_rscript_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("heinz_bum")

    assert node_class.render_command(
        {
            "p_values": "p values.txt",
            "script_path": "/tools/heinz/bum.R",
            "output": "/work/heinz_bum",
        }
    ) == "Rscript /tools/heinz/bum.R --input 'p values.txt' --output /work/heinz_bum/dist_params.txt"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "heinz_bum" / "dist_params.txt",
    ]


def test_heinz_bum_validates_required_input() -> None:
    node_class = _node_class("heinz_bum")

    assert node_class.VALIDATE_INPUTS({}) == "p_values is required"
    assert node_class.VALIDATE_INPUTS({"p_values": "BUM_input.txt"}) is True
