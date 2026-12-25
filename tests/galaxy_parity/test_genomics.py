from __future__ import annotations

import asyncio
import shlex
from pathlib import Path

import pytest

from tests.galaxy_parity._helpers import _RecordingCommandContext, _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_bam_to_scidx_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["bam_to_scidx"]

    assert node_info["display_name"] == "Convert BAM to ScIdx"
    assert node_info["category"] == "chip_seq"
    assert node_info["description"] == "Convert BAM alignments to Strand-specific coordinate count ScIdx format."
    assert node_info["output"] == ["FILE"]
    assert node_info["output_name"] == ["output"]
    assert node_info["required_executables"] == ["java"]
    assert node_info["required_conda_packages"] == ["openjdk"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/bam_to_scidx"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/galaxyproject/tools-iuc/tree/main/tools/bam_to_scidx"]
    assert "Strand-specific coordinate count" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "ScIdx" in node_info["search_aliases"]
    assert node_info["input"]["required"]["input_bam"][0] == "BAM"
    assert node_info["input"]["required"]["bam_index"][0] == "BAI"
    assert node_info["input"]["optional"]["require_proper_mate_pairing"][1]["default"] == "1"
    assert node_info["input"]["optional"]["require_proper_mate_pairing"][1]["options"] == ["1", "0"]
    assert node_info["input"]["optional"]["read"][1]["options"] == ["0", "1", "2"]
    assert node_info["input"]["optional"]["jar_path"][1]["default"] == "BAMtoscIDX.jar"


def test_bam_to_scidx_renders_default_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("bam_to_scidx")
    inputs = {
        "input_bam": "aligned reads.bam",
        "bam_index": "aligned reads.bam.bai",
        "output": "/work/bam_to_scidx",
    }

    with pytest.raises(ValueError, match="needs the helper script BAMtoscIDX.jar"):
        node_class.render_command(inputs)
    jar = _galaxy_helper(tmp_path, "BAMtoscIDX.jar") / "BAMtoscIDX.jar"
    assert node_class.render_command({**inputs, "jar_path": str(jar)}) == (
        "ln -s 'aligned reads.bam' localbam.bam && "
        "ln -f -s 'aligned reads.bam.bai' localbam.bam.bai && "
        f"java -jar {shlex.quote(str(jar))} -b localbam.bam -i localbam.bam.bai -p 1 -r 0 "
        "-o /work/bam_to_scidx/output.scidx 1>/dev/null"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "bam_to_scidx" / "output.scidx"]


def test_bam_to_scidx_renders_insert_size_filters_and_custom_jar(tmp_path: Path) -> None:
    node_class = _node_class("bam_to_scidx")
    jar = _galaxy_helper(tmp_path, "BAMtoscIDX.jar") / "BAMtoscIDX.jar"

    assert node_class.render_command(
        {
            "input_bam": "input.bam",
            "bam_index": "input.bam.bai",
            "require_proper_mate_pairing": "0",
            "read": "2",
            "min_insert_size": 50,
            "max_insert_size": 500,
            "jar_path": str(jar),
            "output": "/work/bam_to_scidx",
        }
    ) == (
        "ln -s input.bam localbam.bam && ln -f -s input.bam.bai localbam.bam.bai && "
        f"java -jar {shlex.quote(str(jar))} -b localbam.bam -i localbam.bam.bai -p 0 -r 2 "
        "-m 50 -M 500 -o /work/bam_to_scidx/output.scidx 1>/dev/null"
    )


def test_bam_to_scidx_validates_required_inputs_modes_and_insert_sizes() -> None:
    node_class = _node_class("bam_to_scidx")

    assert node_class.VALIDATE_INPUTS({}) == "input_bam is required"
    assert node_class.VALIDATE_INPUTS({"input_bam": "input.bam"}) == "bam_index is required"
    assert node_class.VALIDATE_INPUTS({"input_bam": "input.bam", "bam_index": "input.bam.bai", "read": "bad"}) == (
        "read must be one of: 0, 1, 2"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_bam": "input.bam", "bam_index": "input.bam.bai", "require_proper_mate_pairing": "bad"}
    ) == "require_proper_mate_pairing must be one of: 1, 0"
    assert node_class.VALIDATE_INPUTS({"input_bam": "input.bam", "bam_index": "input.bam.bai", "min_insert_size": -1}) == (
        "min_insert_size must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_bam": "input.bam", "bam_index": "input.bam.bai", "min_insert_size": 500, "max_insert_size": 50}
    ) == "max_insert_size must be greater than or equal to min_insert_size"
    assert node_class.VALIDATE_INPUTS({"input_bam": "input.bam", "bam_index": "input.bam.bai"}) is True


