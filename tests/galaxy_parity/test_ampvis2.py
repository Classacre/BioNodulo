from __future__ import annotations

from pathlib import Path

import pytest

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_ampvis2_alpha_diversity_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_alpha_diversity"]

    assert info["display_name"] == "ampvis2 alpha diversity"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Calculate alpha-diversity indices for samples in an ampvis2 RDS dataset."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS dataset generated with ampvis2: load"
    assert info["input"]["optional"]["measure"][1]["multiple"] is True
    assert info["input"]["optional"]["measure"][1]["default"] == [
        "uniqueotus",
        "shannon",
        "simpson",
        "invsimpson",
    ]
    assert info["input"]["optional"]["measure"][1]["options"] == [
        "uniqueotus",
        "shannon",
        "simpson",
        "invsimpson",
    ]
    assert info["input"]["optional"]["richness"][1]["default"] is False
    assert info["input"]["optional"]["rarefy"][1]["min"] == 0
    assert info["input"]["optional"]["out_format"][1]["default"] == "pdf"
    assert info["input"]["optional"]["out_format"][1]["options"] == ["pdf", "png", "svg"]
    assert info["input"]["optional"]["plot_width"][1]["min"] == 1
    assert info["input"]["optional"]["plot_height"][1]["min"] == 1
    assert info["output"] == ["TSV", "IMAGE"]
    assert info["output_name"] == ["alphadiv", "alphadiv_plot"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_alphadiv.html"
    assert info["citation_dois"] == ["10.1101/299537", "10.1371/journal.pcbi.1003531"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537", "https://doi.org/10.1371/journal.pcbi.1003531"]
    assert "ampvis2" in info["citation_text"]
    assert "Waste Not, Want Not" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "ampvis2 alpha diversity" in info["search_aliases"]
    assert "vegan diversity" in info["search_aliases"]


def test_ampvis2_alpha_diversity_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_alpha_diversity")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "measure": ["uniqueotus", "shannon"],
            "richness": True,
            "rarefy": 500,
            "group_by": "Plant",
            "plot_scatter": True,
            "out_format": "svg",
            "plot_width": 12.5,
            "plot_height": 8,
            "output": "/work/ampvis2_alpha_diversity",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_alpha_diversity"}) == "Rscript /work/ampvis2_alpha_diversity/alpha_diversity.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'd <- readRDS("AalborgWWTPs.rds")' in command
    assert 'measure = c("uniqueotus", "shannon")' in command
    assert "richness = TRUE" in command
    assert ", rarefy = 500" in command
    assert "plot = TRUE" in command
    assert 'plot_group_by = "Plant"' in command
    assert "plot_scatter = TRUE" in command
    assert "write.table(table, file=\"/work/ampvis2_alpha_diversity/alphadiv.tsv\", quote=FALSE, sep='\\t', row.names=FALSE)" in command
    assert 'ggsave("/work/ampvis2_alpha_diversity/alphadiv_plot.svg",' in command
    assert 'device = "svg"' in command
    assert "    width = 12.5," in command
    assert "    height = 8" in command

    default_command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "group_by": "Plant",
            "output": "/work/ampvis2_alpha_diversity",
        }
    )
    assert 'measure = c("uniqueotus", "shannon", "simpson", "invsimpson")' in default_command
    assert "richness = FALSE" in default_command
    assert "rarefy =" not in default_command
    assert 'plot_scatter = FALSE' in default_command
    assert 'device = "pdf"' in default_command
    assert "width =" not in default_command
    assert "height =" not in default_command

    assert node_class.PLAN_OUTPUTS({"out_format": "svg"}, tmp_path) == [
        tmp_path / "ampvis2_alpha_diversity" / "alphadiv.tsv",
        tmp_path / "ampvis2_alpha_diversity" / "alphadiv_plot.svg",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_alpha_diversity" / "alphadiv.tsv",
        tmp_path / "ampvis2_alpha_diversity" / "alphadiv_plot.pdf",
    ]

    assert node_class.VALIDATE_INPUTS({"data": "", "group_by": "Plant"}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "measure": []}) == (
        "at least one alpha-diversity measure is required"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "measure": ["bad"]}) == (
        "measure contains unsupported values: bad"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": "Plant", "rarefy": -1}) == (
        "rarefy must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": "Plant", "out_format": "jpg"}) == (
        "out_format must be one of: pdf, png, svg"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": "Plant", "plot_width": 0.5}) == (
        "plot_width must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": "Plant"}) is True


def test_ampvis2_boxplot_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_boxplot"]

    assert info["display_name"] == "ampvis2 boxplot"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Generate boxplots of abundant taxa from an ampvis2 RDS dataset."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["optional"]["sort_by"][1]["default"] == "median"
    assert info["input"]["optional"]["sort_by"][1]["options"] == ["median", "mean", "sum"]
    assert info["input"]["optional"]["plot_type"][1]["default"] == "boxplot"
    assert info["input"]["optional"]["plot_type"][1]["options"] == ["boxplot", "point"]
    assert info["input"]["optional"]["point_size"][1]["min"] == 0
    assert info["input"]["optional"]["tax_aggregate"][1]["default"] == "Genus"
    assert info["input"]["optional"]["tax_aggregate"][1]["options"] == [
        "OTU",
        "Species",
        "Genus",
        "Family",
        "Order",
        "Class",
        "Phylum",
        "Kingdom",
    ]
    assert info["input"]["optional"]["tax_add"][1]["multiple"] is True
    assert info["input"]["optional"]["tax_show_mode"][1]["options"] == ["number", "explicit"]
    assert info["input"]["optional"]["tax_show"][1]["default"] == 20
    assert info["input"]["optional"]["tax_empty"][1]["default"] == "best"
    assert info["input"]["optional"]["out_format"][1]["options"] == ["pdf", "png", "svg"]
    assert info["output"] == ["IMAGE"]
    assert info["output_name"] == ["plot"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_boxplot.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 boxplot" in info["search_aliases"]
    assert "amp_boxplot" in info["search_aliases"]


def test_ampvis2_boxplot_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_boxplot")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "group_by": "Plant",
            "sort_by": "sum",
            "plot_type": "point",
            "point_size": 5,
            "tax_aggregate": "Order",
            "tax_add": ["Phylum", "Class"],
            "tax_show_mode": "explicit",
            "tax_show": ["Nitrospira", "Accumulibacter"],
            "tax_empty": "OTU",
            "plot_flip": True,
            "plot_log": True,
            "adjust_zero": 100000,
            "normalise": True,
            "out_format": "png",
            "plot_width": 10,
            "plot_height": 6.5,
            "output": "/work/ampvis2_boxplot",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_boxplot"}) == "Rscript /work/ampvis2_boxplot/boxplot.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'd <- readRDS("AalborgWWTPs.rds")' in command
    assert "plot <- amp_boxplot(" in command
    assert 'group_by = "Plant",' in command
    assert 'sort_by = "sum",' in command
    assert 'plot_type = "point",' in command
    assert "point_size = 5," in command
    assert 'tax_aggregate = "Order",' in command
    assert 'tax_add = c("Phylum", "Class"),' in command
    assert 'tax_show = c("Nitrospira", "Accumulibacter"),' in command
    assert 'tax_empty = "OTU",' in command
    assert "plot_flip = TRUE," in command
    assert "plot_log = TRUE," in command
    assert "adjust_zero = 100000," in command
    assert "normalise = TRUE" in command
    assert 'ggsave("/work/ampvis2_boxplot/plot.png",' in command
    assert "    print(plot)," in command
    assert 'device = "png"' in command
    assert "    width = 10," in command
    assert "    height = 6.5" in command

    default_command = node_class.build_script({"data": "AalborgWWTPs.rds", "output": "/work/ampvis2_boxplot"})
    assert "group_by =" not in default_command
    assert 'sort_by = "median",' in default_command
    assert 'plot_type = "boxplot",' in default_command
    assert "point_size = 1," in default_command
    assert 'tax_aggregate = "Genus",' in default_command
    assert "tax_add = NULL," in default_command
    assert "tax_show = 20," in default_command
    assert 'tax_empty = "best",' in default_command
    assert "plot_flip = FALSE," in default_command
    assert "plot_log = FALSE," in default_command
    assert "adjust_zero =" not in default_command
    assert "normalise = FALSE" in default_command
    assert 'device = "pdf"' in default_command

    assert node_class.PLAN_OUTPUTS({"out_format": "png"}, tmp_path) == [
        tmp_path / "ampvis2_boxplot" / "plot.png",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_boxplot" / "plot.pdf",
    ]

    assert node_class.VALIDATE_INPUTS({"data": ""}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "sort_by": "bad"}) == (
        "sort_by must be one of: median, mean, sum"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "plot_type": "bad"}) == (
        "plot_type must be one of: boxplot, point"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "point_size": -1}) == (
        "point_size must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_aggregate": "bad"}) == (
        "tax_aggregate must be one of: OTU, Species, Genus, Family, Order, Class, Phylum, Kingdom"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_add": ["bad"]}) == (
        "tax_add contains unsupported values: bad"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_show_mode": "explicit", "tax_show": []}) == (
        "tax_show must include at least one taxon when tax_show_mode is explicit"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_show": 0}) == "tax_show must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_empty": "bad"}) == (
        "tax_empty must be one of: remove, best, OTU"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "adjust_zero": 0}) == "adjust_zero must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "out_format": "jpg"}) == (
        "out_format must be one of: pdf, png, svg"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "plot_height": 0.5}) == "plot_height must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds"}) is True


