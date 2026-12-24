from __future__ import annotations

import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from bionodulo.nodes.scripts import script_path
from tests.galaxy_parity._helpers import _galaxy_helper, _hyphy_started, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_hyphy_absrel_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_absrel"]

    assert info["display_name"] == "HyPhy-aBSREL"
    assert info["category"] == "phylogeny"
    assert info["description"] == (
        "Detect episodic diversifying selection with adaptive Branch-Site Random Effects Likelihood."
    )
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "aBSREL",
        "adaptive branch-site random effects likelihood",
        "episodic diversifying selection",
        "selection",
        "phylogenetics",
    ]
    assert info["output"] == ["TEXT", "JSON"]
    assert info["output_name"] == ["absrel_md_report", "absrel_output"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "http://www.hyphy.org/methods/selection-methods/#absrel"
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.1093/molbev/msv022"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/molbev/msv022",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "Less Is More: an adaptive branch-site random effects model for efficient detection of "
        "episodic diversifying selection."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Codon alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_nhx"][0] == "FILE"
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["gencodeid"][1]["options"] == [
        "Universal",
        "Vertebrate-mtDNA",
        "Yeast-mtDNA",
        "Mold-Protozoan-mtDNA",
        "Invertebrate-mtDNA",
        "Ciliate-Nuclear",
        "Echinoderm-mtDNA",
        "Euplotid-Nuclear",
        "Alt-Yeast-Nuclear",
        "Ascidian-mtDNA",
        "Flatworm-mtDNA",
        "Blepharisma-Nuclear",
        "Chlorophycean-mtDNA",
        "Trematode-mtDNA",
        "Scenedesmus-obliquus-mtDNA",
        "Thraustochytrium-mtDNA",
        "Pterobranchia-mtDNA",
        "SR1-and-Gracilibacteria",
        "Pachysolen-Nuclear",
        "Mesodinium-Nuclear",
        "Peritrich-Nuclear",
        "Cephalodiscidae-mtDNA",
    ]
    assert info["input"]["optional"]["branch_sel"][1]["default"] == "All"
    assert info["input"]["optional"]["branch_sel"][1]["options"] == [
        "All",
        "Internal",
        "Leaves",
        "Unlabeled branches",
        "specify",
    ]
    assert info["input"]["optional"]["multiple_hits"][1]["default"] == "None"
    assert info["input"]["optional"]["multiple_hits"][1]["options"] == ["None", "Double", "Double+Triple"]
    assert info["input"]["optional"]["srv_enabled"][1]["default"] is True
    assert info["input"]["optional"]["syn_rates"][1]["default"] == 3
    assert info["input"]["optional"]["kill_zero_lengths"][1]["default"] == "Yes"
    assert info["input"]["optional"]["kill_zero_lengths"][1]["options"] == ["Yes", "Constrain", "No"]


def test_hyphy_absrel_renders_default_command_and_outputs(tmp_path: Path) -> None:
    from bionodulo.nodes.builtin.hyphy_family.absrel import HYPHY_INIT_CHECK, HYPHY_LIBRARY

    node_class = _node_class("hyphy_absrel")

    assert node_class.render_command(
        {
            "input_file": "absrel-in1.fa",
            "input_ext": "fasta",
            "input_nhx": "absrel-in1.nhx",
            "output": "/work/hyphy_absrel",
        }
    ) == (
        f"{HYPHY_LIBRARY} && "
        "ln -s absrel-in1.nhx input.nhx && "
        "ln -s absrel-in1.fa input.fasta && "
        "ln -s /work/hyphy_absrel/absrel_output.json input.fasta.aBSREL.json && "
        f"{HYPHY_INIT_CHECK} && "
        'hyphy "LIBPATH=$hyphy_library/" CPU=4 absrel --alignment ./input.fasta --tree input.nhx --code Universal '
        "--branches All --output /work/hyphy_absrel/absrel_output.json --multiple-hits None "
        "--srv Yes --syn-rates 3 --blb 1.0 --kill-zero-lengths Yes > /work/hyphy_absrel/absrel_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_absrel" / "absrel_stdout.md",
        tmp_path / "hyphy_absrel" / "absrel_output.json",
    ]


def test_hyphy_absrel_renders_custom_branch_command_without_tree_or_srv() -> None:
    from bionodulo.nodes.builtin.hyphy_family.absrel import HYPHY_INIT_CHECK, HYPHY_LIBRARY

    node_class = _node_class("hyphy_absrel")

    command = node_class.render_command(
        {
            "input_file": "codon alignment.nex",
            "input_ext": "nex",
            "gencodeid": "Vertebrate-mtDNA",
            "branch_sel": "specify",
            "branch_label": "Foreground clade",
            "multiple_hits": "Double+Triple",
            "srv_enabled": False,
            "blb": 0.5,
            "kill_zero_lengths": "Constrain",
            "threads": 8,
            "output": "/work/hyphy_absrel",
        }
    )

    assert command == (
        f"{HYPHY_LIBRARY} && "
        "ln -s 'codon alignment.nex' input.nex && "
        "ln -s /work/hyphy_absrel/absrel_output.json input.nex.aBSREL.json && "
        f"{HYPHY_INIT_CHECK} && "
        'hyphy "LIBPATH=$hyphy_library/" CPU=8 absrel --alignment ./input.nex --code Vertebrate-mtDNA '
        "--branches 'Foreground clade' --output /work/hyphy_absrel/absrel_output.json "
        "--multiple-hits Double+Triple --blb 0.5 --kill-zero-lengths Constrain "
        "> /work/hyphy_absrel/absrel_stdout.md"
    )
    assert "--tree" not in command
    assert "--srv" not in command
    assert "--syn-rates" not in command


def test_hyphy_absrel_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_absrel")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-aBSREL alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "Foreground"}) == (
        "Unsupported HyPhy-aBSREL branch selection: Foreground"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "specify"}) == (
        "HyPhy-aBSREL custom branch selection requires a branch label"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "multiple_hits": "Triple"}) == (
        "Unsupported HyPhy-aBSREL multiple-hits mode: Triple"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "srv_enabled": True, "syn_rates": 0}) == (
        "HyPhy-aBSREL synonymous rate classes must be between 1 and 10"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "kill_zero_lengths": "Maybe"}) == (
        "Unsupported HyPhy-aBSREL zero-length branch handling: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "threads": 0}) == (
        "HyPhy-aBSREL threads must be a positive integer"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "blb": -0.1}) == (
        "HyPhy-aBSREL BLB resampling value must be between 0.01 and 1 (1 is no resampling), not -0.1"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "branch_sel": "specify",
            "branch_label": "Foreground",
            "gencodeid": "Universal",
            "multiple_hits": "Double",
            "srv_enabled": True,
            "syn_rates": 3,
            "kill_zero_lengths": "Yes",
            "threads": 4,
            "blb": 1.0,
        }
    ) is True


def test_hyphy_annotate_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_annotate"]

    assert info["display_name"] == "HyPhy Annotate"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Annotate a Newick/NHX phylogenetic tree with HyPhy label-tree."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "label-tree",
        "Annotate",
        "Newick annotation",
        "branch labels",
        "phylogenetic tree annotation",
    ]
    assert info["output"] == ["PHYLOGENY_TREE", "TEXT"]
    assert info["output_name"] == ["labeled_tree", "annotate_md_report"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "https://github.com/veg/hyphy/blob/master/res/TemplateBatchFiles/lib/label-tree.bf"
    assert info["citation_dois"] == ["10.1093/molbev/msz197"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/molbev/msz197"]
    assert info["citation_text"] == "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies."
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_tree"][0] == "PHYLOGENY_TREE"
    assert info["input"]["required"]["selection_method"][1]["default"] == "regexp"
    assert info["input"]["required"]["selection_method"][1]["options"] == ["regexp", "list"]
    assert info["input"]["optional"]["regexp"][0] == "STRING"
    assert info["input"]["optional"]["list_file"][0] == "FILE"
    assert info["input"]["optional"]["label"][1]["default"] == "Foreground"
    assert info["input"]["optional"]["reroot"][1]["default"] == "None"
    assert info["input"]["optional"]["invert"][1]["default"] is False
    assert info["input"]["optional"]["internal_nodes"][1]["default"] == "All descendants"
    assert info["input"]["optional"]["internal_nodes"][1]["options"] == [
        "All descendants",
        "None",
        "All descendants, no MRCA",
        "Some descendants",
        "Parsimony",
    ]
    assert info["input"]["optional"]["leaf_nodes"][1]["default"] == "Label"
    assert info["input"]["optional"]["leaf_nodes"][1]["options"] == ["Label", "Skip"]


def test_hyphy_annotate_renders_regexp_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_annotate")

    assert node_class.render_command(
        {
            "input_tree": "annotate-in1.nhx",
            "selection_method": "regexp",
            "regexp": "_USA_",
            "label": "Annotated",
            "reroot": "None",
            "invert": False,
            "internal_nodes": "All descendants",
            "leaf_nodes": "Label",
            "output": "/work/hyphy_annotate",
        }
    ) == _hyphy_started(
        "cp annotate-in1.nhx input.nhx && "
        "hyphy label-tree --tree input.nhx --output /work/hyphy_annotate/labeled_tree.nhx "
        "--regexp _USA_ --label Annotated --reroot None --invert No "
        "--internal-nodes 'All descendants' --leaf-nodes Label "
        "> /work/hyphy_annotate/annotate_stdout.md 2>/dev/null"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_annotate" / "labeled_tree.nhx",
        tmp_path / "hyphy_annotate" / "annotate_stdout.md",
    ]


def test_hyphy_annotate_renders_list_command_with_inverted_selection() -> None:
    node_class = _node_class("hyphy_annotate")

    assert node_class.render_command(
        {
            "input_tree": "trees/input tree.nhx",
            "selection_method": "list",
            "list_file": "annotate-list1.txt",
            "label": "Foreground clade",
            "reroot": "gb_MW540268",
            "invert": True,
            "internal_nodes": "Parsimony",
            "leaf_nodes": "Skip",
            "output": "/work/hyphy_annotate",
        }
    ) == _hyphy_started(
        "cp 'trees/input tree.nhx' input.nhx && "
        "hyphy label-tree --tree input.nhx --output /work/hyphy_annotate/labeled_tree.nhx "
        "--list annotate-list1.txt --label 'Foreground clade' --reroot gb_MW540268 --invert Yes "
        "--internal-nodes Parsimony --leaf-nodes Skip "
        "> /work/hyphy_annotate/annotate_stdout.md 2>/dev/null"
    )


def test_hyphy_annotate_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_annotate")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy Annotate input tree is required"
    assert node_class.VALIDATE_INPUTS({"input_tree": "tree.nhx", "selection_method": "regexp"}) == (
        "HyPhy Annotate regular expression is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_tree": "tree.nhx", "selection_method": "list"}) == (
        "HyPhy Annotate sequence list file is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_tree": "tree.nhx", "selection_method": "manual"}) == (
        "Unsupported HyPhy Annotate selection method: manual"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_tree": "tree.nhx", "selection_method": "regexp", "regexp": "bad\\"}
    ) == "HyPhy Annotate regular expression must not end with a backslash"
    assert node_class.VALIDATE_INPUTS(
        {"input_tree": "tree.nhx", "selection_method": "regexp", "regexp": "_USA_", "label": ""}
    ) == "HyPhy Annotate label is required"
    assert node_class.VALIDATE_INPUTS(
        {"input_tree": "tree.nhx", "selection_method": "regexp", "regexp": "_USA_", "internal_nodes": "Everywhere"}
    ) == "Unsupported HyPhy Annotate internal-node strategy: Everywhere"
    assert node_class.VALIDATE_INPUTS(
        {"input_tree": "tree.nhx", "selection_method": "regexp", "regexp": "_USA_", "leaf_nodes": "Maybe"}
    ) == "Unsupported HyPhy Annotate leaf-node strategy: Maybe"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_tree": "tree.nhx",
            "selection_method": "list",
            "list_file": "names.txt",
            "label": "Annotated",
            "reroot": "None",
            "internal_nodes": "Some descendants",
            "leaf_nodes": "Skip",
        }
    ) is True