def test_roary_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["roary"]

    assert node_info["display_name"] == "Roary"
    assert node_info["category"] == "pangenomics"
    assert node_info["description"] == (
        "Quickly generate prokaryotic pan-genome gene clusters and core gene alignments from GFF3 annotations."
    )
    assert node_info["output"] == [
        "TSV",
        "FASTA",
        "CSV",
        "FASTA",
        "FILE",
        "FILE",
        "FILE",
        "TSV",
        "TXT",
        "TXT",
        "FILE",
        "FILE",
        "TSV",
        "TXT",
        "TXT",
        "TXT",
        "TXT",
        "TXT",
        "FASTA",
    ]
    assert node_info["output_name"] == [
        "summary_statistics",
        "core_gene_alignment",
        "gene_presence_absence",
        "accessory_binary_genes",
        "accessory_binary_genes_newick",
        "accessory_graph",
        "accessory_header_embl",
        "accessory_table",
        "blast_identity_frequency",
        "clustered_proteins",
        "core_accessory_graph",
        "core_accessory_embl",
        "core_accessory_table",
        "gene_presence_absence_rtab",
        "number_of_conserved_genes",
        "number_of_genes_in_pan_genome",
        "number_of_new_genes",
        "number_of_unique_genes",
        "pan_genome_reference",
    ]
    assert node_info["required_executables"] == ["roary"]
    assert node_info["required_conda_packages"] == ["roary"]
    assert node_info["documentation_url"] == "https://doi.org/10.1093/bioinformatics/btv421"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btv421"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btv421"]
    assert "prokaryote pan genome analysis" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "pan genome" in node_info["search_aliases"]
    assert "core gene alignment" in node_info["search_aliases"]
    assert "Prokka GFF3" in node_info["search_aliases"]
    assert node_info["input"]["required"]["gffs"][0] == "GFF"
    assert node_info["input"]["required"]["gffs"][1]["multiple"] is True
    assert node_info["input"]["required"]["gffs"][1]["min_items"] == 2
    assert node_info["input"]["optional"]["gff_input_selector"][1]["default"] == "individual"
    assert node_info["input"]["optional"]["gff_input_selector"][1]["options"] == ["individual", "collection"]
    assert node_info["input"]["optional"]["percent_ident"][1]["default"] == 95
    assert node_info["input"]["optional"]["percent_ident"][1]["min"] == 1
    assert node_info["input"]["optional"]["percent_ident"][1]["max"] == 100
    assert node_info["input"]["optional"]["core_diff"][1]["default"] == 99.0
    assert node_info["input"]["optional"]["outputs"][1]["default"] == []
    assert node_info["input"]["optional"]["outputs"][1]["multiple"] is True
    assert node_info["input"]["optional"]["outputs"][1]["options"] == [
        "abg_nw",
        "abg_fa",
        "accgraph",
        "acchead_embl",
        "acctab",
        "blastfreq",
        "clust",
        "coreaccgraph",
        "coreaccembl",
        "coreacctab",
        "genepa_rtab",
        "numcons_rtab",
        "numpangene_rtab",
        "numnew_rtab",
        "numuniq_rtab",
        "pangenomeref",
    ]
    assert node_info["input"]["optional"]["trans_tab"][1]["default"] == 11
    assert node_info["input"]["optional"]["trans_tab"][1]["options"] == [1, 4, 11]


def test_roary_renders_default_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("roary")

    cmd = node_class.render_command(
        {
            "gffs": ["sample one.gff3", "sample-two.gff"],
            "percent_ident": 95,
            "core_diff": 99.0,
            "maxclust": 50000,
            "trans_tab": 11,
            "mcl": 1.5,
            "output": "/work/roary",
        }
    )

    assert cmd == (
        "cp 'sample one.gff3' sample_one.gff && cp sample-two.gff sample-two.gff && "
        "roary -f /work/roary/out -p ${GALAXY_SLOTS:-1} -e -z -n -i 95 -cd 99.0 "
        "-g 50000 -t 11 -iv 1.5 sample_one.gff sample-two.gff"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "roary" / "out" / "summary_statistics.txt",
        tmp_path / "roary" / "out" / "core_gene_alignment.aln",
        tmp_path / "roary" / "out" / "gene_presence_absence.csv",
    ]


def test_roary_renders_split_paralogs_and_optional_outputs(tmp_path: Path) -> None:
    node_class = _node_class("roary")

    cmd = node_class.render_command(
        {
            "gffs": ["isolate 1.gff3", "isolate.2.gff3"],
            "percent_ident": 90,
            "core_diff": 95.5,
            "maxclust": 1000,
            "split_para": True,
            "trans_tab": 4,
            "mcl": 2.0,
            "output": "/work/roary",
        }
    )

    assert cmd == (
        "cp 'isolate 1.gff3' isolate_1.gff && cp isolate.2.gff3 isolate_2.gff && "
        "roary -f /work/roary/out -p ${GALAXY_SLOTS:-1} -e -z -n -i 90 -cd 95.5 "
        "-g 1000 -s -t 4 -iv 2.0 isolate_1.gff isolate_2.gff"
    )
    assert node_class.PLAN_OUTPUTS(
        {"outputs": ["abg_fa", "abg_nw", "accgraph", "pangenomeref"]},
        tmp_path,
    ) == [
        tmp_path / "roary" / "out" / "summary_statistics.txt",
        tmp_path / "roary" / "out" / "core_gene_alignment.aln",
        tmp_path / "roary" / "out" / "gene_presence_absence.csv",
        tmp_path / "roary" / "out" / "accessory_binary_genes.fa",
        tmp_path / "roary" / "out" / "accessory_binary_genes.fa.newick",
        tmp_path / "roary" / "out" / "accessory_graph.dot",
        tmp_path / "roary" / "out" / "pan_genome_reference.fa",
    ]