def test_ampvis2_core_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_core"]

    assert info["display_name"] == "ampvis2 core community analysis"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Create core-community plots for grouped ampvis2 samples."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["group_by"][0] == "STRING_LIST"
    assert info["input"]["required"]["group_by"][1]["multiple"] is True
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["optional"]["core_pct"][1]["default"] == 80
    assert info["input"]["optional"]["core_pct"][1]["min"] == 0
    assert info["input"]["optional"]["core_pct"][1]["max"] == 100
    assert info["input"]["optional"]["margin_plots"][1]["default"] == "xy"
    assert info["input"]["optional"]["margin_plots"][1]["options"] == ["x", "y", "xy", ""]
    assert info["input"]["optional"]["margin_plot_values_size"][1]["min"] == 0
    assert info["input"]["optional"]["widths"][1]["min"] == 1
    assert info["input"]["optional"]["heights"][1]["min"] == 1
    assert info["input"]["optional"]["out_format"][1]["options"] == ["pdf", "png", "svg"]
    assert info["output"] == ["IMAGE"]
    assert info["output_name"] == ["plot"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_core.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 core community analysis" in info["search_aliases"]
    assert "amp_core" in info["search_aliases"]


def test_ampvis2_core_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_core")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "group_by": ["Plant", "Period"],
            "core_pct": 90,
            "margin_plots": "x",
            "margin_plot_values_size": 4,
            "widths": 4,
            "heights": 6,
            "out_format": "svg",
            "plot_width": 12,
            "plot_height": 8.5,
            "output": "/work/ampvis2_core",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_core"}) == "Rscript /work/ampvis2_core/core.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs.rds")' in command
    assert "plot <- amp_core(" in command
    assert 'group_by = c("Plant", "Period"),' in command
    assert "core_pct = 90," in command
    assert 'margin_plots = "x",' in command
    assert "margin_plot_values_size = 4," in command
    assert "widths = c(4, 1)," in command
    assert "heights = c(1, 6)" in command
    assert 'ggsave("/work/ampvis2_core/plot.svg",' in command
    assert "    print(plot)," in command
    assert 'device = "svg"' in command
    assert "    width = 12," in command
    assert "    height = 8.5" in command

    default_command = node_class.build_script(
        {"data": "AalborgWWTPs.rds", "group_by": ["Period"], "output": "/work/ampvis2_core"}
    )
    assert 'group_by = c("Period"),' in default_command
    assert "core_pct = 80," in default_command
    assert 'margin_plots = "xy",' in default_command
    assert "margin_plot_values_size = 3," in default_command
    assert "widths = c(5, 1)," in default_command
    assert "heights = c(1, 5)" in default_command
    assert 'device = "pdf"' in default_command
    assert "width =" not in default_command
    assert "height =" not in default_command

    assert node_class.PLAN_OUTPUTS({"out_format": "svg"}, tmp_path) == [
        tmp_path / "ampvis2_core" / "plot.svg",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_core" / "plot.pdf",
    ]

    assert node_class.VALIDATE_INPUTS({"data": "", "group_by": ["Period"]}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": []}) == (
        "at least one group_by metadata variable is required"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": ["Period"], "core_pct": -1}) == (
        "core_pct must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": ["Period"], "core_pct": 101}) == (
        "core_pct must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": ["Period"], "margin_plots": "bad"}) == (
        "margin_plots must be one of: x, y, xy, "
    )
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "group_by": ["Period"], "margin_plot_values_size": -1}
    ) == "margin_plot_values_size must be >= 0"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": ["Period"], "widths": 0}) == (
        "widths must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": ["Period"], "heights": 0}) == (
        "heights must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": ["Period"], "out_format": "jpg"}) == (
        "out_format must be one of: pdf, png, svg"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": ["Period"], "plot_width": 0.5}) == (
        "plot_width must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": ["Period"]}) is True


def test_ampvis2_export_fasta_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_export_fasta"]

    assert info["display_name"] == "ampvis2 export fasta"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Export sequences from an ampvis2 RDS dataset as FASTA."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["optional"]["tax"][0] == "BOOLEAN"
    assert info["input"]["optional"]["tax"][1]["default"] is False
    assert info["output"] == ["FASTA"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_export_fasta.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 export fasta" in info["search_aliases"]
    assert "amp_export_fasta" in info["search_aliases"]


def test_ampvis2_export_fasta_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_export_fasta")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs-complete.rds",
            "tax": True,
            "output": "/work/ampvis2_export_fasta",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_export_fasta"}) == "Rscript /work/ampvis2_export_fasta/export_fasta.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs-complete.rds")' in command
    assert 'amp_export_fasta(data, filename = "/work/ampvis2_export_fasta/output.fasta", tax = TRUE)' in command

    default_command = node_class.build_script(
        {
            "data": "AalborgWWTPs-complete.rds",
            "output": "/work/ampvis2_export_fasta",
        }
    )
    assert 'tax = FALSE)' in default_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_export_fasta" / "output.fasta",
    ]
    assert node_class.VALIDATE_INPUTS({"data": ""}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds"}) is True


def test_ampvis2_export_otu_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_export_otu"]

    assert info["display_name"] == "ampvis2 export otu"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Export OTU, taxonomy, metadata, and phyloseq tables from an ampvis2 object."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["optional"]["norm"][0] == "BOOLEAN"
    assert info["input"]["optional"]["norm"][1]["default"] is False
    assert info["input"]["optional"]["output_selection"][1]["multiple"] is True
    assert info["input"]["optional"]["output_selection"][1]["default"] == ["otu_short", "tax", "meta"]
    assert info["input"]["optional"]["output_selection"][1]["options"] == [
        "otu_long",
        "otu_short",
        "tax",
        "meta",
        "phyloseq",
    ]
    assert info["output"] == ["TSV", "TSV", "TSV", "TSV", "FILE"]
    assert info["output_name"] == ["otu_long", "otu_short", "tax", "meta", "phyloseq"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_export_otutable.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 export otu" in info["search_aliases"]
    assert "amp_export_otutable" in info["search_aliases"]


def test_ampvis2_export_otu_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_export_otu")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs-complete.rds",
            "norm": True,
            "output_selection": ["otu_long", "otu_short", "tax", "meta", "phyloseq"],
            "output": "/work/ampvis2_export_otu",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_export_otu"}) == (
        "Rscript /work/ampvis2_export_otu/export_otu.R && mv tmp_otu.tsv /work/ampvis2_export_otu/otu_long.tsv"
    )
    assert "library(ampvis2, quietly = TRUE)" in command
    assert "library(phyloseq)" in command
    assert "library(tibble)" in command
    assert 'data <- readRDS("AalborgWWTPs-complete.rds")' in command
    assert 'amp_export_otutable(data, filename = "tmp_otu", sep = "\\t", extension = "tsv", normalise = TRUE)' in command
    assert 'write.table(tax_table, "/work/ampvis2_export_otu/tax.tsv", sep = "\\t", row.names=FALSE, quote = FALSE)' in command
    assert "data_norm <- normaliseTo100(data)" in command
    assert 'write.table(otu_table, "/work/ampvis2_export_otu/otu_short.tsv", sep = "\\t", row.names=FALSE, quote = FALSE)' in command
    assert 'write.table(meta_data, "/work/ampvis2_export_otu/meta.tsv", sep = "\\t", row.names = FALSE, quote = FALSE)' in command
    assert 'saveRDS(physeq, "/work/ampvis2_export_otu/phyloseq.rds")' in command

    default_command = node_class.build_script(
        {"data": "AalborgWWTPs-complete.rds", "output": "/work/ampvis2_export_otu"}
    )
    assert "normalise = FALSE" in default_command
    assert "data_norm <- normaliseTo100(data)" not in default_command
    assert "otu_table <- data$abund" in default_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_export_otu" / "otu_short.tsv",
        tmp_path / "ampvis2_export_otu" / "tax.tsv",
        tmp_path / "ampvis2_export_otu" / "meta.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"output_selection": ["otu_long", "otu_short", "tax", "meta", "phyloseq"]}, tmp_path) == [
        tmp_path / "ampvis2_export_otu" / "otu_long.tsv",
        tmp_path / "ampvis2_export_otu" / "otu_short.tsv",
        tmp_path / "ampvis2_export_otu" / "tax.tsv",
        tmp_path / "ampvis2_export_otu" / "meta.tsv",
        tmp_path / "ampvis2_export_otu" / "phyloseq.rds",
    ]

    assert node_class.VALIDATE_INPUTS({"data": ""}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "output_selection": []}) == (
        "at least one output_selection value is required"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "output_selection": ["bad"]}) == (
        "output_selection contains unsupported values: bad"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds"}) is True


def test_ampvis2_frequency_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_frequency"]

    assert info["display_name"] == "ampvis2 frequency plot"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Generate frequency versus read-abundance barplots from an ampvis2 RDS dataset."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["optional"]["group_by"][1]["default"] == ""
    assert info["input"]["optional"]["tax_empty"][1]["default"] == "best"
    assert info["input"]["optional"]["tax_empty"][1]["options"] == ["remove", "best", "OTU"]
    assert info["input"]["optional"]["tax_aggregate"][1]["default"] == "OTU"
    assert info["input"]["optional"]["tax_aggregate"][1]["options"] == [
        "OTU",
        "Species",
        "Genus",
        "Family",
        "Order",
        "Class",
        "Phylum",
        "Kingdom",
    ]
    assert info["input"]["optional"]["weight"][1]["default"] is True
    assert info["input"]["optional"]["normalise"][1]["default"] is True
    assert info["input"]["optional"]["out_format"][1]["default"] == "pdf"
    assert info["input"]["optional"]["out_format"][1]["options"] == ["pdf", "png", "svg"]
    assert info["input"]["optional"]["plot_width"][1]["min"] == 1
    assert info["input"]["optional"]["plot_height"][1]["min"] == 1
    assert info["output"] == ["IMAGE"]
    assert info["output_name"] == ["plot"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_frequency.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 frequency plot" in info["search_aliases"]
    assert "amp_frequency" in info["search_aliases"]


def test_ampvis2_frequency_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_frequency")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "group_by": "Period",
            "tax_empty": "remove",
            "tax_aggregate": "Genus",
            "weight": False,
            "normalise": False,
            "out_format": "svg",
            "plot_width": 11,
            "plot_height": 7.5,
            "output": "/work/ampvis2_frequency",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_frequency"}) == "Rscript /work/ampvis2_frequency/frequency.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs.rds")' in command
    assert "plot <- amp_frequency(" in command
    assert 'group_by = "Period",' in command
    assert 'tax_empty = "remove",' in command
    assert 'tax_aggregate = "Genus",' in command
    assert "weight = FALSE," in command
    assert "normalise = FALSE," in command
    assert "detailed_output = FALSE" in command
    assert 'ggsave("/work/ampvis2_frequency/plot.svg",' in command
    assert "    print(plot)," in command
    assert 'device = "svg"' in command
    assert "    width = 11," in command
    assert "    height = 7.5" in command

    default_command = node_class.build_script({"data": "AalborgWWTPs.rds", "output": "/work/ampvis2_frequency"})
    assert "group_by =" not in default_command
    assert 'tax_empty = "best",' in default_command
    assert 'tax_aggregate = "OTU",' in default_command
    assert "weight = TRUE," in default_command
    assert "normalise = TRUE," in default_command
    assert 'device = "pdf"' in default_command
    assert "width =" not in default_command
    assert "height =" not in default_command

    assert node_class.PLAN_OUTPUTS({"out_format": "svg"}, tmp_path) == [
        tmp_path / "ampvis2_frequency" / "plot.svg",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_frequency" / "plot.pdf",
    ]

    assert node_class.VALIDATE_INPUTS({"data": ""}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_empty": "bad"}) == (
        "tax_empty must be one of: remove, best, OTU"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_aggregate": "bad"}) == (
        "tax_aggregate must be one of: OTU, Species, Genus, Family, Order, Class, Phylum, Kingdom"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "out_format": "jpg"}) == (
        "out_format must be one of: pdf, png, svg"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "plot_width": 0.5}) == "plot_width must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds"}) is True