def test_hyphy_b_still_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_b_still"]

    assert info["display_name"] == "HyPhy-B-STILL"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Detect invariant or near-invariant codon sites with HyPhy B-STILL."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "B-STILL",
        "Bayesian Significance Test of Invariant Low Likelihoods",
        "FUBAR",
        "invariant sites",
        "purifying selection",
        "phylogenetics",
    ]
    assert info["output"] == ["JSON", "TEXT"]
    assert info["output_name"] == ["b_still_output", "b_still_md_report"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == (
        "https://github.com/veg/hyphy/blob/master/res/TemplateBatchFiles/SelectionAnalyses/B-STILL.bf"
    )
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.1093/molbev/mst030"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/molbev/mst030",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "FUBAR: A Fast, Unconstrained Bayesian AppRoximation for Inferring Selection."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Codon alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_nhx"][0] == "FILE"
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fasta", "fasta.gz", "nex"]
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["method"][1]["default"] == "Variational-Bayes"
    assert info["input"]["optional"]["method"][1]["options"] == [
        "Variational-Bayes",
        "Metropolis-Hastings",
        "Collapsed-Gibbs",
    ]
    assert info["input"]["optional"]["grid"][1]["default"] == 20
    assert info["input"]["optional"]["concentration_parameter"][1]["default"] == 0.5
    assert info["input"]["optional"]["non_zero"][1]["default"] is False
    assert info["input"]["optional"]["ebf"][1]["default"] == 10.0
    assert info["input"]["optional"]["radius_threshold"][1]["default"] == 0.5
    assert info["input"]["optional"]["kill_zero_lengths"][1]["default"] == "Yes"
    assert info["input"]["optional"]["kill_zero_lengths"][1]["options"] == ["Yes", "Constrain", "No"]
    assert info["input"]["optional"]["chains"][1]["default"] == 5
    assert info["input"]["optional"]["chain_length"][1]["default"] == 2000000
    assert info["input"]["optional"]["burn_in"][1]["default"] == 1000000
    assert info["input"]["optional"]["samples"][1]["default"] == 100


def test_hyphy_b_still_renders_default_variational_bayes_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_b_still")

    assert node_class.render_command(
        {
            "input_file": "fubar-in1.fa.gz",
            "input_ext": "fasta.gz",
            "input_nhx": "fubar-in1.nhx",
            "output": "/work/hyphy_b_still",
        }
    ) == _hyphy_started(
        "ln -s fubar-in1.nhx input.nhx && "
        "ln -s fubar-in1.fa.gz input.fasta.gz && "
        "hyphy b-still --alignment ./input.fasta.gz --tree input.nhx --code Universal "
        "--method Variational-Bayes --grid 20 --concentration_parameter 0.5 "
        "--non-zero No --ebf 10.0 --radius-threshold 0.5 --kill-zero-lengths Yes "
        "--output /work/hyphy_b_still/b_still_output.json "
        "> /work/hyphy_b_still/b_still_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_b_still" / "b_still_output.json",
        tmp_path / "hyphy_b_still" / "b_still_stdout.md",
    ]


def test_hyphy_b_still_renders_collapsed_gibbs_command_without_tree() -> None:
    node_class = _node_class("hyphy_b_still")

    command = node_class.render_command(
        {
            "input_file": "codon alignment.nex",
            "input_ext": "nex",
            "gencodeid": "Vertebrate-mtDNA",
            "method": "Collapsed-Gibbs",
            "chains": 7,
            "chain_length": 3000000,
            "burn_in": 1200000,
            "samples": 250,
            "grid": 35,
            "concentration_parameter": 0.75,
            "non_zero": True,
            "ebf": 25,
            "radius_threshold": 0.75,
            "kill_zero_lengths": "Constrain",
            "output": "/work/hyphy_b_still",
        }
    )

    assert command == _hyphy_started(
        "ln -s 'codon alignment.nex' input.nex && "
        "hyphy b-still --alignment ./input.nex --code Vertebrate-mtDNA "
        "--method Collapsed-Gibbs --chain-length 3000000 "
        "--burn-in 1200000 --samples 250 --grid 35 --concentration_parameter 0.75 "
        "--non-zero Yes --ebf 25 --radius-threshold 0.75 --kill-zero-lengths Constrain "
        "--output /work/hyphy_b_still/b_still_output.json "
        "> /work/hyphy_b_still/b_still_stdout.md"
    )
    assert "--tree" not in command


def test_hyphy_b_still_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_b_still")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-B-STILL alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "method": "Bootstrap"}) == (
        "Unsupported HyPhy-B-STILL posterior estimation method: Bootstrap"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "grid": 4}) == (
        "HyPhy-B-STILL grid points must be between 5 and 50"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "grid": 51}) == (
        "HyPhy-B-STILL grid points must be between 5 and 50"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "concentration_parameter": 0}) == (
        "HyPhy-B-STILL concentration parameter must be between 0.001 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "ebf": -0.1}) == (
        "HyPhy-B-STILL EBF threshold must be non-negative"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "radius_threshold": 11}) == (
        "HyPhy-B-STILL radius threshold must be between 0 and 10"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "kill_zero_lengths": "Maybe"}) == (
        "Unsupported HyPhy-B-STILL zero-length branch handling: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "method": "Metropolis-Hastings", "chains": 1}) == (
        "HyPhy-B-STILL chains must be between 2 and 20"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "alignment.fa", "method": "Collapsed-Gibbs", "chain_length": 499999}
    ) == "HyPhy-B-STILL chain length must be between 500000 and 50000000"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "alignment.fa", "method": "Metropolis-Hastings", "burn_in": 99999}
    ) == "HyPhy-B-STILL burn-in samples must be between 100000 and 1900000 for a chain length of 2000000, not 99999"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "alignment.fa", "method": "Collapsed-Gibbs", "samples": 49}
    ) == "HyPhy-B-STILL samples per chain must be between 50 and 1000000"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "gencodeid": "Universal",
            "method": "Variational-Bayes",
            "grid": 20,
            "concentration_parameter": 0.5,
            "non_zero": False,
            "ebf": 10,
            "radius_threshold": 0.5,
            "kill_zero_lengths": "Yes",
        }
    ) is True


def test_hyphy_bgm_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_bgm"]

    assert info["display_name"] == "HyPhy-BGM"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Detect coevolving sites in sequence alignments with HyPhy Bayesian graphical models."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "BGM",
        "Bayesian graphical model",
        "Spidermonkey",
        "coevolving sites",
        "correlated substitutions",
        "phylogenetics",
    ]
    assert info["output"] == ["JSON", "TEXT"]
    assert info["output_name"] == ["bgm_output", "bgm_md_report"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "http://hyphy.org/methods/selection-methods/#BGM"
    assert info["citation_dois"] == [
        "10.1093/molbev/msz197",
        "10.1093/bioinformatics/btn313",
        "10.1371/journal.pcbi.0030231",
    ]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/bioinformatics/btn313",
        "https://doi.org/10.1371/journal.pcbi.0030231",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "Spidermonkey: rapid detection of co-evolving sites using Bayesian graphical models; "
        "An evolutionary-network model reveals stratified interactions in the V3 loop of the HIV-1 envelope."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Sequence alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_nhx"][0] == "FILE"
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fasta", "fasta.gz", "nex"]
    assert info["input"]["optional"]["datatype"][1]["default"] == "codon"
    assert info["input"]["optional"]["datatype"][1]["options"] == ["nucleotide", "amino-acid", "codon"]
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["baseline_model"][1]["default"] == "LG"
    assert info["input"]["optional"]["baseline_model"][1]["options"] == [
        "LG",
        "WAG",
        "JTT",
        "JC69",
        "mtMet",
        "mtVer",
        "mtInv",
        "gcpREV",
        "HIVBm",
        "HIVWm",
        "GTR",
    ]
    assert info["input"]["optional"]["branch_sel"][1]["default"] == "All"
    assert info["input"]["optional"]["branch_sel"][1]["options"] == [
        "All",
        "Internal",
        "Leaves",
        "Unlabeled branches",
        "specify",
    ]
    assert info["input"]["optional"]["chain_length"][1]["default"] == 100000
    assert info["input"]["optional"]["burn_in"][1]["default"] == 10000
    assert info["input"]["optional"]["samples"][1]["default"] == 100
    assert info["input"]["optional"]["parents"][1]["default"] == 1
    assert info["input"]["optional"]["min_subs"][1]["default"] == 1
    assert info["input"]["optional"]["threads"][1]["default"] == 4


def test_hyphy_bgm_renders_default_codon_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_bgm")

    assert node_class.render_command(
        {
            "input_file": "bgm-in1.fa",
            "input_ext": "fasta",
            "input_nhx": "bgm-in1.nhx",
            "output": "/work/hyphy_bgm",
        }
    ) == _hyphy_started(
        "ln -s bgm-in1.nhx input.nhx && "
        "ln -s bgm-in1.fa input.fasta && "
        "hyphy 'ENV=TOLERATE_NUMERICAL_ERRORS=1;' CPU=4 bgm --alignment ./input.fasta "
        "--tree input.nhx --type codon --code Universal --branches All --steps 100000 "
        "--burn-in 10000 --samples 100 --max-parents 1 --min-subs 1 "
        "--output /work/hyphy_bgm/bgm_output.json > /work/hyphy_bgm/bgm_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_bgm" / "bgm_output.json",
        tmp_path / "hyphy_bgm" / "bgm_stdout.md",
    ]


def test_hyphy_bgm_renders_amino_acid_command_with_custom_branch_without_tree() -> None:
    node_class = _node_class("hyphy_bgm")

    command = node_class.render_command(
        {
            "input_file": "protein alignment.fasta",
            "input_ext": "fasta",
            "datatype": "amino-acid",
            "baseline_model": "WAG",
            "branch_sel": "specify",
            "branch_label": "Compensatory clade",
            "chain_length": 250000,
            "burn_in": 50000,
            "samples": 250,
            "parents": 2,
            "min_subs": 3,
            "threads": 8,
            "output": "/work/hyphy_bgm",
        }
    )

    assert command == _hyphy_started(
        "ln -s 'protein alignment.fasta' input.fasta && "
        "hyphy 'ENV=TOLERATE_NUMERICAL_ERRORS=1;' CPU=8 bgm --alignment ./input.fasta "
        "--type amino-acid --baseline_model WAG --branches 'Compensatory clade' "
        "--steps 250000 --burn-in 50000 --samples 250 --max-parents 2 --min-subs 3 "
        "--output /work/hyphy_bgm/bgm_output.json > /work/hyphy_bgm/bgm_stdout.md"
    )
    assert "--tree" not in command
    assert "--code" not in command


def test_hyphy_bgm_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_bgm")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-BGM alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "datatype": "rna"}) == (
        "Unsupported HyPhy-BGM data type: rna"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "datatype": "codon", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "alignment.fa", "datatype": "amino-acid", "baseline_model": "PAM250"}
    ) == "Unsupported HyPhy-BGM amino-acid substitution model: PAM250"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "Foreground"}) == (
        "Unsupported HyPhy-BGM branch selection: Foreground"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "specify"}) == (
        "HyPhy-BGM custom branch selection requires a branch label"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "chain_length": -1}) == (
        "HyPhy-BGM chain length must be between 0 and 1000000000"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "burn_in": -1}) == (
        "HyPhy-BGM burn-in must be between 0 and 1000000000"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "samples": 0}) == (
        "HyPhy-BGM samples must be between 100 and 100000"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "parents": 4}) == (
        "HyPhy-BGM maximum parents must be between 1 and 3"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "min_subs": 0}) == (
        "HyPhy-BGM minimum substitutions must be between 1 and 1000"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "threads": 0}) == (
        "HyPhy-BGM threads must be a positive integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "datatype": "nucleotide",
            "branch_sel": "Internal",
            "chain_length": 100000,
            "burn_in": 10000,
            "samples": 100,
            "parents": 1,
            "min_subs": 1,
            "threads": 4,
        }
    ) is True


def test_hyphy_fade_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_fade"]

    assert info["display_name"] == "HyPhy-FADE"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Test a protein alignment for directional selection with HyPhy FADE."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "FADE",
        "FUBAR Approach to Directional Evolution",
        "directional selection",
        "protein alignment",
        "amino acid substitution bias",
        "empirical Bayes factor",
        "phylogenetics",
    ]
    assert info["output"] == ["JSON", "TEXT"]
    assert info["output_name"] == ["fade_output", "fade_md_report"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "http://hyphy.org/methods/selection-methods/#FADE"
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.1093/molbev/mst030"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/molbev/mst030",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "FUBAR: A Fast, Unconstrained Bayesian AppRoximation for Inferring Selection."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Protein alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_nhx"][0] == "FILE"
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fasta", "fasta.gz", "nex"]
    assert info["input"]["optional"]["branch_sel"][1]["default"] == "All"
    assert info["input"]["optional"]["branch_sel"][1]["options"] == [
        "All",
        "Internal",
        "Leaves",
        "Unlabeled branches",
        "specify",
    ]
    assert info["input"]["optional"]["model"][1]["default"] == "GTR"
    assert info["input"]["optional"]["model"][1]["options"] == [
        "LG",
        "WAG",
        "JTT",
        "JC69",
        "mtMet",
        "mtVer",
        "mtInv",
        "gcpREV",
        "HIVBm",
        "HIVWm",
        "GTR",
    ]
    assert info["input"]["optional"]["method"][1]["default"] == "Variational-Bayes"
    assert info["input"]["optional"]["method"][1]["options"] == [
        "Variational-Bayes",
        "Metropolis-Hastings",
        "Collapsed-Gibbs",
    ]
    assert info["input"]["optional"]["grid"][1]["default"] == 20
    assert info["input"]["optional"]["concentration_parameter"][1]["default"] == 0.5
    assert info["input"]["optional"]["chains"][1]["default"] == 5
    assert info["input"]["optional"]["chain_length"][1]["default"] == 2000000
    assert info["input"]["optional"]["burn_in"][1]["default"] == 1000000
    assert info["input"]["optional"]["samples"][1]["default"] == 100


def test_hyphy_fade_renders_default_variational_bayes_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_fade")

    assert node_class.render_command(
        {
            "input_file": "fade-in1.fa",
            "input_ext": "fasta",
            "input_nhx": "fade-in1.nhx",
            "output": "/work/hyphy_fade",
        }
    ) == _hyphy_started(
        "ln -s fade-in1.nhx input.nhx && "
        "ln -s fade-in1.fa input.fasta && "
        "hyphy fade --alignment input.fasta --tree input.nhx --branches All "
        "--model GTR --method Variational-Bayes --grid 20 --concentration_parameter 0.5 "
        "--output /work/hyphy_fade/fade_output.json > /work/hyphy_fade/fade_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_fade" / "fade_output.json",
        tmp_path / "hyphy_fade" / "fade_stdout.md",
    ]


def test_hyphy_fade_renders_mcmc_command_with_custom_branch_without_tree() -> None:
    node_class = _node_class("hyphy_fade")

    command = node_class.render_command(
        {
            "input_file": "protein alignment.nex",
            "input_ext": "nex",
            "branch_sel": "specify",
            "branch_label": "Directional clade",
            "model": "WAG",
            "method": "Metropolis-Hastings",
            "chains": 7,
            "chain_length": 3000000,
            "burn_in": 1200000,
            "samples": 250,
            "grid": 35,
            "concentration_parameter": 0.75,
            "output": "/work/hyphy_fade",
        }
    )

    assert command == _hyphy_started(
        "ln -s 'protein alignment.nex' input.nex && "
        "hyphy fade --alignment input.nex --branches 'Directional clade' "
        "--model WAG --method Metropolis-Hastings --chains 7 --chain-length 3000000 "
        "--burn-in 1200000 --samples 250 --grid 35 --concentration_parameter 0.75 "
        "--output /work/hyphy_fade/fade_output.json > /work/hyphy_fade/fade_stdout.md"
    )
    assert "--tree" not in command


def test_hyphy_fade_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_fade")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-FADE protein alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "input_ext": "stockholm"}) == (
        "Unsupported HyPhy-FADE input extension: stockholm"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "Foreground"}) == (
        "Unsupported HyPhy-FADE branch selection: Foreground"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "specify"}) == (
        "HyPhy-FADE custom branch selection requires a branch label"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "model": "PAM250"}) == (
        "Unsupported HyPhy-FADE amino-acid substitution model: PAM250"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "method": "Bootstrap"}) == (
        "Unsupported HyPhy-FADE posterior estimation method: Bootstrap"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "grid": 4}) == (
        "HyPhy-FADE grid points must be between 5 and 50"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "concentration_parameter": 1.5}) == (
        "HyPhy-FADE concentration parameter must be between 0.001 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "method": "Metropolis-Hastings", "chains": 1}) == (
        "HyPhy-FADE chains must be between 2 and 20"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "alignment.fa", "method": "Collapsed-Gibbs", "chain_length": 499999}
    ) == "HyPhy-FADE chain length must be between 500000 and 50000000"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "alignment.fa", "method": "Collapsed-Gibbs", "burn_in": 99999}
    ) == "HyPhy-FADE burn-in samples must be between 100000 and 1900000 for a chain length of 2000000, not 99999"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "method": "Collapsed-Gibbs", "samples": 49}) == (
        "HyPhy-FADE samples per chain must be between 50 and 1000000"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "input_ext": "fasta",
            "branch_sel": "Internal",
            "model": "GTR",
            "method": "Variational-Bayes",
            "grid": 20,
            "concentration_parameter": 0.5,
        }
    ) is True


