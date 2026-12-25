from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

import pytest

from bionodulo.execution.posix_shell import posix_shell_program
from bionodulo.nodes.command_node import _shell_join
from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_aegean_canongff3_exposes_galaxy_metadata_without_citation_doi() -> None:
    info = shared_builtin_registry().object_info()["aegean_canongff3"]

    assert info["display_name"] == "AEGeAn CanonGFF3"
    assert info["category"] == "annotation"
    assert info["description"] == "Clean GFF3 annotations so they contain canonical protein-coding gene features."
    assert info["input"]["required"]["gff3file"][0] == "GFF3_LIST"
    assert info["input"]["required"]["gff3file"][1]["multiple"] is True
    assert info["input"]["optional"]["infer"][1]["default"] is False
    assert info["input"]["optional"]["source"][1]["default"] == ""
    assert info["output"] == ["GFF3"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["canon-gff3"]
    assert info["required_conda_packages"] == ["aegean"]
    assert info["documentation_url"] == "https://github.com/BrendelGroup/AEGeAn"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/BrendelGroup/AEGeAn"]
    assert "AEGeAn genome annotation toolkit" in info["citation_text"]
    assert "canonical protein-coding genes" in info["search_aliases"]


def test_aegean_canongff3_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("aegean_canongff3")

    assert node_class.render_command(
        {
            "gff3file": ["TAIR10_GFF3_genes.gff3", "extra genes.gff3"],
            "infer": True,
            "source": "test_source",
            "output": "/work/aegean_canongff3",
        }
    ) == (
        "canon-gff3 TAIR10_GFF3_genes.gff3 'extra genes.gff3' --infer "
        "-s test_source -o /work/aegean_canongff3/canonical.gff3"
    )

    assert node_class.render_command(
        {"gff3file": "genes.gff3", "source": "", "output": "/work/aegean_canongff3"}
    ) == "canon-gff3 genes.gff3 -o /work/aegean_canongff3/canonical.gff3"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "aegean_canongff3" / "canonical.gff3",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "at least one GFF3 input file is required"
    assert node_class.VALIDATE_INPUTS({"gff3file": []}) == "at least one GFF3 input file is required"
    assert node_class.VALIDATE_INPUTS({"gff3file": "genes.gff3", "source": "bad source"}) == (
        "source may only contain letters, numbers, and underscores"
    )
    assert node_class.VALIDATE_INPUTS({"gff3file": "genes.gff3", "source": "TAIR10"}) is True


def test_aegean_gaeval_exposes_galaxy_metadata_without_citation_doi() -> None:
    info = shared_builtin_registry().object_info()["aegean_gaeval"]

    assert info["display_name"] == "AEGeAn GAEVAL"
    assert info["category"] == "annotation"
    assert info["description"] == "Compute gene model coverage and integrity scores from transcript alignments."
    assert info["input"]["required"]["alignmentgff3"][0] == "GFF3"
    assert info["input"]["required"]["genesgff3"][0] == "GFF3"
    assert info["input"]["optional"]["alpha"][1]["default"] == 0.6
    assert info["input"]["optional"]["beta"][1]["default"] == 0.3
    assert info["input"]["optional"]["gamma"][1]["default"] == 0.05
    assert info["input"]["optional"]["epsilon"][1]["default"] == 0.05
    assert info["input"]["optional"]["expcds"][1]["default"] == 400
    assert info["input"]["optional"]["exp5putr"][1]["default"] == 200
    assert info["input"]["optional"]["exp3putr"][1]["default"] == 100
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["gaeval"]
    assert info["required_conda_packages"] == ["aegean"]
    assert info["documentation_url"] == "https://github.com/BrendelGroup/AEGeAn"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/BrendelGroup/AEGeAn"]
    assert "AEGeAn genome annotation toolkit" in info["citation_text"]
    assert "gene model integrity" in info["search_aliases"]


def test_aegean_gaeval_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("aegean_gaeval")

    assert node_class.render_command(
        {
            "alignmentgff3": "TAIR10_GFF3_alignment.gff3",
            "genesgff3": "TAIR10_GFF3_genes.gff3",
            "alpha": 0.5,
            "beta": 0.4,
            "gamma": 0.05,
            "epsilon": 0.05,
            "expcds": 20,
            "exp5putr": 150,
            "exp3putr": 120,
            "output": "/work/aegean_gaeval",
        }
    ) == (
        "gaeval TAIR10_GFF3_alignment.gff3 TAIR10_GFF3_genes.gff3 "
        "-a 0.5 -b 0.4 -g 0.05 -e 0.05 -c 20 -5 150 -3 120 > /work/aegean_gaeval/gaeval.tsv"
    )

    assert node_class.render_command(
        {
            "alignmentgff3": "alignment support.gff3",
            "genesgff3": "genes.gff3",
            "output": "/work/aegean_gaeval",
        }
    ) == (
        "gaeval 'alignment support.gff3' genes.gff3 "
        "-a 0.6 -b 0.3 -g 0.05 -e 0.05 -c 400 -5 200 -3 100 > /work/aegean_gaeval/gaeval.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "aegean_gaeval" / "gaeval.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "alignmentgff3 is required"
    assert node_class.VALIDATE_INPUTS({"alignmentgff3": "align.gff3"}) == "genesgff3 is required"
    assert node_class.VALIDATE_INPUTS(
        {"alignmentgff3": "align.gff3", "genesgff3": "genes.gff3", "alpha": 1.2}
    ) == "alpha must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS(
        {"alignmentgff3": "align.gff3", "genesgff3": "genes.gff3", "expcds": 1500}
    ) is True
    assert node_class.VALIDATE_INPUTS(
        {"alignmentgff3": "align.gff3", "genesgff3": "genes.gff3", "exp5putr": -1}
    ) == "exp5putr must be 0 or more"
    assert node_class.VALIDATE_INPUTS({"alignmentgff3": "align.gff3", "genesgff3": "genes.gff3"}) is True


def test_aegean_locuspocus_exposes_galaxy_metadata_with_iloci_doi() -> None:
    info = shared_builtin_registry().object_info()["aegean_locuspocus"]

    assert info["display_name"] == "AEGeAn LocusPocus"
    assert info["category"] == "annotation"
    assert info["description"] == "Calculate interval locus coordinates from GFF3 gene annotations."
    assert info["input"]["required"]["genesgff3"][0] == "GFF3"
    assert info["input"]["optional"]["delta"][1]["default"] == 500
    assert info["input"]["optional"]["mode"][1]["options"] == ["", "--skipends", "--endsonly"]
    assert info["input"]["optional"]["skipiloci"][1]["default"] is False
    assert info["input"]["optional"]["refine"][1]["options"] == ["", "--refine"]
    assert info["input"]["optional"]["cds"][1]["default"] is False
    assert info["input"]["optional"]["minoverlap"][1]["default"] == 1
    assert info["input"]["optional"]["filter"][1]["default"] == "gene"
    assert info["input"]["optional"]["outputfiles"][1]["options"] == ["ilens", "genemap", "transmap"]
    assert info["input"]["optional"]["outputfiles"][1]["multiple"] is True
    assert info["output"] == ["GFF3", "TSV", "TSV", "TSV"]
    assert info["output_name"] == ["output", "output_ilens", "output_genemap", "output_transmap"]
    assert info["required_executables"] == ["locuspocus"]
    assert info["required_conda_packages"] == ["aegean"]
    assert info["citation_dois"] == ["10.1093/nargab/lqac013"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/nargab/lqac013"]
    assert "interval locus" in info["citation_text"].lower()
    assert "iLoci" in info["search_aliases"]


def test_aegean_locuspocus_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("aegean_locuspocus")

    assert node_class.render_command(
        {
            "genesgff3": "TAIR10_GFF3_genes.gff3",
            "delta": 400,
            "mode": "--skipends",
            "skipiloci": True,
            "refine": "--refine",
            "cds": True,
            "minoverlap": 5,
            "filter": "gene,intron",
            "parent": "mRNA:gene",
            "pseudo": True,
            "outputfiles": ["ilens", "genemap", "transmap"],
            "namefmt": "test%lu",
            "retainids": True,
            "output": "/work/aegean_locuspocus",
        }
    ) == (
        "locuspocus TAIR10_GFF3_genes.gff3 -l 400 --skipends --skipiiloci --refine --cds -m 5 -f gene,intron "
        "-p mRNA:gene --pseudo --ilens /work/aegean_locuspocus/ilens.tsv "
        "--genemap /work/aegean_locuspocus/genemap.tsv --transmap /work/aegean_locuspocus/transmap.tsv "
        "-n test%lu --retainids -o /work/aegean_locuspocus/loci.gff3"
    )

    assert node_class.render_command(
        {"genesgff3": "genes with spaces.gff3", "output": "/work/aegean_locuspocus"}
    ) == (
        "locuspocus 'genes with spaces.gff3' -l 500 -m 1 -f gene "
        "-o /work/aegean_locuspocus/loci.gff3"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "aegean_locuspocus" / "loci.gff3",
    ]
    assert node_class.PLAN_OUTPUTS({"outputfiles": ["ilens", "genemap"]}, tmp_path) == [
        tmp_path / "aegean_locuspocus" / "loci.gff3",
        tmp_path / "aegean_locuspocus" / "ilens.tsv",
        tmp_path / "aegean_locuspocus" / "genemap.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "genesgff3 is required"
    assert node_class.VALIDATE_INPUTS({"genesgff3": "genes.gff3", "delta": -1}) == (
        "delta must be between 0 and 1000"
    )
    assert node_class.VALIDATE_INPUTS({"genesgff3": "genes.gff3", "mode": "--middle"}) == (
        "mode must be one of: , --skipends, --endsonly"
    )
    assert node_class.VALIDATE_INPUTS({"genesgff3": "genes.gff3", "refine": "yes"}) == (
        "refine must be one of: , --refine"
    )
    assert node_class.VALIDATE_INPUTS({"genesgff3": "genes.gff3", "minoverlap": 0}) == (
        "minoverlap must be between 1 and 20"
    )
    assert node_class.VALIDATE_INPUTS({"genesgff3": "genes.gff3", "outputfiles": ["ilens", "bad"]}) == (
        "outputfiles contains unsupported values: bad"
    )
    assert node_class.VALIDATE_INPUTS({"genesgff3": "genes.gff3"}) is True


def test_aegean_parseval_exposes_galaxy_metadata_with_doi() -> None:
    info = shared_builtin_registry().object_info()["aegean_parseval"]

    assert info["display_name"] == "AEGeAn ParsEval"
    assert info["category"] == "annotation"
    assert info["description"] == "Compare two GFF3 gene annotation sets for the same sequence."
    assert info["input"]["required"]["referencegff3"][0] == "GFF3"
    assert info["input"]["required"]["predictiongff3"][0] == "GFF3"
    assert info["input"]["optional"]["delta"][1]["default"] == 0
    assert info["input"]["optional"]["maxtrans"][1]["default"] == 32
    assert info["input"]["optional"]["output_type"][1]["options"] == ["text", "html"]
    assert info["input"]["optional"]["refrlabel"][1]["default"] == ""
    assert info["input"]["optional"]["predlabel"][1]["default"] == ""
    assert info["output"] == ["TXT", "HTML_REPORT"]
    assert info["output_name"] == ["output_txt", "output_html"]
    assert info["required_executables"] == ["parseval"]
    assert info["required_conda_packages"] == ["aegean"]
    assert info["citation_dois"] == ["10.1186/1471-2105-13-187"]
    assert info["citation_urls"] == ["https://doi.org/10.1186/1471-2105-13-187"]
    assert "ParsEval" in info["citation_text"]
    assert "gene annotation comparison" in info["search_aliases"]


def test_aegean_parseval_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("aegean_parseval")

    assert node_class.render_command(
        {
            "referencegff3": "TAIR9_GFF3_genes.gff3",
            "predictiongff3": "TAIR10_GFF3_genes.gff3",
            "delta": 5,
            "maxtrans": 20,
            "output_type": "text",
            "refrlabel": "example_ref_label",
            "predlabel": "example_pred_label",
            "output": "/work/aegean_parseval",
        }
    ) == (
        "parseval TAIR9_GFF3_genes.gff3 TAIR10_GFF3_genes.gff3 --delta 5 --maxtrans 20 -w "
        "--refrlabel example_ref_label --predlabel example_pred_label -f text -o /work/aegean_parseval/parseval.txt"
    )

    assert node_class.render_command(
        {
            "referencegff3": "reference genes.gff3",
            "predictiongff3": "prediction.gff3",
            "output_type": "html",
            "output": "/work/aegean_parseval",
        }
    ) == (
        "mkdir -p /work/aegean_parseval/parseval_html.files && "
        "parseval 'reference genes.gff3' prediction.gff3 --delta 0 --maxtrans 32 -w "
        "-f html -o /work/aegean_parseval/parseval_html.files && "
        "echo '</div> </body> </html>' >> /work/aegean_parseval/parseval_html.files/index.html"
    )

    assert node_class.PLAN_OUTPUTS({"output_type": "text"}, tmp_path) == [
        tmp_path / "aegean_parseval" / "parseval.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"output_type": "html"}, tmp_path) == [
        tmp_path / "aegean_parseval" / "parseval_html.files" / "index.html",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "referencegff3 is required"
    assert node_class.VALIDATE_INPUTS({"referencegff3": "ref.gff3"}) == "predictiongff3 is required"
    assert node_class.VALIDATE_INPUTS(
        {"referencegff3": "ref.gff3", "predictiongff3": "pred.gff3", "delta": 21}
    ) == "delta must be between 0 and 20"
    assert node_class.VALIDATE_INPUTS(
        {"referencegff3": "ref.gff3", "predictiongff3": "pred.gff3", "maxtrans": -1}
    ) == "maxtrans must be between 0 and 2147483647"
    assert node_class.VALIDATE_INPUTS(
        {"referencegff3": "ref.gff3", "predictiongff3": "pred.gff3", "output_type": "pdf"}
    ) == "output_type must be one of: text, html"
    assert node_class.VALIDATE_INPUTS({"referencegff3": "ref.gff3", "predictiongff3": "pred.gff3"}) is True


def test_augustus_exposes_galaxy_metadata_inputs_outputs_and_dois() -> None:
    info = shared_builtin_registry().object_info()["augustus"]

    assert info["display_name"] == "Augustus"
    assert info["category"] == "annotation"
    assert info["description"] == "Predict genes in prokaryotic and eukaryotic genomes with AUGUSTUS."
    assert info["input"]["required"]["input_genome"][0] == "FASTA"
    assert info["input"]["required"]["model_mode"][1]["default"] == "builtin"
    assert info["input"]["required"]["model_mode"][1]["options"] == ["builtin", "history"]
    assert info["input"]["optional"]["organism"][1]["default"] == "human"
    assert "fly" in info["input"]["optional"]["organism"][1]["options"]
    assert "generic" in info["input"]["optional"]["organism"][1]["options"]
    assert info["input"]["optional"]["custom_model"][0] == "FILE"
    assert info["input"]["optional"]["strand"][1]["options"] == ["both", "forward", "backward"]
    assert info["input"]["optional"]["genemodel"][1]["options"] == [
        "complete",
        "partial",
        "intronless",
        "atleastone",
        "exactlyone",
    ]
    assert info["input"]["optional"]["outputs"][1]["default"] == ["cds"]
    assert info["input"]["optional"]["outputs"][1]["multiple"] is True
    assert info["input"]["optional"]["output_format"][1]["options"] == ["gtf", "gff3"]
    assert info["output"] == ["GTF", "FASTA", "FASTA"]
    assert info["output_name"] == ["output", "protein_output", "codingseq_output"]
    assert info["required_executables"] == ["augustus", "python"]
    assert info["required_conda_packages"] == ["augustus"]
    assert info["documentation_url"] == "https://bioinf.uni-greifswald.de/augustus/"
    assert info["citation_dois"] == [
        "10.1093/bioinformatics/btg1080",
        "10.1093/bioinformatics/btr010",
        "10.1093/bioinformatics/btn013",
    ]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/bioinformatics/btg1080",
        "https://doi.org/10.1093/bioinformatics/btr010",
        "https://doi.org/10.1093/bioinformatics/btn013",
    ]
    assert "AUGUSTUS" in info["citation_text"]
    assert "ab initio gene prediction" in info["search_aliases"]


def test_augustus_renders_builtin_history_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("augustus")
    helper = _galaxy_helper(tmp_path, "extract_features.py") / "extract_features.py"
    quoted = shlex.quote(str(helper))
    with_features = {
        "input_genome": "human_augustus.fa",
        "model_mode": "builtin",
        "organism": "human",
        "utr": True,
        "softmasking": False,
        "strand": "both",
        "genemodel": "complete",
        "outputs": ["protein", "codingseq", "introns", "start", "stop", "cds"],
        "output_format": "gff3",
        "output": "/work/augustus",
    }

    with pytest.raises(ValueError, match="needs the helper script extract_features.py"):
        node_class.render_command(with_features)
    assert node_class.render_command({**with_features, "extract_features_path": str(helper)}) == (
        "set -o pipefail && augustus --strand=both --noInFrameStop=false --gff3=on --uniqueGeneId=true "
        "--protein=on --codingseq=on --introns=on --start=on --stop=on --cds=on "
        "--singlestrand=false human_augustus.fa --UTR=on --genemodel=complete --softmasking=0 "
        f"--species=human | tee /work/augustus/augustus.gff3 | python {quoted} "
        "--protein /work/augustus/protein.fasta --codingseq /work/augustus/codingseq.fasta"
    )
    assert node_class.PLAN_OUTPUTS({"output_format": "gff3"}, tmp_path) == [tmp_path / "augustus" / "augustus.gff3"]
    assert node_class.PLAN_OUTPUTS({"output_format": "gff3", "outputs": ["protein", "codingseq"]}, tmp_path) == [
        tmp_path / "augustus" / "augustus.gff3",
        tmp_path / "augustus" / "protein.fasta",
        tmp_path / "augustus" / "codingseq.fasta",
    ]

    assert node_class.render_command(
        {
            "input_genome": "chr2R truncated.fa",
            "model_mode": "builtin",
            "organism": "fly",
            "hintsfile": "hints adjusted.gff",
            "extrinsiccfg": "extrinsic.cfg",
            "range_start": 7000,
            "range_stop": 9000,
            "outputs": [],
            "output_format": "gtf",
            "noInFrameStop": True,
            "singlestrand": True,
            "strand": "backward",
            "output": "/work/augustus",
        }
    ) == (
        "set -o pipefail && augustus --strand=backward --noInFrameStop=true --gff3=off --uniqueGeneId=true "
        "--protein=off --codingseq=off --introns=off --start=off --stop=off --cds=off "
        "--singlestrand=true 'chr2R truncated.fa' --UTR=off --genemodel=partial --softmasking=1 "
        "'--hintsfile=hints adjusted.gff' --extrinsicCfgFile=extrinsic.cfg "
        "--predictionStart=7000 --predictionEnd=9000 --species=fly | tee /work/augustus/augustus.gtf"
    )
    assert node_class.PLAN_OUTPUTS({"outputs": [], "output_format": "gtf"}, tmp_path) == [
        tmp_path / "augustus" / "augustus.gtf",
    ]

    assert node_class.render_command(
        {
            "input_genome": "genome.fa",
            "model_mode": "history",
            "custom_model": "trained model.tar.gz",
            "outputs": ["codingseq"],
            "extract_features_path": str(helper),
            "output": "/work/augustus",
        }
    ) == (
        "cp -r $(dirname $(command -v augustus))/../config/ augustus_dir/ && "
        "mkdir -p augustus_dir/species/ && "
        "tar -C augustus_dir/species/ -xzvf 'trained model.tar.gz' > /dev/null && "
        "export AUGUSTUS_CONFIG_PATH=./augustus_dir/ && "
        "set -o pipefail && augustus --strand=both --noInFrameStop=false --gff3=off --uniqueGeneId=true "
        "--protein=off --codingseq=on --introns=off --start=off --stop=off --cds=off "
        "--singlestrand=false genome.fa --UTR=off --genemodel=partial --softmasking=1 "
        f"--species=local | tee /work/augustus/augustus.gtf | python {quoted} "
        "--codingseq /work/augustus/codingseq.fasta"
    )
    assert node_class.PLAN_OUTPUTS({"outputs": ["codingseq"]}, tmp_path) == [
        tmp_path / "augustus" / "augustus.gtf",
        tmp_path / "augustus" / "codingseq.fasta",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input_genome is required"
    assert node_class.VALIDATE_INPUTS({"input_genome": "genome.fa", "model_mode": "history"}) == (
        "custom_model is required when model_mode is history"
    )
    assert node_class.VALIDATE_INPUTS({"input_genome": "genome.fa", "model_mode": "bad"}) == (
        "model_mode must be one of: builtin, history"
    )
    assert node_class.VALIDATE_INPUTS({"input_genome": "genome.fa", "strand": "reverse"}) == (
        "strand must be one of: both, forward, backward"
    )
    assert node_class.VALIDATE_INPUTS({"input_genome": "genome.fa", "genemodel": "bad"}) == (
        "genemodel must be one of: complete, partial, intronless, atleastone, exactlyone"
    )
    assert node_class.VALIDATE_INPUTS({"input_genome": "genome.fa", "outputs": ["protein", "bad"]}) == (
        "outputs values must be one of: protein, codingseq, introns, start, stop, cds"
    )
    assert node_class.VALIDATE_INPUTS({"input_genome": "genome.fa", "hintsfile": "hints.gff"}) == (
        "extrinsiccfg is required when hintsfile is provided"
    )
    assert node_class.VALIDATE_INPUTS({"input_genome": "genome.fa", "range_start": 9000, "range_stop": 7000}) == (
        "range_stop must be greater than range_start"
    )
    assert node_class.VALIDATE_INPUTS({"input_genome": "genome.fa"}) is True


def test_augustus_training_exposes_galaxy_metadata_inputs_outputs_and_dois() -> None:
    info = shared_builtin_registry().object_info()["augustus_training"]

    assert info["display_name"] == "Train Augustus"
    assert info["category"] == "annotation"
    assert info["description"] == "Train an AUGUSTUS species model from genome sequence and MAKER gene annotations."
    assert info["input"]["required"]["genome"][0] == "FASTA"
    assert info["input"]["required"]["maker_gff"][0] == "GFF"
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["output_tar"]
    assert info["required_executables"] == ["augustus", "maker2zff", "zff2gff3.pl", "autoAugTrain.pl", "perl", "tar"]
    assert info["required_conda_packages"] == ["augustus", "maker"]
    assert info["documentation_url"] == "https://bioinf.uni-greifswald.de/augustus/"
    assert info["citation_dois"] == [
        "10.1093/bioinformatics/btg1080",
        "10.1093/bioinformatics/btr010",
        "10.1093/bioinformatics/btn013",
    ]
    assert "AUGUSTUS" in info["citation_text"]
    assert "Train Augustus" in info["search_aliases"]
    assert "MAKER" in info["search_aliases"]


def test_augustus_training_renders_command_output_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("augustus_training")

    assert node_class.render_command(
        {
            "genome": "genome assembly.fa",
            "maker_gff": "maker annotations.gff3",
            "output": "/work/augustus_training",
        }
    ) == (
        "cp -r $(dirname $(command -v augustus))/../config/ augustus_dir/ && "
        "export AUGUSTUS_CONFIG_PATH=$(pwd)/augustus_dir/ && "
        "maker2zff 'maker annotations.gff3' && "
        "zff2gff3.pl genome.ann | perl -plne 's/\\t(\\S+)$/\\t\\.\\t$1/' > genome.gff3 && "
        "autoAugTrain.pl --genome='genome assembly.fa' --species=local --trainingset=genome.gff3 -v && "
        "cd augustus_dir/species/ && tar cvfz /work/augustus_training/output_tar.augustus local"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "augustus_training" / "output_tar.augustus",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "genome is required"
    assert node_class.VALIDATE_INPUTS({"genome": "genome.fa"}) == "maker_gff is required"
    assert node_class.VALIDATE_INPUTS({"genome": "genome.fa", "maker_gff": "maker.gff3"}) is True


def test_hmmer_alimask_renders_mask_ranges_and_output(tmp_path: Path) -> None:
    node_class = _node_class("hmmer_alimask")
    info = shared_builtin_registry().object_info()["hmmer_alimask"]

    assert info["output"] == ["ALIGNMENT"]
    assert info["output_name"] == ["masked_alignment"]
    assert "10.1093/nar/gkr367" in info["citation_dois"]
    assert info["input"]["optional"]["symfrac"][1]["displayOptions"] == {
        "show": {"model_construction": ["fast"]},
    }
    assert info["input"]["optional"]["wid"][1]["displayOptions"] == {
        "show": {"relative_weighting": ["--wblosum"]},
    }
    assert node_class.render_command(
        {
            "msafile": "globins.sto",
            "range_type": "model",
            "ranges": ["10-20", "45-60"],
            "input_format": "--amino",
            "model_construction": "fast",
            "symfrac": 0.45,
            "fragthresh": 0.7,
            "relative_weighting": "--wblosum",
            "wid": 0.8,
            "seed": 4,
            "output": "/work/alimask",
        }
    ) == [
        "alimask",
        "--modelrange",
        "10-20,45-60",
        "--amino",
        "--fast",
        "--symfrac",
        "0.45",
        "--fragthresh",
        "0.7",
        "--wblosum",
        "--wid",
        "0.8",
        "--seed",
        "4",
        "globins.sto",
        "/work/alimask/masked.sto",
    ]

    assert node_class.render_command(
        {
            "msafile": "globins.sto",
            "range_type": "ali",
            "ranges": ["5-15"],
            "input_format": "--dna",
            "model_construction": "hand",
            "relative_weighting": "--wpb",
            "seed": 42,
            "output": "/work/alimask",
        }
    ) == [
        "alimask",
        "--alirange",
        "5-15",
        "--dna",
        "--hand",
        "--fragthresh",
        "0.5",
        "--wpb",
        "--seed",
        "42",
        "globins.sto",
        "/work/alimask/masked.sto",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "hmmer_alimask" / "masked.sto"]


def test_hmmer_hmmalign_renders_stockholm_alignment_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("hmmer_hmmalign")
    info = shared_builtin_registry().object_info()["hmmer_hmmalign"]

    assert info["output"] == ["ALIGNMENT"]
    assert info["output_name"] == ["alignment"]
    assert "10.1093/nar/gkr367" in info["citation_dois"]
    assert info["input"]["required"]["input_format_select"][1]["options"] == ["--amino", "--dna", "--rna"]
    assert node_class.render_command(
        {
            "seq": "globins45.fa",
            "hmmfile": "globins4.hmm",
            "trim": True,
            "input_format_select": "--amino",
            "output": "/work/hmmalign",
        }
    ) == [
        "hmmalign",
        "-o",
        "/work/hmmalign/alignment.sto",
        "--trim",
        "--amino",
        "--outformat",
        "stockholm",
        "globins4.hmm",
        "globins45.fa",
    ]

    assert node_class.render_command(
        {
            "seq": "reads.fasta",
            "hmmfile": "model.hmm",
            "trim": False,
            "input_format_select": "--rna",
            "output": "/work/hmmalign",
        }
    ) == [
        "hmmalign",
        "-o",
        "/work/hmmalign/alignment.sto",
        "--rna",
        "--outformat",
        "stockholm",
        "model.hmm",
        "reads.fasta",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "hmmer_hmmalign" / "alignment.sto"]


def test_hmmer_hmmbuild_renders_profile_build_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("hmmer_hmmbuild")
    info = shared_builtin_registry().object_info()["hmmer_hmmbuild"]

    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["hmm_profile"]
    assert "10.1093/nar/gkr367" in info["citation_dois"]
    assert info["input"]["optional"]["symfrac"][1]["displayOptions"] == {
        "show": {"model_construction": ["fast"]},
    }
    assert info["input"]["optional"]["wid"][1]["displayOptions"] == {
        "show": {"relative_weighting": ["--wblosum"]},
    }
    assert info["input"]["optional"]["esigma"][1]["displayOptions"] == {
        "show": {"effective_weighting": ["eent"]},
    }
    assert node_class.render_command(
        {
            "msafile": "globins4.sto",
            "hmmname": "globins",
            "input_format_select": "--amino",
            "model_construction": "fast",
            "symfrac": 0.6,
            "fragthresh": 0.4,
            "relative_weighting": "--wblosum",
            "wid": 0.7,
            "effective_weighting": "eent",
            "ere": 0.59,
            "esigma": 45,
            "prior": "--pnone",
            "single_sequence_scoring": "singlemx",
            "popen": 0.03,
            "pextend": 0.5,
            "eml": 220,
            "emn": 210,
            "evl": 230,
            "evn": 220,
            "efl": 120,
            "efn": 210,
            "eft": 0.05,
            "threads": 6,
            "seed": 4,
            "w_beta": 1e-7,
            "w_length": 450,
            "maxinsertlen": 25,
            "output": "/work/hmmbuild",
        }
    ) == [
        "hmmbuild",
        "-n",
        "globins",
        "--amino",
        "--fast",
        "--symfrac",
        "0.6",
        "--fragthresh",
        "0.4",
        "--wblosum",
        "--wid",
        "0.7",
        "--eent",
        "--ere",
        "0.59",
        "--esigma",
        "45",
        "--pnone",
        "--singlemx",
        "--popen",
        "0.03",
        "--pextend",
        "0.5",
        "--EmL",
        "220",
        "--EmN",
        "210",
        "--EvL",
        "230",
        "--EvN",
        "220",
        "--EfL",
        "120",
        "--EfN",
        "210",
        "--Eft",
        "0.05",
        "--cpu",
        "6",
        "--seed",
        "4",
        "--w_beta",
        "1e-07",
        "--w_length",
        "450",
        "--maxinsertlen",
        "25",
        "/work/hmmbuild/profile.hmm",
        "globins4.sto",
    ]

    assert node_class.render_command(
        {
            "msafile": "MADE1.sto",
            "input_format_select": "--dna",
            "model_construction": "hand",
            "relative_weighting": "--wpb",
            "effective_weighting": "enone",
            "prior": "",
            "single_sequence_scoring": "false",
            "threads": 1,
            "seed": 42,
            "output": "/work/hmmbuild",
        }
    ) == [
        "hmmbuild",
        "--dna",
        "--hand",
        "--fragthresh",
        "0.5",
        "--wpb",
        "--enone",
        "--EmL",
        "200",
        "--EmN",
        "200",
        "--EvL",
        "200",
        "--EvN",
        "200",
        "--EfL",
        "100",
        "--EfN",
        "200",
        "--Eft",
        "0.04",
        "--cpu",
        "1",
        "--seed",
        "42",
        "/work/hmmbuild/profile.hmm",
        "MADE1.sto",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "hmmer_hmmbuild" / "profile.hmm"]


def test_hmmer_hmmconvert_renders_conversion_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("hmmer_hmmconvert")
    info = shared_builtin_registry().object_info()["hmmer_hmmconvert"]

    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["converted_profile"]
    assert "10.1093/nar/gkr367" in info["citation_dois"]
    assert info["input"]["required"]["format"][1]["options"] == ["-a", "-2"]
    assert node_class.render_command(
        {
            "hmmfile": "globins4.hmm",
            "format": "-2",
            "output": "/work/hmmconvert",
        }
    ) == [
        "hmmconvert",
        "-2",
        "globins4.hmm",
    ]
    assert node_class.render_command(
        {
            "hmmfile": "legacy.hmm2",
            "format": "-a",
            "output": "/work/hmmconvert",
        }
    ) == [
        "hmmconvert",
        "-a",
        "legacy.hmm2",
    ]
    assert node_class.PLAN_OUTPUTS({"format": "-2"}, tmp_path) == [tmp_path / "hmmer_hmmconvert" / "converted.hmm2"]
    assert node_class.PLAN_OUTPUTS({"format": "-a"}, tmp_path) == [tmp_path / "hmmer_hmmconvert" / "converted.hmm3"]


def test_hmmer_hmmemit_renders_sampling_command_and_dynamic_output(tmp_path: Path) -> None:
    node_class = _node_class("hmmer_hmmemit")
    info = shared_builtin_registry().object_info()["hmmer_hmmemit"]

    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["emitted_sequences"]
    assert "10.1093/nar/gkr367" in info["citation_dois"]
    assert info["input"]["required"]["output_mode"][1]["options"] == ["fasta", "aln", "mrcs", "mrcsf", "sample"]
    assert info["input"]["optional"]["length"][1]["displayOptions"] == {
        "show": {"output_mode": ["sample"]},
    }
    assert node_class.render_command(
        {
            "hmmfile": "globins4.hmm",
            "output_mode": "fasta",
            "n_fasta": 3,
            "seed": 4,
            "output": "/work/hmmemit",
        }
    ) == [
        "hmmemit",
        "-o",
        "/work/hmmemit/emitted.fasta",
        "-N",
        "3",
        "--seed",
        "4",
        "globins4.hmm",
    ]

    assert node_class.render_command(
        {
            "hmmfile": "globins4.hmm",
            "output_mode": "aln",
            "n_alignment": 10,
            "seed": 4,
            "output": "/work/hmmemit",
        }
    ) == [
        "hmmemit",
        "-o",
        "/work/hmmemit/emitted.sto",
        "-N",
        "10",
        "-a",
        "--seed",
        "4",
        "globins4.hmm",
    ]

    assert node_class.render_command(
        {
            "hmmfile": "profile.hmm",
            "output_mode": "mrcsf",
            "minl": 0.75,
            "minu": 0.35,
            "seed": 42,
            "output": "/work/hmmemit",
        }
    ) == [
        "hmmemit",
        "-o",
        "/work/hmmemit/emitted.fasta",
        "--minl",
        "0.75",
        "--minu",
        "0.35",
        "-C",
        "--seed",
        "42",
        "profile.hmm",
    ]

    assert node_class.render_command(
        {
            "hmmfile": "profile.hmm",
            "output_mode": "sample",
            "n_sample": 2,
            "length": 600,
            "emission_profile": "--uniglocal",
            "seed": 7,
            "output": "/work/hmmemit",
        }
    ) == [
        "hmmemit",
        "-o",
        "/work/hmmemit/emitted.fasta",
        "-N",
        "2",
        "-p",
        "-L",
        "600",
        "--uniglocal",
        "--seed",
        "7",
        "profile.hmm",
    ]
    assert node_class.PLAN_OUTPUTS({"output_mode": "aln"}, tmp_path) == [tmp_path / "hmmer_hmmemit" / "emitted.sto"]
    assert node_class.PLAN_OUTPUTS({"output_mode": "mrcs"}, tmp_path) == [tmp_path / "hmmer_hmmemit" / "emitted.fasta"]


def test_hmmer_hmmfetch_renders_model_selection_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("hmmer_hmmfetch")
    info = shared_builtin_registry().object_info()["hmmer_hmmfetch"]

    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["selected_hmm_models"]
    assert "10.1093/nar/gkr367" in info["citation_dois"]
    assert info["input"]["required"]["hmmfile"][0] == "FILE"
    assert info["input"]["required"]["keyfile"][0] == "FILE"
    assert node_class.render_command(
        {
            "hmmfile": "pfam-a.hmm",
            "keyfile": "models.txt",
            "output": "/work/hmmfetch",
        }
    ) == [
        "hmmfetch",
        "-f",
        "-o",
        "/work/hmmfetch/selected.hmm",
        "pfam-a.hmm",
        "models.txt",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "hmmer_hmmfetch" / "selected.hmm"]


def test_hmmer_nodes_skip_blank_advanced_thresholds_from_default_params() -> None:
    node_class = _node_class("hmmer_hmmsearch")

    cmd = node_class.render_command(
        {
            "hmmfile": "profile.hmm",
            "seqdb": "proteins.fasta",
            "evalue": 10,
            "incE": "",
            "domE": "",
            "incdomE": "",
            "threads": 1,
            "output": "/work/hmmsearch",
        }
    )

    assert "--incE" not in cmd
    assert "--domE" not in cmd
    assert "--incdomE" not in cmd


def test_bioext_bam2msa_renders_indexed_bam_alignment_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("bioext_bam2msa")
    info = shared_builtin_registry().object_info()["bioext_bam2msa"]

    assert info["display_name"] == "Convert BAM"
    assert info["category"] == "alignment"
    assert info["output"] == ["FASTA"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["bam2msa"]
    assert info["required_conda_packages"] == ["python-bioext"]
    assert info["documentation_url"] == "https://github.com/veg/BioExt"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["http://hyphy.org/"]
    assert "HyPhy: Hypothesis Testing using Phylogenies" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "bam2msa" in info["search_aliases"]
    assert info["input"]["required"]["input"][0] == "BAM"
    assert info["input"]["optional"]["region_start"][1]["default"] == 0
    assert info["input"]["optional"]["region_end"][1]["default"] == 0

    assert node_class.render_command(
        {
            "input": "sample reads.bam",
            "bam_index": "sample reads.bam.bai",
            "region_start": 12,
            "region_end": 98,
            "output": "/work/bioext_bam2msa",
        }
    ) == (
        "ln -sf 'sample reads.bam' /work/bioext_bam2msa/input_bam && "
        "ln -sf 'sample reads.bam.bai' /work/bioext_bam2msa/input_bam.bai && "
        "bam2msa -r 12:98 /work/bioext_bam2msa/input_bam /work/bioext_bam2msa/output.fasta"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "bioext_bam2msa" / "output.fasta"]
    assert node_class.VALIDATE_INPUTS({}) == "input BAM file is required"
    assert node_class.VALIDATE_INPUTS({"input": "reads.bam", "region_start": 10}) == (
        "region_start and region_end must be provided together"
    )
    assert node_class.VALIDATE_INPUTS({"input": "reads.bam", "region_start": 20, "region_end": 10}) == (
        "region_end must be greater than or equal to region_start"
    )
    assert node_class.VALIDATE_INPUTS({"input": "reads.bam", "region_start": 0, "region_end": 0}) is True
    assert node_class.VALIDATE_INPUTS(
        {"input": "reads.bam", "bam_index": "reads.bam.bai", "region_start": 0, "region_end": 0}
    ) is True


def test_bioext_bealign_renders_alignment_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("bioext_bealign")
    info = shared_builtin_registry().object_info()["bioext_bealign"]

    assert info["display_name"] == "Align sequences"
    assert info["category"] == "alignment"
    assert info["output"] == ["BAM", "BAM", "FASTA", "FASTA"]
    assert info["output_name"] == ["output", "background", "saved_reference", "discarded_reads"]
    assert info["required_executables"] == ["bealign", "samtools", "gawk", "sed"]
    assert info["required_conda_packages"] == ["python-bioext", "gawk", "samtools"]
    assert info["documentation_url"] == "https://github.com/veg/BioExt"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["http://hyphy.org/"]
    assert "HyPhy: Hypothesis Testing using Phylogenies" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "bealign" in info["search_aliases"]
    assert info["input"]["required"]["input"][0] == "FASTA"
    assert info["input"]["optional"]["reference_type"][1]["options"] == ["preset", "dataset"]
    assert info["input"]["optional"]["alphabet"][1]["default"] == "codon"
    assert "HIV_BETWEEN_F" in info["input"]["optional"]["score_matrix"][1]["options"]

    assert node_class.render_command(
        {
            "input": "query reads.fa",
            "reference_type": "dataset",
            "reference": "reference genome.fa",
            "alphabet": "dna",
            "expected_identity": 0.85,
            "discard": True,
            "score_matrix": "DNA80",
            "reverse_complement": True,
            "keep_reference": True,
            "threads": 6,
            "output": "/work/bioext_bealign",
        }
    ) == (
        "set -o pipefail && "
        "cat 'query reads.fa' | gawk '{ if ($0 ~ \"^[^>]\") {a = gensub(/[^ACGTURYKMSWBDHVNacgturykmswbdhvn?-]/, \"\", \"g\"); } else {a=gensub(/[^>A-Za-z0-9_]/, \"_\", \"g\"); }; print a } ' | sed 's,_\\+,_,g' > /work/bioext_bealign/reads.fa && "
        "NCPU=${GALAXY_SLOTS:-6} bealign --reference 'reference genome.fa' --alphabet dna "
        "--expected-identity 0.85 --discard /work/bioext_bealign/discarded_reads.fasta "
        "--score-matrix DNA80 --reverse-complement --keep-reference --no-sort /work/bioext_bealign/reads.fa /work/bioext_bealign/bealign_out.bam && "
        "samtools sort -@${GALAXY_SLOTS:-6} -T ${TMPDIR:-.} -O bam -o /work/bioext_bealign/output.bam /work/bioext_bealign/bealign_out.bam"
    )
    assert node_class.PLAN_OUTPUTS(
        {
            "background_source": "history",
            "background_sequences": "background.fa",
            "save_reference": True,
            "discard": True,
        },
        tmp_path,
    ) == [
        tmp_path / "bioext_bealign" / "output.bam",
        tmp_path / "bioext_bealign" / "background.bam",
        tmp_path / "bioext_bealign" / "saved_reference.fasta",
        tmp_path / "bioext_bealign" / "discarded_reads.fasta",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "input FASTA reads are required"
    assert node_class.VALIDATE_INPUTS({"input": "query.fa", "reference_type": "dataset"}) == (
        "reference FASTA is required when reference_type is dataset"
    )
    assert node_class.VALIDATE_INPUTS({"input": "query.fa", "reference_type": "preset", "reference": "bad"}) == (
        "reference must be one of the BioExt preset references"
    )
    assert node_class.VALIDATE_INPUTS({"input": "query.fa", "reference_type": "dataset", "reference": "ref.fa", "alphabet": "rna"}) == (
        "alphabet must be one of: codon, dna, amino"
    )
    assert node_class.VALIDATE_INPUTS({"input": "query.fa", "reference_type": "dataset", "reference": "ref.fa"}) is True


def test_bioext_bealign_renders_preset_background_and_saved_reference_command(tmp_path: Path) -> None:
    node_class = _node_class("bioext_bealign")
    helper = _galaxy_helper(tmp_path, "copy_reference.py") / "copy_reference.py"
    with pytest.raises(ValueError, match="needs the helper script copy_reference.py"):
        node_class.render_command(
            {"input": "query.fa", "reference_type": "preset", "reference": "CoV2-nsp8", "save_reference": True}
        )
    assert node_class.render_command(
        {"input": "query.fa", "reference_type": "preset", "reference": "CoV2-nsp8", "output": "/work/bioext_bealign"}
    ).count("copy_reference") == 0

    assert node_class.render_command(
        {
            "input": "query.fa",
            "reference_type": "preset",
            "reference": "CoV2-nsp8",
            "background_source": "data_table",
            "background_sequences": "/data/bealign/CoV2-nsp8.fa",
            "score_matrix": "HIV_BETWEEN_F",
            "save_reference": True,
            "copy_reference_script": str(helper),
            "threads": 2,
            "output": "/work/bioext_bealign",
        }
    ) == (
        "set -o pipefail && "
        "cat query.fa | gawk '{ if ($0 ~ \"^[^>]\") {a = gensub(/[^ACGTURYKMSWBDHVNacgturykmswbdhvn?-]/, \"\", \"g\"); } else {a=gensub(/[^>A-Za-z0-9_]/, \"_\", \"g\"); }; print a } ' | sed 's,_\\+,_,g' > /work/bioext_bealign/reads.fa && "
        "NCPU=${GALAXY_SLOTS:-2} bealign --reference CoV2-nsp8 --alphabet codon "
        "--score-matrix HIV_BETWEEN_F --no-sort /work/bioext_bealign/reads.fa /work/bioext_bealign/bealign_out.bam && "
        "samtools sort -@${GALAXY_SLOTS:-2} -T ${TMPDIR:-.} -O bam -o /work/bioext_bealign/output.bam /work/bioext_bealign/bealign_out.bam && "
        "cat /data/bealign/CoV2-nsp8.fa | gawk '{ if ($0 ~ \"^[^>]\") {a = gensub(/[^ACGTURYKMSWBDHVNacgturykmswbdhvn?-]/, \"\", \"g\"); } else {a=gensub(/[^>A-Za-z0-9_]/, \"_\", \"g\"); }; print a } ' | sed 's,_\\+,_,g' > /work/bioext_bealign/background.fa && "
        "NCPU=${GALAXY_SLOTS:-2} bealign --reference CoV2-nsp8 --alphabet codon "
        "--keep-reference --score-matrix HIV_BETWEEN_F --no-sort /work/bioext_bealign/background.fa /work/bioext_bealign/bealign_background.bam && "
        "samtools sort -@${GALAXY_SLOTS:-2} -T ${TMPDIR:-.} -O bam -o /work/bioext_bealign/background.bam /work/bioext_bealign/bealign_background.bam && "
        f"python {shlex.quote(str(helper))} --reference CoV2-nsp8 --dataset /work/bioext_bealign/saved_reference.fasta"
    )


def test_bigscape_renders_network_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("bigscape")
    info = shared_builtin_registry().object_info()["bigscape"]

    assert info["output"] == ["HTML_REPORT", "DIRECTORY", "DIRECTORY", "DIRECTORY", "DIRECTORY", "TXT"]
    assert info["output_name"] == [
        "html",
        "network_annotations",
        "clan_tables",
        "clustering_tables",
        "network_files",
        "logfile",
    ]
    assert info["input"]["optional"]["mibig"][1]["options"] == ["", "--mibig", "--mibig21", "--mibig14", "--mibig13"]
    assert "10.1038/s41589-019-0400-9" in info["citation_dois"]
    assert node_class.render_command(
        {
            "inputdir": ["cluster one.gbk", "cluster two.gbk"],
            "element_identifiers": ["NC_001.region001", "NC 002/region002"],
            "pfam_dir": "Pfam-A.hmm",
            "mibig": "--mibig21",
            "label": "experiment A",
            "verbose": True,
            "log": True,
            "include_singletons": True,
            "domain_overlap_cutoff": 0.2,
            "min_big_size": 1000,
            "mix": True,
            "no_classify": True,
            "banned_classes": ["NRPS", "RiPPs"],
            "cutoffs": [0.3, 0.5],
            "clans_off": True,
            "clan_cutoff": [0.25, 0.65],
            "hybrids_off": True,
            "mode": "global",
            "anchorfile": "anchors.txt",
            "anchor_identifier": "custom_anchor.txt",
            "force_hmmscan": True,
            "output": "/work/bigscape",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/bigscape/result",
        "/work/bigscape/input",
        "/work/bigscape/pfam",
        "/work/bigscape/network_annotations",
        "/work/bigscape/clustering_tables",
        "/work/bigscape/network_files",
        "&&",
        "ln",
        "-s",
        "cluster one.gbk",
        "/work/bigscape/input/region.NC_001.region001.gbk",
        "&&",
        "ln",
        "-s",
        "cluster two.gbk",
        "/work/bigscape/input/region.NC_002_region002.gbk",
        "&&",
        "ln",
        "-s",
        "Pfam-A.hmm",
        "/work/bigscape/pfam/Pfam-A.hmm",
        "&&",
        "hmmpress",
        "/work/bigscape/pfam/Pfam-A.hmm",
        "&&",
        "ln",
        "-s",
        "anchors.txt",
        "/work/bigscape/custom_anchor.txt",
        "&&",
        "bigscape",
        "--inputdir",
        "/work/bigscape/input",
        "--mibig21",
        "--outputdir",
        "/work/bigscape/result",
        "--label",
        "experiment A",
        "--pfam_dir",
        "/work/bigscape/pfam",
        "--cores",
        "8",
        "--verbose",
        "--include_singletons",
        "--domain_overlap_cutoff",
        "0.2",
        "--min_bgc_size",
        "1000",
        "--mix",
        "--no_classify",
        "--banned_classes",
        "NRPS",
        "RiPPs",
        "--cutoffs",
        "0.3",
        "0.5",
        "--clans-off",
        "--clan_cutoff",
        "0.25",
        "0.65",
        "--hybrids-off",
        "--mode",
        "global",
        "--anchorfile",
        "/work/bigscape/custom_anchor.txt",
        "--force_hmmscan",
        ">",
        "/work/bigscape/log.txt",
        "&&",
        "cp",
        "/work/bigscape/result/index.html",
        "/work/bigscape/index.html",
        "&&",
        "cp",
        "-r",
        "/work/bigscape/result/html_content",
        "/work/bigscape",
        "&&",
        "find",
        "/work/bigscape/result/network_files",
        "-type",
        "f",
        "-name",
        "Network_Annotations_*.tsv",
        "-exec",
        "sh",
        "-c",
        'cp "$@" "$0"',
        "/work/bigscape/network_annotations",
        "{}",
        "+",
        "&&",
        "find",
        "/work/bigscape/result/network_files",
        "-type",
        "f",
        "-name",
        "*_clustering_*.tsv",
        "-exec",
        "sh",
        "-c",
        'cp "$@" "$0"',
        "/work/bigscape/clustering_tables",
        "{}",
        "+",
        "&&",
        "find",
        "/work/bigscape/result/network_files",
        "-type",
        "f",
        "-name",
        "*.network",
        "-exec",
        "sh",
        "-c",
        'cp "$@" "$0"',
        "/work/bigscape/network_files",
        "{}",
        "+",
        "&&",
        "test",
        "-f",
        "/work/bigscape/network_annotations/Network_Annotations_Full.tsv",
        "&&",
        "cp",
        "/work/bigscape/log.txt",
        "/work/bigscape/bigscape.log",
    ]

    assert node_class.PLAN_OUTPUTS({"log": True, "clans_off": False}, tmp_path) == [
        tmp_path / "bigscape" / "index.html",
        tmp_path / "bigscape" / "network_annotations",
        tmp_path / "bigscape" / "clan_tables",
        tmp_path / "bigscape" / "clustering_tables",
        tmp_path / "bigscape" / "network_files",
        tmp_path / "bigscape" / "bigscape.log",
    ]
    assert node_class.PLAN_OUTPUTS({"clans_off": True}, tmp_path) == [
        tmp_path / "bigscape" / "index.html",
        tmp_path / "bigscape" / "network_annotations",
        tmp_path / "bigscape" / "clustering_tables",
        tmp_path / "bigscape" / "network_files",
    ]
    assert node_class.VALIDATE_INPUTS({"pfam_dir": "Pfam-A.hmm"}) == "at least one GenBank BGC input is required"
    assert node_class.VALIDATE_INPUTS({"inputdir": ["cluster.gbk"]}) == "Pfam-A.hmm input is required"
    assert node_class.VALIDATE_INPUTS({"inputdir": ["cluster.gbk"], "pfam_dir": "Pfam-A.hmm", "domain_overlap_cutoff": 1.5}) == (
        "domain_overlap_cutoff must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"inputdir": ["cluster.gbk"], "pfam_dir": "Pfam-A.hmm", "cutoffs": [0.05]}) == (
        "cutoff values must be between 0.1 and 1.0"
    )
    assert node_class.VALIDATE_INPUTS({"inputdir": ["cluster.gbk"], "pfam_dir": "Pfam-A.hmm"}) is True


def test_bigscape_hands_on_every_table_and_network_of_the_run(tmp_path: Path) -> None:
    node_class = _node_class("bigscape")
    out = tmp_path / "step one"
    run = out / "result" / "network_files" / "2026-01-01_00-00-00_hybrids_glocal"
    (run / "NRPS").mkdir(parents=True)
    names = {
        "network_annotations": ["Network_Annotations_Full.tsv", "NRPS/Network_Annotations_NRPS.tsv"],
        "clan_tables": ["NRPS/NRPS_clans_0.30_0.70.tsv"],
        "clustering_tables": ["NRPS/NRPS_clustering_c0.30.tsv"],
        "network_files": ["NRPS/NRPS_c0.30.network"],
    }
    for name in sum(names.values(), []):
        (run / name).write_text(name, encoding="utf-8")
    command = node_class.render_command({"inputdir": [], "pfam_dir": "Pfam-A.hmm", "output": out.as_posix()})
    joined = _shell_join(command)
    collect = joined[joined.index("find ") :]
    for folder in names:
        (out / folder).mkdir()

    ran = subprocess.run([posix_shell_program(), "-c", collect], capture_output=True, text=True, timeout=60)

    assert ran.returncode == 0, ran.stderr
    for folder, files in names.items():
        assert sorted(path.name for path in (out / folder).iterdir()) == sorted(Path(name).name for name in files)


def test_bioext_bealign_asks_only_for_the_files_the_inputs_produce(tmp_path: Path) -> None:
    node_class = _node_class("bioext_bealign")
    inputs = {"input": "reads.fa", "discard": True}
    planned = node_class.PLAN_OUTPUTS(inputs, tmp_path)
    assert [path.name for path in planned] == ["output.bam", "background.bam", "saved_reference.fasta", "discarded_reads.fasta"]
    assert [path.name for path in node_class.REQUIRED_OUTPUT_PATHS(inputs, planned)] == ["output.bam"]
    everything = {"input": "reads.fa", "background_sequences": "b.fa", "save_reference": True, "discard": True}
    planned = node_class.PLAN_OUTPUTS(everything, tmp_path)
    assert [path.name for path in node_class.REQUIRED_OUTPUT_PATHS(everything, planned)] == [
        "output.bam",
        "background.bam",
        "saved_reference.fasta",
    ]


def test_bioext_bam2msa_links_the_index_only_when_one_is_given() -> None:
    node_class = _node_class("bioext_bam2msa")
    assert node_class.render_command({"input": "reads.bam", "output": "/work/bam2msa"}) == (
        "ln -sf reads.bam /work/bam2msa/input_bam && bam2msa /work/bam2msa/input_bam /work/bam2msa/output.fasta"
    )
    info = shared_builtin_registry().object_info()["bioext_bam2msa"]
    assert "base" in info["input"]["optional"]["region_start"][1]["description"]
    assert "BAM" in info["input"]["required"]["input"][1]["description"]