def test_ampvis2_heatmap_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_heatmap"]

    assert info["display_name"] == "ampvis2 heatmap"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Generate ampvis2 heatmaps from metadata-grouped samples and aggregated OTUs."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["optional"]["group_by"][1]["default"] == ""
    assert info["input"]["optional"]["facet_by"][1]["default"] == ""
    assert info["input"]["optional"]["normalise"][1]["default"] is True
    assert info["input"]["optional"]["normalise_by_mode"][1]["options"] == ["no", "variable", "sample"]
    assert info["input"]["optional"]["tax_aggregate"][1]["default"] == "Phylum"
    assert info["input"]["optional"]["tax_add"][1]["multiple"] is True
    assert info["input"]["optional"]["tax_show_mode"][1]["options"] == ["number", "explicit"]
    assert info["input"]["optional"]["tax_show"][1]["default"] == 10
    assert info["input"]["optional"]["showRemainingTaxa"][1]["default"] is False
    assert info["input"]["optional"]["tax_empty"][1]["options"] == ["remove", "best", "OTU"]
    assert info["input"]["optional"]["order_x_by"][1]["default"] is False
    assert info["input"]["optional"]["order_y_by"][1]["default"] is False
    assert info["input"]["optional"]["plot_values"][1]["default"] is True
    assert info["input"]["optional"]["plot_values_size"][1]["default"] == 4
    assert info["input"]["optional"]["plot_colorscale"][1]["options"] == ["sqrt", "log10"]
    assert info["input"]["optional"]["plot_na"][1]["default"] is False
    assert info["input"]["optional"]["measure"][1]["options"] == ["mean", "max", "median"]
    assert info["input"]["optional"]["min_abundance"][1]["default"] == 0.1
    assert info["input"]["optional"]["sort_by_mode"][1]["options"] == ["no", "group", "sample"]
    assert info["input"]["optional"]["plot_functions_mode"][1]["options"] == ["no", "midasfieldguide", "file"]
    assert info["input"]["optional"]["functions"][1]["multiple"] is True
    assert info["input"]["optional"]["out_format"][1]["options"] == ["pdf", "png", "svg", "tabular"]
    assert info["output"] == ["IMAGE", "TSV"]
    assert info["output_name"] == ["plot", "plot_raw"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_heatmap.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 heatmap" in info["search_aliases"]
    assert "amp_heatmap" in info["search_aliases"]


def test_ampvis2_heatmap_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_heatmap")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "group_by": "Plant",
            "facet_by": "Year",
            "normalise": False,
            "normalise_by_mode": "variable",
            "normalise_by": "Aalborg West",
            "tax_aggregate": "Genus",
            "tax_add": ["Phylum", "Class"],
            "tax_show_mode": "explicit",
            "tax_show": ["Nitrospira", "Accumulibacter"],
            "showRemainingTaxa": True,
            "tax_empty": "remove",
            "order_x_by": True,
            "order_y_by": True,
            "plot_values": True,
            "plot_values_size": 6,
            "plot_colorscale": "sqrt",
            "plot_na": True,
            "measure": "median",
            "min_abundance": 0.2,
            "max_abundance": 90,
            "sort_by_mode": "group",
            "sort_by": "Winter",
            "scale_by": "Depth",
            "color_palette_start": "#ff0000",
            "color_palette_end": "#ffff00",
            "plot_functions_mode": "file",
            "function_data": "functions.tsv",
            "functions": ["Foo", "Bar"],
            "out_format": "svg",
            "plot_width": 14,
            "plot_height": 9.5,
            "output": "/work/ampvis2_heatmap",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_heatmap"}) == "Rscript /work/ampvis2_heatmap/heatmap.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'd <- readRDS("AalborgWWTPs.rds")' in command
    assert "plot <- amp_heatmap(" in command
    assert 'group_by = "Plant",' in command
    assert 'facet_by = "Year",' in command
    assert "normalise = FALSE," in command
    assert 'normalise_by = "Aalborg West",' in command
    assert 'tax_aggregate = "Genus",' in command
    assert 'tax_add = c("Phylum", "Class"),' in command
    assert 'tax_show = c("Nitrospira", "Accumulibacter"),' in command
    assert "showRemainingTaxa = TRUE," in command
    assert 'tax_empty = "remove",' in command
    assert 'order_x_by = "cluster",' in command
    assert 'order_y_by = "cluster",' in command
    assert "plot_values = TRUE," in command
    assert "plot_values_size = 6," in command
    assert 'plot_colorscale = "sqrt",' in command
    assert "plot_na = TRUE," in command
    assert 'measure = "median",' in command
    assert "min_abundance = 0.2," in command
    assert "max_abundance = 90," in command
    assert 'sort_by = "Winter",' in command
    assert 'scale_by = "Depth",' in command
    assert 'color_vector = c("#ff0000", "#ffff00"),' in command
    assert "textmap = FALSE," in command
    assert "plot_functions = TRUE," in command
    assert 'function_data = read.table("functions.tsv", header = TRUE, sep = "\\t"),' in command
    assert 'functions = c("Foo", "Bar"),' in command
    assert "rel_widths = c(0.75, 0.25)" in command
    assert 'ggsave("/work/ampvis2_heatmap/plot.svg",' in command
    assert 'device = "svg"' in command
    assert "    width = 14," in command
    assert "    height = 9.5" in command

    raw_command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "out_format": "tabular",
            "normalise_by_mode": "no",
            "sort_by_mode": "no",
            "plot_functions_mode": "no",
            "output": "/work/ampvis2_heatmap",
        }
    )
    assert "raw <- amp_heatmap(" in raw_command
    assert "plot <- amp_heatmap(" not in raw_command
    assert "normalise_by = NULL," in raw_command
    assert "sort_by =" not in raw_command
    assert "plot_functions = TRUE" not in raw_command
    assert "textmap = TRUE," in raw_command
    assert 'write.table(raw, file = "/work/ampvis2_heatmap/plot_raw.tsv", sep = "\\t", col.names = NA)' in raw_command
    assert "ggsave(" not in raw_command

    default_command = node_class.build_script({"data": "AalborgWWTPs.rds", "output": "/work/ampvis2_heatmap"})
    assert "group_by =" not in default_command
    assert "facet_by =" not in default_command
    assert "normalise = TRUE," in default_command
    assert 'tax_aggregate = "Phylum",' in default_command
    assert "tax_add = NULL," in default_command
    assert "tax_show = 10," in default_command
    assert "showRemainingTaxa = FALSE," in default_command
    assert 'tax_empty = "best",' in default_command
    assert "order_x_by =" not in default_command
    assert "order_y_by =" not in default_command
    assert "plot_values = TRUE," in default_command
    assert "plot_values_size = 4," in default_command
    assert 'plot_colorscale = "log10",' in default_command
    assert "plot_na = FALSE," in default_command
    assert 'measure = "mean",' in default_command
    assert "min_abundance = 0.1," in default_command
    assert "max_abundance =" not in default_command
    assert "normalise_by = NULL," in default_command
    assert "color_vector" not in default_command
    assert "plot_functions = TRUE" not in default_command

    assert node_class.PLAN_OUTPUTS({"out_format": "svg"}, tmp_path) == [
        tmp_path / "ampvis2_heatmap" / "plot.svg",
    ]
    assert node_class.PLAN_OUTPUTS({"out_format": "tabular"}, tmp_path) == [
        tmp_path / "ampvis2_heatmap" / "plot_raw.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_heatmap" / "plot.pdf",
    ]

    assert node_class.VALIDATE_INPUTS({"data": ""}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "normalise_by_mode": "bad"}) == (
        "normalise_by_mode must be one of: no, variable, sample"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_aggregate": "bad"}) == (
        "tax_aggregate must be one of: OTU, Species, Genus, Family, Order, Class, Phylum, Kingdom"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_show_mode": "explicit", "tax_show": []}) == (
        "tax_show must include at least one taxon when tax_show_mode is explicit"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_show": 0}) == "tax_show must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "plot_values_size": 0}) == (
        "plot_values_size must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "plot_colorscale": "linear"}) == (
        "plot_colorscale must be one of: sqrt, log10"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "measure": "sum"}) == (
        "measure must be one of: mean, max, median"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "min_abundance": -0.1}) == (
        "min_abundance must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "sort_by_mode": "bad"}) == (
        "sort_by_mode must be one of: no, group, sample"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "plot_functions_mode": "file"}) == (
        "function_data is required when plot_functions_mode is file"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "plot_functions_mode": "file", "function_data": "f.tsv"}) == (
        "functions must include at least one value when plot_functions_mode is file"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "out_format": "jpg"}) == (
        "out_format must be one of: pdf, png, svg, tabular"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "plot_height": 0.5}) == "plot_height must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds"}) is True