def test_hyphy_fel_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_fel"]

    assert info["display_name"] == "HyPhy-FEL"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Detect pervasive site-level selection with HyPhy Fixed Effects Likelihood."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "FEL",
        "Fixed Effects Likelihood",
        "pervasive selection",
        "site-level selection",
        "diversifying selection",
        "purifying selection",
        "synonymous rate variation",
        "multiple nucleotide substitutions",
        "phylogenetics",
    ]
    assert info["output"] == ["JSON", "TEXT"]
    assert info["output_name"] == ["fel_output", "fel_md_report"]
    assert info["required_executables"] == ["HYPHYMPI", "mpirun"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "http://hyphy.org/methods/selection-methods/#FEL"
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.1093/molbev/msi105"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/molbev/msi105",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "Not So Different After All: A Comparison of Methods for Detecting Amino Acid Sites Under Selection."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Codon alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_nhx"][0] == "FILE"
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fasta", "fasta.gz", "nex"]
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["branch_sel"][1]["default"] == "All"
    assert info["input"]["optional"]["branch_sel"][1]["options"] == [
        "All",
        "Internal",
        "Leaves",
        "Unlabeled branches",
        "specify",
    ]
    assert info["input"]["optional"]["multiple_hits"][1]["default"] == "None"
    assert info["input"]["optional"]["multiple_hits"][1]["options"] == ["None", "Double", "Double+Triple"]
    assert info["input"]["optional"]["site_multihit"][1]["default"] == "Estimate"
    assert info["input"]["optional"]["site_multihit"][1]["options"] == ["Estimate", "Global"]
    assert info["input"]["optional"]["srv"][1]["default"] == "Yes"
    assert info["input"]["optional"]["srv"][1]["options"] == ["Yes", "No"]
    assert info["input"]["optional"]["pvalue"][1]["default"] == 0.1
    assert info["input"]["optional"]["ci"][1]["default"] is False
    assert info["input"]["optional"]["resample"][1]["default"] == 0
    assert info["input"]["optional"]["restrict_sites"][1]["default"] is False
    assert info["input"]["optional"]["limit_to_sites"][1]["default"] == "null"
    assert info["input"]["optional"]["save_lf_for_sites"][1]["default"] == "null"
    assert info["input"]["optional"]["precision"][1]["default"] == "standard"
    assert info["input"]["optional"]["precision"][1]["options"] == ["standard", "reduced"]
    assert info["input"]["optional"]["kill_zero_lengths"][1]["default"] == "Yes"
    assert info["input"]["optional"]["kill_zero_lengths"][1]["options"] == ["Yes", "Constrain", "No"]
    assert info["input"]["optional"]["full_model"][1]["default"] is True
    assert info["input"]["optional"]["threads"][1]["default"] == 4


def test_hyphy_fel_renders_default_mpi_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_fel")

    assert node_class.render_command(
        {
            "input_file": "absrel-in1.fa",
            "input_ext": "fasta",
            "input_nhx": "absrel-in1.nhx",
            "output": "/work/hyphy_fel",
        }
    ) == _hyphy_started(
        "ln -s absrel-in1.nhx input.nhx && "
        "ln -s absrel-in1.fa input.fasta && "
        '${GALAXY_MPIRUN:-mpirun --allow-run-as-root --oversubscribe -mca orte_tmpdir_base "${TMPDIR:-.}" -np 4} '
        "HYPHYMPI fel --alignment ./input.fasta --tree input.nhx --code Universal "
        "--multiple-hits None --branches All --srv Yes --pvalue 0.1 --precision standard "
        "--output /work/hyphy_fel/fel_output.json --kill-zero-lengths Yes --full-model Yes "
        "> /work/hyphy_fel/fel_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_fel" / "fel_output.json",
        tmp_path / "hyphy_fel" / "fel_stdout.md",
    ]


def test_hyphy_fel_renders_advanced_mpi_command_without_tree() -> None:
    node_class = _node_class("hyphy_fel")

    command = node_class.render_command(
        {
            "input_file": "codon alignment.nex",
            "input_ext": "nex",
            "gencodeid": "Vertebrate-mtDNA",
            "branch_sel": "specify",
            "branch_label": "Foreground clade",
            "multiple_hits": "Double+Triple",
            "site_multihit": "Global",
            "srv": "No",
            "pvalue": 0.05,
            "ci": True,
            "resample": 25,
            "restrict_sites": True,
            "limit_to_sites": "1,2,3",
            "save_lf_for_sites": "4,5",
            "precision": "reduced",
            "kill_zero_lengths": "Constrain",
            "full_model": False,
            "threads": 8,
            "output": "/work/hyphy_fel",
        }
    )

    assert command == _hyphy_started(
        "ln -s 'codon alignment.nex' input.nex && "
        '${GALAXY_MPIRUN:-mpirun --allow-run-as-root --oversubscribe -mca orte_tmpdir_base "${TMPDIR:-.}" -np 8} '
        "HYPHYMPI fel --alignment ./input.nex --code Vertebrate-mtDNA --multiple-hits Double+Triple "
        "--branches 'Foreground clade' --srv No --pvalue 0.05 --resample 25 --limit-to-sites ,1,2,3 "
        "--save-lf-for-sites ,4,5 --precision reduced --ci Yes --output /work/hyphy_fel/fel_output.json "
        "--site-multihit Global --kill-zero-lengths Constrain > /work/hyphy_fel/fel_stdout.md"
    )
    assert "--tree" not in command
    assert "--full-model" not in command


def test_hyphy_fel_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_fel")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-FEL alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "input_ext": "stockholm"}) == (
        "Unsupported HyPhy-FEL input extension: stockholm"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "Foreground"}) == (
        "Unsupported HyPhy-FEL branch selection: Foreground"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "specify"}) == (
        "HyPhy-FEL custom branch selection requires a branch label"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "multiple_hits": "Triple"}) == (
        "Unsupported HyPhy-FEL multiple-hits mode: Triple"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "alignment.fa", "multiple_hits": "Double", "site_multihit": "Local"}
    ) == "Unsupported HyPhy-FEL site-multihit mode: Local"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "srv": "Maybe"}) == (
        "Unsupported HyPhy-FEL synonymous rate variation setting: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "pvalue": 1.1}) == (
        "HyPhy-FEL p-value threshold must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "resample": 1001}) == (
        "HyPhy-FEL resampling replicates must be between 0 and 1000"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "precision": "exact"}) == (
        "Unsupported HyPhy-FEL optimization precision: exact"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "kill_zero_lengths": "Maybe"}) == (
        "Unsupported HyPhy-FEL zero-length branch handling: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "threads": 0}) == (
        "HyPhy-FEL threads must be a positive integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "input_ext": "fasta",
            "gencodeid": "Universal",
            "branch_sel": "Internal",
            "multiple_hits": "Double",
            "site_multihit": "Estimate",
            "srv": "Yes",
            "pvalue": 0.1,
            "resample": 0,
            "precision": "standard",
            "kill_zero_lengths": "Yes",
            "threads": 4,
        }
    ) is True


def test_hyphy_fubar_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_fubar"]

    assert info["display_name"] == "HyPhy-FUBAR"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Detect pervasive site-level selection with HyPhy FUBAR."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "FUBAR",
        "Fast Unconstrained Bayesian AppRoximation",
        "pervasive selection",
        "site-level selection",
        "diversifying selection",
        "purifying selection",
        "posterior probability",
        "empirical Bayes factor",
        "phylogenetics",
    ]
    assert info["output"] == ["JSON", "TEXT"]
    assert info["output_name"] == ["fubar_output", "fubar_md_report"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "http://hyphy.org/methods/selection-methods/#FUBAR"
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.1093/molbev/mst030"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/molbev/mst030",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "FUBAR: A Fast, Unconstrained Bayesian AppRoximation for Inferring Selection."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Codon alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_nhx"][0] == "FILE"
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fasta", "fasta.gz", "nex"]
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["method"][1]["default"] == "Variational-Bayes"
    assert info["input"]["optional"]["method"][1]["options"] == [
        "Variational-Bayes",
        "Metropolis-Hastings",
        "Collapsed-Gibbs",
    ]
    assert info["input"]["optional"]["grid"][1]["default"] == 20
    assert info["input"]["optional"]["concentration_parameter"][1]["default"] == 0.5
    assert info["input"]["optional"]["non_zero"][1]["default"] is False
    assert info["input"]["optional"]["chains"][1]["default"] == 5
    assert info["input"]["optional"]["chain_length"][1]["default"] == 2000000
    assert info["input"]["optional"]["burn_in"][1]["default"] == 1000000
    assert info["input"]["optional"]["samples"][1]["default"] == 100
    assert info["input"]["optional"]["kill_zero_lengths"][1]["default"] == "Yes"
    assert info["input"]["optional"]["kill_zero_lengths"][1]["options"] == ["Yes", "Constrain", "No"]


def test_hyphy_fubar_renders_default_variational_bayes_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_fubar")

    assert node_class.render_command(
        {
            "input_file": "fubar-in1.fa.gz",
            "input_ext": "fasta.gz",
            "input_nhx": "fubar-in1.nhx",
            "output": "/work/hyphy_fubar",
        }
    ) == _hyphy_started(
        "ln -s fubar-in1.nhx input.nhx && "
        "ln -s fubar-in1.fa.gz input.fasta.gz && "
        "ln -s /work/hyphy_fubar/fubar_output.json input.fasta.gz.FUBAR.json && "
        "hyphy fubar --alignment ./input.fasta.gz --tree input.nhx --code Universal "
        "--method Variational-Bayes --grid 20 --concentration_parameter 0.5 "
        "--non-zero No --kill-zero-lengths Yes > /work/hyphy_fubar/fubar_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_fubar" / "fubar_output.json",
        tmp_path / "hyphy_fubar" / "fubar_stdout.md",
    ]


def test_hyphy_fubar_renders_mcmc_command_without_tree() -> None:
    node_class = _node_class("hyphy_fubar")

    command = node_class.render_command(
        {
            "input_file": "codon alignment.nex",
            "input_ext": "nex",
            "gencodeid": "Vertebrate-mtDNA",
            "method": "Collapsed-Gibbs",
            "chains": 7,
            "chain_length": 3000000,
            "burn_in": 1200000,
            "samples": 250,
            "grid": 35,
            "concentration_parameter": 0.75,
            "non_zero": True,
            "kill_zero_lengths": "Constrain",
            "output": "/work/hyphy_fubar",
        }
    )

    assert command == _hyphy_started(
        "ln -s 'codon alignment.nex' input.nex && "
        "ln -s /work/hyphy_fubar/fubar_output.json input.nex.FUBAR.json && "
        "hyphy fubar --alignment ./input.nex --code Vertebrate-mtDNA --method Collapsed-Gibbs "
        "--chain-length 3000000 --burn-in 1200000 --samples 250 "
        "--grid 35 --concentration_parameter 0.75 --non-zero Yes --kill-zero-lengths Constrain "
        "> /work/hyphy_fubar/fubar_stdout.md"
    )
    assert "--tree" not in command


def test_hyphy_fubar_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_fubar")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-FUBAR alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "input_ext": "stockholm"}) == (
        "Unsupported HyPhy-FUBAR input extension: stockholm"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "method": "Bootstrap"}) == (
        "Unsupported HyPhy-FUBAR posterior estimation method: Bootstrap"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "grid": 4}) == (
        "HyPhy-FUBAR grid points must be between 5 and 50"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "concentration_parameter": 1.5}) == (
        "HyPhy-FUBAR concentration parameter must be between 0.001 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "kill_zero_lengths": "Maybe"}) == (
        "Unsupported HyPhy-FUBAR zero-length branch handling: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "method": "Metropolis-Hastings", "chains": 1}) == (
        "HyPhy-FUBAR chains must be between 2 and 20"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "alignment.fa", "method": "Collapsed-Gibbs", "chain_length": 499999}
    ) == "HyPhy-FUBAR chain length must be between 500000 and 50000000"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "alignment.fa", "method": "Collapsed-Gibbs", "burn_in": 99999}
    ) == "HyPhy-FUBAR burn-in samples must be between 100000 and 1900000 for a chain length of 2000000, not 99999"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "method": "Collapsed-Gibbs", "samples": 49}) == (
        "HyPhy-FUBAR samples per chain must be between 50 and 1000000"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "input_ext": "fasta",
            "gencodeid": "Universal",
            "method": "Variational-Bayes",
            "grid": 20,
            "concentration_parameter": 0.5,
            "kill_zero_lengths": "Yes",
        }
    ) is True


