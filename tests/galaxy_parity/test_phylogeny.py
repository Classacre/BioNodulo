from __future__ import annotations

from pathlib import Path

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_clustalw_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["clustalw"]

    assert node_info["display_name"] == "ClustalW"
    assert node_info["category"] == "phylogeny"
    assert node_info["description"].startswith("Align DNA or protein FASTA sequences")
    assert node_info["output"] == ["ALIGNMENT", "PHYLOGENY_TREE"]
    assert node_info["output_name"] == ["alignment", "guide_tree"]
    assert node_info["required_executables"] == ["clustalw2"]
    assert node_info["required_conda_packages"] == ["clustalw"]
    assert node_info["documentation_url"] == "http://www.clustal.org/clustal2/"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btm404"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btm404"]
    assert node_info["citation_text"] == "Clustal W and Clustal X version 2.0."
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "multiple sequence alignment" in node_info["search_aliases"]


def test_clustalw_renders_dna_slow_alignment_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("clustalw")

    assert node_class.render_command(
        {
            "input": "sequences.fa",
            "sequence_type": "DNA",
            "outform": "fasta",
            "out_order": "ALIGNED",
            "range_mode": "part",
            "seq_range_start": 5,
            "seq_range_end": 120,
            "outputtree": "PHYLIP",
            "kimura": True,
            "tossgaps": True,
            "algorithm": "slow",
            "pwdnamatrix": "IUB",
            "dn_matrix": "CLUSTALW",
            "pwgapopen": 2,
            "pwgapext": 1.5,
            "gapopen": 8,
            "gapext": 0.3,
            "endgaps": True,
            "gapdist": 4,
            "nopgap": True,
            "nohgap": True,
            "maxdiv": 30,
            "negative": True,
            "transweight": 0.75,
            "output": "/work/clustalw",
        }
    ) == (
        "ln -sf sequences.fa input.fasta && "
        "clustalw2 -INFILE=input.fasta -OUTFILE=/work/clustalw/alignment.fasta -OUTORDER=ALIGNED "
        "-TYPE=DNA -OUTPUT=FASTA -RANGE=5,120 -PWDNAMATRIX=IUB -PWGAPOPEN=2 -PWGAPEXT=1.5 "
        "-DNAMATRIX=CLUSTALW -GAPOPEN=8 -GAPEXT=0.3 -ENDGAPS -GAPDIST=4 -NOPGAP -NOHGAP "
        "-MAXDIV=30 -NEGATIVE -TRANSWEIGHT=0.75 -OUTPUTTREE=PHYLIP -KIMURA -TOSSGAPS && "
        "cp input.dnd /work/clustalw/guide_tree.dnd"
    )
    assert node_class.PLAN_OUTPUTS({"outform": "fasta"}, tmp_path) == [
        tmp_path / "clustalw" / "alignment.fasta",
        tmp_path / "clustalw" / "guide_tree.dnd",
    ]


def test_clustalw_renders_protein_quicktree_command_and_validates_input(tmp_path: Path) -> None:
    node_class = _node_class("clustalw")

    assert node_class.render_command(
        {
            "input": "proteins.fa",
            "sequence_type": "PROTEIN",
            "outform": "clustal",
            "out_seqnos": True,
            "out_order": "INPUT",
            "algorithm": "fast",
            "ktuple": 1,
            "topdiags": 2,
            "window": 3,
            "pairgap": 4,
            "score": "ABSOLUTE",
            "pwmatrix": "BLOSUM",
            "matrix": "GONNET",
            "outputtree": "NJ",
            "output": "/work/clustalw",
        }
    ) == (
        "ln -sf proteins.fa input.fasta && "
        "clustalw2 -INFILE=input.fasta -OUTFILE=/work/clustalw/alignment.aln -OUTORDER=INPUT "
        "-TYPE=PROTEIN -OUTPUT=CLUSTAL -SEQNOS=ON -QUICKTREE -KTUPLE=1 -TOPDIAGS=2 -WINDOW=3 "
        "-PAIRGAP=4 -SCORE=ABSOLUTE -MATRIX=GONNET -OUTPUTTREE=NJ && "
        "cp input.dnd /work/clustalw/guide_tree.dnd"
    )
    assert node_class.PLAN_OUTPUTS({"outform": "clustal"}, tmp_path) == [
        tmp_path / "clustalw" / "alignment.aln",
        tmp_path / "clustalw" / "guide_tree.dnd",
    ]
    assert node_class.PLAN_OUTPUTS({"outform": "phylip"}, tmp_path) == [
        tmp_path / "clustalw" / "alignment.phy",
        tmp_path / "clustalw" / "guide_tree.dnd",
    ]
    assert node_class.VALIDATE_INPUTS({"input": ""}) == "input FASTA is required"