def test_ampvis2_load_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_load"]

    assert info["display_name"] == "ampvis2 load"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Load OTU, ASV, BIOM, or phyloseq data into an ampvis2 RDS object."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["otutable"][0] == "FILE"
    assert info["input"]["optional"]["otutable_type"][1]["default"] == "tabular"
    assert info["input"]["optional"]["otutable_type"][1]["options"] == [
        "tabular",
        "dada2_sequencetable",
        "biom1",
        "biom2",
        "phyloseq",
    ]
    assert info["input"]["optional"]["asv_sequences"][1]["default"] is False
    assert info["input"]["optional"]["metadata"][0] == "TSV"
    assert info["input"]["optional"]["guess_column_types"][1]["default"] is True
    assert info["input"]["optional"]["taxonomy"][0] == "TSV"
    assert info["input"]["optional"]["fasta"][0] == "FASTA"
    assert info["input"]["optional"]["tree"][0] == "FILE"
    assert info["input"]["optional"]["pruneSingletons"][1]["default"] is False
    assert info["input"]["optional"]["write_lists"][1]["multiple"] is True
    assert info["input"]["optional"]["write_lists"][1]["default"] == ["tax", "metadata"]
    assert info["input"]["optional"]["write_lists"][1]["options"] == ["tax", "metadata"]
    assert info["input"]["optional"]["asv_otu_col_empty"][1]["default"] is False
    assert info["input"]["optional"]["otutable_OTUcolname"][1]["default"] == ""
    assert info["input"]["optional"]["taxonomy_OTUcolname"][1]["default"] == ""
    assert info["output"] == ["FILE", "TSV", "TSV"]
    assert info["output_name"] == ["ampvis", "metadata_list_out", "taxonomy_list_out"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_load.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 load" in info["search_aliases"]
    assert "amp_load" in info["search_aliases"]
    assert "BIOM" in info["search_aliases"]


def test_ampvis2_load_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_load")

    inputs = {
        "otutable": "dada2 table.tsv",
        "otutable_type": "dada2_sequencetable",
        "asv_sequences": True,
        "metadata": "metadata.tsv",
        "guess_column_types": True,
        "taxonomy": "taxonomy.tsv",
        "fasta": "sequences.fa",
        "tree": "tree.nwk",
        "pruneSingletons": True,
        "write_lists": ["metadata", "tax"],
        "asv_otu_col_empty": True,
        "otutable_OTUcolname": "custom",
        "taxonomy_OTUcolname": "custom2",
        "output": "/work/ampvis2_load",
    }
    command = node_class.build_script(inputs)

    assert node_class.render_command(inputs) == (
        "sed -e '1 s/^\\t/ASV\\t/' 'dada2 table.tsv' > otutable.tsv && "
        "sed -e '1 s/^\\t/ASV\\t/' taxonomy.tsv > taxonomy.tsv && "
        "Rscript /work/ampvis2_load/load.R"
    )
    assert "library(ampvis2, quietly = TRUE)" in command
    assert "library(readr, quietly = TRUE)" in command
    assert 'metadata_text <- readLines("metadata.tsv")' in command
    assert (
        'metadata <- read.table(text = metadata_text, header = TRUE, sep = "\\t", colClasses = "character", '
        'check.names=F, comment.char = "", quote = "\\"")'
    ) in command
    assert 'colnames(metadata)[1] <- "SampleID"' in command
    assert 'rownames(metadata) <- metadata[["SampleID"]]' in command
    assert 'otutable = "otutable.tsv",' in command
    assert "metadata = metadata," in command
    assert 'taxonomy = "taxonomy.tsv",' in command
    assert 'fasta = "sequences.fa",' in command
    assert 'tree = "tree.nwk",' in command
    assert 'otutable_OTUcolname = c("custom"),' in command
    assert 'taxonomy_OTUcolname = c("custom2"),' in command
    assert "pruneSingletons = TRUE" in command
    assert "library(ape, quietly = TRUE)" in command
    assert 'names(seq) <- paste0("ASV", seq_along(seq))' in command
    assert "data <- matchOTUs(data, seq)" in command
    assert "data$metadata <- readr::type_convert(data$metadata, guess_integer=TRUE)" in command
    assert 'saveRDS(data, "/work/ampvis2_load/ampvis.rds")' in command
    assert 'file="/work/ampvis2_load/metadata_list.tsv"' in command
    assert 'file="/work/ampvis2_load/taxonomy_list.tsv"' in command

    biom_inputs = {
        "otutable": "rich dense.biom",
        "otutable_type": "biom1",
        "guess_column_types": False,
        "write_lists": [],
        "output": "/work/ampvis2_load",
    }
    biom_command = node_class.build_script(biom_inputs)
    assert node_class.render_command(biom_inputs) == (
        "ln -s 'rich dense.biom' otutable.biom && Rscript /work/ampvis2_load/load.R"
    )
    assert 'otutable = "otutable.biom",' in biom_command
    assert "metadata = metadata" not in biom_command
    assert "readr::type_convert" not in biom_command
    assert "metadata_list.tsv" not in biom_command
    assert "taxonomy_list.tsv" not in biom_command
    assert "library(ape" not in biom_command

    phyloseq_inputs = {
        "otutable": "output.phyloseq",
        "otutable_type": "phyloseq",
        "output": "/work/ampvis2_load",
    }
    phyloseq_command = node_class.build_script(phyloseq_inputs)
    assert node_class.render_command(phyloseq_inputs) == "Rscript /work/ampvis2_load/load.R"
    assert 'otutable <- readRDS("output.phyloseq")' in phyloseq_command
    assert "print(class(otutable))" in phyloseq_command
    assert "otutable = otutable," in phyloseq_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_load" / "ampvis.rds",
        tmp_path / "ampvis2_load" / "metadata_list.tsv",
        tmp_path / "ampvis2_load" / "taxonomy_list.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"write_lists": ["metadata"]}, tmp_path) == [
        tmp_path / "ampvis2_load" / "ampvis.rds",
        tmp_path / "ampvis2_load" / "metadata_list.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"write_lists": []}, tmp_path) == [
        tmp_path / "ampvis2_load" / "ampvis.rds",
    ]

    assert node_class.VALIDATE_INPUTS({"otutable": ""}) == "otutable is required"
    assert node_class.VALIDATE_INPUTS({"otutable": "otu.tsv", "otutable_type": "bad"}) == (
        "otutable_type must be one of: tabular, dada2_sequencetable, biom1, biom2, phyloseq"
    )
    assert node_class.VALIDATE_INPUTS({"otutable": "otu.tsv", "write_lists": ["bad"]}) == (
        "write_lists contains unsupported values: bad"
    )
    assert node_class.VALIDATE_INPUTS({"otutable": "otu.tsv", "write_lists": []}) is True
    assert node_class.VALIDATE_INPUTS({"otutable": "otu.tsv"}) is True


def test_ampvis2_merge_ampvis2_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_merge_ampvis2"]

    assert info["display_name"] == "ampvis2 merge ampvis2 data sets"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Merge multiple ampvis2 RDS datasets into a single ampvis2 object."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["multiple"] is True
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS datasets generated with ampvis2: load"
    assert info["input"]["optional"]["by_refseq"][0] == "BOOLEAN"
    assert info["input"]["optional"]["by_refseq"][1]["default"] is True
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_merge_ampvis2.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 merge ampvis2 data sets" in info["search_aliases"]
    assert "amp_merge_ampvis2" in info["search_aliases"]
    assert "DNA reference sequences" in info["search_aliases"]


def test_ampvis2_merge_ampvis2_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_merge_ampvis2")

    command = node_class.build_script(
        {
            "data": ["AalborgWWTPs.2010.rds", "Aalborg WWTPs 2011.rds"],
            "by_refseq": False,
            "output": "/work/ampvis2_merge_ampvis2",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_merge_ampvis2"}) == "Rscript /work/ampvis2_merge_ampvis2/merge_ampvis2.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert "merged <- amp_merge_ampvis2(" in command
    assert '    readRDS("AalborgWWTPs.2010.rds"),' in command
    assert '    readRDS("Aalborg WWTPs 2011.rds"),' in command
    assert "    by_refseq = FALSE" in command
    assert 'saveRDS(merged, "/work/ampvis2_merge_ampvis2/output.rds")' in command

    default_command = node_class.build_script(
        {
            "data": ["AalborgWWTPs.2010.rds", "AalborgWWTPs.2011.rds"],
            "output": "/work/ampvis2_merge_ampvis2",
        }
    )
    assert "    by_refseq = TRUE" in default_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_merge_ampvis2" / "output.rds",
    ]
    assert node_class.VALIDATE_INPUTS({"data": []}) == "at least one ampvis2 data set is required"
    assert node_class.VALIDATE_INPUTS({"data": ["dataset.rds"]}) is True


def test_ampvis2_mergereplicates_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_mergereplicates"]

    assert info["display_name"] == "ampvis2 merge replicates"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Merge replicate samples in an ampvis2 RDS dataset by averaging OTU abundances."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS dataset generated with ampvis2: load"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["required"]["merge_var"][0] == "STRING"
    assert info["input"]["optional"]["round"][1]["default"] == ""
    assert info["input"]["optional"]["round"][1]["options"] == ["", "up", "down"]
    assert info["output"] == ["FILE", "TSV"]
    assert info["output_name"] == ["ampvis", "metadata_list_out"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_merge_replicates.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 merge replicates" in info["search_aliases"]
    assert "amp_mergereplicates" in info["search_aliases"]
    assert "replicate samples" in info["search_aliases"]


def test_ampvis2_mergereplicates_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_mergereplicates")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "merge_var": "Period",
            "round": "up",
            "output": "/work/ampvis2_mergereplicates",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_mergereplicates"}) == "Rscript /work/ampvis2_mergereplicates/mergereplicates.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs.rds")' in command
    assert "data <- amp_mergereplicates(" in command
    assert 'merge_var = "Period",' in command
    assert 'round = "up"' in command
    assert 'saveRDS(data, "/work/ampvis2_mergereplicates/ampvis.rds")' in command
    assert 'file="/work/ampvis2_mergereplicates/metadata_list.tsv"' in command

    default_command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "merge_var": "Period",
            "output": "/work/ampvis2_mergereplicates",
        }
    )
    assert "round =" not in default_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_mergereplicates" / "ampvis.rds",
        tmp_path / "ampvis2_mergereplicates" / "metadata_list.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"data": "", "metadata_list": "metadata.list", "merge_var": "Period"}) == (
        "data is required"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "metadata_list": "", "merge_var": "Period"}) is True
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "metadata_list": "metadata.list", "merge_var": ""}) == (
        "merge_var is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "metadata_list": "metadata.list", "merge_var": "Period", "round": "nearest"}
    ) == "round must be one of: , up, down"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "metadata_list": "metadata.list", "merge_var": "Period"}) is True


def test_ampvis2_octave_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_octave"]

    assert info["display_name"] == "ampvis2 octave plot"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Generate octave plots to assess alpha diversity sequencing depth."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS dataset generated with ampvis2: load"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["optional"]["tax_aggregate"][1]["default"] == "OTU"
    assert info["input"]["optional"]["tax_aggregate"][1]["options"] == [
        "OTU",
        "Species",
        "Genus",
        "Family",
        "Order",
        "Class",
        "Phylum",
        "Kingdom",
    ]
    assert info["input"]["optional"]["group_by"][0] == "STRING"
    assert info["input"]["optional"]["scales"][1]["default"] == "fixed"
    assert info["input"]["optional"]["scales"][1]["options"] == ["fixed", "free", "free_x", "free_y"]
    assert info["input"]["optional"]["out_format"][1]["default"] == "pdf"
    assert info["input"]["optional"]["out_format"][1]["options"] == ["pdf", "png", "svg"]
    assert info["input"]["optional"]["plot_width"][1]["min"] == 1
    assert info["input"]["optional"]["plot_height"][1]["min"] == 1
    assert info["output"] == ["IMAGE"]
    assert info["output_name"] == ["plot"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_octave.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 octave plot" in info["search_aliases"]
    assert "amp_octave" in info["search_aliases"]
    assert "sequencing depth" in info["search_aliases"]


def test_ampvis2_octave_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_octave")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "tax_aggregate": "Class",
            "group_by": "Year",
            "scales": "free",
            "out_format": "svg",
            "plot_width": 12,
            "plot_height": 8.5,
            "output": "/work/ampvis2_octave",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_octave"}) == "Rscript /work/ampvis2_octave/octave.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'd <- readRDS("AalborgWWTPs.rds")' in command
    assert "plot <- amp_octave(" in command
    assert 'tax_aggregate = "Class",' in command
    assert 'group_by = "Year",' in command
    assert 'scales = "free",' in command
    assert "num_threads = 1" in command
    assert 'ggsave("/work/ampvis2_octave/plot.svg",' in command
    assert 'device = "svg"' in command
    assert "    width = 12," in command
    assert "    height = 8.5" in command

    default_command = node_class.build_script({"data": "AalborgWWTPs.rds", "output": "/work/ampvis2_octave"})
    assert 'tax_aggregate = "OTU",' in default_command
    assert "group_by =" not in default_command
    assert 'scales = "fixed",' in default_command
    assert 'device = "pdf"' in default_command

    assert node_class.PLAN_OUTPUTS({"out_format": "png"}, tmp_path) == [
        tmp_path / "ampvis2_octave" / "plot.png",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_octave" / "plot.pdf",
    ]
    assert node_class.VALIDATE_INPUTS({"data": ""}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_aggregate": "bad"}) == (
        "tax_aggregate must be one of: OTU, Species, Genus, Family, Order, Class, Phylum, Kingdom"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "scales": "bad"}) == (
        "scales must be one of: fixed, free, free_x, free_y"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "out_format": "jpg"}) == (
        "out_format must be one of: pdf, png, svg"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "plot_width": 0.5}) == "plot_width must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds"}) is True