def test_hyphy_gard_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_gard"]

    assert info["display_name"] == "HyPhy-GARD"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Detect recombination breakpoints with HyPhy Genetic Algorithm for Recombination Detection."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "GARD",
        "Genetic Algorithm for Recombination Detection",
        "recombination detection",
        "breakpoints",
        "phylogenetic incongruence",
        "partitioned alignment",
        "site-to-site rate variation",
        "phylogenetics",
    ]
    assert info["output"] == ["ALIGNMENT", "JSON", "TEXT"]
    assert info["output_name"] == ["gard_output", "gard_output_json", "gard_md_report"]
    assert info["required_executables"] == ["HYPHYMPI", "mpirun"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "https://veg.github.io/hyphy-site/methods/gard/"
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.1093/molbev/msl051"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/molbev/msl051",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "Automated Phylogenetic Detection of Recombination Using a Genetic Algorithm."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Sequence alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fasta", "fasta.gz", "nex"]
    assert info["input"]["optional"]["datatype"][1]["default"] == "nucleotide"
    assert info["input"]["optional"]["datatype"][1]["options"] == ["nucleotide", "amino-acid", "codon"]
    assert info["input"]["optional"]["model"][1]["default"] == "GTR"
    assert info["input"]["optional"]["model"][1]["options"] == [
        "LG",
        "WAG",
        "JTT",
        "JC69",
        "mtMet",
        "mtVer",
        "mtInv",
        "gcpREV",
        "HIVBm",
        "HIVWm",
        "GTR",
    ]
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["rate"][1]["default"] == ""
    assert info["input"]["optional"]["rate"][1]["options"] == ["", "GDD", "Gamma"]
    assert info["input"]["optional"]["rate_classes"][1]["default"] == 2
    assert info["input"]["optional"]["rate_classes"][1]["min"] == 2
    assert info["input"]["optional"]["rate_classes"][1]["max"] == 6
    assert info["input"]["optional"]["max_breakpoints"][1]["default"] == 10000
    assert info["input"]["optional"]["max_breakpoints"][1]["min"] == 1
    assert info["input"]["optional"]["max_breakpoints"][1]["max"] == 10000
    assert info["input"]["optional"]["mode"][1]["default"] == "Normal"
    assert info["input"]["optional"]["mode"][1]["options"] == ["Normal", "Faster"]
    assert info["input"]["optional"]["threads"][1]["default"] == 4


def test_hyphy_gard_renders_default_nucleotide_mpi_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_gard")

    assert node_class.render_command(
        {
            "input_file": "gard-in1.fa",
            "input_ext": "fasta",
            "output": "/work/hyphy_gard",
        }
    ) == _hyphy_started(
        "ln -s gard-in1.fa input.fasta && "
        '${GALAXY_MPIRUN:-mpirun --allow-run-as-root --oversubscribe -mca orte_tmpdir_base "${TMPDIR:-.}" -np 4} '
        "HYPHYMPI gard --alignment input.fasta --type nucleotide --max-breakpoints 10000 --mode Normal "
        'ENV="TOLERATE_NUMERICAL_ERRORS=1;" --output /work/hyphy_gard/gard_output.json '
        "--output-lf /work/hyphy_gard/gard_output.nex > /work/hyphy_gard/gard_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_gard" / "gard_output.nex",
        tmp_path / "hyphy_gard" / "gard_output.json",
        tmp_path / "hyphy_gard" / "gard_stdout.md",
    ]


def test_hyphy_gard_renders_amino_acid_and_codon_mpi_commands() -> None:
    node_class = _node_class("hyphy_gard")

    amino_command = node_class.render_command(
        {
            "input_file": "protein alignment.nex",
            "input_ext": "nex",
            "datatype": "amino-acid",
            "model": "WAG",
            "rate": "Gamma",
            "rate_classes": 4,
            "max_breakpoints": 500,
            "mode": "Faster",
            "threads": 8,
            "output": "/work/hyphy_gard",
        }
    )
    assert amino_command == _hyphy_started(
        "ln -s 'protein alignment.nex' input.nex && "
        '${GALAXY_MPIRUN:-mpirun --allow-run-as-root --oversubscribe -mca orte_tmpdir_base "${TMPDIR:-.}" -np 8} '
        "HYPHYMPI gard --alignment input.nex --type amino-acid --model WAG --rv Gamma --rate-classes 4 "
        "--max-breakpoints 500 --mode Faster "
        'ENV="TOLERATE_NUMERICAL_ERRORS=1;" --output /work/hyphy_gard/gard_output.json '
        "--output-lf /work/hyphy_gard/gard_output.nex > /work/hyphy_gard/gard_stdout.md"
    )
    assert "--code" not in amino_command

    codon_command = node_class.render_command(
        {
            "input_file": "codon alignment.fa.gz",
            "input_ext": "fasta.gz",
            "datatype": "codon",
            "gencodeid": "Vertebrate-mtDNA",
            "rate": "GDD",
            "rate_classes": 6,
            "output": "/work/hyphy_gard",
        }
    )
    assert codon_command == _hyphy_started(
        "ln -s 'codon alignment.fa.gz' input.fasta.gz && "
        '${GALAXY_MPIRUN:-mpirun --allow-run-as-root --oversubscribe -mca orte_tmpdir_base "${TMPDIR:-.}" -np 4} '
        "HYPHYMPI gard --alignment input.fasta.gz --type codon --code Vertebrate-mtDNA "
        "--rv GDD --rate-classes 6 --max-breakpoints 10000 --mode Normal "
        'ENV="TOLERATE_NUMERICAL_ERRORS=1;" --output /work/hyphy_gard/gard_output.json '
        "--output-lf /work/hyphy_gard/gard_output.nex > /work/hyphy_gard/gard_stdout.md"
    )
    assert "--model" not in codon_command


def test_hyphy_gard_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_gard")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-GARD alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "input_ext": "stockholm"}) == (
        "Unsupported HyPhy-GARD input extension: stockholm"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "datatype": "rna"}) == (
        "Unsupported HyPhy-GARD data type: rna"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "alignment.fa", "datatype": "amino-acid", "model": "PAM250"}
    ) == "Unsupported HyPhy-GARD amino-acid substitution model: PAM250"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "datatype": "codon", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "rate": "Beta"}) == (
        "Unsupported HyPhy-GARD rate variation setting: Beta"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "rate": "GDD", "rate_classes": 1}) == (
        "HyPhy-GARD rate classes must be between 2 and 6"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "max_breakpoints": 0}) == (
        "HyPhy-GARD maximum breakpoints must be between 1 and 10000"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "mode": "Turbo"}) == (
        "Unsupported HyPhy-GARD run mode: Turbo"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "threads": 0}) == (
        "HyPhy-GARD threads must be a positive integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "input_ext": "fasta",
            "datatype": "nucleotide",
            "rate": "Gamma",
            "rate_classes": 2,
            "max_breakpoints": 10000,
            "mode": "Normal",
            "threads": 4,
        }
    ) is True


def test_hyphy_infer_stasis_clusters_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_infer_stasis_clusters"]

    assert info["display_name"] == "HyPhy-Infer Stasis Clusters"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Identify regional footprints of extreme purifying selection from B-STILL results."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "B-STILL",
        "Infer Stasis Clusters",
        "stasis clusters",
        "purifying selection",
        "Empirical Bayes Factor",
        "hypergeometric scan statistic",
        "family-wise error rate",
        "protein domains",
    ]
    assert info["output"] == ["JSON", "TEXT"]
    assert info["output_name"] == ["output_json", "output_log"]
    assert info["required_executables"] == ["python3"]
    assert info["required_conda_packages"] == ["python", "numpy", "scipy"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/hyphy"
    assert info["citation_dois"] == ["10.1093/molbev/msz197"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/molbev/msz197"]
    assert info["citation_text"] == "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies."
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_json"][0] == "JSON"
    assert info["input"]["required"]["input_json"][1]["description"] == "JSON output file from HyPhy B-STILL analysis"
    assert info["input"]["optional"]["ebf"][1]["default"] == 10.0
    assert info["input"]["optional"]["ebf"][1]["min"] == 0
    assert info["input"]["optional"]["ebf"][1]["max"] == 10000
    assert info["input"]["optional"]["permutations"][1]["default"] == 10000
    assert info["input"]["optional"]["permutations"][1]["min"] == 100
    assert info["input"]["optional"]["permutations"][1]["max"] == 100000
    assert info["input"]["optional"]["alpha"][1]["default"] == 0.05
    assert info["input"]["optional"]["alpha"][1]["min"] == 0.001
    assert info["input"]["optional"]["alpha"][1]["max"] == 0.5
    assert info["input"]["optional"]["max_cluster"][1]["default"] == 30
    assert info["input"]["optional"]["max_cluster"][1]["min"] == 3
    assert info["input"]["optional"]["max_cluster"][1]["max"] == 100
    assert info["input"]["optional"]["merge"][1]["default"] == 15
    assert info["input"]["optional"]["merge"][1]["min"] == 0
    assert info["input"]["optional"]["merge"][1]["max"] == 100
    assert info["input"]["optional"]["script_path"][0] == "FILE"
    # Blank by design: an absolute path here is frozen into node_metadata.json
    # and would ship the build host's layout to clients and cloud workers. The
    # vendored script is resolved at render time instead.
    assert info["input"]["optional"]["script_path"][1]["default"] == ""


def test_hyphy_infer_stasis_clusters_renders_default_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_infer_stasis_clusters")

    command = node_class.render_command(
        {
            "input_json": "bstill-in1.json",
            "output": "/work/hyphy_infer_stasis_clusters",
        }
    )

    assert command.startswith("python3 ")
    tokens = shlex.split(command)
    assert tokens[0] == "python3"
    assert tokens[1].endswith("infer_stasis_clusters.py")
    assert Path(tokens[1]).is_file()
    assert tokens[2] == "bstill-in1.json"
    assert command.endswith(
        "--ebf 10.0 --permutations 10000 --alpha 0.05 --max-cluster 30 --merge 15 "
        "--output /work/hyphy_infer_stasis_clusters/output_json.json "
        "> /work/hyphy_infer_stasis_clusters/output_log.txt"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_infer_stasis_clusters" / "output_json.json",
        tmp_path / "hyphy_infer_stasis_clusters" / "output_log.txt",
    ]


def test_hyphy_infer_stasis_clusters_renders_custom_script_and_thresholds(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_infer_stasis_clusters")
    script = tmp_path / "galaxy tools" / "infer_stasis_clusters.py"
    script.parent.mkdir()
    script.write_text("print('stasis')\n", encoding="utf-8")

    assert node_class.render_command(
        {
            "input_json": "B-STILL results.json",
            "script_path": str(script),
            "ebf": 1.5,
            "permutations": 250,
            "alpha": 0.01,
            "max_cluster": 12,
            "merge": 0,
            "output": "/work/hyphy_infer_stasis_clusters",
        }
    ) == (
        f"python3 {shlex.quote(str(script.resolve()))} 'B-STILL results.json' "
        "--ebf 1.5 --permutations 250 --alpha 0.01 --max-cluster 12 --merge 0 "
        "--output /work/hyphy_infer_stasis_clusters/output_json.json "
        "> /work/hyphy_infer_stasis_clusters/output_log.txt"
    )


def test_hyphy_infer_stasis_clusters_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_infer_stasis_clusters")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-Infer Stasis Clusters B-STILL JSON input is required"
    assert node_class.VALIDATE_INPUTS({"input_json": "bstill.json", "ebf": -0.1}) == (
        "HyPhy-Infer Stasis Clusters EBF threshold must be between 0 and 10000"
    )
    assert node_class.VALIDATE_INPUTS({"input_json": "bstill.json", "permutations": 99}) == (
        "HyPhy-Infer Stasis Clusters permutations must be between 100 and 100000"
    )
    assert node_class.VALIDATE_INPUTS({"input_json": "bstill.json", "alpha": 0.0009}) == (
        "HyPhy-Infer Stasis Clusters alpha must be between 0.001 and 0.5"
    )
    assert node_class.VALIDATE_INPUTS({"input_json": "bstill.json", "max_cluster": 2}) == (
        "HyPhy-Infer Stasis Clusters maximum cluster size must be between 3 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"input_json": "bstill.json", "merge": 101}) == (
        "HyPhy-Infer Stasis Clusters merge distance must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_json": "bstill.json",
            "ebf": 10.0,
            "permutations": 10000,
            "alpha": 0.05,
            "max_cluster": 30,
            "merge": 15,
        }
    ) is True


def test_hyphy_meme_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_meme"]

    assert info["display_name"] == "HyPhy-MEME"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Detect pervasive or episodic site-level diversifying selection with HyPhy MEME."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "MEME",
        "Mixed Effects Model of Evolution",
        "episodic diversifying selection",
        "pervasive selection",
        "site-level selection",
        "positive selection",
        "multiple nucleotide substitutions",
        "imputed states",
        "phylogenetics",
    ]
    assert info["output"] == ["JSON", "TEXT"]
    assert info["output_name"] == ["meme_output", "meme_md_report"]
    assert info["required_executables"] == ["HYPHYMPI", "mpirun"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "http://hyphy.org/methods/selection-methods/#MEME"
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.1371/journal.pgen.1002764"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1371/journal.pgen.1002764",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "Detecting Individual Sites Subject to Episodic Diversifying Selection."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Codon alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_nhx"][0] == "FILE"
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fasta", "fasta.gz", "nex"]
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["branch_sel"][1]["default"] == "All"
    assert info["input"]["optional"]["branch_sel"][1]["options"] == [
        "All",
        "Internal",
        "Leaves",
        "Unlabeled branches",
        "specify",
    ]
    assert info["input"]["optional"]["p_value"][1]["default"] == 0.1
    assert info["input"]["optional"]["p_value"][1]["min"] == 0
    assert info["input"]["optional"]["p_value"][1]["max"] == 1
    assert info["input"]["optional"]["resample"][1]["default"] == 0
    assert info["input"]["optional"]["resample"][1]["min"] == 0
    assert info["input"]["optional"]["resample"][1]["max"] == 1000
    assert info["input"]["optional"]["rates"][1]["default"] == 2
    assert info["input"]["optional"]["rates"][1]["min"] == 2
    assert info["input"]["optional"]["rates"][1]["max"] == 4
    assert info["input"]["optional"]["multiple_hits"][1]["default"] == "None"
    assert info["input"]["optional"]["multiple_hits"][1]["options"] == ["None", "Double", "Double+Triple"]
    assert info["input"]["optional"]["site_multihit"][1]["default"] == "Estimate"
    assert info["input"]["optional"]["site_multihit"][1]["options"] == ["Estimate", "Global"]
    assert info["input"]["optional"]["impute_states"][1]["default"] is False
    assert info["input"]["optional"]["precision"][1]["default"] == "standard"
    assert info["input"]["optional"]["precision"][1]["options"] == ["standard", "reduced"]
    assert info["input"]["optional"]["kill_zero_lengths"][1]["default"] == "Yes"
    assert info["input"]["optional"]["kill_zero_lengths"][1]["options"] == ["Yes", "Constrain", "No"]
    assert info["input"]["optional"]["restrict_sites"][1]["default"] is False
    assert info["input"]["optional"]["limit_to_sites"][1]["default"] == "null"
    assert info["input"]["optional"]["save_lf_for_sites"][1]["default"] == "null"
    assert info["input"]["optional"]["full_model"][1]["default"] is True
    assert info["input"]["optional"]["threads"][1]["default"] == 4


def test_hyphy_meme_renders_default_mpi_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_meme")

    assert node_class.render_command(
        {
            "input_file": "meme-in1.fa",
            "input_ext": "fasta",
            "input_nhx": "meme-in1.nhx",
            "output": "/work/hyphy_meme",
        }
    ) == _hyphy_started(
        "ln -s meme-in1.nhx input.nhx && "
        "ln -s meme-in1.fa input.fasta && "
        '${GALAXY_MPIRUN:-mpirun --allow-run-as-root --oversubscribe -mca orte_tmpdir_base "${TMPDIR:-.}" -np 4} '
        "HYPHYMPI meme --alignment ./input.fasta --tree input.nhx --code Universal --branches All "
        "--pvalue 0.1 --resample 0 --rates 2 --multiple-hits None --impute-states No "
        "--precision standard --kill-zero-lengths Yes --output /work/hyphy_meme/meme_output.json "
        "--full-model Yes > /work/hyphy_meme/meme_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_meme" / "meme_output.json",
        tmp_path / "hyphy_meme" / "meme_stdout.md",
    ]


def test_hyphy_meme_renders_advanced_mpi_command_without_tree() -> None:
    node_class = _node_class("hyphy_meme")

    command = node_class.render_command(
        {
            "input_file": "codon alignment.nex",
            "input_ext": "nex",
            "gencodeid": "Vertebrate-mtDNA",
            "branch_sel": "specify",
            "branch_label": "Foreground clade",
            "p_value": 0.05,
            "resample": 25,
            "rates": 4,
            "multiple_hits": "Double+Triple",
            "site_multihit": "Global",
            "impute_states": True,
            "precision": "reduced",
            "kill_zero_lengths": "Constrain",
            "restrict_sites": True,
            "limit_to_sites": "1,2,3",
            "save_lf_for_sites": "4,5",
            "full_model": False,
            "threads": 8,
            "output": "/work/hyphy_meme",
        }
    )

    assert command == _hyphy_started(
        "ln -s 'codon alignment.nex' input.nex && "
        '${GALAXY_MPIRUN:-mpirun --allow-run-as-root --oversubscribe -mca orte_tmpdir_base "${TMPDIR:-.}" -np 8} '
        "HYPHYMPI meme --alignment ./input.nex --code Vertebrate-mtDNA --branches 'Foreground clade' "
        "--pvalue 0.05 --resample 25 --rates 4 --multiple-hits Double+Triple --site-multihit Global "
        "--impute-states Yes --precision reduced --kill-zero-lengths Constrain --limit-to-sites ,1,2,3 "
        "--save-lf-for-sites ,4,5 --output /work/hyphy_meme/meme_output.json --full-model No "
        "> /work/hyphy_meme/meme_stdout.md"
    )
    assert "--tree" not in command


def test_hyphy_meme_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_meme")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-MEME alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "input_ext": "stockholm"}) == (
        "Unsupported HyPhy-MEME input extension: stockholm"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "Foreground"}) == (
        "Unsupported HyPhy-MEME branch selection: Foreground"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "specify"}) == (
        "HyPhy-MEME custom branch selection requires a branch label"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "p_value": 1.1}) == (
        "HyPhy-MEME p-value threshold must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "resample": 1001}) == (
        "HyPhy-MEME resampling replicates must be between 0 and 1000"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "rates": 1}) == (
        "HyPhy-MEME omega rate classes must be between 2 and 4"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "multiple_hits": "Triple"}) == (
        "Unsupported HyPhy-MEME multiple-hits mode: Triple"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "alignment.fa", "multiple_hits": "Double", "site_multihit": "Local"}
    ) == "Unsupported HyPhy-MEME site-multihit mode: Local"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "precision": "exact"}) == (
        "Unsupported HyPhy-MEME optimization precision: exact"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "kill_zero_lengths": "Maybe"}) == (
        "Unsupported HyPhy-MEME zero-length branch handling: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "threads": 0}) == (
        "HyPhy-MEME threads must be a positive integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "input_ext": "fasta",
            "gencodeid": "Universal",
            "branch_sel": "Internal",
            "p_value": 0.1,
            "resample": 0,
            "rates": 2,
            "multiple_hits": "Double",
            "site_multihit": "Estimate",
            "precision": "standard",
            "kill_zero_lengths": "Yes",
            "threads": 4,
        }
    ) is True