def test_roary_validates_required_options_and_ranges() -> None:
    node_class = _node_class("roary")

    assert node_class.VALIDATE_INPUTS({}) == "at least two gffs are required"
    assert node_class.VALIDATE_INPUTS({"gffs": ["one.gff3"]}) == "at least two gffs are required"
    assert node_class.VALIDATE_INPUTS({"gffs": ["one.gff3", "two.gff3"], "gff_input_selector": "bad"}) == (
        "gff_input_selector must be one of: individual, collection"
    )
    assert node_class.VALIDATE_INPUTS({"gffs": ["one.gff3", "two.gff3"], "outputs": ["bad"]}) == (
        "outputs contains unsupported values: bad"
    )
    assert node_class.VALIDATE_INPUTS({"gffs": ["one.gff3", "two.gff3"], "percent_ident": 0}) == (
        "percent_ident must be between 1 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"gffs": ["one.gff3", "two.gff3"], "core_diff": 101}) == (
        "core_diff must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"gffs": ["one.gff3", "two.gff3"], "maxclust": 0}) == (
        "maxclust must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"gffs": ["one.gff3", "two.gff3"], "trans_tab": 2}) == (
        "trans_tab must be one of: 1, 4, 11"
    )
    assert node_class.VALIDATE_INPUTS({"gffs": ["one.gff3", "two.gff3"], "mcl": 0}) == "mcl must be > 0"
    assert node_class.VALIDATE_INPUTS({"gffs": ["one.gff3", "two.gff3"]}) is True


def test_red_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["red"]

    assert node_info["display_name"] == "Red"
    assert node_info["category"] == "genomics"
    assert node_info["description"].startswith("Detect and mask repeats")
    assert node_info["output"] == ["FASTA", "BED"]
    assert node_info["output_name"] == ["masked", "bed"]
    assert node_info["required_executables"] == ["Red"]
    assert node_info["required_conda_packages"] == ["red"]
    assert node_info["documentation_url"] == "https://github.com/BioinformaticsToolsmith/Red"
    assert node_info["citation_dois"] == ["10.1186/s12859-015-0654-5"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1186/s12859-015-0654-5"]
    assert "detecting repeats de-novo" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "repeat masking" in node_info["search_aliases"]


def test_red_renders_repeat_masking_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("red")

    assert node_class.render_command(
        {
            "input": "draft genome.fa",
            "threads": 8,
            "output": "/work/red",
        }
    ) == (
        "mkdir -p /work/red/input /work/red/output && "
        "ln -s 'draft genome.fa' /work/red/input/genome.fa && "
        "Red -gnm /work/red/input/ -msk /work/red/output/ -rpt /work/red/output/ -frm 2 "
        "-cor ${GALAXY_SLOTS:-8}"
    )
    assert node_class.render_command(
        {
            "input": "genome.fa",
            "output": "/work/red",
        }
    ).endswith("-cor ${GALAXY_SLOTS:-1}")
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "red" / "output" / "genome.msk",
        tmp_path / "red" / "output" / "genome.bed",
    ]
    assert node_class.VALIDATE_INPUTS({"input": ""}) == "genome FASTA is required"
    assert node_class.VALIDATE_INPUTS({"input": "genome.fa", "threads": 0}) == "threads must be >= 1"
    assert node_class.VALIDATE_INPUTS({"input": "genome.fa", "threads": 1}) is True


def test_mash_dist_renders_distance_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("mash_dist")

    assert node_class.render_command(
        {
            "reference": "ref.msh",
            "query": "query.msh",
            "table_output": True,
            "threads": 6,
            "pvalue": 0.05,
            "distance": 0.25,
            "output": "/work/mash_dist",
        }
    ) == [
        "mash",
        "dist",
        "-t",
        "-p",
        "6",
        "-v",
        "0.05",
        "-d",
        "0.25",
        "ref.msh",
        "query.msh",
        ">",
        "/work/mash_dist/distances.tsv",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "mash_dist" / "distances.tsv"]