def test_ampvis2_ordinate_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_ordinate"]

    assert info["display_name"] == "ampvis2 ordination plot"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Generate ampvis2 ordination plots for comparing microbial communities."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS dataset generated with ampvis2: load"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["optional"]["filter_species"][1]["default"] == 0.1
    assert info["input"]["optional"]["filter_species"][1]["min"] == 0
    assert info["input"]["optional"]["type"][1]["default"] == "PCA"
    assert info["input"]["optional"]["type"][1]["options"] == ["PCA", "RDA", "CA", "CCA", "DCA", "NMDS", "MMDS"]
    assert info["input"]["optional"]["distmeasure"][1]["default"] == "bray"
    assert "wunifrac" in info["input"]["optional"]["distmeasure"][1]["options"]
    assert "robust.aitchison" in info["input"]["optional"]["distmeasure"][1]["options"]
    assert info["input"]["optional"]["transform"][1]["default"] == ""
    assert "hellinger" in info["input"]["optional"]["transform"][1]["options"]
    assert info["input"]["optional"]["constrain"][1]["multiple"] is True
    assert info["input"]["optional"]["print_caption"][1]["default"] is False
    assert info["input"]["optional"]["sample_color_by"][0] == "STRING"
    assert info["input"]["optional"]["sample_shape_by"][0] == "STRING"
    assert info["input"]["optional"]["sample_colorframe"][0] == "STRING"
    assert info["input"]["optional"]["sample_colorframe_label"][0] == "STRING"
    assert info["input"]["optional"]["sample_label_by"][0] == "STRING"
    assert info["input"]["optional"]["sample_trajectory"][0] == "STRING"
    assert info["input"]["optional"]["sample_trajectory_group"][0] == "STRING"
    assert info["input"]["optional"]["species_plot"][1]["default"] is False
    assert info["input"]["optional"]["species_nlabels"][1]["default"] == 10
    assert info["input"]["optional"]["species_label_taxonomy"][1]["default"] == "Genus"
    assert info["input"]["optional"]["species_label_size"][1]["default"] == 3
    assert info["input"]["optional"]["envfit_factor"][0] == "STRING"
    assert info["input"]["optional"]["envfit_numeric"][0] == "STRING"
    assert info["input"]["optional"]["envfit_signif_level"][1]["default"] == 0.005
    assert info["input"]["optional"]["repel_labels"][1]["default"] is False
    assert info["input"]["optional"]["opacity"][1]["default"] == 0.8
    assert info["input"]["optional"]["tax_empty"][1]["default"] == "best"
    assert info["input"]["optional"]["out_format"][1]["options"] == ["pdf", "png", "svg"]
    assert info["input"]["optional"]["output_screeplot"][1]["default"] is False
    assert info["output"] == ["IMAGE", "IMAGE"]
    assert info["output_name"] == ["plot", "screeplot"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_ordinate.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 ordination plot" in info["search_aliases"]
    assert "amp_ordinate" in info["search_aliases"]
    assert "vegan ordination" in info["search_aliases"]


def test_ampvis2_ordinate_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_ordinate")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "filter_species": 0.2,
            "type": "RDA",
            "transform": "chi.square",
            "constrain": ["Plant", "Year"],
            "print_caption": True,
            "sample_color_by": "Year",
            "sample_shape_by": "Plant",
            "sample_colorframe": "Year",
            "sample_colorframe_label": "Plant",
            "sample_label_by": "SampleID",
            "sample_trajectory": "Month",
            "sample_trajectory_group": "Plant",
            "species_plot": True,
            "species_nlabels": 2,
            "species_label_taxonomy": "Family",
            "species_label_size": 4,
            "envfit_factor": "Plant",
            "envfit_numeric": "Year",
            "envfit_signif_level": 0.01,
            "repel_labels": True,
            "opacity": 0.6,
            "tax_empty": "OTU",
            "out_format": "svg",
            "plot_width": 14,
            "plot_height": 9.5,
            "output_screeplot": True,
            "output": "/work/ampvis2_ordinate",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_ordinate"}) == "Rscript /work/ampvis2_ordinate/ordinate.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs.rds")' in command
    assert "details <- amp_ordinate(" in command
    assert "filter_species = 0.2," in command
    assert 'type = "RDA",' in command
    assert "distmeasure =" not in command
    assert 'transform = "chi.square",' in command
    assert 'constrain = c("Plant", "Year"),' in command
    assert "print_caption = TRUE," in command
    assert 'sample_color_by = "Year",' in command
    assert 'sample_shape_by = "Plant",' in command
    assert 'sample_colorframe = "Year",' in command
    assert 'sample_colorframe_label = "Plant",' in command
    assert 'sample_label_by = "SampleID",' in command
    assert 'sample_trajectory = "Month",' in command
    assert 'sample_trajectory_group = "Plant",' in command
    assert "species_plot = TRUE," in command
    assert "species_nlabels = 2," in command
    assert 'species_label_taxonomy = "Family",' in command
    assert "species_label_size = 4," in command
    assert 'envfit_factor = "Plant",' in command
    assert 'envfit_numeric = "Year",' in command
    assert "envfit_signif_level = 0.01," in command
    assert "repel_labels = TRUE," in command
    assert "opacity = 0.6," in command
    assert 'tax_empty = "OTU",' in command
    assert "detailed_output = TRUE" in command
    assert "plot <- details$plot" in command
    assert 'ggsave("/work/ampvis2_ordinate/plot.svg",' in command
    assert 'device = "svg"' in command
    assert "    width = 14," in command
    assert "    height = 9.5" in command
    assert 'ggsave("/work/ampvis2_ordinate/screeplot.svg", print(details$screeplot), device = "svg")' in command

    nmds_command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "type": "MMDS",
            "distmeasure": "unifrac",
            "sample_trajectory_group": "Plant",
            "output": "/work/ampvis2_ordinate",
        }
    )
    assert 'type = "MMDS",' in nmds_command
    assert 'distmeasure = "unifrac",' in nmds_command
    assert 'transform = "none",' in nmds_command
    assert "constrain =" not in nmds_command
    assert 'sample_trajectory_group = "Plant",' in nmds_command
    assert "species_plot =" not in nmds_command
    assert "screeplot" not in nmds_command

    default_command = node_class.build_script({"data": "AalborgWWTPs.rds", "output": "/work/ampvis2_ordinate"})
    assert 'type = "PCA",' in default_command
    assert 'transform = "hellinger",' in default_command
    assert "distmeasure =" not in default_command
    assert "constrain =" not in default_command
    assert "print_caption = FALSE," in default_command
    assert "repel_labels = FALSE," in default_command
    assert 'tax_empty = "best",' in default_command

    assert node_class.PLAN_OUTPUTS({"out_format": "png", "output_screeplot": True}, tmp_path) == [
        tmp_path / "ampvis2_ordinate" / "plot.png",
        tmp_path / "ampvis2_ordinate" / "screeplot.png",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_ordinate" / "plot.pdf",
    ]
    assert node_class.VALIDATE_INPUTS({"data": ""}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "type": "bad"}) == (
        "type must be one of: PCA, RDA, CA, CCA, DCA, NMDS, MMDS"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "type": "NMDS", "distmeasure": "bad"}) == (
        "distmeasure must be one of: wunifrac, unifrac, jsd, manhattan, euclidean, canberra, bray, kulczynski, "
        "jaccard, gower, morisita, horn, mountford, raup, binomial, chao, cao, mahalanobis, clark, "
        "chisq, chord, hellinger, aitchison, robust.aitchison"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "transform": "bad"}) == (
        "transform must be one of: none, total, max, freq, normalize, range, standardize, pa, chi.square, "
        "hellinger, log, sqrt"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "type": "RDA", "constrain": []}) == (
        "constrain must include at least one metadata variable for RDA/CCA"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "filter_species": -0.1}) == (
        "filter_species must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "species_label_taxonomy": "bad"}) == (
        "species_label_taxonomy must be one of: OTU, Species, Genus, Family, Order, Class, Phylum, Kingdom"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "envfit_signif_level": 2}) == (
        "envfit_signif_level must be <= 1"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "opacity": -0.1}) == "opacity must be >= 0"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "out_format": "jpg"}) == (
        "out_format must be one of: pdf, png, svg"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "type": "CCA", "constrain": ["Plant"]}) is True
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds"}) is True


def test_ampvis2_otu_network_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_otu_network"]

    assert info["display_name"] == "ampvis2 OTU network plot"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Generate network plots connecting taxa and samples from an ampvis2 RDS dataset."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS dataset generated with ampvis2: load"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["optional"]["min_abundance"][1]["default"] == 0
    assert info["input"]["optional"]["min_abundance"][1]["min"] == 0
    assert info["input"]["optional"]["color_by"][0] == "STRING"
    assert info["input"]["optional"]["tax_aggregate"][1]["default"] == "Phylum"
    assert info["input"]["optional"]["tax_aggregate"][1]["options"] == [
        "OTU",
        "Species",
        "Genus",
        "Family",
        "Order",
        "Class",
        "Phylum",
        "Kingdom",
    ]
    assert info["input"]["optional"]["tax_add"][1]["multiple"] is True
    assert info["input"]["optional"]["tax_show_mode"][1]["default"] == "number"
    assert info["input"]["optional"]["tax_show_mode"][1]["options"] == ["number"]
    assert info["input"]["optional"]["taxonomy_list"][0] == "TSV"
    assert info["input"]["optional"]["tax_show"][1]["default"] == 10
    assert info["input"]["optional"]["tax_empty"][1]["default"] == "best"
    assert info["input"]["optional"]["tax_empty"][1]["options"] == ["remove", "best", "OTU"]
    assert info["input"]["optional"]["normalise"][1]["default"] is True
    assert info["input"]["optional"]["out_format"][1]["options"] == ["pdf", "png", "svg"]
    assert info["input"]["optional"]["plot_width"][1]["min"] == 1
    assert info["input"]["optional"]["plot_height"][1]["min"] == 1
    assert info["output"] == ["IMAGE"]
    assert info["output_name"] == ["plot"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_otu_network.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 OTU network plot" in info["search_aliases"]
    assert "amp_otu_network" in info["search_aliases"]
    assert "ggnet2" in info["search_aliases"]


def test_ampvis2_otu_network_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_otu_network")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "min_abundance": 0.25,
            "color_by": "Plant",
            "tax_aggregate": "Genus",
            "tax_add": ["Family", "Phylum"],
            "tax_show_mode": "number",
            "tax_show": 15,
            "taxonomy_list": "AalborgWWTPs-taxonomy.list",
            "tax_empty": "OTU",
            "normalise": False,
            "out_format": "svg",
            "plot_width": 12,
            "plot_height": 8.5,
            "output": "/work/ampvis2_otu_network",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_otu_network"}) == "Rscript /work/ampvis2_otu_network/otu_network.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs.rds")' in command
    assert "plot <- amp_otu_network(" in command
    assert "min_abundance = 0.25," in command
    assert 'color_by = "Plant",' in command
    assert 'tax_aggregate = "Genus",' in command
    assert 'tax_add = c("Family", "Phylum"),' in command
    assert "tax_show = 15," in command
    assert "tax_class = NULL," in command
    assert 'tax_empty = "OTU",' in command
    assert "normalise = FALSE" in command
    assert 'ggsave("/work/ampvis2_otu_network/plot.svg",' in command
    assert 'device = "svg"' in command
    assert "    width = 12," in command
    assert "    height = 8.5" in command

    default_command = node_class.build_script({"data": "AalborgWWTPs.rds", "output": "/work/ampvis2_otu_network"})
    assert "min_abundance = 0," in default_command
    assert "color_by =" not in default_command
    assert 'tax_aggregate = "Phylum",' in default_command
    assert "tax_add = NULL," in default_command
    assert "tax_show = 10," in default_command
    assert 'tax_empty = "best",' in default_command
    assert "normalise = TRUE" in default_command
    assert 'device = "pdf"' in default_command

    assert node_class.PLAN_OUTPUTS({"out_format": "png"}, tmp_path) == [
        tmp_path / "ampvis2_otu_network" / "plot.png",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_otu_network" / "plot.pdf",
    ]
    assert node_class.VALIDATE_INPUTS({"data": ""}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "min_abundance": -0.1}) == (
        "min_abundance must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_aggregate": "bad"}) == (
        "tax_aggregate must be one of: OTU, Species, Genus, Family, Order, Class, Phylum, Kingdom"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_add": ["bad"]}) == (
        "tax_add contains unsupported values: bad"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_show_mode": "explicit", "tax_show": []}).startswith(
        "tax_show_mode explicit does not work here"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_show": 0}) == "tax_show must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "tax_empty": "bad"}) == (
        "tax_empty must be one of: remove, best, OTU"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "out_format": "jpg"}) == (
        "out_format must be one of: pdf, png, svg"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "plot_height": 0.5}) == "plot_height must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds"}) is True