def test_hyphy_prime_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_prime"]

    assert info["display_name"] == "HyPhy-PRIME"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Model site-level physicochemical selection with HyPhy PRIME."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "PRIME",
        "Property Informed Models of Evolution",
        "PRoperty Informed Models of Evolution",
        "physicochemical selection",
        "biochemical properties",
        "amino-acid properties",
        "property-informed codon model",
        "site-level constraints",
        "protein evolution",
        "phylogenetics",
    ]
    assert info["output"] == ["JSON", "TEXT", "JSON"]
    assert info["output_name"] == ["prime_output", "prime_md_report", "intermediate_fits"]
    assert info["required_executables"] == ["HYPHYMPI", "mpirun"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "http://hyphy.org/methods/selection-methods/#PRIME"
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.64898/2026.03.09.710461"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.64898/2026.03.09.710461",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "Characterizing Physicochemical Selection in Protein Evolution with Property-Informed Models (PRIME)."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Codon alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_nhx"][0] == "FILE"
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fasta", "fasta.gz", "nex"]
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["branch_sel"][1]["default"] == "All"
    assert info["input"]["optional"]["branch_sel"][1]["options"] == [
        "All",
        "Internal",
        "Leaves",
        "Unlabeled branches",
        "specify",
    ]
    assert info["input"]["optional"]["prop_source_type"][1]["default"] == "builtin"
    assert info["input"]["optional"]["prop_source_type"][1]["options"] == ["builtin", "custom"]
    assert info["input"]["optional"]["prop_set"][1]["default"] == "3PROP"
    assert info["input"]["optional"]["prop_set"][1]["options"] == [
        "Atchley",
        "2PROP",
        "3PROP",
        "4PROP",
        "5PROP",
        "Random-2",
        "Random-3",
        "Random-4",
        "Random-5",
    ]
    assert info["input"]["optional"]["property_file"][0] == "JSON"
    assert info["input"]["optional"]["p_value"][1]["default"] == 0.1
    assert info["input"]["optional"]["p_value"][1]["min"] == 0
    assert info["input"]["optional"]["p_value"][1]["max"] == 1
    assert info["input"]["optional"]["impute_states"][1]["default"] is False
    assert info["input"]["optional"]["save_intermediate"][1]["default"] is False
    assert info["input"]["optional"]["kill_zero_lengths"][1]["default"] == "Yes"
    assert info["input"]["optional"]["kill_zero_lengths"][1]["options"] == ["Yes", "Constrain", "No"]
    assert info["input"]["optional"]["threads"][1]["default"] == 4


def test_hyphy_prime_renders_default_mpi_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_prime")

    assert node_class.render_command(
        {
            "input_file": "prime-in1.fa",
            "input_ext": "fasta",
            "input_nhx": "prime-in1.nhx",
            "output": "/work/hyphy_prime",
        }
    ) == _hyphy_started(
        "ln -s prime-in1.nhx input.nhx && "
        "ln -s prime-in1.fa input.fasta && "
        '${GALAXY_MPIRUN:-mpirun --allow-run-as-root --oversubscribe -mca orte_tmpdir_base "${TMPDIR:-.}" -np 4} '
        "HYPHYMPI prime --alignment ./input.fasta --tree input.nhx --code Universal --branches All "
        "--property-set 3PROP --pvalue 0.1 --impute-states No --kill-zero-lengths Yes "
        "--output /work/hyphy_prime/prime_output.json > /work/hyphy_prime/prime_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_prime" / "prime_output.json",
        tmp_path / "hyphy_prime" / "prime_stdout.md",
    ]


def test_hyphy_prime_renders_custom_property_command_with_intermediate_fits(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_prime")

    command = node_class.render_command(
        {
            "input_file": "codon alignment.nex",
            "input_ext": "nex",
            "gencodeid": "Vertebrate-mtDNA",
            "branch_sel": "specify",
            "branch_label": "Foreground clade",
            "prop_source_type": "custom",
            "property_file": "property weights.json",
            "p_value": 0.05,
            "impute_states": True,
            "save_intermediate": True,
            "kill_zero_lengths": "Constrain",
            "threads": 8,
            "output": "/work/hyphy_prime",
        }
    )

    assert command == _hyphy_started(
        "ln -s 'codon alignment.nex' input.nex && "
        '${GALAXY_MPIRUN:-mpirun --allow-run-as-root --oversubscribe -mca orte_tmpdir_base "${TMPDIR:-.}" -np 8} '
        "HYPHYMPI prime --alignment ./input.nex --code Vertebrate-mtDNA --branches 'Foreground clade' "
        "--property-set Custom --property-file 'property weights.json' --pvalue 0.05 --impute-states Yes "
        "--intermediate-fits /work/hyphy_prime/intermediate_fits.json --kill-zero-lengths Constrain "
        "--output /work/hyphy_prime/prime_output.json > /work/hyphy_prime/prime_stdout.md"
    )
    assert "--tree" not in command

    assert node_class.PLAN_OUTPUTS({"save_intermediate": True}, tmp_path) == [
        tmp_path / "hyphy_prime" / "prime_output.json",
        tmp_path / "hyphy_prime" / "prime_stdout.md",
        tmp_path / "hyphy_prime" / "intermediate_fits.json",
    ]


def test_hyphy_prime_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_prime")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-PRIME alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "input_ext": "stockholm"}) == (
        "Unsupported HyPhy-PRIME input extension: stockholm"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "Foreground"}) == (
        "Unsupported HyPhy-PRIME branch selection: Foreground"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "specify"}) == (
        "HyPhy-PRIME custom branch selection requires a branch label"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "prop_source_type": "remote"}) == (
        "Unsupported HyPhy-PRIME property source: remote"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "prop_set": "6PROP"}) == (
        "Unsupported HyPhy-PRIME property set: 6PROP"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "prop_source_type": "custom"}) == (
        "HyPhy-PRIME custom property source requires a property JSON file"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "p_value": 1.1}) == (
        "HyPhy-PRIME p-value threshold must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "kill_zero_lengths": "Maybe"}) == (
        "Unsupported HyPhy-PRIME zero-length branch handling: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "threads": 0}) == (
        "HyPhy-PRIME threads must be a positive integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "input_ext": "fasta",
            "gencodeid": "Universal",
            "branch_sel": "Internal",
            "prop_source_type": "builtin",
            "prop_set": "Atchley",
            "p_value": 0.1,
            "kill_zero_lengths": "Yes",
            "threads": 4,
        }
    ) is True