def test_quicktree_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["quicktree"]

    assert node_info["display_name"] == "Quicktree"
    assert node_info["category"] == "phylogeny"
    assert node_info["description"].startswith("Construct phylogenetic trees")
    assert node_info["output"] == ["PHYLOGENY_TREE"]
    assert node_info["output_name"] == ["output_file"]
    assert node_info["required_executables"] == ["quicktree", "esl-reformat"]
    assert node_info["required_conda_packages"] == ["quicktree", "hmmer"]
    assert node_info["documentation_url"] == "https://github.com/khowe/quicktree"
    assert node_info["citation_dois"] == ["10.1093/oxfordjournals.molbev.a040454"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/oxfordjournals.molbev.a040454"]
    assert "neighbor-joining method" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "distance matrix" in node_info["search_aliases"]


def test_quicktree_renders_alignment_and_distance_commands(tmp_path: Path) -> None:
    node_class = _node_class("quicktree")

    assert node_class.render_command(
        {
            "format": "align",
            "input_file": "protein alignment.fa",
            "output_type": "tree_out",
            "upgma": True,
            "kimura": True,
            "boot": 100,
            "output": "/work/quicktree",
        }
    ) == (
        "esl-reformat -o input.quicktree stockholm 'protein alignment.fa' && "
        "quicktree -in a -out t -upgma -kimura -boot 100 input.quicktree > /work/quicktree/output_file.nwk"
    )
    assert node_class.render_command(
        {
            "format": "dist",
            "input_file": "distances.phy",
            "output_type": "dist_out",
            "output": "/work/quicktree",
        }
    ) == (
        "ln -s distances.phy input.quicktree && "
        "quicktree -in m -out m input.quicktree > /work/quicktree/output_file.dist"
    )
    assert node_class.PLAN_OUTPUTS({"output_type": "tree_out"}, tmp_path) == [
        tmp_path / "quicktree" / "output_file.nwk",
    ]
    assert node_class.PLAN_OUTPUTS({"output_type": "dist_out"}, tmp_path) == [
        tmp_path / "quicktree" / "output_file.dist",
    ]
    assert node_class.VALIDATE_INPUTS({"format": "align", "input_file": ""}) == (
        "input alignment or distance matrix is required"
    )
    assert node_class.VALIDATE_INPUTS({"format": "align", "input_file": "alignment.fa", "boot": -1}) == (
        "boot must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"format": "dist", "input_file": "distances.phy", "output_type": "dist_out"}) is True


def test_rapidnj_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["rapidnj"]

    assert node_info["display_name"] == "RapidNJ"
    assert node_info["category"] == "phylogeny"
    assert node_info["description"] == (
        "Construct neighbour-joining phylogenetic trees or distance matrices rapidly with RapidNJ."
    )
    assert node_info["output"] == ["PHYLOGENY_TREE"]
    assert node_info["output_name"] == ["distances"]
    assert node_info["required_executables"] == ["rapidnj"]
    assert node_info["required_conda_packages"] == ["rapidnj"]
    assert node_info["documentation_url"] == "https://birc.au.dk/software/rapidnj"
    assert node_info["citation_dois"] == ["10.1007/978-3-540-87361-7_10"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1007/978-3-540-87361-7_10"]
    assert "Rapid Neighbour Joining" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "RapidNJ" in node_info["search_aliases"]
    assert node_info["version"] == "2.3.2"
    assert node_info["input"]["required"]["alignments"][0] == "ALIGNMENT"
    assert node_info["input"]["optional"]["output_format"][1]["options"] == ["t", "m"]
    assert node_info["input"]["optional"]["evolution_model"][1]["options"] == ["kim", "jc"]
    assert node_info["input"]["optional"]["alignment_type"][1]["options"] == ["p", "d", "auto"]
    assert node_info["input"]["optional"]["no_negative_length"][1]["default"] is False


def test_rapidnj_renders_tree_and_matrix_commands_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("rapidnj")

    assert node_class.render_command(
        {
            "alignments": "protein alignment.fa",
            "input_format": "fasta",
            "output_format": "t",
            "evolution_model": "kim",
            "bootstrap": 100,
            "alignment_type": "p",
            "no_negative_length": True,
            "threads": 8,
            "output": "/work/rapidnj",
        }
    ) == (
        "mkdir -p /work/rapidnj && "
        "ln -s 'protein alignment.fa' /work/rapidnj/input.fa && "
        "rapidnj /work/rapidnj/input.fa --input-format fa --output-format t --evolution-model kim "
        "--cores 8 --bootstrap 100 --alignment-type p --no-negative-length > /work/rapidnj/distances.nhx"
    )
    assert node_class.render_command(
        {
            "alignments": "distances.phy",
            "input_format": "phylip",
            "output_format": "m",
            "evolution_model": "jc",
            "alignment_type": "d",
            "output": "/work/rapidnj",
        }
    ) == (
        "mkdir -p /work/rapidnj && "
        "ln -s distances.phy /work/rapidnj/input.pd && "
        "rapidnj /work/rapidnj/input.pd --input-format pd --output-format m --evolution-model jc "
        "--cores 1 --alignment-type d > /work/rapidnj/distances.tsv"
    )

    assert node_class.PLAN_OUTPUTS({"output_format": "t"}, tmp_path) == [
        tmp_path / "rapidnj" / "distances.nhx",
    ]
    assert node_class.PLAN_OUTPUTS({"output_format": "m"}, tmp_path) == [
        tmp_path / "rapidnj" / "distances.tsv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "alignments is required"
    assert node_class.VALIDATE_INPUTS({"alignments": "alignment.fa", "input_format": "bad"}) == (
        "input_format must be one of: fasta, stockholm, phylip"
    )
    assert node_class.VALIDATE_INPUTS({"alignments": "alignment.fa", "bootstrap": "bad"}) == (
        "bootstrap must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"alignments": "alignment.fa", "bootstrap": -1}) == "bootstrap must be >= 0"
    assert node_class.VALIDATE_INPUTS({"alignments": "alignment.fa", "output_format": "bad"}) == (
        "output_format must be one of: t, m"
    )
    assert node_class.VALIDATE_INPUTS({"alignments": "alignment.fa"}) is True


def test_astral_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["astral"]

    assert node_info["display_name"] == "ASTRAL-III"
    assert node_info["category"] == "phylogeny"
    assert node_info["description"] == "Estimate an unrooted species tree from unrooted gene trees with ASTRAL-III."
    assert node_info["output"] == ["PHYLOGENY_TREE", "TXT", "TSV"]
    assert node_info["output_name"] == ["output", "log_output", "branch_annotations"]
    assert node_info["required_executables"] == ["astral"]
    assert node_info["required_conda_packages"] == ["astral-tree"]
    assert node_info["documentation_url"] == "https://github.com/smirarab/ASTRAL"
    assert node_info["citation_dois"] == ["10.1186/s12859-018-2129-y"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1186/s12859-018-2129-y"]
    assert "ASTRAL-III" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "species tree" in node_info["search_aliases"]
    assert node_info["version"] == "5.7.8+galaxy0"
    assert node_info["input"]["required"]["input"][0] == "PHYLOGENY_TREE"
    assert node_info["input"]["optional"]["branch_annotate"][1]["default"] == "3"
    assert node_info["input"]["optional"]["branch_annotate"][1]["options"] == ["0", "1", "2", "3", "4", "8", "16", "32", "10"]
    assert node_info["input"]["optional"]["lambda"][1]["default"] == 0.5
    assert node_info["input"]["optional"]["lambda"][1]["min"] == 0
    assert node_info["input"]["optional"]["lambda"][1]["max"] == 10


def test_astral_renders_wrapper_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("astral")

    assert node_class.render_command(
        {
            "input": "song mammals.gene.tre",
            "branch_annotate": "16",
            "lambda": 2.0,
            "output": "/work/astral",
        }
    ) == (
        "mkdir -p /work/astral && cd /work/astral && astral --input 'song mammals.gene.tre' "
        "--branch-annotate 16 --output ./output.tre --lambda 2.0 2>&1 | tee /work/astral/log_output.txt && "
        "mv ./output.tre /work/astral/output.tre && mv freqQuad.csv /work/astral/branch_annotations.tsv"
    )
    assert node_class.PLAN_OUTPUTS({"branch_annotate": "16"}, tmp_path) == [
        tmp_path / "astral" / "output.tre",
        tmp_path / "astral" / "log_output.txt",
        tmp_path / "astral" / "branch_annotations.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"branch_annotate": "0"}, tmp_path) == [
        tmp_path / "astral" / "output.tre",
        tmp_path / "astral" / "log_output.txt",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input tree file is required"
    assert node_class.VALIDATE_INPUTS({"input": "trees.tre", "branch_annotate": "99"}) == (
        "branch_annotate must be one of: 0, 1, 2, 3, 4, 8, 16, 32, 10"
    )
    assert node_class.VALIDATE_INPUTS({"input": "trees.tre", "lambda": "bad"}) == "lambda must be numeric"
    assert node_class.VALIDATE_INPUTS({"input": "trees.tre", "lambda": -0.1}) == "lambda must be between 0 and 10"
    assert node_class.VALIDATE_INPUTS({"input": "trees.tre", "lambda": 10.1}) == "lambda must be between 0 and 10"
    assert node_class.VALIDATE_INPUTS({"input": "trees.tre"}) is True


def test_phyml_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["phyml"]

    assert node_info["display_name"] == "PhyML"
    assert node_info["category"] == "phylogeny"
    assert node_info["description"] == "Infer maximum-likelihood phylogenies from PHYLIP alignments with PhyML."
    assert node_info["output"] == ["PHYLOGENY_TREE", "TXT", "TXT"]
    assert node_info["output_name"] == ["output_tree", "output_stats", "output_stdout"]
    assert node_info["required_executables"] == ["phyml"]
    assert node_info["required_conda_packages"] == ["phyml"]
    assert node_info["documentation_url"] == "https://doi.org/10.1093/sysbio/syq010"
    assert node_info["citation_dois"] == ["10.1093/sysbio/syq010"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/sysbio/syq010"]
    assert "Maximum-Likelihood Phylogenies" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "maximum likelihood" in node_info["search_aliases"]
    assert "PHYLIP" in node_info["search_aliases"]
    assert node_info["input"]["required"]["input"][0] == "FILE"
    assert node_info["input"]["optional"]["phylip_format"][1]["options"] == ["", "--sequential"]
    assert node_info["input"]["optional"]["type_of_seq"][1]["options"] == ["nt", "aa"]
    assert node_info["input"]["optional"]["nt_model"][1]["options"] == [
        "HKY85",
        "JC69",
        "K80",
        "F81",
        "F84",
        "TN93",
        "GTR",
    ]
    assert node_info["input"]["optional"]["aa_model"][1]["options"] == [
        "LG",
        "WAG",
        "JTT",
        "MtREV",
        "Dayhoff",
        "DCMut",
        "RtREV",
        "CpREV",
        "VT",
        "Blosum62",
        "MtMam",
        "MtArt",
        "HIVw",
        "HIVb",
    ]
    assert node_info["input"]["optional"]["branchSupport"][1]["default"] == "-4"
    assert node_info["input"]["optional"]["branchSupport"][1]["options"] == ["0", "1", "-1", "-2", "-4", "-5"]


def test_phyml_renders_default_nucleotide_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("phyml")

    assert node_class.render_command(
        {
            "input": "primate alignment.phy",
            "type_of_seq": "nt",
            "nt_model": "HKY85",
            "tstv": "e",
            "prop_invar": "0",
            "equi_freq": "m",
            "nbSubstCat": 4,
            "gamma": "e",
            "move": "NNI",
            "optimisationTopology": "tlr",
            "branchSupport": "-4",
            "numStartSeed": 1458308600,
            "output": "/work/phyml",
        }
    ) == (
        "ln -sf 'primate alignment.phy' 'primate alignment_phy' && "
        "phyml --input 'primate alignment_phy' --datatype nt --multiple 1 --bootstrap -4 "
        "--model HKY85 -t e -f m --pinv 0 --nclasses 4 --alpha e --search NNI -o tlr "
        "--r_seed 1458308600 --no_memory_check | tee /work/phyml/output_stdout.txt && "
        "cp 'primate alignment_phy_phyml_tree.txt' /work/phyml/output_tree.nwk && "
        "cp 'primate alignment_phy_phyml_stats.txt' /work/phyml/output_stats.txt"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "phyml" / "output_tree.nwk",
        tmp_path / "phyml" / "output_stats.txt",
        tmp_path / "phyml" / "output_stdout.txt",
    ]


def test_phyml_renders_protein_bootstrap_tree_command_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("phyml")

    assert node_class.render_command(
        {
            "input": "protein.phy",
            "phylip_format": "--sequential",
            "type_of_seq": "aa",
            "aa_model": "LG",
            "nb_data_set": 2,
            "branchSupport": "1",
            "replicate": 100,
            "prop_invar": "e",
            "equi_freq": "e",
            "nbSubstCat": 1,
            "move": "BEST",
            "optimisationTopology": "tl",
            "userInputTree": "starting tree.nhx",
            "output": "/work/phyml",
        }
    ) == (
        "ln -sf protein.phy protein_phy && ln -sf 'starting tree.nhx' 'starting tree_nhx' && "
        "phyml --input protein_phy --sequential --datatype aa --multiple 2 --bootstrap 100 "
        "--model LG -f e --pinv e --nclasses 1 --search BEST -o tl "
        "--inputtree 'starting tree_nhx' --no_memory_check | tee /work/phyml/output_stdout.txt && "
        "cp protein_phy_phyml_tree.txt /work/phyml/output_tree.nwk && "
        "cp protein_phy_phyml_stats.txt /work/phyml/output_stats.txt"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "phyml" / "output_tree.nwk",
        tmp_path / "phyml" / "output_stats.txt",
        tmp_path / "phyml" / "output_stdout.txt",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "input alignment is required"
    assert node_class.VALIDATE_INPUTS({"input": "alignment.phy", "phylip_format": "bad"}) == (
        "phylip_format must be one of: , --sequential"
    )
    assert node_class.VALIDATE_INPUTS({"input": "alignment.phy", "type_of_seq": "bad"}) == (
        "type_of_seq must be one of: nt, aa"
    )
    assert node_class.VALIDATE_INPUTS({"input": "alignment.phy", "type_of_seq": "nt", "nt_model": "LG"}) == (
        "nt_model must be one of: HKY85, JC69, K80, F81, F84, TN93, GTR"
    )
    assert node_class.VALIDATE_INPUTS({"input": "alignment.phy", "type_of_seq": "aa", "aa_model": "GTR"}) == (
        "aa_model must be one of: LG, WAG, JTT, MtREV, Dayhoff, DCMut, RtREV, CpREV, VT, Blosum62, MtMam, MtArt, HIVw, HIVb"
    )
    assert node_class.VALIDATE_INPUTS({"input": "alignment.phy", "nb_data_set": 0}) == "nb_data_set must be >= 1"
    assert node_class.VALIDATE_INPUTS({"input": "alignment.phy", "nbSubstCat": 0}) == "nbSubstCat must be >= 1"
    assert node_class.VALIDATE_INPUTS({"input": "alignment.phy", "branchSupport": "bad"}) == (
        "branchSupport must be one of: 0, 1, -1, -2, -4, -5"
    )
    assert node_class.VALIDATE_INPUTS({"input": "alignment.phy", "branchSupport": "1", "replicate": 0}) == (
        "replicate must be >= 1 when branchSupport is 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "alignment.phy", "move": "bad"}) == "move must be one of: NNI, SPR, BEST"
    assert node_class.VALIDATE_INPUTS({"input": "alignment.phy", "optimisationTopology": "bad"}) == (
        "optimisationTopology must be one of: tlr, tl, l, r, n"
    )
    assert node_class.VALIDATE_INPUTS({"input": "alignment.phy"}) is True