def test_ampvis2_rankabundance_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_rankabundance"]

    assert info["display_name"] == "ampvis2 rank abundance plot"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Generate rank-abundance curves from grouped ampvis2 samples."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS dataset generated with ampvis2: load"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["required"]["group_by"][0] == "STRING"
    assert info["input"]["required"]["group_by"][1]["description"] == "Discrete metadata variable used to group samples"
    assert info["input"]["optional"]["showSD"][1]["default"] is True
    assert info["input"]["optional"]["log10_x"][1]["default"] is True
    assert info["input"]["optional"]["out_format"][1]["default"] == "pdf"
    assert info["input"]["optional"]["out_format"][1]["options"] == ["pdf", "png", "svg"]
    assert info["input"]["optional"]["plot_width"][1]["min"] == 1
    assert info["input"]["optional"]["plot_height"][1]["min"] == 1
    assert info["output"] == ["IMAGE"]
    assert info["output_name"] == ["plot"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_rankabundance.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 rank abundance plot" in info["search_aliases"]
    assert "amp_rankabundance" in info["search_aliases"]
    assert "rank abundance curve" in info["search_aliases"]


def test_ampvis2_rankabundance_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_rankabundance")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "group_by": "Plant",
            "showSD": False,
            "log10_x": False,
            "out_format": "svg",
            "plot_width": 11,
            "plot_height": 7.5,
            "output": "/work/ampvis2_rankabundance",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_rankabundance"}) == "Rscript /work/ampvis2_rankabundance/rankabundance.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs.rds")' in command
    assert "plot <- amp_rankabundance(" in command
    assert 'group_by = "Plant",' in command
    assert "showSD = FALSE," in command
    assert "log10_x = FALSE" in command
    assert 'ggsave("/work/ampvis2_rankabundance/plot.svg",' in command
    assert 'device = "svg"' in command
    assert "    width = 11," in command
    assert "    height = 7.5" in command

    default_command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "group_by": "Plant",
            "output": "/work/ampvis2_rankabundance",
        }
    )
    assert "showSD = TRUE," in default_command
    assert "log10_x = TRUE" in default_command
    assert 'device = "pdf"' in default_command

    assert node_class.PLAN_OUTPUTS({"out_format": "png"}, tmp_path) == [
        tmp_path / "ampvis2_rankabundance" / "plot.png",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_rankabundance" / "plot.pdf",
    ]
    assert node_class.VALIDATE_INPUTS({"data": "", "metadata_list": "metadata.list", "group_by": "Plant"}) == (
        "data is required"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "metadata_list": "", "group_by": "Plant"}) is True
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "metadata_list": "metadata.list", "group_by": ""}) == (
        "group_by is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "metadata_list": "metadata.list", "group_by": "Plant", "out_format": "jpg"}
    ) == "out_format must be one of: pdf, png, svg"
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "metadata_list": "metadata.list", "group_by": "Plant", "plot_width": 0.5}
    ) == "plot_width must be >= 1"
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "metadata_list": "metadata.list", "group_by": "Plant"}
    ) is True


def test_ampvis2_rarecurve_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_rarecurve"]

    assert info["display_name"] == "ampvis2 rarefaction curve"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Generate rarefaction curves showing reads versus observed OTUs for ampvis2 samples."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS dataset generated with ampvis2: load"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["optional"]["stepsize"][1]["default"] == 1000
    assert info["input"]["optional"]["stepsize"][1]["min"] == 1
    assert info["input"]["optional"]["color_by"][0] == "STRING"
    assert info["input"]["optional"]["facet_by"][0] == "STRING"
    assert info["input"]["optional"]["facet_scales"][1]["options"] == ["fixed", "free", "free_x", "free_y"]
    assert info["input"]["optional"]["out_format"][1]["default"] == "pdf"
    assert info["input"]["optional"]["out_format"][1]["options"] == ["pdf", "png", "svg"]
    assert info["input"]["optional"]["plot_width"][1]["min"] == 1
    assert info["input"]["optional"]["plot_height"][1]["min"] == 1
    assert info["output"] == ["IMAGE"]
    assert info["output_name"] == ["plot"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_rarecurve.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 rarefaction curve" in info["search_aliases"]
    assert "amp_rarecurve" in info["search_aliases"]
    assert "rarefaction curve" in info["search_aliases"]


def test_ampvis2_rarecurve_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_rarecurve")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "stepsize": 100,
            "color_by": "Plant",
            "facet_by": "Year",
            "facet_scales": "free_y",
            "out_format": "svg",
            "plot_width": 10,
            "plot_height": 6.5,
            "output": "/work/ampvis2_rarecurve",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_rarecurve"}) == "Rscript /work/ampvis2_rarecurve/rarecurve.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs.rds")' in command
    assert "plot <- amp_rarecurve(" in command
    assert "data,,\n" not in command
    assert "    data,\n    stepsize = 100," in command
    assert "stepsize = 100" in command
    assert 'color_by = "Plant",' in command
    assert 'facet_by = "Year",' in command
    assert 'facet_scales = "free_y"' in command
    assert 'ggsave("/work/ampvis2_rarecurve/plot.svg",' in command
    assert 'device = "svg"' in command
    assert "    width = 10," in command
    assert "    height = 6.5" in command

    default_command = node_class.build_script({"data": "AalborgWWTPs.rds", "output": "/work/ampvis2_rarecurve"})
    assert "stepsize = 1000" in default_command
    assert "color_by =" not in default_command
    assert "facet_by =" not in default_command
    assert "facet_scales =" not in default_command
    assert 'device = "pdf"' in default_command

    assert node_class.PLAN_OUTPUTS({"out_format": "png"}, tmp_path) == [
        tmp_path / "ampvis2_rarecurve" / "plot.png",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_rarecurve" / "plot.pdf",
    ]
    assert node_class.VALIDATE_INPUTS({"data": ""}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "stepsize": 0}) == "stepsize must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "facet_scales": "bad"}) == (
        "facet_scales must be one of: fixed, free, free_x, free_y"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "out_format": "jpg"}) == (
        "out_format must be one of: pdf, png, svg"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "plot_width": 0.5}) == "plot_width must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds"}) is True


def test_ampvis2_setmetadata_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_setmetadata"]

    assert info["display_name"] == "ampvis2 set metadata"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Manually set ampvis2 sample metadata column types and regenerate the metadata list."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS dataset generated with ampvis2: load"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["optional"]["character"][1]["multiple"] is True
    assert info["input"]["optional"]["numbers"][1]["multiple"] is True
    assert info["input"]["optional"]["integers"][1]["multiple"] is True
    assert info["input"]["optional"]["dates"][1]["multiple"] is True
    assert info["output"] == ["FILE", "TSV"]
    assert info["output_name"] == ["ampvis", "metadata_list_out"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert (
        info["documentation_url"]
        == "https://github.com/galaxyproject/tools-iuc/blob/main/tools/ampvis2/setmetadata.xml"
    )
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 set metadata" in info["search_aliases"]
    assert "metadata type conversion" in info["search_aliases"]
    assert "lubridate as_date" in info["search_aliases"]


def test_ampvis2_setmetadata_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_setmetadata")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "character": ["Plant"],
            "numbers": ["Year", "Temperature"],
            "integers": ["Replicate"],
            "dates": ["Date"],
            "output": "/work/ampvis2_setmetadata",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_setmetadata"}) == "Rscript /work/ampvis2_setmetadata/setmetadata.R"
    assert "library(lubridate, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs.rds")' in command
    assert 'data$metadata[["Year"]] <- as.numeric(data$metadata[["Year"]])' in command
    assert 'data$metadata[["Temperature"]] <- as.numeric(data$metadata[["Temperature"]])' in command
    assert 'data$metadata[["Replicate"]] <- as.integer(data$metadata[["Replicate"]])' in command
    assert 'data$metadata[["Date"]] <- as_date(data$metadata[["Date"]])' in command
    assert 'data$metadata[["Plant"]] <- as.character(data$metadata[["Plant"]])' in command
    assert 'saveRDS(data, "/work/ampvis2_setmetadata/ampvis.rds")' in command
    assert 'file="/work/ampvis2_setmetadata/metadata_list.tsv"' in command

    default_command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "output": "/work/ampvis2_setmetadata",
        }
    )
    assert "as.numeric" not in default_command
    assert "as.integer" not in default_command
    assert "as_date" not in default_command
    assert "as.character(data$metadata" not in default_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_setmetadata" / "ampvis.rds",
        tmp_path / "ampvis2_setmetadata" / "metadata_list.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"data": "", "metadata_list": "metadata.list"}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "metadata_list": ""}) is True
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "metadata_list": "metadata.list", "numbers": ["Year"], "integers": ["Year"]}
    ) == "metadata columns can only be assigned to one type: Year"
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "metadata_list": "metadata.list", "dates": ["", "Date"]}
    ) == "metadata column names must be non-empty"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "metadata_list": "metadata.list"}) is True