def test_hyphy_relax_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_relax"]

    assert info["display_name"] == "HyPhy-RELAX"
    assert info["category"] == "phylogeny"
    assert info["description"] == (
        "Detect relaxed or intensified selection in a codon-based phylogenetic framework with HyPhy RELAX."
    )
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "RELAX",
        "relaxed selection",
        "intensified selection",
        "selection intensity",
        "phylogenetic framework",
        "test branches",
        "reference branches",
        "group mode",
        "multiple alignments",
        "synonymous rate variation",
        "phylogenetics",
    ]
    assert info["output"] == ["JSON", "TEXT"]
    assert info["output_name"] == ["relax_output", "relax_md_report"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "http://hyphy.org/methods/selection-methods/#RELAX"
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.1093/molbev/msu400"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/molbev/msu400",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "RELAX: Detecting Relaxed Selection in a Phylogenetic Framework."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Codon alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_type"][1]["default"] == "single"
    assert info["input"]["optional"]["input_type"][1]["options"] == ["single", "multiple"]
    assert info["input"]["optional"]["input_nhx"][0] == "FILE"
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fasta", "fasta.gz", "nex"]
    assert info["input"]["optional"]["input_data_and_tree"][0] == "JSON"
    assert info["input"]["optional"]["input_files"][1]["multiple"] is True
    assert info["input"]["optional"]["input_trees"][1]["multiple"] is True
    assert info["input"]["optional"]["input_exts"][1]["multiple"] is True
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["models"][1]["default"] == "All"
    assert info["input"]["optional"]["models"][1]["options"] == ["All", "Minimal"]
    assert info["input"]["optional"]["test"][1]["default"] == "Unlabeled branches"
    assert info["input"]["optional"]["reference"][1]["default"] == ""
    assert info["input"]["optional"]["mode"][1]["default"] == "Classic mode"
    assert info["input"]["optional"]["mode"][1]["options"] == ["Classic mode", "Group mode"]
    assert info["input"]["optional"]["reference_group"][1]["default"] == ""
    assert info["input"]["optional"]["grid_size"][1]["default"] == 250
    assert info["input"]["optional"]["grid_size"][1]["max"] == 5000
    assert info["input"]["optional"]["starting_points"][1]["default"] == 1
    assert info["input"]["optional"]["starting_points"][1]["max"] == 1000
    assert info["input"]["optional"]["syn_rates"][1]["default"] == 3
    assert info["input"]["optional"]["syn_rates"][1]["min"] == 1
    assert info["input"]["optional"]["syn_rates"][1]["max"] == 10
    assert info["input"]["optional"]["rates"][1]["default"] == 3
    assert info["input"]["optional"]["rates"][1]["min"] == 2
    assert info["input"]["optional"]["rates"][1]["max"] == 10
    assert info["input"]["optional"]["srv"][1]["default"] == "No"
    assert info["input"]["optional"]["srv"][1]["options"] == ["No", "Yes", "Branch-site", "HMM"]
    assert info["input"]["optional"]["multiple_hits"][1]["default"] == "None"
    assert info["input"]["optional"]["multiple_hits"][1]["options"] == ["None", "Double", "Double+Triple"]
    assert info["input"]["optional"]["kill_zero_lengths"][1]["default"] == "Yes"
    assert info["input"]["optional"]["kill_zero_lengths"][1]["options"] == ["Yes", "Constrain", "No"]
    assert info["input"]["optional"]["threads"][1]["default"] == 1


def test_hyphy_relax_renders_single_alignment_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_relax")

    assert node_class.render_command(
        {
            "input_file": "relax-in1.fa",
            "input_ext": "fasta",
            "input_nhx": "relax-in1.nhx",
            "test": "TEST",
            "output": "/work/hyphy_relax",
        }
    ) == _hyphy_started(
        "ln -s relax-in1.nhx input.nhx && "
        "ln -s relax-in1.fa input.fasta && "
        'export OMP_NUM_THREADS="${GALAXY_SLOTS:-1}" && '
        "hyphy relax --alignment input.fasta --tree input.nhx --models All --code Universal --test TEST "
        "--mode 'Classic mode' --grid-size 250 --starting-points 1 --syn-rates 3 --rates 3 --srv No "
        "--kill-zero-lengths Yes --output /work/hyphy_relax/relax_output.json "
        "> /work/hyphy_relax/relax_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_relax" / "relax_output.json",
        tmp_path / "hyphy_relax" / "relax_stdout.md",
    ]


def test_hyphy_relax_renders_multiple_alignment_group_mode_command() -> None:
    node_class = _node_class("hyphy_relax")

    command = node_class.render_command(
        {
            "input_type": "multiple",
            "input_data_and_tree": [
                {"input_file": "first alignment.fa", "input_ext": "fasta", "input_nhx": "first tree.nhx"},
                {"input_file": "second.nex", "input_ext": "nex", "input_nhx": ""},
            ],
            "gencodeid": "Vertebrate-mtDNA",
            "models": "Minimal",
            "test": "Unlabeled branches",
            "reference": "Reference clade",
            "mode": "Group mode",
            "reference_group": "TEST",
            "grid_size": 500,
            "starting_points": 2,
            "syn_rates": 4,
            "rates": 5,
            "srv": "HMM",
            "multiple_hits": "Double+Triple",
            "kill_zero_lengths": "Constrain",
            "threads": 8,
            "output": "/work/hyphy_relax",
        }
    )

    assert command == _hyphy_started(
        "rm -f filelist.txt && "
        "ln -s 'first alignment.fa' input_0.fasta && "
        "ln -s 'first tree.nhx' input_0.nhx && "
        "echo input_0.fasta >> filelist.txt && "
        "ln -s second.nex input_1.nex && "
        "echo input_1.nex >> filelist.txt && "
        'export OMP_NUM_THREADS="${GALAXY_SLOTS:-8}" && '
        "hyphy relax --multiple-files Yes --filelist filelist.txt --tree input_0.nhx --models Minimal "
        "--code Vertebrate-mtDNA --test 'Unlabeled branches' --reference 'Reference clade' "
        "--mode 'Group mode' --reference-group TEST --grid-size 500 --starting-points 2 --syn-rates 4 "
        "--rates 5 --srv HMM --multiple-hits Double+Triple --kill-zero-lengths Constrain "
        "--output /work/hyphy_relax/relax_output.json > /work/hyphy_relax/relax_stdout.md"
    )


def test_hyphy_relax_accepts_parallel_multiple_input_lists() -> None:
    node_class = _node_class("hyphy_relax")

    command = node_class.render_command(
        {
            "input_type": "multiple",
            "input_files": ["alpha.fa", "beta.nex"],
            "input_exts": ["fasta", "nex"],
            "input_trees": ["alpha.nhx", "beta.nhx"],
            "test": "TEST",
            "output": "/work/hyphy_relax",
        }
    )

    assert "ln -s alpha.fa input_0.fasta" in command
    assert "ln -s beta.nex input_1.nex" in command
    assert "--tree input_0.nhx --tree input_1.nhx" in command


def test_hyphy_relax_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_relax")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-RELAX alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_type": "remote", "input_file": "alignment.fa"}) == (
        "Unsupported HyPhy-RELAX input type: remote"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "input_ext": "stockholm"}) == (
        "Unsupported HyPhy-RELAX input extension: stockholm"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "models": "Fast"}) == (
        "Unsupported HyPhy-RELAX analysis type: Fast"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "test": ""}) == (
        "HyPhy-RELAX test branch label is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "mode": "Batch mode"}) == (
        "Unsupported HyPhy-RELAX run mode: Batch mode"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "grid_size": 5001}) == (
        "HyPhy-RELAX grid size must be between 10 and 5000"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "starting_points": 0}) == (
        "HyPhy-RELAX starting points must be between 1 and 1000"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "syn_rates": 0}) == (
        "HyPhy-RELAX synonymous rate classes must be between 1 and 10"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "rates": 1}) == (
        "HyPhy-RELAX non-synonymous rate classes must be between 2 and 10"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "srv": "Maybe"}) == (
        "Unsupported HyPhy-RELAX synonymous rate variation setting: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "multiple_hits": "Triple"}) == (
        "Unsupported HyPhy-RELAX multiple-hits mode: Triple"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "kill_zero_lengths": "Maybe"}) == (
        "Unsupported HyPhy-RELAX zero-length branch handling: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "threads": 0}) == (
        "HyPhy-RELAX threads must be a positive integer"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "multiple", "input_data_and_tree": []}) == (
        "HyPhy-RELAX multiple-input mode requires at least two alignments; use single mode for one"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_type": "multiple",
            "input_data_and_tree": [
                {"input_file": "alignment.fa", "input_ext": "stockholm"},
                {"input_file": "second.fa", "input_ext": "fasta"},
            ],
        }
    ) == "Unsupported HyPhy-RELAX input extension: stockholm"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_type": "multiple",
            "input_data_and_tree": [
                {"input_file": "alignment.fa", "input_ext": "fasta"},
                {"input_file": "second.fa", "input_ext": "fasta"},
            ],
            "test": "TEST",
        }
    ) is True


def test_hyphy_slac_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_slac"]

    assert info["display_name"] == "HyPhy-SLAC"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Detect pervasive site-level selection with HyPhy SLAC."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "SLAC",
        "Single Likelihood Ancestor Counting",
        "pervasive selection",
        "site-level selection",
        "ancestral state reconstruction",
        "synonymous substitutions",
        "nonsynonymous substitutions",
        "positive selection",
        "purifying selection",
        "phylogenetics",
    ]
    assert info["output"] == ["TEXT", "JSON"]
    assert info["output_name"] == ["slac_md_report", "slac_output"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "http://hyphy.org/methods/selection-methods/#SLAC"
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.1093/molbev/msi105"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/molbev/msi105",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "Not So Different After All: A Comparison of Methods for Detecting Amino Acid Sites Under Selection."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Codon alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_nhx"][0] == "FILE"
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fasta", "fasta.gz", "nex"]
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["branch_sel"][1]["default"] == "All"
    assert info["input"]["optional"]["branch_sel"][1]["options"] == [
        "All",
        "Internal",
        "Leaves",
        "Unlabeled branches",
        "specify",
    ]
    assert info["input"]["optional"]["p_value"][1]["default"] == 0.1
    assert info["input"]["optional"]["p_value"][1]["min"] == 0
    assert info["input"]["optional"]["p_value"][1]["max"] == 1
    assert info["input"]["optional"]["number_of_samples"][1]["default"] == 0
    assert info["input"]["optional"]["number_of_samples"][1]["min"] == 0
    assert info["input"]["optional"]["number_of_samples"][1]["max"] == 10000
    assert info["input"]["optional"]["kill_zero_lengths"][1]["default"] == "Yes"
    assert info["input"]["optional"]["kill_zero_lengths"][1]["options"] == ["Yes", "Constrain", "No"]
    assert info["input"]["optional"]["threads"][1]["default"] == 4


def test_hyphy_slac_renders_default_hyphy_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_slac")

    assert node_class.render_command(
        {
            "input_file": "slac-in1.fa",
            "input_ext": "fasta",
            "input_nhx": "slac-in1.nhx",
            "output": "/work/hyphy_slac",
        }
    ) == _hyphy_started(
        "ln -s slac-in1.nhx input.nhx && "
        "ln -s slac-in1.fa input.fasta && "
        "hyphy CPU=4 slac --alignment ./input.fasta --tree input.nhx --code Universal --branches All "
        "--samples 0 --pvalue 0.1 --output /work/hyphy_slac/slac_output.json --kill-zero-lengths Yes "
        "> /work/hyphy_slac/slac_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_slac" / "slac_stdout.md",
        tmp_path / "hyphy_slac" / "slac_output.json",
    ]


def test_hyphy_slac_renders_advanced_hyphy_command_without_tree() -> None:
    node_class = _node_class("hyphy_slac")

    command = node_class.render_command(
        {
            "input_file": "codon alignment.nex",
            "input_ext": "nex",
            "gencodeid": "Vertebrate-mtDNA",
            "branch_sel": "specify",
            "branch_label": "Foreground clade",
            "p_value": 0.05,
            "number_of_samples": 100,
            "kill_zero_lengths": "Constrain",
            "threads": 8,
            "output": "/work/hyphy_slac",
        }
    )

    assert command == _hyphy_started(
        "ln -s 'codon alignment.nex' input.nex && "
        "hyphy CPU=8 slac --alignment ./input.nex --code Vertebrate-mtDNA --branches 'Foreground clade' "
        "--samples 100 --pvalue 0.05 --output /work/hyphy_slac/slac_output.json "
        "--kill-zero-lengths Constrain > /work/hyphy_slac/slac_stdout.md"
    )
    assert "--tree" not in command


def test_hyphy_slac_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_slac")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-SLAC alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "input_ext": "stockholm"}) == (
        "Unsupported HyPhy-SLAC input extension: stockholm"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "Foreground"}) == (
        "Unsupported HyPhy-SLAC branch selection: Foreground"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "specify"}) == (
        "HyPhy-SLAC custom branch selection requires a branch label"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "p_value": 1.1}) == (
        "HyPhy-SLAC p-value threshold must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "number_of_samples": 10001}) == (
        "HyPhy-SLAC ancestral reconstruction samples must be between 0 and 10000"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "kill_zero_lengths": "Maybe"}) == (
        "Unsupported HyPhy-SLAC zero-length branch handling: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "threads": 0}) == (
        "HyPhy-SLAC threads must be a positive integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "input_ext": "fasta",
            "gencodeid": "Universal",
            "branch_sel": "Internal",
            "p_value": 0.1,
            "number_of_samples": 0,
            "kill_zero_lengths": "Yes",
            "threads": 4,
        }
    ) is True


def test_hyphy_sm19_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_sm19"]

    assert info["display_name"] == "HyPhy-SM2019"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Partition trees using the modified Slatkin-Maddison test with HyPhy SM2019."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "SM2019",
        "SM19",
        "Structured Slatkin-Maddison",
        "Modified Slatkin-Maddison Test",
        "population segregation",
        "gene flow",
        "migration events",
        "compartmentalization",
        "phylogenetics",
    ]
    assert info["output"] == ["JSON", "TEXT"]
    assert info["output_name"] == ["sm19_output", "sm19_md_report"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "https://github.com/veg/hyphy-analyses/tree/master/SlatkinMaddison"
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.1093/genetics/123.3.603"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/genetics/123.3.603",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "A cladistic measure of gene flow inferred from the phylogenies of alleles."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "PHYLOGENY_TREE"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Newick, NHX, or NEXUS tree whose leaf names can be partitioned by regular expression"
    )
    assert info["input"]["required"]["partitions"][0] == "JSON"
    assert info["input"]["required"]["partitions"][1]["description"] == (
        "List of partition objects with label and regex fields"
    )
    assert info["input"]["required"]["partitions"][1]["default"] == [
        {"label": "Partition 1", "regex": "P1[0-9]+"},
        {"label": "Partition 2", "regex": "P2[0-9]+"},
    ]
    assert info["input"]["required"]["partitions"][1]["min_items"] == 2
    assert info["input"]["required"]["partitions"][1]["max_items"] == 50
    assert info["input"]["optional"]["replicates"][1]["default"] == 100
    assert info["input"]["optional"]["replicates"][1]["min"] == 1
    assert info["input"]["optional"]["replicates"][1]["max"] == 1000000
    assert info["input"]["optional"]["weight"][1]["default"] == 0.2
    assert info["input"]["optional"]["weight"][1]["min"] == 0
    assert info["input"]["optional"]["weight"][1]["max"] == 1
    assert info["input"]["optional"]["use_bootstrap"][1]["default"] is True
    assert info["input"]["optional"]["threads"][1]["default"] == 4


def test_hyphy_sm19_renders_default_hyphy_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_sm19")

    assert node_class.render_command(
        {
            "input_file": "sm19-in1.nhx",
            "partitions": [
                {"label": "Blood", "regex": "B[0-9]+"},
                {"label": "Semen", "regex": "S[0-9]+"},
            ],
            "replicates": 1000,
            "weight": 0.2,
            "use_bootstrap": True,
            "output": "/work/hyphy_sm19",
        }
    ) == _hyphy_started(
        "ln -s sm19-in1.nhx sm19_input.nhx && "
        "hyphy CPU=4 sm --tree ./sm19_input.nhx --groups 2 --description-1 Blood --regexp-1 'B[0-9]+' "
        "--description-2 Semen --regexp-2 'S[0-9]+' --replicates 1000 --weight 0.2 "
        "--use-bootstrap Yes --output /work/hyphy_sm19/sm19_output.json > /work/hyphy_sm19/sm19_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_sm19" / "sm19_output.json",
        tmp_path / "hyphy_sm19" / "sm19_stdout.md",
    ]


def test_hyphy_sm19_renders_advanced_hyphy_command_without_bootstrap() -> None:
    node_class = _node_class("hyphy_sm19")

    assert node_class.render_command(
        {
            "input_file": "tree with spaces.nexus",
            "partitions": [
                {"label": "Compartment A", "regex": "^A(1|2)$"},
                {"label": "Compartment B", "regex": "^B[0-9]+$"},
                {"label": "Compartment C", "regex": "C sample"},
            ],
            "replicates": 50,
            "weight": 0,
            "use_bootstrap": "No",
            "threads": 8,
            "output": "/work/hyphy_sm19",
        }
    ) == _hyphy_started(
        "ln -s 'tree with spaces.nexus' sm19_input.nhx && "
        "hyphy CPU=8 sm --tree ./sm19_input.nhx --groups 3 --description-1 'Compartment A' "
        "--regexp-1 '^A(1|2)$' --description-2 'Compartment B' --regexp-2 '^B[0-9]+$' "
        "--description-3 'Compartment C' --regexp-3 'C sample' --replicates 50 --weight 0 "
        "--use-bootstrap No --output /work/hyphy_sm19/sm19_output.json > /work/hyphy_sm19/sm19_stdout.md"
    )