def test_mash_sketch_renders_reads_and_assembly_commands(tmp_path: Path) -> None:
    node_class = _node_class("mash_sketch")
    info = shared_builtin_registry().object_info()["mash_sketch"]

    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["sketch"]
    assert node_class.render_command(
        {
            "reads_assembly_selector": "reads",
            "reads_input_selector": "single",
            "reads": "reads.fastq.gz",
            "minimum_kmer_copies": 10,
            "target_coverage": 30,
            "genome_size": 5000000,
            "sketch_size": 5000,
            "kmer_size": 21,
            "prob_threshold": 0.01,
            "output": "/work/mash_sketch",
        }
    ) == (
        "ln -sf reads.fastq.gz reads.fastq.gz && "
        "mash sketch -s 5000 -k 21 -w 0.01 -m 10 -r -c 30 -g 5000000 "
        "reads.fastq.gz -o /work/mash_sketch/sketch"
    )
    assert node_class.render_command(
        {
            "reads_assembly_selector": "assembly",
            "assembly": "contigs.fasta",
            "individual_sequences": True,
            "threads": 8,
            "sketch_size": 1000,
            "kmer_size": 17,
            "prob_threshold": 0.1,
            "output": "/work/mash_sketch",
        }
    ) == (
        "ln -sf contigs.fasta contigs.fasta && "
        "mash sketch -s 1000 -k 17 -w 0.1 -p 8 -i contigs.fasta -o /work/mash_sketch/sketch"
    )
    assert node_class.render_command(
        {
            "reads_assembly_selector": "reads",
            "reads_input_selector": "paired",
            "reads_1": "L1 R1.fastq.gz",
            "reads_2": "L1 R2.fastq.gz",
            "minimum_kmer_copies": 2,
            "output": "/work/mash_sketch",
        }
    ) == (
        "cat 'L1 R1.fastq.gz' 'L1 R2.fastq.gz' > L1_R1.fastq.gz && "
        "mash sketch -s 1000 -k 21 -w 0.01 -m 2 -r L1_R1.fastq.gz -o /work/mash_sketch/sketch"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "mash_sketch" / "sketch.msh"]


def test_mash_paste_renders_merge_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("mash_paste")
    info = shared_builtin_registry().object_info()["mash_paste"]

    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["sketch"]
    assert node_class.render_command(
        {
            "msh_files": ["alpha sketch.msh", "beta.msh"],
            "output": "/work/mash_paste",
        }
    ) == (
        "ln -sf 'alpha sketch.msh' 1_alpha_sketch.msh && "
        "ln -sf beta.msh 2_beta.msh && "
        "mash paste /work/mash_paste/sketch 1_alpha_sketch.msh 2_beta.msh"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "mash_paste" / "sketch.msh"]