def test_ampvis2_subset_samples_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_subset_samples"]

    assert info["display_name"] == "ampvis2 subset samples"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Subset ampvis2 samples by sample metadata values."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS dataset generated with ampvis2: load"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["required"]["var"][0] == "STRING"
    assert info["input"]["required"]["vals"][1]["multiple"] is True
    assert info["input"]["optional"]["invert"][1]["default"] is False
    assert info["input"]["optional"]["minreads"][1]["default"] == 0
    assert info["input"]["optional"]["minreads"][1]["min"] == 0
    assert info["input"]["optional"]["rarefy"][1]["default"] == ""
    assert info["input"]["optional"]["rarefy"][1]["min"] == 0
    assert info["input"]["optional"]["normalise"][1]["default"] is False
    assert info["input"]["optional"]["removeAbsents"][1]["default"] is True
    assert info["output"] == ["FILE", "TSV"]
    assert info["output_name"] == ["ampvis", "metadata_list_out"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_filter_samples.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 subset samples" in info["search_aliases"]
    assert "amp_subset_samples" in info["search_aliases"]
    assert "sample metadata filtering" in info["search_aliases"]


def test_ampvis2_subset_samples_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_subset_samples")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "var": "Plant",
            "vals": ["Aalborg East", "Aalborg West"],
            "invert": True,
            "minreads": 1000,
            "rarefy": 5000,
            "normalise": True,
            "removeAbsents": False,
            "output": "/work/ampvis2_subset_samples",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_subset_samples"}) == "Rscript /work/ampvis2_subset_samples/subset_samples.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs.rds")' in command
    assert "data <- amp_subset_samples(" in command
    assert '    ! Plant %in% c("Aalborg East", "Aalborg West"),' in command
    assert "    minreads = 1000," in command
    assert "    rarefy = 5000," in command
    assert "    normalise = TRUE," in command
    assert "    removeAbsentOTUs = FALSE" in command
    assert 'saveRDS(data, "/work/ampvis2_subset_samples/ampvis.rds")' in command
    assert 'file="/work/ampvis2_subset_samples/metadata_list.tsv"' in command

    default_command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "var": "Plant",
            "vals": ["Aalborg East"],
            "output": "/work/ampvis2_subset_samples",
        }
    )
    assert '    Plant %in% c("Aalborg East"),' in default_command
    assert "rarefy =" not in default_command
    assert "    minreads = 0," in default_command
    assert "    normalise = FALSE," in default_command
    assert "    removeAbsentOTUs = TRUE" in default_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_subset_samples" / "ampvis.rds",
        tmp_path / "ampvis2_subset_samples" / "metadata_list.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"data": "", "metadata_list": "metadata.list", "var": "Plant", "vals": ["A"]}) == (
        "data is required"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "metadata_list": "", "var": "Plant", "vals": ["A"]}) is True
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "metadata_list": "metadata.list", "var": "", "vals": ["A"]}) == (
        "var is required"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "metadata_list": "metadata.list", "var": "Plant", "vals": []}) == (
        "vals must include at least one metadata value"
    )
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "metadata_list": "metadata.list", "var": "Plant", "vals": [""], "minreads": 0}
    ) == "metadata values must be non-empty"
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "metadata_list": "metadata.list", "var": "Plant", "vals": ["A"], "minreads": -1}
    ) == "minreads must be >= 0"
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "metadata_list": "metadata.list", "var": "Plant", "vals": ["A"], "rarefy": -1}
    ) == "rarefy must be >= 0"
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "metadata_list": "metadata.list", "var": "Plant", "vals": ["A"]}
    ) is True


def test_ampvis2_subset_taxa_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_subset_taxa"]

    assert info["display_name"] == "ampvis2 subset data"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Subset ampvis2 data by matching taxa across taxonomy ranks."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS dataset generated with ampvis2: load"
    assert info["input"]["required"]["select_param"][1]["options"] == [
        "option_input_file",
        "option_input_selected_file",
    ]
    assert info["input"]["optional"]["taxonomy_list"][0] == "TSV"
    assert info["input"]["optional"]["tax_vector"][1]["multiple"] is True
    assert info["input"]["optional"]["selected_taxonomy_list"][0] == "TSV"
    assert info["input"]["optional"]["normalise"][1]["default"] is False
    assert info["input"]["optional"]["remove"][1]["default"] is False
    assert info["output"] == ["FILE", "TSV"]
    assert info["output_name"] == ["ampvis", "taxonomy_list_out"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_filter_taxa.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 subset data" in info["search_aliases"]
    assert "amp_subset_taxa" in info["search_aliases"]
    assert "taxonomy filtering" in info["search_aliases"]


def test_ampvis2_subset_taxa_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_subset_taxa")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "select_param": "option_input_file",
            "taxonomy_list": "AalborgWWTPs-taxonomy.list",
            "tax_vector": ["f__Caldilineaceae", "p__Elusimicrobia"],
            "normalise": True,
            "remove": True,
            "output": "/work/ampvis2_subset_taxa",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_subset_taxa"}) == "Rscript /work/ampvis2_subset_taxa/subset_taxa.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs.rds")' in command
    assert 'tax_vector <- c("f__Caldilineaceae", "p__Elusimicrobia")' in command
    assert "data <- amp_subset_taxa(" in command
    assert "    tax_vector = tax_vector," in command
    assert "    normalise = TRUE," in command
    assert "    remove = TRUE" in command
    assert 'saveRDS(data, "/work/ampvis2_subset_taxa/ampvis.rds")' in command
    assert 'file="/work/ampvis2_subset_taxa/taxonomy_list.tsv"' in command

    file_command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "select_param": "option_input_selected_file",
            "selected_taxonomy_list": "selected_taxa.tsv",
            "output": "/work/ampvis2_subset_taxa",
        }
    )
    assert 'file_path <- "selected_taxa.tsv"' in file_command
    assert "lines <- readLines(file_path)" in file_command
    assert "tax_vector <- trimws(lines)" in file_command
    assert "normalise = FALSE," in file_command
    assert "remove = FALSE" in file_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_subset_taxa" / "ampvis.rds",
        tmp_path / "ampvis2_subset_taxa" / "taxonomy_list.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"data": "", "select_param": "option_input_file", "tax_vector": ["f__A"]}) == (
        "data is required"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "select_param": "bad", "tax_vector": ["f__A"]}) == (
        "select_param must be one of: option_input_file, option_input_selected_file"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "select_param": "option_input_file", "taxonomy_list": ""}) == (
        "tax_vector must include at least one taxon"
    )
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "select_param": "option_input_file", "taxonomy_list": "tax.list", "tax_vector": []}
    ) == "tax_vector must include at least one taxon"
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "select_param": "option_input_file", "taxonomy_list": "tax.list", "tax_vector": [""]}
    ) == "tax_vector values must be non-empty"
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "select_param": "option_input_selected_file", "selected_taxonomy_list": ""}
    ) == "selected_taxonomy_list is required when select_param is option_input_selected_file"
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "select_param": "option_input_file", "taxonomy_list": "tax.list", "tax_vector": ["f__A"]}
    ) is True


def test_ampvis2_timeseries_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_timeseries"]

    assert info["display_name"] == "ampvis2 timeseries plot"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Generate ampvis2 time-series plots of relative read abundance over time."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS dataset generated with ampvis2: load"
    assert info["input"]["required"]["time_variable"][0] == "STRING"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["optional"]["group_by"][0] == "STRING"
    assert info["input"]["optional"]["tax_aggregate"][1]["default"] == "OTU"
    assert info["input"]["optional"]["tax_add"][1]["multiple"] is True
    assert info["input"]["optional"]["tax_show_mode"][1]["options"] == ["number", "explicit"]
    assert info["input"]["optional"]["tax_show"][1]["default"] == 6
    assert info["input"]["optional"]["tax_empty"][1]["options"] == ["remove", "best", "OTU"]
    assert info["input"]["optional"]["split"][1]["default"] is False
    assert info["input"]["optional"]["scales"][1]["default"] == "free_y"
    assert info["input"]["optional"]["normalise"][1]["default"] is True
    assert info["input"]["optional"]["out_format"][1]["options"] == ["pdf", "png", "svg"]
    assert info["output"] == ["IMAGE"]
    assert info["output_name"] == ["plot"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_timeseries.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 timeseries plot" in info["search_aliases"]
    assert "amp_timeseries" in info["search_aliases"]
    assert "time-series abundance" in info["search_aliases"]


def test_ampvis2_timeseries_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_timeseries")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "time_variable": "Date",
            "group_by": "Plant",
            "tax_aggregate": "Family",
            "tax_add": ["Phylum", "Class"],
            "tax_show_mode": "explicit",
            "taxonomy_list": "AalborgWWTPs-taxonomy.list",
            "tax_show": ["f__Caldilineaceae", "p__Elusimicrobia"],
            "tax_empty": "OTU",
            "split": True,
            "scales": "free",
            "normalise": False,
            "out_format": "svg",
            "plot_width": 13,
            "plot_height": 7.5,
            "output": "/work/ampvis2_timeseries",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_timeseries"}) == "Rscript /work/ampvis2_timeseries/timeseries.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs.rds")' in command
    assert "plot <- amp_timeseries(" in command
    assert 'time_variable = "Date",' in command
    assert 'group_by = "Plant",' in command
    assert 'tax_aggregate = "Family",' in command
    assert 'tax_add = c("Phylum", "Class"),' in command
    assert 'tax_show = c("f__Caldilineaceae", "Caldilineaceae", "p__Elusimicrobia", "Elusimicrobia"),' in command
    assert "tax_class = NULL," in command
    assert 'tax_empty = "OTU",' in command
    assert "split = TRUE," in command
    assert 'scales = "free",' in command
    assert "normalise = FALSE," in command
    assert "plotly = FALSE," in command
    assert 'format = "%Y-%m-%d"' in command
    assert 'ggsave("/work/ampvis2_timeseries/plot.svg",' in command
    assert 'device = "svg"' in command
    assert "    width = 13," in command
    assert "    height = 7.5" in command

    default_command = node_class.build_script(
        {"data": "AalborgWWTPs.rds", "time_variable": "Date", "output": "/work/ampvis2_timeseries"}
    )
    assert "group_by =" not in default_command
    assert 'tax_aggregate = "OTU",' in default_command
    assert "tax_add = NULL," in default_command
    assert "tax_show = 6," in default_command
    assert 'tax_empty = "best",' in default_command
    assert "split = FALSE," in default_command
    assert 'scales = "free_y",' in default_command
    assert "normalise = TRUE," in default_command
    assert 'device = "pdf"' in default_command

    assert node_class.PLAN_OUTPUTS({"out_format": "png"}, tmp_path) == [
        tmp_path / "ampvis2_timeseries" / "plot.png",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_timeseries" / "plot.pdf",
    ]
    assert node_class.VALIDATE_INPUTS({"data": "", "time_variable": "Date"}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "time_variable": ""}) == "time_variable is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "time_variable": "Date", "tax_aggregate": "bad"}) == (
        "tax_aggregate must be one of: OTU, Species, Genus, Family, Order, Class, Phylum, Kingdom"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "time_variable": "Date", "tax_add": ["bad"]}) == (
        "tax_add contains unsupported values: bad"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "time_variable": "Date", "tax_show": 0}) == (
        "tax_show must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS(
        {"data": "dataset.rds", "time_variable": "Date", "tax_show_mode": "explicit", "tax_show": []}
    ) == "tax_show must include at least one taxon when tax_show_mode is explicit"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "time_variable": "Date", "scales": "bad"}) == (
        "scales must be one of: fixed, free, free_x, free_y"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "time_variable": "Date", "out_format": "jpg"}) == (
        "out_format must be one of: pdf, png, svg"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "time_variable": "Date", "plot_height": 0.5}) == (
        "plot_height must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "time_variable": "Date"}) is True


def test_ampvis2_venn_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["ampvis2_venn"]

    assert info["display_name"] == "ampvis2 venn diagram"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Generate ampvis2 Venn diagrams of core OTUs shared across sample groups."
    assert info["version"] == "2.8.11+galaxy2"
    assert info["input"]["required"]["data"][0] == "FILE"
    assert info["input"]["required"]["data"][1]["description"] == "Ampvis2 RDS dataset generated with ampvis2: load"
    assert info["input"]["optional"]["metadata_list"][0] == "TSV"
    assert info["input"]["optional"]["group_by"][0] == "STRING"
    assert info["input"]["optional"]["cut_a"][1]["default"] == 0.1
    assert info["input"]["optional"]["cut_a"][1]["min"] == 0
    assert info["input"]["optional"]["cut_a"][1]["max"] == 100
    assert info["input"]["optional"]["cut_f"][1]["default"] == 80
    assert info["input"]["optional"]["cut_f"][1]["min"] == 0
    assert info["input"]["optional"]["cut_f"][1]["max"] == 100
    assert info["input"]["optional"]["text_size"][1]["default"] == 5
    assert info["input"]["optional"]["text_size"][1]["min"] == 1
    assert info["input"]["optional"]["normalise"][1]["default"] is True
    assert info["input"]["optional"]["out_format"][1]["options"] == ["pdf", "png", "svg"]
    assert info["output"] == ["IMAGE"]
    assert info["output_name"] == ["plot"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    assert info["documentation_url"] == "https://kasperskytte.github.io/ampvis2/reference/amp_venn.html"
    assert info["citation_dois"] == ["10.1101/299537"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/299537"]
    assert "ampvis2" in info["citation_text"]
    assert "ampvis2 venn diagram" in info["search_aliases"]
    assert "amp_venn" in info["search_aliases"]
    assert "Venn diagram" in info["search_aliases"]
    assert "core OTUs" in info["search_aliases"]


def test_ampvis2_venn_renders_script_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("ampvis2_venn")

    command = node_class.build_script(
        {
            "data": "AalborgWWTPs.rds",
            "metadata_list": "AalborgWWTPs-metadata.list",
            "group_by": "Plant",
            "cut_a": 0.25,
            "cut_f": 70,
            "text_size": 7,
            "normalise": True,
            "out_format": "svg",
            "plot_width": 13,
            "plot_height": 7.5,
            "output": "/work/ampvis2_venn",
        }
    )

    assert node_class.render_command({"output": "/work/ampvis2_venn"}) == "Rscript /work/ampvis2_venn/venn.R"
    assert "library(ampvis2, quietly = TRUE)" in command
    assert 'data <- readRDS("AalborgWWTPs.rds")' in command
    assert "plot <- amp_venn(" in command
    assert 'group_by = "Plant",' in command
    assert "cut_a = 0.25," in command
    assert "cut_f = 70," in command
    assert "text_size = 7," in command
    assert "normalise = TRUE" in command
    assert 'ggsave("/work/ampvis2_venn/plot.svg",' in command
    assert 'device = "svg"' in command
    assert "    width = 13," in command
    assert "    height = 7.5" in command

    default_command = node_class.build_script({"data": "AalborgWWTPs.rds", "output": "/work/ampvis2_venn"})
    assert "group_by =" not in default_command
    assert "cut_a = 0.1," in default_command
    assert "cut_f = 80," in default_command
    assert "text_size = 5," in default_command
    assert "normalise = TRUE" in default_command
    assert 'device = "pdf"' in default_command

    assert node_class.PLAN_OUTPUTS({"out_format": "png"}, tmp_path) == [
        tmp_path / "ampvis2_venn" / "plot.png",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ampvis2_venn" / "plot.pdf",
    ]
    assert node_class.VALIDATE_INPUTS({"data": ""}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "cut_a": -1}) == "cut_a must be >= 0"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "cut_a": 101}) == "cut_a must be <= 100"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "cut_f": 101}) == "cut_f must be <= 100"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "text_size": 0}) == "text_size must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "group_by": "A,B,C,D"}) == (
        "group_by supports at most 3 groups"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "out_format": "jpg"}) == (
        "out_format must be one of: pdf, png, svg"
    )
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds", "plot_width": 0.5}) == "plot_width must be >= 1"
    assert node_class.VALIDATE_INPUTS({"data": "dataset.rds"}) is True