def test_hyphy_sm19_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_sm19")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-SM2019 input tree is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "tree.nhx", "partitions": []}) == (
        "HyPhy-SM2019 requires between 2 and 50 partitions"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "tree.nhx",
            "partitions": [{"label": "Blood", "regex": "B[0-9]+"}],
        }
    ) == "HyPhy-SM2019 requires between 2 and 50 partitions"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "tree.nhx",
            "partitions": [{"label": f"P{i}", "regex": f"P{i}"} for i in range(51)],
        }
    ) == "HyPhy-SM2019 requires between 2 and 50 partitions"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "tree.nhx",
            "partitions": [{"label": "Blood", "regex": "B"}, {"label": "", "regex": "S"}],
        }
    ) == "HyPhy-SM2019 partition labels and regular expressions are required"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "tree.nhx",
            "partitions": [{"label": "Blood", "regex": "B"}, {"label": "Semen", "regex": ""}],
        }
    ) == "HyPhy-SM2019 partition labels and regular expressions are required"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "tree.nhx",
            "partitions": [{"label": "Blood", "regex": "B"}, {"label": "Semen", "regex": "S"}],
            "replicates": 0,
        }
    ) == "HyPhy-SM2019 bootstrap replicates must be between 1 and 1000000"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "tree.nhx",
            "partitions": [{"label": "Blood", "regex": "B"}, {"label": "Semen", "regex": "S"}],
            "weight": 1.1,
        }
    ) == "HyPhy-SM2019 structured permutation weight must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "tree.nhx",
            "partitions": [{"label": "Blood", "regex": "B"}, {"label": "Semen", "regex": "S"}],
            "threads": 0,
        }
    ) == "HyPhy-SM2019 threads must be a positive integer"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "tree.nhx",
            "partitions": [{"label": "Blood", "regex": "B"}, {"label": "Semen", "regex": "S"}],
            "replicates": 100,
            "weight": 0.2,
            "threads": 4,
        }
    ) is True


def test_hyphy_strike_ambigs_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_strike_ambigs"]

    assert info["display_name"] == "Replace ambiguous codons"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Replace ambiguous codons in an in-frame alignment using HyPhy."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "Strike-Ambigs",
        "Replace ambiguous codons",
        "ambiguous codons",
        "codon alignment",
        "FASTA",
        "gap codons",
        "sequencing ambiguity",
        "phylogenetics",
    ]
    assert info["output"] == ["FASTA", "TEXT"]
    assert info["output_name"] == ["output", "strike_ambigs_md_report"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "https://github.com/veg/hyphy/blob/master/res/TemplateBatchFiles"
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.1093/bioinformatics/bti079"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/bioinformatics/bti079",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "HyPhy: hypothesis testing using phylogenies."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["alignment"][0] == "FASTA"
    assert info["input"]["required"]["alignment"][1]["description"] == "In-frame codon alignment in FASTA format"
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert "Vertebrate-mtDNA" in info["input"]["optional"]["gencodeid"][1]["options"]


def test_hyphy_strike_ambigs_renders_hyphy_command_and_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bionodulo.nodes.builtin.hyphy_family.absrel import HYPHY_INIT_CHECK, HYPHY_LIBRARY

    node_class = _node_class("hyphy_strike_ambigs")
    inputs = {
        "alignment": "strike-ambigs-in1.fa",
        "gencodeid": "Universal",
        "output": "/work/hyphy_strike_ambigs",
    }
    monkeypatch.delenv("HYPHY_STRIKE_AMBIGS_BF", raising=False)
    with pytest.raises(ValueError, match="needs the helper script strike-ambigs.bf"):
        node_class.render_command(inputs)
    batch_file = _galaxy_helper(tmp_path, "strike-ambigs.bf") / "strike-ambigs.bf"
    monkeypatch.setenv("HYPHY_STRIKE_AMBIGS_BF", str(batch_file))

    assert node_class.render_command(inputs) == (
        f"{HYPHY_LIBRARY} && "
        f"{HYPHY_INIT_CHECK} && "
        f'hyphy "LIBPATH=$hyphy_library/" {shlex.quote(str(batch_file))} --alignment strike-ambigs-in1.fa '
        "--code Universal "
        "--output /work/hyphy_strike_ambigs/output.fasta > /work/hyphy_strike_ambigs/strike_ambigs_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_strike_ambigs" / "output.fasta",
        tmp_path / "hyphy_strike_ambigs" / "strike_ambigs_stdout.md",
    ]


def test_hyphy_strike_ambigs_renders_advanced_hyphy_command(tmp_path: Path) -> None:
    from bionodulo.nodes.builtin.hyphy_family.absrel import HYPHY_INIT_CHECK, HYPHY_LIBRARY

    node_class = _node_class("hyphy_strike_ambigs")
    batch_file = _galaxy_helper(tmp_path, "strike-ambigs.bf") / "strike-ambigs.bf"

    assert node_class.render_command(
        {
            "alignment": "codon alignment.fa",
            "gencodeid": "Vertebrate-mtDNA",
            "batch_file": str(batch_file),
            "output": "/work/hyphy_strike_ambigs",
        }
    ) == (
        f"{HYPHY_LIBRARY} && "
        f"{HYPHY_INIT_CHECK} && "
        f'hyphy "LIBPATH=$hyphy_library/" {shlex.quote(str(batch_file))} --alignment \'codon alignment.fa\' '
        "--code Vertebrate-mtDNA "
        "--output /work/hyphy_strike_ambigs/output.fasta > /work/hyphy_strike_ambigs/strike_ambigs_stdout.md"
    )


def test_hyphy_strike_ambigs_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_strike_ambigs")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy Strike-Ambigs alignment input is required"
    assert node_class.VALIDATE_INPUTS({"alignment": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"alignment": "alignment.fa", "gencodeid": "Universal"}) is True


def test_hyphy_busted_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_busted"]

    assert info["display_name"] == "HyPhy-BUSTED"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Detect gene-wide episodic diversifying selection with HyPhy BUSTED."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "BUSTED",
        "Branch-site Unrestricted Statistical Test",
        "Bayesian UnresTricted Test of Episodic Diversification",
        "episodic diversifying selection",
        "gene-wide selection",
        "positive selection",
        "synonymous rate variation",
        "multiple synonymous rate classes",
        "phylogenetics",
    ]
    assert info["output"] == ["JSON", "TEXT", "PHYLOGENY_TREE"]
    assert info["output_name"] == ["busted_output", "busted_md_report", "alternative_model"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "http://hyphy.org/methods/selection-methods/#busted"
    assert info["citation_dois"] == [
        "10.1093/molbev/msz197",
        "10.1093/molbev/msv035",
        "10.1093/molbev/msaa037",
        "10.1093/molbev/msaf068",
    ]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/molbev/msv035",
        "https://doi.org/10.1093/molbev/msaa037",
        "https://doi.org/10.1093/molbev/msaf068",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "Gene-Wide Identification of Episodic Selection; "
        "Synonymous Site-to-Site Substitution Rate Variation Dramatically Inflates False Positive Rates of "
        "Selection Analyses: Ignore at Your Own Peril; "
        "A New Comparative Framework for Estimating Selection on Synonymous Substitutions."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Codon alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_nhx"][0] == "FILE"
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fasta", "fasta.gz", "nex"]
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["branch_sel"][1]["default"] == "All"
    assert info["input"]["optional"]["branch_sel"][1]["options"] == [
        "All",
        "Internal",
        "Leaves",
        "Unlabeled branches",
        "specify",
    ]
    assert info["input"]["optional"]["syn_rates"][1]["default"] == 3
    assert info["input"]["optional"]["rates"][1]["default"] == 3
    assert info["input"]["optional"]["grid_size"][1]["default"] == 250
    assert info["input"]["optional"]["starting_points"][1]["default"] == 1
    assert info["input"]["optional"]["multiple_hits"][1]["default"] == "None"
    assert info["input"]["optional"]["multiple_hits"][1]["options"] == ["None", "Double", "Double+Triple"]
    assert info["input"]["optional"]["error_sink"][1]["default"] is True
    assert info["input"]["optional"]["save_alternative_model"][1]["default"] is False
    assert info["input"]["optional"]["mss_enabled"][1]["default"] is False
    assert info["input"]["optional"]["mss_type"][1]["default"] == "Full"
    assert info["input"]["optional"]["mss_type"][1]["options"] == [
        "Full",
        "SynREV",
        "SynREV2",
        "SynREV2g",
        "SynREVCodon",
        "Random",
        "Empirical",
        "File",
        "Codon-file",
    ]
    assert info["input"]["optional"]["mss_classes"][1]["default"] == 2
    assert info["input"]["optional"]["mss_file"][0] == "FILE"
    assert info["input"]["optional"]["mss_neutral"][1]["default"] == "neutral"
    assert info["input"]["optional"]["kill_zero_lengths"][1]["default"] == "Yes"
    assert info["input"]["optional"]["kill_zero_lengths"][1]["options"] == ["Yes", "Constrain", "No"]
    assert info["input"]["optional"]["threads"][1]["default"] == 4


def test_hyphy_busted_renders_default_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_busted")

    assert node_class.render_command(
        {
            "input_file": "absrel-in1.fa",
            "input_ext": "fasta",
            "input_nhx": "absrel-in1.nhx",
            "output": "/work/hyphy_busted",
        }
    ) == _hyphy_started(
        "ln -s absrel-in1.nhx input.nhx && "
        "ln -s absrel-in1.fa input.fasta && "
        "hyphy 'ENV=TOLERATE_NUMERICAL_ERRORS=1;' CPU=4 busted --alignment ./input.fasta "
        "--tree input.nhx --code Universal --branches All --output /work/hyphy_busted/busted_output.json "
        "--syn-rates 3 --rates 3 --grid-size 250 --starting-points 1 --error-sink Yes "
        "--kill-zero-lengths Yes > /work/hyphy_busted/busted_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_busted" / "busted_output.json",
        tmp_path / "hyphy_busted" / "busted_stdout.md",
    ]
    assert node_class.PLAN_OUTPUTS({"save_alternative_model": True}, tmp_path) == [
        tmp_path / "hyphy_busted" / "busted_output.json",
        tmp_path / "hyphy_busted" / "busted_stdout.md",
        tmp_path / "hyphy_busted" / "alternative_model.nex",
    ]


def test_hyphy_busted_renders_advanced_command_with_saved_model_and_mss() -> None:
    node_class = _node_class("hyphy_busted")

    command = node_class.render_command(
        {
            "input_file": "codon alignment.nex",
            "input_ext": "nex",
            "gencodeid": "Vertebrate-mtDNA",
            "branch_sel": "specify",
            "branch_label": "Foreground clade",
            "syn_rates": 5,
            "rates": 4,
            "grid_size": 500,
            "starting_points": 10,
            "multiple_hits": "None",
            "error_sink": False,
            "save_alternative_model": True,
            "mss_enabled": True,
            "mss_type": "Codon-file",
            "mss_file": "mss partitions.tsv",
            "mss_neutral": "NEUTRAL",
            "kill_zero_lengths": "Constrain",
            "threads": 8,
            "output": "/work/hyphy_busted",
        }
    )

    assert command == _hyphy_started(
        "ln -s 'codon alignment.nex' input.nex && "
        "hyphy 'ENV=TOLERATE_NUMERICAL_ERRORS=1;' CPU=8 busted --alignment ./input.nex "
        "--code Vertebrate-mtDNA --branches 'Foreground clade' "
        "--output /work/hyphy_busted/busted_output.json --syn-rates 5 --rates 4 "
        "--grid-size 500 --starting-points 10 --save-fit /work/hyphy_busted/alternative_model.nex "
        "--mss Yes --mss-type Codon-file --mss-file 'mss partitions.tsv' --mss-neutral NEUTRAL "
        "--kill-zero-lengths Constrain > /work/hyphy_busted/busted_stdout.md"
    )
    assert "--tree" not in command
    assert "--multiple-hits" not in command
    assert "--error-sink" not in command


def test_hyphy_busted_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_busted")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-BUSTED alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "Foreground"}) == (
        "Unsupported HyPhy-BUSTED branch selection: Foreground"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sel": "specify"}) == (
        "HyPhy-BUSTED custom branch selection requires a branch label"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "syn_rates": 0}) == (
        "HyPhy-BUSTED synonymous rate classes must be between 1 and 10"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "rates": 1}) == (
        "HyPhy-BUSTED non-synonymous rate classes must be between 2 and 10"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "grid_size": 0}) == (
        "HyPhy-BUSTED grid size must be between 10 and 5000"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "starting_points": 0}) == (
        "HyPhy-BUSTED starting points must be between 1 and 1000"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "multiple_hits": "Triple"}) == (
        "Unsupported HyPhy-BUSTED multiple-hits mode: Triple"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "kill_zero_lengths": "Maybe"}) == (
        "Unsupported HyPhy-BUSTED zero-length branch handling: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "threads": 0}) == (
        "HyPhy-BUSTED threads must be a positive integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "alignment.fa", "mss_enabled": True, "mss_type": "Codon-file"}
    ) == "HyPhy-BUSTED MSS file is required for Codon-file"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "mss_enabled": True,
            "mss_type": "Random",
            "mss_classes": 0,
        }
    ) == "HyPhy-BUSTED MSS classes must be between 2 and 10, not 0"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "multiple_hits": "Double",
            "mss_enabled": True,
            "mss_type": "Full",
        }
    ) == "HyPhy-BUSTED MSS cannot be combined with multiple-hit correction"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "gencodeid": "Universal",
            "branch_sel": "Internal",
            "syn_rates": 3,
            "rates": 3,
            "grid_size": 250,
            "starting_points": 1,
            "multiple_hits": "Double",
            "kill_zero_lengths": "Yes",
            "threads": 4,
        }
    ) is True