def test_mash_screen_renders_single_and_paired_commands_and_output(tmp_path: Path) -> None:
    node_class = _node_class("mash_screen")
    info = shared_builtin_registry().object_info()["mash_screen"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["screen"]
    assert "10.1186/s13059-019-1841-x" in info["citation_dois"]
    assert "10.1186/s13059-016-0997-x" in info["citation_dois"]
    assert node_class.render_command(
        {
            "queries": "Ref Seq.msh",
            "pool_input_selector": "single",
            "pool": "reads.fastq.gz",
            "winner_takes_all": True,
            "minimum_identity_to_report": 0.8,
            "maximum_p_value_to_report": 0.05,
            "output": "/work/mash_screen",
        }
    ) == (
        "ln -sf 'Ref Seq.msh' queries.msh && "
        "mash screen -w -i 0.8 -v 0.05 queries.msh reads.fastq.gz > /work/mash_screen/screen.tsv"
    )
    assert node_class.render_command(
        {
            "queries": "refs.msh",
            "pool_input_selector": "paired",
            "pool_1": "R1.fastq.gz",
            "pool_2": "R2.fastq.gz",
            "winner_takes_all": False,
            "output": "/work/mash_screen",
        }
    ) == (
        "ln -sf refs.msh queries.msh && "
        "mash screen -i 0.0 -v 1.0 queries.msh R1.fastq.gz R2.fastq.gz > /work/mash_screen/screen.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "mash_screen" / "screen.tsv"]


def test_mashmap_exposes_galaxy_metadata_inputs_outputs_and_verified_dois() -> None:
    node_info = shared_builtin_registry().object_info()["mashmap"]

    assert node_info["display_name"] == "MashMap"
    assert node_info["category"] == "genomics"
    assert node_info["description"] == (
        "Compute fast approximate local alignment boundaries between query and reference DNA sequences."
    )
    assert node_info["output"] == ["PAF"]
    assert node_info["output_name"] == ["mashout"]
    assert node_info["required_executables"] == ["mashmap"]
    assert node_info["required_conda_packages"] == ["mashmap"]
    assert node_info["documentation_url"] == "https://github.com/marbl/MashMap"
    assert node_info["citation_dois"] == [
        "10.1093/bioinformatics/btad512",
        "10.1093/bioinformatics/bty597",
        "10.1007/978-3-319-56970-3_5",
    ]
    assert "10.1093/bioinformatics/bts573" not in node_info["citation_dois"]
    assert node_info["citation_urls"] == [
        "https://doi.org/10.1093/bioinformatics/btad512",
        "https://doi.org/10.1093/bioinformatics/bty597",
        "https://doi.org/10.1007/978-3-319-56970-3_5",
    ]
    assert "fast approximate algorithm" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "local alignment boundaries" in node_info["search_aliases"]
    assert node_info["input"]["required"]["query"] == (
        "FASTA_LIST",
        {"multiple": True, "description": "One or more query FASTA or FASTQ sequences"},
    )
    assert node_info["input"]["required"]["reflist"] == (
        "FASTA_LIST",
        {"multiple": True, "description": "One or more reference FASTA or FASTQ sequences"},
    )
    assert node_info["input"]["optional"]["perc_identity"][1]["default"] == 85.0
    assert node_info["input"]["optional"]["seqLength"][1]["default"] == 5000
    assert node_info["input"]["optional"]["sketchSize"][1]["default"] == 0
    assert node_info["input"]["optional"]["filter_mode"][1]["options"] == ["map", "one-to-one", "none"]
    assert node_info["input"]["optional"]["dense"][1]["default"] is True
    assert node_info["input"]["optional"]["reportPercentage"][1]["default"] is False
    assert node_info["input"]["optional"]["noMerge"][1]["default"] is False
    assert node_info["input"]["optional"]["noHgFilter"][1]["default"] is False


def test_mashmap_renders_single_and_multi_input_commands_and_output(tmp_path: Path) -> None:
    node_class = _node_class("mashmap")

    assert node_class.render_command(
        {
            "query": ["query.fasta"],
            "reflist": ["ref.fasta"],
            "perc_identity": 85.0,
            "seqLength": 5000,
            "sketchSize": 0,
            "dense": True,
            "filter_mode": "map",
            "output": "/work/mashmap",
        }
    ) == (
        "mashmap --threads ${GALAXY_SLOTS:-1} --perc_identity 85.0 --segLength 5000 "
        "--filter_mode map --dense -r ref.fasta -q query.fasta -o /work/mashmap/mashmap.out"
    )

    assert node_class.render_command(
        {
            "query": ["q1.fa", "q two.fa"],
            "reflist": ["r1.fa", "ref two.fa"],
            "perc_identity": 92.5,
            "seqLength": 10000,
            "sketchSize": 30000,
            "dense": False,
            "reportPercentage": True,
            "noMerge": True,
            "noHgFilter": True,
            "kmerThreshold": 0.0,
            "kmerComplexity": 0.7,
            "filter_mode": "one-to-one",
            "output": "/work/mashmap",
        }
    ) == (
        "printf '%s\\n' r1.fa 'ref two.fa' > /work/mashmap/reflist && "
        "printf '%s\\n' q1.fa 'q two.fa' > /work/mashmap/query && "
        "mashmap --threads ${GALAXY_SLOTS:-1} --perc_identity 92.5 --segLength 10000 "
        "--filter_mode one-to-one --reportPercentage --noMerge --noHgFilter "
        "--kmerThreshold 0.0 --kmerComplexity 0.7 -J 30000 "
        "--rl /work/mashmap/reflist --ql /work/mashmap/query -o /work/mashmap/mashmap.out"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "mashmap" / "mashmap.out"]


def test_mashmap_run_writes_list_files_for_multi_inputs(tmp_path: Path) -> None:
    class _MashMapContext(_RecordingCommandContext):
        async def run_command(self, cmd: str, **_: object) -> dict[str, object]:
            self.commands.append(cmd)
            words = shlex.split(cmd)
            Path(words[words.index("-o") + 1]).write_text("q1\t4\t0\t4\t+\tr1\n", encoding="utf-8")
            return {"returncode": 0, "stdout": "", "stderr": ""}

    node_class = _node_class("mashmap")
    context = _MashMapContext(tmp_path / "mashmap")

    result = asyncio.run(
        node_class().run(
            query=["q1.fa", "q two.fa"],
            reflist=["r1.fa", "ref two.fa"],
            context=context,
            output_dir=tmp_path,
        )
    )

    assert result == (str(tmp_path / "mashmap" / "mashmap.out"),)
    assert (tmp_path / "mashmap" / "query").read_text(encoding="utf-8") == "q1.fa\nq two.fa\n"
    assert (tmp_path / "mashmap" / "reflist").read_text(encoding="utf-8") == "r1.fa\nref two.fa\n"
    assert context.commands


def test_mashmap_validates_required_inputs_ranges_and_modes() -> None:
    node_class = _node_class("mashmap")

    assert node_class.VALIDATE_INPUTS({}) == "At least one query sequence is required"
    assert node_class.VALIDATE_INPUTS({"query": ["query.fa"]}) == "At least one reference sequence is required"
    assert node_class.VALIDATE_INPUTS({"query": ["query.fa"], "reflist": ["ref.fa"], "perc_identity": -1}) == (
        "perc_identity -1 is not possible: MashMap needs a value from 50 to 100"
    )
    assert node_class.VALIDATE_INPUTS({"query": ["query.fa"], "reflist": ["ref.fa"], "seqLength": 0}) == (
        "seqLength 0 is too short: MashMap needs at least 100"
    )
    assert node_class.VALIDATE_INPUTS({"query": ["query.fa"], "reflist": ["ref.fa"], "sketchSize": -1}) == (
        "sketchSize must be at least 0"
    )
    assert node_class.VALIDATE_INPUTS({"query": ["query.fa"], "reflist": ["ref.fa"], "kmerThreshold": -0.1}) == (
        "kmerThreshold must be at least 0"
    )
    assert node_class.VALIDATE_INPUTS({"query": ["query.fa"], "reflist": ["ref.fa"], "kmerComplexity": 1.5}) == (
        "kmerComplexity must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"query": ["query.fa"], "reflist": ["ref.fa"], "filter_mode": "bad"}) == (
        "filter_mode must be one of: map, one-to-one, none"
    )
    assert node_class.VALIDATE_INPUTS({"query": ["query.fa"], "reflist": ["ref.fa"], "filter_mode": "none"}) is True


def test_fastani_renders_many_to_many_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("fastani")

    assert node_class.render_command(
        {
            "query": ["q1.fna", "q2.fna"],
            "reference": ["r1.fna", "r2.fna"],
            "threads": 12,
            "frag_len": 3000,
            "min_fraction": 0.2,
            "kmer": 16,
            "matrix": True,
            "visualize": True,
            "output": "/work/fastani",
        }
    ) == [
        "fastANI",
        "--ql",
        "/work/fastani/query.lst",
        "--rl",
        "/work/fastani/ref.lst",
        "-o",
        "/work/fastani/fastani.tsv",
        "-t",
        "12",
        "--fragLen",
        "3000",
        "--minFraction",
        "0.2",
        "-k",
        "16",
        "--matrix",
        "--visualize",
    ]

    assert node_class.PLAN_OUTPUTS({"matrix": True, "visualize": True}, tmp_path) == [
        tmp_path / "fastani" / "fastani.tsv",
        tmp_path / "fastani" / "fastani.tsv.matrix",
        tmp_path / "fastani" / "fastani.tsv.visual",
    ]


def test_fastani_run_writes_many_to_many_list_files(tmp_path: Path) -> None:
    node_class = _node_class("fastani")
    context = _RecordingCommandContext(tmp_path / "fastani")

    result = asyncio.run(
        node_class().run(
            query=["q1.fna", "q2.fna"],
            reference=["r1.fna", "r2.fna"],
            threads=2,
            matrix=True,
            context=context,
            output_dir=tmp_path,
        )
    )

    assert result == {
        "outputs": {
            "ani_table": str(tmp_path / "fastani" / "fastani.tsv"),
            "ani_matrix": str(tmp_path / "fastani" / "fastani.tsv.matrix"),
        }
    }
    assert (tmp_path / "fastani" / "query.lst").read_text(encoding="utf-8") == "q1.fna\nq2.fna\n"
    assert (tmp_path / "fastani" / "ref.lst").read_text(encoding="utf-8") == "r1.fna\nr2.fna\n"
    assert context.commands


def test_fastani_run_writes_single_file_lists_for_planned_outputs(tmp_path: Path) -> None:
    node_class = _node_class("fastani")
    context = _RecordingCommandContext(tmp_path / "fastani")

    result = asyncio.run(
        node_class().run(
            query="q1.fna",
            reference="r1.fna",
            threads=2,
            context=context,
            output_dir=tmp_path,
        )
    )

    assert result == {"outputs": {"ani_table": str(tmp_path / "fastani" / "fastani.tsv")}}
    assert (tmp_path / "fastani" / "query.lst").read_text(encoding="utf-8") == "q1.fna\n"
    assert (tmp_path / "fastani" / "ref.lst").read_text(encoding="utf-8") == "r1.fna\n"


def test_fastani_sends_each_planned_file_to_its_own_output(tmp_path: Path) -> None:
    node_class = _node_class("fastani")
    assert node_class.CACHE_VERSION == "1.3-ports"
    # The step's own folder, not a made-up absolute path: PLAN_OUTPUTS makes it.
    base = tmp_path / "fastani"

    assert node_class.MAP_PLANNED_OUTPUTS(
        node_class.PLAN_OUTPUTS({"visualize": True}, base.parent)
    ) == {
        "ani_table": str(base / "fastani.tsv"),
        "visual_mappings": str(base / "fastani.tsv.visual"),
    }
    assert node_class.VALIDATE_INPUTS({"query": ["a.fna"], "reference": ["b.fna"], "visualize": True}) is True
    assert "one query and one reference" in node_class.VALIDATE_INPUTS(
        {"query": ["a.fna", "c.fna"], "reference": ["b.fna"], "visualize": True}
    )


def test_chromeister_renders_pairwise_genome_comparison_command_outputs(tmp_path: Path) -> None:
    node_class = _node_class("chromeister")
    info = shared_builtin_registry().object_info()["chromeister"]

    assert info["output"] == ["TXT", "IMAGE", "CSV", "TXT", "IMAGE", "TXT"]
    assert info["output_name"] == ["matrix", "dotplot_png", "metainfo_csv", "events_txt", "events_png", "score"]
    assert "10.1038/s41598-019-46773-w" in info["citation_dois"]
    assert node_class.render_command(
        {
            "query": "query genome.fa",
            "db": "reference genome.fa",
            "dimension": 500,
            "kmer": 16,
            "diffuse": 3,
            "grid": False,
            "pngevents": True,
            "output": "/work/chromeister",
        }
    ) == [
        "ln",
        "-s",
        "query genome.fa",
        "/work/chromeister/query_genome.fa",
        "&&",
        "ln",
        "-s",
        "reference genome.fa",
        "/work/chromeister/reference_genome.fa",
        "&&",
        "CHROMEISTER",
        "-query",
        "/work/chromeister/query_genome.fa",
        "-db",
        "/work/chromeister/reference_genome.fa",
        "-dimension",
        "500",
        "-kmer",
        "16",
        "-diffuse",
        "3",
        "-out",
        "/work/chromeister/query_genome.fa-reference_genome.fa.mat",
        "&&",
        "compute_score-nogrid.R",
        "/work/chromeister/query_genome.fa-reference_genome.fa.mat",
        "500",
        ">",
        "/work/chromeister/comparison_score.txt",
        "&&",
        "detect_events.py",
        "/work/chromeister/query_genome.fa-reference_genome.fa.mat.raw.txt",
        "png",
        "&&",
        "mv",
        "/work/chromeister/query_genome.fa-reference_genome.fa.mat.events.png",
        "/work/chromeister/events.png",
        "&&",
        "mv",
        "/work/chromeister/query_genome.fa-reference_genome.fa.mat",
        "/work/chromeister/comparison_matrix.txt",
        "&&",
        "mv",
        "/work/chromeister/query_genome.fa-reference_genome.fa.mat.filt.png",
        "/work/chromeister/dotplot.png",
        "&&",
        "mv",
        "/work/chromeister/query_genome.fa-reference_genome.fa.mat.events.txt",
        "/work/chromeister/events.txt",
        "&&",
        "mv",
        "/work/chromeister/query_genome.fa-reference_genome.fa.mat.csv",
        "/work/chromeister/comparison_metainfo.csv",
    ]

    assert node_class.PLAN_OUTPUTS({"pngevents": True}, tmp_path) == [
        tmp_path / "chromeister" / "comparison_matrix.txt",
        tmp_path / "chromeister" / "dotplot.png",
        tmp_path / "chromeister" / "comparison_metainfo.csv",
        tmp_path / "chromeister" / "events.txt",
        tmp_path / "chromeister" / "events.png",
        tmp_path / "chromeister" / "comparison_score.txt",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "chromeister" / "comparison_matrix.txt",
        tmp_path / "chromeister" / "dotplot.png",
        tmp_path / "chromeister" / "comparison_metainfo.csv",
        tmp_path / "chromeister" / "events.txt",
        tmp_path / "chromeister" / "comparison_score.txt",
    ]


def test_bigwig_outlier_bed_renders_conditional_bed_and_table_outputs(tmp_path: Path) -> None:
    node_class = _node_class("bigwig_outlier_bed")
    info = shared_builtin_registry().object_info()["bigwig_outlier_bed"]

    assert info["output"] == ["BED", "BED", "BED", "BED", "TXT"]
    assert info["output_name"] == ["high_low_bed", "high_bed", "low_bed", "zero_bed", "contig_statistics"]
    assert "10.1093/bioinformatics/btae350" in info["citation_dois"]
    with pytest.raises(ValueError, match="needs the helper script bigwig_outlier_bed.py"):
        node_class.render_command({"bigwig": ["a.bw"], "script": "bigwig_outlier_bed.py", "output": "/work/bigwig_outlier_bed"})
    helper = _galaxy_helper(tmp_path, "bigwig_outlier_bed.py") / "bigwig_outlier_bed.py"
    assert node_class.render_command(
        {
            "bigwig": ["coverage A.bw", "coverage B.bw"],
            "bigwiglabels": ["sample A", "sample B"],
            "outbeds": "outlohi",
            "tableout": "create",
            "minwin": 25,
            "qhi": 0.95,
            "qlo": 0.05,
            "script": str(helper),
            "output": "/work/bigwig_outlier_bed",
        }
    ) == [
        "python",
        str(helper),
        "--bigwig",
        "coverage A.bw",
        "coverage B.bw",
        "--bigwiglabels",
        "sample A",
        "sample B",
        "--outbeds",
        "outlohi",
        "--bedouthi",
        "/work/bigwig_outlier_bed/high_regions.bed",
        "--bedoutlo",
        "/work/bigwig_outlier_bed/low_regions.bed",
        "--minwin",
        "25",
        "--qhi",
        "0.95",
        "--qlo",
        "0.05",
        "--tableoutfile",
        "/work/bigwig_outlier_bed/contig_statistics.txt",
    ]

    assert node_class.PLAN_OUTPUTS({"outbeds": "outlohi", "tableout": "create"}, tmp_path) == [
        tmp_path / "bigwig_outlier_bed" / "high_regions.bed",
        tmp_path / "bigwig_outlier_bed" / "low_regions.bed",
        tmp_path / "bigwig_outlier_bed" / "contig_statistics.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"outbeds": "outtab", "tableout": "donotmake"}, tmp_path) == [
        tmp_path / "bigwig_outlier_bed" / "contig_statistics.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"outbeds": "outzero", "tableout": "donotmake"}, tmp_path) == [
        tmp_path / "bigwig_outlier_bed" / "zero_regions.bed",
    ]


def test_bedops_sort_bed_exposes_citation_and_dependency_metadata() -> None:
    node_info = shared_builtin_registry().object_info()["bedops_sort_bed"]

    assert node_info["display_name"] == "BEDOPS Sort BED"
    assert node_info["category"] == "genomics"
    assert node_info["description"].startswith("Sort one or more BED files")
    assert node_info["output"] == ["BED"]
    assert node_info["output_name"] == ["sorted_bed"]
    assert node_info["required_executables"] == ["sort-bed"]
    assert node_info["required_conda_packages"] == ["bedops"]
    assert node_info["documentation_url"] == "https://bedops.readthedocs.io/en/latest/content/reference/file-management/sorting/sort-bed.html"
    assert "10.1093/bioinformatics/bts277" in node_info["citation_dois"]
    assert "https://doi.org/10.1093/bioinformatics/bts277" in node_info["citation_urls"]
    assert "BEDOPS: high-performance genomic feature operations" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "sort-bed" in node_info["search_aliases"]


def test_bedops_sort_bed_renders_sort_unique_and_duplicate_commands(tmp_path: Path) -> None:
    node_class = _node_class("bedops_sort_bed")

    assert node_class.render_command(
        {
            "inputs": ["sample.bed"],
            "memory_mb": 2048,
            "tmpdir": "/scratch/job",
            "output": "/work/bedops_sort_bed",
        }
    ) == [
        "sort-bed",
        "--max-mem",
        "2048M",
        "--tmpdir",
        "/scratch/job",
        "sample.bed",
    ]

    assert node_class.render_command(
        {
            "inputs": ["a.bed", "b.bed"],
            "unique": True,
            "memory_mb": 1024,
            "output": "/work/bedops_sort_bed",
        }
    ) == [
        "sort-bed",
        "--max-mem",
        "1024M",
        "--tmpdir",
        ".",
        "--unique",
        "a.bed",
        "b.bed",
    ]

    assert node_class.render_command(
        {
            "inputs": ["a.bed", "b.bed"],
            "duplicates": True,
            "memory_mb": 512,
            "output": "/work/bedops_sort_bed",
        }
    ) == [
        "sort-bed",
        "--max-mem",
        "512M",
        "--tmpdir",
        ".",
        "--duplicates",
        "a.bed",
        "b.bed",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "bedops_sort_bed" / "sorted.bed"]


def test_bedops_sort_bed_validates_inputs_and_filter_modes() -> None:
    node_class = _node_class("bedops_sort_bed")

    assert node_class.VALIDATE_INPUTS({"inputs": [], "memory_mb": 1024}) == "at least one BED input is required"
    assert (
        node_class.VALIDATE_INPUTS({"inputs": ["sample.bed"], "unique": True, "duplicates": True})
        == "unique and duplicates modes are mutually exclusive"
    )


def test_bedops_sort_bed_galaxy_id_exposes_existing_metadata() -> None:
    node_info = shared_builtin_registry().object_info()

    canonical_info = node_info["bedops_sort_bed"]
    galaxy_info = node_info["bedops-sort-bed"]

    assert galaxy_info["display_name"] == "BEDOPS sort-bed"
    assert galaxy_info["category"] == canonical_info["category"]
    assert galaxy_info["description"] == canonical_info["description"]
    assert galaxy_info["output"] == canonical_info["output"]
    assert galaxy_info["output_name"] == canonical_info["output_name"]
    assert galaxy_info["required_executables"] == canonical_info["required_executables"]
    assert galaxy_info["required_conda_packages"] == canonical_info["required_conda_packages"]
    assert galaxy_info["documentation_url"] == canonical_info["documentation_url"]
    assert galaxy_info["citation_dois"] == canonical_info["citation_dois"]
    assert galaxy_info["citation_urls"] == canonical_info["citation_urls"]
    assert galaxy_info["citation_text"] == canonical_info["citation_text"]
    assert "bedops-sort-bed" in galaxy_info["search_aliases"]


def test_bedops_sort_bed_galaxy_id_uses_hyphenated_output_path(tmp_path: Path) -> None:
    node_class = _node_class("bedops-sort-bed")

    assert node_class.render_command(
        {
            "inputs": ["sample.bed"],
            "memory_mb": 2048,
            "tmpdir": "/scratch/job",
            "output": "/work/bedops-sort-bed",
        }
    ) == [
        "sort-bed",
        "--max-mem",
        "2048M",
        "--tmpdir",
        "/scratch/job",
        "sample.bed",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "bedops-sort-bed" / "sorted.bed"]


def test_bedops_sort_bed_galaxy_id_inherits_validation() -> None:
    node_class = _node_class("bedops-sort-bed")

    assert node_class.VALIDATE_INPUTS({"inputs": [], "memory_mb": 1024}) == "at least one BED input is required"
    assert (
        node_class.VALIDATE_INPUTS({"inputs": ["sample.bed"], "unique": True, "duplicates": True})
        == "unique and duplicates modes are mutually exclusive"
    )