# What the R scripts hold, against ampvis2 at b1a664b4 (the source of 2.8.11). The command of these nodes is
# only "Rscript <script>", so tests/test_node_docs.py cannot show it.
_TAXA_TYPED = 'tax_show = c("Chloroflexi", "p__Firmicutes", "Firmicutes")'
_EXPLICIT = {"tax_show_mode": "explicit", "tax_show": "Chloroflexi, p__Firmicutes"}


@pytest.mark.parametrize(
    ("node_id", "inputs", "has", "lacks"),
    [
        # An empty plot_group_by is not a column: the default step left no output.
        ("ampvis2_alpha_diversity", {}, ["plot = TRUE"], ["plot_group_by"]),
        # ggsave reads a size as inches unless it is told the unit.
        ("ampvis2_alpha_diversity", {"plot_width": 20}, ['width = 20,\n    units = "cm"'], []),
        ("ampvis2_boxplot", {"plot_width": 20, "plot_height": 12}, ['height = 12,\n    units = "cm"'], []),
        ("ampvis2_venn", {"plot_height": 12}, ['height = 12,\n    units = "cm"'], []),
        ("ampvis2_venn", {}, [], ["units"]),
        # A typed list of names is several names, and ampvis2 cuts prefixes such as p__ before it matches.
        ("ampvis2_boxplot", _EXPLICIT, [_TAXA_TYPED], []),
        ("ampvis2_heatmap", _EXPLICIT, [_TAXA_TYPED], []),
        ("ampvis2_timeseries", {"time_variable": "Date", **_EXPLICIT}, [_TAXA_TYPED], []),
        (
            "ampvis2_boxplot",
            {"tax_show_mode": "explicit", "tax_show": "p__Firmicutes; g__Bacillus"},
            ['tax_show = c("p__Firmicutes; g__Bacillus", "Firmicutes; Bacillus")'],
            [],
        ),
        # Empty colour names stopped every image output; the table output draws no colours.
        ("ampvis2_heatmap", {}, ["amp_heatmap("], ["color_vector"]),
        ("ampvis2_heatmap", {"color_palette_end": "red", "out_format": "tabular"}, ["textmap = TRUE"], ["color_vector"]),
        # The taxa are row names, so the header needs a cell for them.
        ("ampvis2_heatmap", {"out_format": "tabular"}, ['sep = "\\t", col.names = NA)'], []),
        (
            "ampvis2_heatmap",
            {"tax_aggregate": "Genus", "plot_functions_mode": "midasfieldguide"},
            ['functions = c("MiDAS", "Filamentous", "AOB", "NOB", "PAO", "GAO")'],
            [],
        ),
        # amp_octave draws one panel per sample by default.
        ("ampvis2_octave", {"scales": "free"}, ['scales = "free"'], ["group_by"]),
        # cut_a is a percentage.
        ("ampvis2_venn", {}, ["cut_a = 0.1", "normalise = TRUE"], []),
        ("ampvis2_venn", {"normalise": False}, ["normalise = FALSE"], []),
        # data$tax is Kingdom..Species, OTU, and phyloseq must join the two tables by OTU name.
        (
            "ampvis2_export_otu",
            {},
            [
                'data$tax[, c("OTU", colnames(data$tax)[1:7])]',
                "OTU <- otu_table(as.matrix(data$abund), taxa_are_rows = TRUE)",
                "TAX <- tax_table(as.matrix(data$tax[, 1:7]))",
            ],
            ["ncol(tax_table)", "as.numeric"],
        ),
        ("ampvis2_export_otu", {"norm": True}, ["otu_table(as.matrix(data_norm$abund), taxa_are_rows = TRUE)"], []),
        # amp_load makes the sample IDs text; type_convert must not turn them back into numbers.
        (
            "ampvis2_load",
            {"otutable": "otu.tsv"},
            [
                "sample_ids <- data$metadata[[1]]\n"
                "data$metadata <- readr::type_convert(data$metadata, guess_integer=TRUE)\n"
                "data$metadata[[1]] <- sample_ids",
            ],
            [],
        ),
        ("ampvis2_load", {"otutable": "otu.tsv", "guess_column_types": False}, [], ["sample_ids"]),
        # matchOTUs writes one set of names onto both tables, so they need one order.
        (
            "ampvis2_load",
            {"otutable": "otu.tsv", "taxonomy": "tax.tsv", "asv_sequences": True},
            ["data$tax <- data$tax[intersect(rownames(data$abund), rownames(data$tax)), , drop = FALSE]\n"
             'seq <- as.DNAbin(strsplit(rownames(data$abund), ""))'],
            [],
        ),
        # A #SampleID header line is not a comment, and an apostrophe does not open a quote.
        (
            "ampvis2_load",
            {"otutable": "otu.tsv", "metadata": "meta.tsv"},
            ['metadata_text <- readLines("meta.tsv")', 'comment.char = "", quote = "\\"")'],
            ['read.table("meta.tsv"'],
        ),
        # The parameter of amp_filter_samples is removeAbsentOTUs.
        (
            "ampvis2_subset_samples",
            {"var": "Plant", "vals": ["A"], "removeAbsents": False},
            ["removeAbsentOTUs = FALSE"],
            ["removeAbsents"],
        ),
        # An empty name matches every OTU with an unassigned rank.
        (
            "ampvis2_subset_taxa",
            {"select_param": "option_input_selected_file", "selected_taxonomy_list": "taxa.tsv"},
            ["tax_vector <- trimws(lines)\ntax_vector <- tax_vector[nzchar(tax_vector)]"],
            [],
        ),
    ],
)
def test_ampvis2_script_follows_the_ampvis2_source(
    node_id: str, inputs: dict, has: list[str], lacks: list[str]
) -> None:
    script = _node_class(node_id).build_script({"data": "d.rds", "output": "/work/step", **inputs})

    for part in has:
        assert part in script
    for part in lacks:
        assert part not in script


@pytest.mark.parametrize(
    ("node_id", "extra"),
    [
        ("ampvis2_load", {"otutable": "otu.tsv"}),
        ("ampvis2_mergereplicates", {"merge_var": "Plant"}),
        ("ampvis2_setmetadata", {}),
        ("ampvis2_subset_samples", {"var": "Plant", "vals": ["A"]}),
    ],
)
def test_ampvis2_metadata_list_is_written_from_a_text_copy(node_id: str, extra: dict) -> None:
    """Text cannot go into a Date column, and a date-time column has two classes."""
    script = _node_class(node_id).build_script({"data": "d.rds", "output": "/work/step", **extra})

    assert "classes <- sapply(data$metadata, function(x) class(x)[1])" in script
    assert 'listed[] <- lapply(listed, as.character)\nlisted[is.na(listed)] <- "NA"' in script
    assert 'data$metadata[is.na(data$metadata)] <- "NA"' not in script
    assert "for(m in unique(listed[[name]])){" in script


def test_ampvis2_inputs_without_effect_say_so() -> None:
    info = shared_builtin_registry().object_info()
    descriptions = {
        (node_id, name): spec[1]["description"]
        for node_id, node in info.items()
        if node_id.startswith("ampvis2_")
        for section in ("required", "optional")
        for name, spec in node["input"].get(section, {}).items()
    }

    lists = [key for key in descriptions if key[1] in ("metadata_list", "taxonomy_list")]
    assert len(lists) == 19
    for key in [*lists, ("ampvis2_boxplot", "adjust_zero")]:
        assert descriptions[key].startswith("Has no effect"), key
    assert "normalise is off" in descriptions[("ampvis2_heatmap", "scale_by")]