def test_hyphy_cfel_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_cfel"]

    assert info["display_name"] == "HyPhy-CFEL"
    assert info["category"] == "phylogeny"
    assert info["description"] == (
        "Test for site-wise selective pressure differences among clades or branch sets with HyPhy Contrast-FEL."
    )
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "CFEL",
        "Contrast-FEL",
        "Fixed Effects Likelihood",
        "Contrast-FEL branch sets",
        "branch sets",
        "clade selection",
        "selective pressure differences",
        "site-wise selection",
        "phylogenetics",
    ]
    assert info["output"] == ["JSON", "TEXT", "JSON"]
    assert info["output_name"] == ["cfel_output", "cfel_md_report", "intermediate_fits"]
    assert info["required_executables"] == ["HYPHYMPI", "mpirun"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert info["documentation_url"] == "http://www.hyphy.org/methods/other/contrast-fel/"
    assert info["citation_dois"] == ["10.1093/molbev/msz197", "10.1093/molbev/msaa263"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/molbev/msz197",
        "https://doi.org/10.1093/molbev/msaa263",
    ]
    assert info["citation_text"] == (
        "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies; "
        "Contrast-FEL: A Test for Differences in Selective Pressures at Individual Sites among Clades and "
        "Sets of Branches."
    )
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "Codon alignment in FASTA, compressed FASTA, or NEXUS format"
    )
    assert info["input"]["optional"]["input_nhx"][0] == "FILE"
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["fasta", "fasta.gz", "nex"]
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["branch_sets"][1]["default"] == ["Test"]
    assert info["input"]["optional"]["branch_sets"][1]["multiple"] is True
    assert info["input"]["optional"]["pvalue"][1]["default"] == 0.05
    assert info["input"]["optional"]["qvalue"][1]["default"] == 0.2
    assert info["input"]["optional"]["srv"][1]["default"] == "Yes"
    assert info["input"]["optional"]["srv"][1]["options"] == ["Yes", "No"]
    assert info["input"]["optional"]["permutations"][1]["default"] is False
    assert info["input"]["optional"]["limit_to_sites"][1]["default"] == ""
    assert info["input"]["optional"]["save_lf_for_sites"][1]["default"] == ""
    assert info["input"]["optional"]["intermediate_fits"][1]["default"] is False
    assert info["input"]["optional"]["kill_zero_lengths"][1]["default"] == "Yes"
    assert info["input"]["optional"]["kill_zero_lengths"][1]["options"] == ["Yes", "Constrain", "No"]
    assert info["input"]["optional"]["threads"][1]["default"] == 4


def test_hyphy_cfel_renders_default_mpi_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_cfel")

    assert node_class.render_command(
        {
            "input_file": "cfel-in1.fa",
            "input_ext": "fasta",
            "input_nhx": "cfel-in1.nhx",
            "branch_sets": ["Internal branches", "Terminal branches"],
            "output": "/work/hyphy_cfel",
        }
    ) == _hyphy_started(
        "ln -s cfel-in1.nhx input.nhx && "
        "ln -s cfel-in1.fa input.fasta && "
        '${GALAXY_MPIRUN:-mpirun --allow-run-as-root --oversubscribe -mca orte_tmpdir_base "${TMPDIR:-.}" -np 4} '
        "HYPHYMPI contrast-fel --alignment input.fasta --tree input.nhx --code Universal "
        "--branch-set 'Internal branches' --branch-set 'Terminal branches' --srv Yes --permutations No "
        "--p-value 0.05 --q-value 0.2 --kill-zero-lengths Yes "
        "--output /work/hyphy_cfel/cfel_output.json > /work/hyphy_cfel/cfel_stdout.md"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_cfel" / "cfel_output.json",
        tmp_path / "hyphy_cfel" / "cfel_stdout.md",
    ]


def test_hyphy_cfel_renders_advanced_command_without_tree() -> None:
    node_class = _node_class("hyphy_cfel")

    command = node_class.render_command(
        {
            "input_file": "codon alignment.nex",
            "input_ext": "nex",
            "gencodeid": "Vertebrate-mtDNA",
            "branch_sets": ["Test", "Reference group"],
            "srv": "No",
            "permutations": True,
            "pvalue": 0.01,
            "qvalue": 0.1,
            "limit_to_sites": "1,3,5",
            "save_lf_for_sites": "2,4",
            "intermediate_fits": True,
            "kill_zero_lengths": "Constrain",
            "threads": 8,
            "output": "/work/hyphy_cfel",
        }
    )

    assert command == _hyphy_started(
        "ln -s 'codon alignment.nex' input.nex && "
        '${GALAXY_MPIRUN:-mpirun --allow-run-as-root --oversubscribe -mca orte_tmpdir_base "${TMPDIR:-.}" -np 8} '
        "HYPHYMPI contrast-fel --alignment input.nex --code Vertebrate-mtDNA "
        "--branch-set Test --branch-set 'Reference group' --srv No --permutations Yes "
        "--p-value 0.01 --q-value 0.1 --limit-to-sites ,1,3,5 --save-lf-for-sites ,2,4 "
        "--intermediate-fits /work/hyphy_cfel/intermediate_fits.json --kill-zero-lengths Constrain "
        "--output /work/hyphy_cfel/cfel_output.json > /work/hyphy_cfel/cfel_stdout.md"
    )
    assert "--tree" not in command


def test_hyphy_cfel_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_cfel")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-CFEL alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sets": []}) == (
        "HyPhy-CFEL requires at least one branch set"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "branch_sets": [""]}) == (
        "HyPhy-CFEL branch set labels must be non-empty"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "srv": "Maybe"}) == (
        "Unsupported HyPhy-CFEL synonymous rate variation setting: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "pvalue": -0.1}) == (
        "HyPhy-CFEL p-value threshold must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "qvalue": 1.1}) == (
        "HyPhy-CFEL q-value threshold must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "kill_zero_lengths": "Maybe"}) == (
        "Unsupported HyPhy-CFEL zero-length branch handling: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "threads": 0}) == (
        "HyPhy-CFEL threads must be a positive integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "gencodeid": "Universal",
            "branch_sets": ["Internal branches", "Terminal branches"],
            "srv": "Yes",
            "pvalue": 0.05,
            "qvalue": 0.2,
            "kill_zero_lengths": "Yes",
            "threads": 4,
        }
    ) is True


def test_hyphy_conv_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_conv"]

    assert info["display_name"] == "HyPhy-Conv"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Translate an in-frame codon alignment to proteins with HyPhy CONV."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "CONV",
        "CodonToProtein",
        "codon to protein",
        "translate codon alignment",
        "amino acid translation",
        "CodonToProtein amino acid translation",
        "protein alignment",
        "keep deletions",
        "skip deletions",
        "phylogenetics",
    ]
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["proteins"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert (
        info["documentation_url"]
        == "https://github.com/veg/hyphy/blob/master/res/TemplateBatchFiles/CodonToProtein.bf"
    )
    assert info["citation_dois"] == ["10.1093/molbev/msz197"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/molbev/msz197"]
    assert info["citation_text"] == "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies."
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "In-frame codon alignment in FASTA format"
    )
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["deletions"][1]["default"] == "Skip Deletions"
    assert info["input"]["optional"]["deletions"][1]["options"] == ["Keep Deletions", "Skip Deletions"]


def test_hyphy_conv_renders_default_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_conv")

    assert node_class.render_command(
        {
            "input_file": "conv-in1.fa",
            "output": "/work/hyphy_conv",
        }
    ) == _hyphy_started(
        "cp conv-in1.fa conv_input.fa && "
        "hyphy 'ENV=TOLERATE_NUMERICAL_ERRORS=1;' conv Universal 'Skip Deletions' "
        "conv_input.fa /work/hyphy_conv/proteins.nex"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_conv" / "proteins.nex",
    ]


def test_hyphy_conv_renders_keep_deletions_command() -> None:
    node_class = _node_class("hyphy_conv")

    assert node_class.render_command(
        {
            "input_file": "codon alignment.fa",
            "gencodeid": "Vertebrate-mtDNA",
            "deletions": "Keep Deletions",
            "output": "/work/hyphy_conv",
        }
    ) == _hyphy_started(
        "cp 'codon alignment.fa' conv_input.fa && "
        "hyphy 'ENV=TOLERATE_NUMERICAL_ERRORS=1;' conv Vertebrate-mtDNA 'Keep Deletions' "
        "conv_input.fa /work/hyphy_conv/proteins.nex"
    )


def test_hyphy_conv_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_conv")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-Conv codon alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "deletions": "Maybe"}) == (
        "Unsupported HyPhy-Conv deletion handling: Maybe"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "gencodeid": "Universal",
            "deletions": "Keep Deletions",
        }
    ) is True


def test_hyphy_cln_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hyphy_cln"]

    assert info["display_name"] == "HyPhy-CLN"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Clean and normalize codon alignments with HyPhy CLN."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HyPhy",
        "CLN",
        "CleanStopCodons",
        "CleanStopCodons duplicate sequences",
        "clean alignment",
        "normalize alignment",
        "duplicate sequences",
        "gap-only sites",
        "stop codons",
        "sequence identifiers",
        "phylogenetics",
    ]
    assert info["output"] == ["FASTA"]
    assert info["output_name"] == ["cleaned_alignment"]
    assert info["required_executables"] == ["hyphy"]
    assert info["required_conda_packages"] == ["hyphy"]
    assert (
        info["documentation_url"]
        == "https://github.com/veg/hyphy/blob/master/res/TemplateBatchFiles/CleanStopCodons.bf"
    )
    assert info["citation_dois"] == ["10.1093/molbev/msz197"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/molbev/msz197"]
    assert info["citation_text"] == "HyPhy 2.5: a customizable platform for evolutionary hypothesis testing using phylogenies."
    assert info["version"] == "2.5.96"

    assert info["input"]["required"]["input_file"][0] == "FASTA"
    assert info["input"]["required"]["input_file"][1]["description"] == (
        "In-frame codon alignment in FASTA, compressed FASTA, NEXUS, PHYLIP, or MEGA format"
    )
    assert info["input"]["optional"]["input_ext"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_ext"][1]["options"] == [
        "fasta",
        "fasta.gz",
        "nex",
        "nexus",
        "phylip",
        "mega",
    ]
    assert info["input"]["optional"]["gencodeid"][1]["default"] == "Universal"
    assert info["input"]["optional"]["filtering_method"][1]["default"] == "No/No"
    assert info["input"]["optional"]["filtering_method"][1]["options"] == [
        "No/No",
        "No/Yes",
        "Yes/No",
        "Yes/Yes",
        "Disallow stops",
    ]
    assert info["input"]["optional"]["threads"][1]["default"] == 4


def test_hyphy_cln_renders_default_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_cln")

    assert node_class.render_command(
        {
            "input_file": "conv-in1.fa",
            "input_ext": "fasta",
            "output": "/work/hyphy_cln",
        }
    ) == _hyphy_started(
        "ln -s conv-in1.fa input.fasta && "
        "hyphy CPU=4 cln --alignment input.fasta --code Universal --filtering-method No/No "
        "--output /work/hyphy_cln/cleaned_alignment.fasta"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "hyphy_cln" / "cleaned_alignment.fasta",
    ]


def test_hyphy_cln_renders_advanced_command() -> None:
    node_class = _node_class("hyphy_cln")

    assert node_class.render_command(
        {
            "input_file": "codon alignment.phy",
            "input_ext": "phylip",
            "gencodeid": "Vertebrate-mtDNA",
            "filtering_method": "Disallow stops",
            "threads": 8,
            "output": "/work/hyphy_cln",
        }
    ) == _hyphy_started(
        "ln -s 'codon alignment.phy' input.phylip && "
        "hyphy CPU=8 cln --alignment input.phylip --code Vertebrate-mtDNA "
        "--filtering-method 'Disallow stops' --output /work/hyphy_cln/cleaned_alignment.fasta"
    )


def test_hyphy_cln_validates_wrapper_inputs() -> None:
    node_class = _node_class("hyphy_cln")

    assert node_class.VALIDATE_INPUTS({}) == "HyPhy-CLN alignment input is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "input_ext": "stockholm"}) == (
        "Unsupported HyPhy-CLN input extension: stockholm"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "gencodeid": "Mars"}) == (
        "Unsupported HyPhy genetic code: Mars"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "filtering_method": "Maybe"}) == (
        "Unsupported HyPhy-CLN filtering method: Maybe"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "alignment.fa", "threads": 0}) == (
        "HyPhy-CLN threads must be a positive integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "alignment.fa",
            "input_ext": "fasta",
            "gencodeid": "Universal",
            "filtering_method": "Yes/Yes",
            "threads": 4,
        }
    ) is True


def test_hyphy_cfel_returns_the_intermediate_fits_it_writes(tmp_path: Path) -> None:
    node_class = _node_class("hyphy_cfel")

    planned = node_class.PLAN_OUTPUTS({"intermediate_fits": True}, tmp_path)

    assert [path.name for path in planned] == ["cfel_output.json", "cfel_stdout.md", "intermediate_fits.json"]
    assert node_class.RETURN_NAMES[len(planned) - 1] == "intermediate_fits"


def _stasis_run(tmp_path: Path, rows: list[list[float]]) -> tuple[subprocess.CompletedProcess[str], Path]:
    pytest.importorskip("scipy")
    source = tmp_path / "b_still.json"
    source.write_text(json.dumps({"MLE": {"content": {"0": rows}}}), encoding="utf-8")
    output = tmp_path / "clusters.json"
    ran = subprocess.run(
        [sys.executable, str(script_path("infer_stasis_clusters.py")), str(source), "--output", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )
    return ran, output


@pytest.mark.parametrize(("codons", "stasis"), [(20, 0), (20, 2), (6, 6)])
def test_hyphy_infer_stasis_clusters_writes_an_empty_result_when_there_is_nothing_to_cluster(
    tmp_path: Path, codons: int, stasis: int
) -> None:
    rows = [[0.0] * 12 + [100.0 if index < stasis else 1.0] for index in range(codons)]

    ran, output = _stasis_run(tmp_path, rows)

    assert ran.returncode == 0, ran.stderr
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["clusters"] == []
    assert result["summary"] == {
        "gene_length": codons,
        "total_stasis_sites": stasis,
        "critical_p_value": None,
        "num_clusters": 0,
    }


def test_hyphy_infer_stasis_clusters_stops_on_a_file_without_b_still_sites(tmp_path: Path) -> None:
    ran, output = _stasis_run(tmp_path, [])

    assert ran.returncode != 0
    assert "no site results" in ran.stdout
    assert not output.exists()


def test_hyphy_strike_ambigs_offers_a_field_for_its_helper_script() -> None:
    info = shared_builtin_registry().object_info()["hyphy_strike_ambigs"]

    kind, options = info["input"]["optional"]["batch_file"]
    assert kind == "FILE"
    assert options["default"] == ""
    assert "strike-ambigs.bf" in options["description"]
