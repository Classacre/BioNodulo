from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from bionodulo.nodes.types import file_extension_for
from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_bwameth_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["bwameth"]

    assert info["display_name"] == "bwameth"
    assert info["category"] == "alignment"
    assert info["description"] == "Align bisulfite-sequencing FASTQ reads to a genome with bwa-meth."
    assert info["output"] == ["BAM"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["bwameth.py", "samtools"]
    assert info["required_conda_packages"] == ["bwameth", "samtools"]
    assert info["documentation_url"] == "https://github.com/brentp/bwa-meth"
    assert info["citation_dois"] == ["10.48550/arXiv.1401.1129"]
    assert info["citation_urls"] == ["https://doi.org/10.48550/arXiv.1401.1129", "http://arxiv.org/abs/1401.1129"]
    assert "Fast and accurate alignment of long bisulfite-seq reads" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "BS-Seq alignment" in info["search_aliases"]
    assert info["input"]["optional"]["input_singles"][0] == "FASTQ"
    assert info["input"]["optional"]["reference_source"][1]["options"] == ["history", "indexed"]
    assert info["input"]["optional"]["single_or_paired_opts"][1]["options"] == ["single", "paired", "paired_collection"]
    assert info["input"]["optional"]["input_mate1"][0] == "FASTQ"
    assert info["input"]["optional"]["readGroup"][0] == "STRING"


def test_bwameth_renders_history_paired_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("bwameth")

    assert node_class.render_command(
        {
            "reference_source": "history",
            "reference": "ref.fa.gz",
            "single_or_paired_opts": "paired",
            "input_mate1": "t_R1.fastq.gz",
            "input_mate2": "t_R2.fastq.gz",
            "readGroup": "@RG\\tID:foo\\tSM:bar",
            "output": "/work/bwameth",
        }
    ) == (
        "mkdir -p /work/bwameth/index_dir && ln -sf ref.fa.gz /work/bwameth/index_dir/genome.fa && "
        "bwameth.py index /work/bwameth/index_dir/genome.fa && "
        "ln -sf t_R1.fastq.gz /work/bwameth/input_f.fastq.gz && "
        "ln -sf t_R2.fastq.gz /work/bwameth/input_r.fastq.gz && "
        "bwameth.py -t ${GALAXY_SLOTS:-4} --reference /work/bwameth/index_dir/genome.fa "
        "--read-group '@RG\\tID:foo\\tSM:bar' /work/bwameth/input_f.fastq.gz /work/bwameth/input_r.fastq.gz | "
        "samtools sort -l 0 -T ${TMPDIR:-.} -O bam | "
        "samtools view -O bam -@ ${GALAXY_SLOTS:-1} -o /work/bwameth/output.bam"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "bwameth" / "output.bam"]


def test_bwameth_renders_indexed_single_command_and_infers_extensions() -> None:
    node_class = _node_class("bwameth")

    assert node_class.render_command(
        {
            "reference_source": "indexed",
            "reference_path": "/indexes/hg38.fa",
            "single_or_paired_opts": "single",
            "input_singles": "sample.fastq.bz2",
            "output": "/work/bwameth",
        }
    ) == (
        "ln -sf sample.fastq.bz2 /work/bwameth/input_f.fastq.bz2 && "
        "bwameth.py -t ${GALAXY_SLOTS:-4} --reference /indexes/hg38.fa /work/bwameth/input_f.fastq.bz2 | "
        "samtools sort -l 0 -T ${TMPDIR:-.} -O bam | "
        "samtools view -O bam -@ ${GALAXY_SLOTS:-1} -o /work/bwameth/output.bam"
    )


def test_bwameth_validates_reference_and_fastq_modes() -> None:
    node_class = _node_class("bwameth")

    assert node_class.VALIDATE_INPUTS({}) == "reference is required for history reference_source"
    assert node_class.VALIDATE_INPUTS({"reference_source": "indexed"}) == (
        "reference_path is required for indexed reference_source"
    )
    assert node_class.VALIDATE_INPUTS({"reference": "ref.fa", "single_or_paired_opts": "bad"}) == (
        "single_or_paired_opts must be one of: single, paired, paired_collection"
    )
    assert node_class.VALIDATE_INPUTS({"reference": "ref.fa", "single_or_paired_opts": "single"}) == (
        "input_singles FASTQ is required for single-end mode"
    )
    assert node_class.VALIDATE_INPUTS(
        {"reference": "ref.fa", "single_or_paired_opts": "paired", "input_mate1": "r1.fq"}
    ) == "input_mate2 FASTQ is required for paired mode"
    assert node_class.VALIDATE_INPUTS(
        {
            "reference": "ref.fa",
            "single_or_paired_opts": "paired",
            "input_mate1": "r1.fq",
            "input_mate2": "r2.fq",
        }
    ) is True


def test_cawlign_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["cawlign"]

    assert node_info["display_name"] == "cawlign"
    assert node_info["category"] == "alignment"
    assert node_info["description"] == "Codon-aware pairwise alignment of FASTA sequences to a reference."
    assert node_info["input"]["required"]["fasta"][0] == "FASTA"
    assert node_info["input"]["optional"]["reference_source"][1]["default"] == "builtin"
    assert node_info["input"]["optional"]["reference_source"][1]["options"] == ["builtin", "history"]
    assert node_info["input"]["optional"]["reference_builtin"][1]["default"] == "HXB2_pol"
    assert "CoV2-S" in node_info["input"]["optional"]["reference_builtin"][1]["options"]
    assert node_info["input"]["optional"]["datatype"][1]["default"] == "codon"
    assert node_info["input"]["optional"]["datatype"][1]["options"] == ["codon", "nucleotide", "protein"]
    assert node_info["input"]["optional"]["scoring_matrix_source"][1]["default"] == "builtin"
    assert node_info["input"]["optional"]["scoring_matrix"][1]["default"] == "BLOSUM62"
    assert node_info["input"]["optional"]["scoring_matrix"][1]["options"] == ["BLOSUM62", "HIV_BETWEEN_F", "NUC4.4"]
    assert node_info["input"]["optional"]["local_alignment"][1]["options"] == ["trim", "global", "local"]
    assert node_info["input"]["optional"]["format"][1]["options"] == ["refmap", "refalign", "pairwise"]
    assert node_info["input"]["optional"]["reverse_complement"][1]["options"] == ["none", "silent", "annotated"]
    assert node_info["input"]["optional"]["affine_gap"][1]["default"] is False
    assert node_info["input"]["optional"]["write_reference"][1]["default"] is False
    assert node_info["output"] == ["FASTA"]
    assert node_info["output_name"] == ["output"]
    assert node_info["required_executables"] == ["cawlign"]
    assert node_info["required_conda_packages"] == ["cawlign"]
    assert node_info["documentation_url"] == "https://github.com/veg/cawlign"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/veg/cawlign"]
    assert "C++ port of bealign" in node_info["citation_text"]
    assert node_info["version"] == "0.1.15+galaxy0"
    assert "codon-aware alignment" in node_info["search_aliases"]
    assert "HXB2_pol" in node_info["search_aliases"]


def test_cawlign_renders_builtin_reference_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("cawlign")

    assert node_class.render_command({"fasta": "query.fa", "output": "/work/cawlign"}) == (
        "cawlign -r HXB2_pol -s BLOSUM62 -t codon -l trim -f refmap -R none query.fa > /work/cawlign/output.fasta"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "cawlign" / "output.fasta"]
    assert node_class.VALIDATE_INPUTS({}) == "fasta is required"
    assert node_class.VALIDATE_INPUTS({"fasta": "query.fa"}) is True


def test_cawlign_renders_history_reference_custom_matrix_flags_and_validates() -> None:
    node_class = _node_class("cawlign")

    assert node_class.render_command(
        {
            "fasta": "query sequences.fa",
            "reference_source": "history",
            "reference_history": "custom reference.fa",
            "datatype": "protein",
            "scoring_matrix_source": "history",
            "scoring_matrix": "protein matrix.tsv",
            "local_alignment": "local",
            "format": "pairwise",
            "reverse_complement": "annotated",
            "affine_gap": True,
            "write_reference": True,
            "output": "/work/cawlign",
        }
    ) == (
        "cawlign -r 'custom reference.fa' -s 'protein matrix.tsv' -t protein -l local -f pairwise "
        "-R annotated -a -I 'query sequences.fa' > /work/cawlign/output.fasta"
    )

    base = {"fasta": "query.fa"}
    assert node_class.VALIDATE_INPUTS({**base, "reference_source": "bad"}) == (
        "reference_source must be one of: builtin, history"
    )
    assert node_class.VALIDATE_INPUTS({**base, "reference_source": "history", "reference_history": ""}) == (
        "reference_history is required when reference_source is history"
    )
    assert node_class.VALIDATE_INPUTS({**base, "reference_source": "builtin", "reference_builtin": "bad"}) == (
        "reference_builtin must be one of the built-in cawlign references"
    )
    assert node_class.VALIDATE_INPUTS({**base, "datatype": "bad"}) == "datatype must be one of: codon, nucleotide, protein"
    assert node_class.VALIDATE_INPUTS({**base, "scoring_matrix_source": "bad"}) == (
        "scoring_matrix_source must be one of: builtin, history"
    )
    assert node_class.VALIDATE_INPUTS({**base, "datatype": "protein", "scoring_matrix_source": "builtin"}) == (
        "protein alignments require scoring_matrix_source history"
    )
    assert node_class.VALIDATE_INPUTS({**base, "datatype": "nucleotide", "scoring_matrix": "BLOSUM62"}) == (
        "scoring_matrix must be one of for nucleotide: NUC4.4"
    )
    assert node_class.VALIDATE_INPUTS({**base, "datatype": "codon", "scoring_matrix": "NUC4.4"}) == (
        "scoring_matrix must be one of for codon: BLOSUM62, HIV_BETWEEN_F"
    )
    assert node_class.VALIDATE_INPUTS({**base, "scoring_matrix_source": "history", "scoring_matrix": ""}) == (
        "scoring_matrix is required when scoring_matrix_source is history"
    )
    assert node_class.VALIDATE_INPUTS({**base, "local_alignment": "bad"}) == (
        "local_alignment must be one of: trim, global, local"
    )
    assert node_class.VALIDATE_INPUTS({**base, "format": "bad"}) == "format must be one of: refmap, refalign, pairwise"
    assert node_class.VALIDATE_INPUTS({**base, "reverse_complement": "bad"}) == (
        "reverse_complement must be one of: none, silent, annotated"
    )


def test_cawlign_takes_its_own_matrices_or_a_matrix_file() -> None:
    node_class = _node_class("cawlign")

    # The editor offers the names as the only choices while scoring_matrix_source is builtin, and a file field otherwise.
    spec = node_class.INPUT_TYPES()["optional"]["scoring_matrix"][1]
    assert spec["options_when"] == {"scoring_matrix_source": ["builtin"]}
    assert spec["options"] == ["BLOSUM62", "HIV_BETWEEN_F", "NUC4.4"]

    own = {"fasta": "query.fa", "scoring_matrix_source": "history", "scoring_matrix": "/data/own.mat", "output": "/work/cawlign"}
    assert node_class.VALIDATE_INPUTS(own) is True
    assert " -s /data/own.mat " in node_class.render_command(own)
    assert node_class.VALIDATE_INPUTS({**own, "scoring_matrix_source": "builtin"}) == (
        "scoring_matrix must be one of for codon: BLOSUM62, HIV_BETWEEN_F"
    )
    protein = {**own, "datatype": "protein", "reference_source": "history", "reference_history": "/data/ref.fa"}
    assert node_class.VALIDATE_INPUTS(protein) is True


def test_cialign_renders_alignment_cleaning_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("cialign")
    info = shared_builtin_registry().object_info()["cialign"]

    assert info["display_name"] == "CIAlign"
    assert info["category"] == "alignment"
    assert info["description"] == "Clean, visualise, and interpret multiple sequence alignments with CIAlign."
    assert info["input"]["required"]["input"][0] == "FASTA"
    assert info["input"]["optional"]["input_is_gz"][1]["default"] is False
    assert info["input"]["optional"]["clean"][1]["default"] is False
    assert info["input"]["optional"]["remove_divergent_minperc"][1]["default"] == 0.65
    assert info["input"]["optional"]["plot_width"][1]["min"] == 2
    assert info["input"]["optional"]["sequence_logo_type"][1]["options"] == ["bar", "text", "both"]
    assert info["input"]["optional"]["consensus_type"][1]["options"] == ["majority", "majority_nongap"]
    assert info["input"]["optional"]["make_simmatrix_keepgaps"][1]["options"] == ["0", "1", "2"]
    assert info["input"]["optional"]["duporder"][1]["options"] == ["first", "last"]
    assert info["output"] == [
        "FASTA",
        "TXT",
        "TXT",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "DIRECTORY",
        "DIRECTORY",
        "FASTA",
        "FASTA",
        "TXT",
        "TXT",
        "TXT",
        "TXT",
        "TXT",
        "TXT",
        "TXT",
        "TXT",
        "TXT",
        "TXT",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "FASTA",
        "FASTA",
        "FASTA",
        "FASTA",
        "FASTA",
        "FASTA",
    ]
    assert info["output_name"][:3] == ["output_cleaned", "output_removed", "output_log"]
    assert info["required_executables"] == ["CIAlign", "gunzip"]
    assert info["required_conda_packages"] == ["cialign"]
    assert info["documentation_url"] == "https://github.com/KatyBrown/CIAlign"
    assert info["citation_dois"] == ["10.7717/peerj.12983"]
    assert info["citation_urls"] == ["https://doi.org/10.7717/peerj.12983"]
    assert "CIAlign: A highly customisable command line tool" in info["citation_text"]
    assert "multiple sequence alignment" in info["search_aliases"]
    assert info["version"] == "1.1.4+galaxy1"

    assert node_class.render_command(
        {
            "input": "example3.fasta.gz",
            "input_is_gz": True,
            "log_out": True,
            "output": "/work/cialign",
        }
    ) == (
        "mkdir -p /work/cialign && cd /work/cialign && gunzip -c example3.fasta.gz > input.fasta && "
        "CIAlign --infile input.fasta --outfile_stem output"
    )
    assert node_class.PLAN_OUTPUTS({"log_out": True}, tmp_path) == [
        tmp_path / "cialign" / "output_cleaned.fasta",
        tmp_path / "cialign" / "output_removed.txt",
        tmp_path / "cialign" / "output_log.txt",
    ]

    command = node_class.render_command(
        {
            "input": "alignment file.fasta",
            "all": True,
            "clean": True,
            "visualise": True,
            "interpret": True,
            "remove_divergent": True,
            "remove_divergent_minperc": 0.9,
            "remove_divergent_retain": ["Seq1", "Seq 2"],
            "remove_divergent_retain_str": ["control"],
            "remove_insertions": True,
            "insertion_min_size": 4,
            "insertion_max_size": 150,
            "insertion_min_flank": 6,
            "insertion_min_perc": 0.6,
            "crop_ends": True,
            "crop_ends_mingap_perc": 0.05,
            "crop_ends_redefine_perc": 0.1,
            "crop_ends_retain": ["Seq3"],
            "crop_ends_retain_str": ["q7"],
            "remove_short": True,
            "remove_min_length": 70,
            "remove_short_retain": ["Seq4"],
            "remove_short_retain_str": ["q2"],
            "crop_divergent": True,
            "crop_divergent_min_prop_ident": 0.5,
            "crop_divergent_min_prop_nongap": 0.6,
            "crop_divergent_buffer_size": 5,
            "retain": ["Seq5"],
            "retain_str": ["keep"],
            "keep_gaponly": True,
            "plot_input": True,
            "plot_output": True,
            "plot_markup": True,
            "plot_consensus_identity": True,
            "plot_consensus_similarity": True,
            "output_settings": True,
            "plot_width": 6,
            "plot_height": 4,
            "plot_dpi": 200,
            "plot_keep_numbers": True,
            "plot_force_numbers": True,
            "plot_identity_palette": "bone",
            "plot_identity_gap_col": "#ffffff",
            "plot_similarity_palette": "bone",
            "plot_similarity_gap_col": "#eeeeee",
            "plot_sub_matrix_name": "BLOSUM62",
            "palette": "CBS",
            "make_sequence_logo": True,
            "sequence_logo_type": "both",
            "sequence_logo_dpi": 300,
            "sequence_logo_font": "monospace",
            "sequence_logo_nt_per_row": 40,
            "logo_start": 2,
            "logo_end": 80,
            "plot_stats_input": True,
            "plot_stats_output": True,
            "plot_stats_dpi": 250,
            "plot_stats_width": 7,
            "plot_stats_height": 5,
            "plot_stats_colour": "#0000ff",
            "make_consensus": True,
            "consensus_type": "majority_nongap",
            "consensus_keep_gaps": True,
            "pwm_input": True,
            "pwm_output": True,
            "pwm_start": 1,
            "pwm_end": 100,
            "pwm_freqtype": "equal",
            "pwm_alphatype": "calc",
            "pwm_alphaval": 1,
            "pwm_output_blamm": True,
            "pwm_output_meme": True,
            "make_similarity_matrix_input": True,
            "make_similarity_matrix_output": True,
            "make_simmatrix_keepgaps": "1",
            "make_simmatrix_dp": 4,
            "make_simmatrix_minoverlap": 2,
            "get_section": True,
            "section_start": 10,
            "section_end": 50,
            "replace_input_tu": True,
            "replace_input_ut": True,
            "replace_output_tu": True,
            "replace_output_ut": True,
            "unalign_input": True,
            "unalign_output": True,
            "deduplicate_ids": True,
            "duporder": "last",
            "output": "/work/cialign",
        }
    )
    assert command == (
        "mkdir -p /work/cialign && cd /work/cialign && CIAlign --infile 'alignment file.fasta' "
        "--outfile_stem output --all --clean --visualise --interpret --remove_divergent "
        "--remove_divergent_minperc 0.9 --remove_divergent_retain Seq1 --remove_divergent_retain 'Seq 2' "
        "--remove_divergent_retain_str control --remove_insertions --insertion_min_size 4 "
        "--insertion_max_size 150 --insertion_min_flank 6 --insertion_min_perc 0.6 --crop_ends "
        "--crop_ends_mingap_perc 0.05 --crop_ends_redefine_perc 0.1 --crop_ends_retain Seq3 "
        "--crop_ends_retain_str q7 --remove_short --remove_min_length 70 --remove_short_retain Seq4 "
        "--remove_short_retain_str q2 --crop_divergent --crop_divergent_min_prop_ident 0.5 "
        "--crop_divergent_min_prop_nongap 0.6 --crop_divergent_buffer_size 5 --retain Seq5 --retain_str keep "
        "--keep_gaponly --plot_input --plot_output --plot_markup --plot_consensus_identity "
        "--plot_consensus_similarity --plot_width 6 --plot_height 4 --plot_dpi 200 --plot_keep_numbers "
        "--plot_force_numbers --plot_identity_palette bone --plot_identity_gap_col '#ffffff' "
        "--plot_similarity_palette bone --plot_similarity_gap_col '#eeeeee' --plot_sub_matrix_name BLOSUM62 "
        "--palette CBS --make_sequence_logo --sequence_logo_type both --sequence_logo_dpi 300 "
        "--sequence_logo_font monospace --sequence_logo_nt_per_row 40 --logo_start 2 --logo_end 80 "
        "--plot_stats_input --plot_stats_output --plot_stats_dpi 250 --plot_stats_height 5 --plot_stats_width 7 "
        "--plot_stats_colour '#0000ff' --make_consensus --consensus_type majority_nongap --consensus_keep_gaps "
        "--pwm_input --pwm_output --pwm_start 1 --pwm_end 100 --pwm_freqtype equal --pwm_alphatype calc "
        "--pwm_alphaval 1 --pwm_output_blamm --pwm_output_meme --make_similarity_matrix_input "
        "--make_similarity_matrix_output --make_simmatrix_keepgaps 1 --make_simmatrix_dp 4 "
        "--make_simmatrix_minoverlap 2 --get_section --section_start 10 --section_end 50 --replace_input_tu "
        "--replace_input_ut --replace_output_tu --replace_output_ut --unalign_input --unalign_output "
        "--deduplicate_ids --duporder last && "
        "mkdir -p input_stats_plots && mv output_input_coverage.png output_input_information_content.png "
        "output_input_shannon_entropy.png output_input_resfreq.png input_stats_plots/ && "
        "if [ -f output_input_changefreq.png ]; then mv output_input_changefreq.png input_stats_plots/; fi && "
        "mkdir -p output_stats_plots && mv output_output_coverage.png output_output_information_content.png "
        "output_output_shannon_entropy.png output_output_resfreq.png output_stats_plots/ && "
        "if [ -f output_output_changefreq.png ]; then mv output_output_changefreq.png output_stats_plots/; fi"
    )
    planned = node_class.PLAN_OUTPUTS({"all": True, "make_sequence_logo": True, "sequence_logo_type": "both"}, tmp_path)
    assert tmp_path / "cialign" / "output_cleaned.fasta" in planned
    assert tmp_path / "cialign" / "output_removed.txt" in planned
    assert tmp_path / "cialign" / "output_input.png" in planned
    assert tmp_path / "cialign" / "output_logo_bar.png" in planned
    assert tmp_path / "cialign" / "input_stats_plots" in planned
    assert tmp_path / "cialign" / "output_consensus.fasta" in planned
    assert tmp_path / "cialign" / "output_input_similarity.tsv" in planned
    assert tmp_path / "cialign" / "output_output_column_stats.tsv" in planned

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "a.fa", "remove_divergent_minperc": 1.2}) == (
        "remove_divergent_minperc must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "a.fa", "insertion_min_size": 0}) == (
        "insertion_min_size must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "a.fa", "plot_width": 1}) == "plot_width must be between 2 and 20"
    assert node_class.VALIDATE_INPUTS({"input": "a.fa", "sequence_logo_type": "bad"}) == (
        "sequence_logo_type must be one of: bar, text, both"
    )
    assert node_class.VALIDATE_INPUTS({"input": "a.fa", "make_simmatrix_keepgaps": "3"}) == (
        "make_simmatrix_keepgaps must be one of: 0, 1, 2"
    )
    assert node_class.VALIDATE_INPUTS({"input": "a.fa", "get_section": True, "section_end": 10}) == (
        "section_start is required when get_section is enabled"
    )
    assert node_class.VALIDATE_INPUTS({"input": "a.fa", "deduplicate_ids": True, "duporder": "bad"}) == (
        "duporder must be one of: first, last"
    )
    assert node_class.VALIDATE_INPUTS({"input": "a.fa", "clean": True}) is True


def test_chromap_renders_mapping_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("chromap")
    info = shared_builtin_registry().object_info()["chromap"]

    assert info["display_name"] == "chromap"
    assert info["category"] == "alignment"
    assert info["description"] == "Fast alignment and preprocessing of chromatin profiling reads."
    assert info["input"]["required"]["read_type"][1]["options"] == ["single", "paired"]
    assert info["input"]["required"]["ref"][0] == "FASTA"
    assert info["input"]["optional"]["preset"][1]["default"] == "atac"
    assert info["input"]["optional"]["preset"][1]["options"] == ["atac", "chip", "hic"]
    assert info["input"]["optional"]["out_format"][1]["options"] == ["", "--SAM", "--BED", "--TagAlign", "--pairs"]
    assert info["input"]["optional"]["MAPQ_threshold"][1]["max"] == 60
    assert info["output"] == ["BED", "TXT"]
    assert info["output_name"] == ["mapping_out", "summary_out"]
    assert info["required_executables"] == ["chromap"]
    assert info["required_conda_packages"] == ["chromap"]
    assert info["documentation_url"] == "https://github.com/haowenz/chromap"
    assert info["citation_dois"] == ["10.1038/s41467-021-26865-w"]
    assert info["citation_urls"] == ["https://doi.org/10.1038/s41467-021-26865-w"]
    assert "Fast alignment and preprocessing of chromatin profiles with Chromap" in info["citation_text"]
    assert "ATAC-seq" in info["search_aliases"]
    assert info["version"] == "0.3.2+galaxy0"

    assert node_class.render_command(
        {
            "read_type": "paired",
            "paired_collection": {"forward": "read 1.fq", "reverse": "read2.fq"},
            "ref": "ref genome.fa",
            "kmer": 17,
            "window": 7,
            "min_frag_length": 30,
            "preset": "chip",
            "error_threshold": 8,
            "min_num_seeds": 2,
            "max_seed_frequencies": "500,1000",
            "max_insert_size": 1000,
            "MAPQ_threshold": 30,
            "min_read_length": 30,
            "out_format": "--BED",
            "summary": True,
            "threads": 6,
            "output": "/work/chromap",
        }
    ) == (
        "mkdir -p /work/chromap && cd /work/chromap && chromap -i -r 'ref genome.fa' -o chromap_index "
        "-k 17 -w 7 --min-frag-length 30 && chromap --preset chip -1 'read 1.fq' -2 read2.fq "
        "-r 'ref genome.fa' -x chromap_index --error-threshold 8 --min-num-seeds 2 "
        "--max-seed-frequencies 500,1000 --max-insert-size 1000 --MAPQ-threshold 30 "
        "--min-read-length 30 --BED --summary /work/chromap/summary.txt -t ${GALAXY_SLOTS:-6} "
        "-o /work/chromap/mapping.bed"
    )
    assert node_class.render_command(
        {
            "read_type": "single",
            "single_reads": ["read1.fq", "read two.fq"],
            "ref": "ref.fa",
            "kmer": 15,
            "window": 5,
            "min_frag_length": "",
            "preset": "atac",
            "barcode": "barcode.fq",
            "barcode_whitelist": "whitelist.txt",
            "read_format": "r1:0:-1,bc:0:-1",
            "barcode_translate": "translate.tsv",
            "split_alignment": True,
            "trim_adapters": True,
            "Tn5_shift": True,
            "bc_error_threshold": 1,
            "bc_probability_threshold": 0.9,
            "chr_order": "chr_order.tsv",
            "pairs_natural_chr_order": "pairs.tsv",
            "out_format": "--SAM",
            "summary": False,
            "output": "/work/chromap",
        }
    ) == (
        "mkdir -p /work/chromap && cd /work/chromap && chromap -i -r ref.fa -o chromap_index -k 15 -w 5 && "
        "chromap --preset atac -1 'read1.fq,read two.fq' -r ref.fa -x chromap_index -b barcode.fq "
        "--barcode-whitelist whitelist.txt --read-format r1:0:-1,bc:0:-1 --barcode-translate translate.tsv "
        "--split-alignment --min-num-seeds 2 --max-seed-frequencies 500,1000 "
        "--min-read-length 30 --trim-adapters --Tn5-shift "
        "--bc-error-threshold 1 --bc-probability-threshold 0.9 --chr-order chr_order.tsv "
        "--pairs-natural-chr-order pairs.tsv --SAM -t ${GALAXY_SLOTS:-8} -o /work/chromap/mapping.sam"
    )

    assert node_class.PLAN_OUTPUTS({"out_format": "--BED", "summary": True}, tmp_path) == [
        tmp_path / "chromap" / "mapping.bed",
        tmp_path / "chromap" / "summary.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"out_format": "--SAM", "summary": False}, tmp_path) == [
        tmp_path / "chromap" / "mapping.sam"
    ]
    assert node_class.PLAN_OUTPUTS({"out_format": "--TagAlign", "summary": False}, tmp_path) == [
        tmp_path / "chromap" / "mapping.tsv"
    ]
    assert node_class.PLAN_OUTPUTS({"out_format": "--pairs", "summary": False}, tmp_path) == [
        tmp_path / "chromap" / "mapping.pairs"
    ]

    assert node_class.VALIDATE_INPUTS({}) == "ref is required"
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa", "read_type": "bad"}) == (
        "read_type must be one of: single, paired"
    )
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa", "read_type": "single"}) == (
        "at least one single_reads value is required"
    )
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa", "read_type": "paired", "paired_collection": {"forward": "r1.fq"}}) == (
        "paired_collection with forward and reverse reads is required"
    )
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa", "read_type": "single", "single_reads": ["r.fq"], "preset": "bad"}) == (
        "preset must be one of: atac, chip, hic"
    )
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa", "read_type": "single", "single_reads": ["r.fq"], "out_format": "bam"}) == (
        "out_format must be one of: --SAM, --BED, --TagAlign, --pairs"
    )
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa", "read_type": "single", "single_reads": ["r.fq"], "kmer": 0}) == (
        "kmer must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa", "read_type": "single", "single_reads": ["r.fq"], "MAPQ_threshold": 61}) == (
        "MAPQ_threshold must be between 0 and 60"
    )
    assert node_class.VALIDATE_INPUTS(
        {"ref": "ref.fa", "read_type": "single", "single_reads": ["r.fq"], "bc_probability_threshold": 1.2}
    ) == "bc_probability_threshold must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"ref": "ref.fa", "read_type": "single", "single_reads": ["r.fq"]}) is True


def test_diamond_nodes_render_database_and_alignment_commands(tmp_path: Path) -> None:
    makedb_class = _node_class("diamond_makedb")
    align_class = _node_class("diamond_align")

    assert makedb_class.render_command(
        {
            "infile": "proteins.faa",
            "threads": 12,
            "taxonmap": "prot.accession2taxid.gz",
            "taxonnodes": "nodes.dmp",
            "taxonnames": "names.dmp",
            "output": "/work/diamond_makedb",
        }
    ) == [
        "diamond",
        "makedb",
        "--threads",
        "12",
        "--in",
        "proteins.faa",
        "--db",
        "/work/diamond_makedb/database",
        "--taxonmap",
        "prot.accession2taxid.gz",
        "--taxonnodes",
        "nodes.dmp",
        "--taxonnames",
        "names.dmp",
    ]
    assert makedb_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "diamond_makedb" / "database.dmnd"]

    assert align_class.render_command(
        {
            "query": "reads.fasta",
            "database": "nr.dmnd",
            "method": "blastx",
            "threads": 10,
            "sensitivity": "--very-sensitive",
            "evalue": 1e-5,
            "max_target_seqs": 25,
            "matrix": "BLOSUM62",
            "query_gencode": 1,
            "query_strand": "both",
            "min_orf": 20,
            "outfmt": "6 qseqid sseqid pident length evalue bitscore",
            "output": "/work/diamond_align",
        }
    ) == [
        "diamond",
        "blastx",
        "--threads",
        "10",
        "--db",
        "nr.dmnd",
        "--query",
        "reads.fasta",
        "--out",
        "/work/diamond_align/matches.tsv",
        "--outfmt",
        "6",
        "qseqid",
        "sseqid",
        "pident",
        "length",
        "evalue",
        "bitscore",
        "--very-sensitive",
        "--evalue",
        "1e-05",
        "--max-target-seqs",
        "25",
        "--matrix",
        "BLOSUM62",
        "--query-gencode",
        "1",
        "--strand",
        "both",
        "--min-orf",
        "20",
    ]


def test_galaxy_diamond_nodes_expose_wrapper_ids_and_citation_metadata() -> None:
    info = shared_builtin_registry().object_info()

    for node_id, display_name, category in (
        ("bg_diamond_makedb", "Diamond makedb", "databases"),
        ("bg_diamond", "Diamond", "alignment"),
        ("bg_diamond_view", "Diamond view", "alignment"),
    ):
        node_info = info[node_id]
        assert node_info["display_name"] == display_name
        assert node_info["category"] == category
        assert node_info["required_executables"] == ["diamond"]
        assert node_info["required_conda_packages"] == ["diamond"]
        assert node_info["documentation_url"] == "https://github.com/bbuchfink/diamond/wiki"
        assert node_info["citation_dois"] == ["10.1038/s41592-021-01101-x"]
        assert node_info["citation_urls"] == ["https://doi.org/10.1038/s41592-021-01101-x"]
        assert "Sensitive protein alignments at tree-of-life scale using DIAMOND" in node_info["citation_text"]
        assert node_id in node_info["search_aliases"]


def test_galaxy_diamond_makedb_renders_taxonomy_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("bg_diamond_makedb")

    assert node_class.render_command(
        {
            "infile": "proteins.faa",
            "threads": 16,
            "tax_select": "yes",
            "taxonmap": "prot.accession2taxid.gz",
            "taxonnodes": "nodes.dmp",
            "taxonnames": "names.dmp",
            "output": "/work/bg_diamond_makedb",
        }
    ) == [
        "diamond",
        "makedb",
        "--threads",
        "16",
        "--in",
        "proteins.faa",
        "--db",
        "/work/bg_diamond_makedb/database",
        "--taxonmap",
        "prot.accession2taxid.gz",
        "--taxonnodes",
        "nodes.dmp",
        "--taxonnames",
        "names.dmp",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "bg_diamond_makedb" / "database.dmnd"]


def test_galaxy_diamond_align_renders_output_filters_and_optional_outputs(tmp_path: Path) -> None:
    node_class = _node_class("bg_diamond")

    inputs = {
        "query": "reads.fasta",
        "database": "nr.dmnd",
        "method": "blastx",
        "threads": 10,
        "outfmt": "6",
        "fields": [
            "qseqid",
            "sseqid",
            "pident",
            "length",
            "mismatch",
            "gapopen",
            "qstart",
            "qend",
            "sstart",
            "send",
            "evalue",
            "bitscore",
        ],
        "header": "verbose",
        "sensitivity": "--very-sensitive",
        "block_size": 0.4,
        "filter_score_select": "min-score",
        "min_score": 50,
        "hit_filter_select": "top",
        "top": 10,
        "id": 95.0,
        "query_cover": 80.0,
        "subject_cover": 70.0,
        "matrix": "BLOSUM62",
        "gapopen": 11,
        "gapextend": 1,
        "masking": "tantan",
        "query_gencode": 1,
        "query_strand": "both",
        "min_orf": 20,
        "frameshift": 15,
        "range_culling": True,
        "tax_select": "list",
        "taxonlist": "2,2759",
        "seed_cut": 100.0,
        "freq_masking": True,
        "motif_masking": "0",
        "soft_masking": "seg",
        "iterate": True,
        "swipe": True,
        "algo": "1",
        "global_ranking": 10,
        "max_hsps": 5,
        "index_chunks": 6,
        "file_buffer_size": 33554432,
        "output_unal": ["--un", "--al"],
        "output": "/work/bg_diamond",
    }
    command = [
        "diamond",
        "blastx",
        "--threads",
        "10",
        "--db",
        "nr.dmnd",
        "--query",
        "reads.fasta",
        "--query-gencode",
        "1",
        "--strand",
        "both",
        "--min-orf",
        "20",
        "--frameshift",
        "15",
        "--range-culling",
        "--outfmt",
        "6",
        "qseqid",
        "sseqid",
        "pident",
        "length",
        "mismatch",
        "gapopen",
        "qstart",
        "qend",
        "sstart",
        "send",
        "evalue",
        "bitscore",
        "--header",
        "verbose",
        "--out",
        "/work/bg_diamond/blast_tabular.tsv",
        "--compress",
        "0",
        "--very-sensitive",
        "--gapopen",
        "11",
        "--gapextend",
        "1",
        "--matrix",
        "BLOSUM62",
        "--comp-based-stats",
        "1",
        "--masking",
        "tantan",
        "--top",
        "10",
        "--min-score",
        "50",
        "--id",
        "95.0",
        "--query-cover",
        "80.0",
        "--subject-cover",
        "70.0",
        "--block-size",
        "0.4",
        "--un",
        "/work/bg_diamond/unaligned_queries.fasta",
        "--unfmt",
        "fasta",
        "--al",
        "/work/bg_diamond/aligned_queries.fasta",
        "--alfmt",
        "fasta",
        "--max-hsps",
        "5",
        "--taxonlist",
        "2,2759",
        "--seed-cut",
        "100.0",
        "--freq-masking",
        "--motif-masking",
        "0",
        "--soft-masking",
        "seg",
        "--iterate",
        "--swipe",
        "--algo",
        "1",
        "--global-ranking",
        "10",
        "--index-chunks",
        "6",
        "--file-buffer-size",
        "33554432",
    ]
    assert node_class.render_command(inputs) == command
    assert node_class.render_command({**inputs, "log": True}) == (
        f"set -o pipefail && {shlex.join([*command, '--log'])} 2>&1 | tee /work/bg_diamond/diamond.log >&2"
    )

    assert node_class.PLAN_OUTPUTS(
        {"outfmt": "6", "output_unal": ["--un", "--al"], "log": True},
        tmp_path,
    ) == [
        tmp_path / "bg_diamond" / "blast_tabular.tsv",
        tmp_path / "bg_diamond" / "unaligned_queries.fasta",
        tmp_path / "bg_diamond" / "aligned_queries.fasta",
        tmp_path / "bg_diamond" / "diamond.log",
    ]


def test_galaxy_diamond_align_plans_galaxy_output_formats(tmp_path: Path) -> None:
    node_class = _node_class("bg_diamond")

    expected = {
        "0": ("blast_pairwise.txt",),
        "5": ("blast.xml",),
        "6": ("blast_tabular.tsv",),
        "100": ("output.daa",),
        "101": ("output.sam",),
        "102": ("taxonomic_classification.tsv",),
        "104": ("output.json",),
    }

    for outfmt, filenames in expected.items():
        assert node_class.PLAN_OUTPUTS({"outfmt": outfmt}, tmp_path) == [
            tmp_path / "bg_diamond" / filename for filename in filenames
        ]


def test_galaxy_diamond_view_renders_format_and_hit_filter_command(tmp_path: Path) -> None:
    node_class = _node_class("bg_diamond_view")

    assert node_class.render_command(
        {
            "daa": "matches.daa",
            "threads": 4,
            "outfmt": "101",
            "hit_filter_select": "top",
            "top": 1,
            "forwardonly": True,
            "output": "/work/bg_diamond_view",
        }
    ) == [
        "diamond",
        "view",
        "--threads",
        "4",
        "--daa",
        "matches.daa",
        "--outfmt",
        "101",
        "--out",
        "/work/bg_diamond_view/output.sam",
        "--top",
        "1",
        "--forwardonly",
    ]

    assert node_class.PLAN_OUTPUTS({"outfmt": "101"}, tmp_path) == [tmp_path / "bg_diamond_view" / "output.sam"]


def test_galaxy_diamond_nodes_validate_required_inputs_and_modes() -> None:
    makedb_class = _node_class("bg_diamond_makedb")
    align_class = _node_class("bg_diamond")
    view_class = _node_class("bg_diamond_view")

    assert makedb_class.VALIDATE_INPUTS({"tax_select": "yes"}) == "infile is required"
    assert makedb_class.VALIDATE_INPUTS({"infile": "proteins.faa", "tax_select": "yes"}) == (
        "taxonmap, taxonnodes, and taxonnames are required when tax_select=yes"
    )
    assert align_class.VALIDATE_INPUTS({"query": "reads.fasta", "database": "nr.dmnd", "method": "blastn"}) == (
        "method must be one of: blastp, blastx"
    )
    assert align_class.VALIDATE_INPUTS({"query": "reads.fasta", "database": "nr.dmnd", "outfmt": "7"}) == (
        "outfmt must be one of: 0, 5, 6, 100, 101, 102, 104"
    )
    assert view_class.VALIDATE_INPUTS({"outfmt": "101"}) == "daa is required"
    assert view_class.VALIDATE_INPUTS({"daa": "matches.daa", "outfmt": "7"}) == (
        "outfmt must be one of: 0, 5, 6, 100, 101, 102, 104"
    )


def test_mmseqs2_easy_search_renders_sensitive_search_command() -> None:
    node_class = _node_class("mmseqs2_easy_search")

    assert node_class.render_command(
        {
            "query_fasta": "query.fasta",
            "target_fasta": "target.fasta",
            "search_type": 0,
            "sensitivity": 7.5,
            "evalue": 1e-5,
            "min_seq_id": 0.4,
            "cov": 0.6,
            "cov_mode": 2,
            "format_output": "query,target,pident,evalue,qaln,taln",
            "num_iterations": 2,
            "threads": 8,
            "output": "/work/mmseqs",
        }
    ) == [
        "mmseqs",
        "easy-search",
        "query.fasta",
        "target.fasta",
        "/work/mmseqs/search_results",
        "/work/mmseqs/tmp",
        "--search-type",
        "0",
        "-s",
        "7.5",
        "-e",
        "1e-05",
        "--min-seq-id",
        "0.4",
        "-c",
        "0.6",
        "--cov-mode",
        "2",
        "--format-output",
        "query,target,pident,evalue,qaln,taln",
        "--num-iterations",
        "2",
        "--threads",
        "8",
    ]


def test_mmseqs2_easy_cluster_renders_cascaded_cluster_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("mmseqs2_easy_cluster")
    info = shared_builtin_registry().object_info()["mmseqs2_easy_cluster"]

    assert info["output"] == ["FASTA", "FASTA", "TSV"]
    assert info["output_name"] == ["representative_sequences", "clustered_sequences", "cluster_tsv"]
    assert "10.1038/nbt.3988" in info["citation_dois"]
    assert info["input"]["required"]["input_fasta"][0] == "FASTA"
    assert info["input"]["optional"]["dbtype"][1]["options"] == ["0", "1", "2"]
    assert info["input"]["optional"]["min_seq_id"][1]["default"] == 0.3
    assert info["input"]["optional"]["cov"][1]["default"] == 0.8
    assert info["input"]["optional"]["output_selection"][1]["default"] == [
        "file_rep_seq",
        "file_all_seq",
        "file_cluster_tsv",
    ]

    assert node_class.render_command(
        {
            "input_fasta": "proteins.fasta.gz",
            "dbtype": "1",
            "comp_bias_corr_scale": 0.7,
            "add_self_matches": 1,
            "kmer_length": 6,
            "mask": 0,
            "mask_prob": 0.75,
            "mask_lower_case": 1,
            "mask_n_repeat": 3,
            "spaced_kmer_mode": 0,
            "sensitivity": 7.5,
            "max_seqs": 500,
            "split": 2,
            "split_mode": 1,
            "diag_score": 0,
            "exact_kmer_matching": 1,
            "min_ungapped_score": 20,
            "convertalis": 1,
            "alignment_output_mode": 1,
            "wrapped_scoring": 1,
            "min_aln_len": 40,
            "seq_id_mode": 1,
            "alt_ali": 2,
            "score_bias": 0.4,
            "realign": 1,
            "realign_score_bias": -0.1,
            "realign_max_seqs": 5000,
            "corr_score_weight": 0.2,
            "alignment_mode": 3,
            "evalue": 1e-6,
            "min_seq_id": 0.55,
            "cov": 0.9,
            "cov_mode": 2,
            "max_rejected": 200,
            "max_accept": 150,
            "cluster_mode": 2,
            "max_iterations": 100,
            "similarity_type": 1,
            "rescore_mode": 2,
            "shuffle": 0,
            "id_offset": 10,
            "threads": 12,
            "max_seq_len": 50000,
            "filter_hits": 1,
            "sort_results": 1,
            "output": "/work/mmseqs_cluster",
        }
    ) == (
        "ln -sf proteins.fasta.gz input.fasta.gz && "
        "mmseqs easy-cluster input.fasta.gz /work/mmseqs_cluster/result /work/mmseqs_cluster/tmp "
        "--comp-bias-corr-scale 0.7 --dbtype 1 --add-self-matches 1 -k 6 --mask 0 "
        "--mask-prob 0.75 --mask-lower-case 1 --mask-n-repeat 3 --spaced-kmer-mode 0 "
        "-s 7.5 --max-seqs 500 --split 2 --split-mode 1 --diag-score 0 "
        "--exact-kmer-matching 1 --min-ungapped-score 20 -a 1 --alignment-output-mode 1 "
        "--wrapped-scoring 1 --min-aln-len 40 --seq-id-mode 1 --alt-ali 2 --score-bias 0.4 "
        "--realign 1 --realign-score-bias -0.1 --realign-max-seqs 5000 --corr-score-weight 0.2 "
        "--alignment-mode 3 -e 1e-06 --min-seq-id 0.55 -c 0.9 --cov-mode 2 --max-rejected 200 "
        "--max-accept 150 --cluster-mode 2 --max-iterations 100 --similarity-type 1 "
        "--shuffle 0 --id-offset 10 --threads 12 --max-seq-len 50000 "
        "--filter-hits 1 --sort-results 1"
    )
    assert node_class.render_command(
        {
            "input_fasta": "contigs.fa",
            "dbtype": "2",
            "zdrop": 80,
            "threads": 1,
            "output": "/work/mmseqs_cluster",
        }
    ).startswith(
        "ln -sf contigs.fa input.fa && "
        "mmseqs easy-cluster input.fa /work/mmseqs_cluster/result /work/mmseqs_cluster/tmp "
        "--zdrop 80 --dbtype 2"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "mmseqs2_easy_cluster" / "result_rep_seq.fasta",
        tmp_path / "mmseqs2_easy_cluster" / "result_all_seqs.fasta",
        tmp_path / "mmseqs2_easy_cluster" / "result_cluster.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"output_selection": ["file_rep_seq", "file_cluster_tsv"]}, tmp_path) == [
        tmp_path / "mmseqs2_easy_cluster" / "result_rep_seq.fasta",
        tmp_path / "mmseqs2_easy_cluster" / "result_cluster.tsv",
    ]


def test_mmseqs2_easy_linclust_renders_linear_cluster_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("mmseqs2_easy_linclust_clustering")
    info = shared_builtin_registry().object_info()["mmseqs2_easy_linclust_clustering"]

    assert info["output"] == ["FASTA", "FASTA", "TSV"]
    assert info["output_name"] == ["representative_sequences", "clustered_sequences", "cluster_tsv"]
    assert "10.1038/s41467-018-04964-5" in info["citation_dois"]
    assert info["input"]["required"]["input_fasta"][0] == "FASTA"
    assert info["input"]["optional"]["dbtype"][1]["options"] == ["0", "1", "2"]
    assert info["input"]["optional"]["min_seq_id"][1]["default"] == 0
    assert info["input"]["optional"]["cov"][1]["default"] == 0.8
    assert info["input"]["optional"]["spaced_kmer_mode"][1]["default"] == "0"
    assert info["input"]["optional"]["kmer_per_seq"][1]["default"] == 21
    assert info["input"]["optional"]["output_selection"][1]["default"] == [
        "file_rep_seq",
        "file_all_seq",
        "file_cluster_tsv",
    ]

    assert node_class.render_command(
        {
            "input_fasta": "proteins.fasta",
            "dbtype": "1",
            "comp_bias_corr_scale": 0.6,
            "kmer_per_seq_scale": 0.15,
            "add_self_matches": 1,
            "kmer_length": 7,
            "mask": 0,
            "mask_prob": 0.7,
            "mask_lower_case": 1,
            "mask_n_repeat": 2,
            "spaced_kmer_mode": 1,
            "convertalis": 1,
            "alignment_output_mode": 1,
            "wrapped_scoring": 1,
            "min_aln_len": 35,
            "seq_id_mode": 1,
            "alt_ali": 2,
            "score_bias": 0.3,
            "realign": 1,
            "realign_score_bias": -0.05,
            "realign_max_seqs": 3000,
            "corr_score_weight": 0.25,
            "alignment_mode": 2,
            "evalue": 1e-5,
            "min_seq_id": 0.5,
            "cov": 0.85,
            "cov_mode": 1,
            "max_rejected": 100,
            "max_accept": 80,
            "cluster_mode": 2,
            "max_iterations": 120,
            "similarity_type": 1,
            "cluster_weight_threshold": 0.95,
            "kmer_per_seq": 30,
            "hash_shift": 99,
            "include_only_extendable": 1,
            "ignore_multi_kmer": 1,
            "rescore_mode": 3,
            "shuffle": 0,
            "id_offset": 5,
            "threads": 16,
            "max_seq_len": 70000,
            "filter_hits": 1,
            "sort_results": 1,
            "output": "/work/mmseqs_linclust",
        }
    ) == (
        "ln -sf proteins.fasta input.fasta && "
        "mmseqs easy-linclust input.fasta /work/mmseqs_linclust/result /work/mmseqs_linclust/tmp "
        "--comp-bias-corr-scale 0.6 --kmer-per-seq-scale 0.15 --dbtype 1 --add-self-matches 1 "
        "-k 7 --mask 0 --mask-prob 0.7 --mask-lower-case 1 --mask-n-repeat 2 --spaced-kmer-mode 1 "
        "-a 1 --alignment-output-mode 1 --wrapped-scoring 1 --min-aln-len 35 --seq-id-mode 1 "
        "--alt-ali 2 --score-bias 0.3 --realign 1 --realign-score-bias -0.05 --realign-max-seqs 3000 "
        "--corr-score-weight 0.25 --alignment-mode 2 -e 1e-05 --min-seq-id 0.5 -c 0.85 --cov-mode 1 "
        "--max-rejected 100 --max-accept 80 --cluster-mode 2 --max-iterations 120 --similarity-type 1 "
        "--cluster-weight-threshold 0.95 --kmer-per-seq 30 --hash-shift 99 --include-only-extendable 1 "
        "--ignore-multi-kmer 1 --shuffle 0 --id-offset 5 --threads 16 --max-seq-len 70000 "
        "--sort-results 1"
    )
    assert node_class.render_command(
        {
            "input_fasta": "reads.fasta.gz",
            "dbtype": "2",
            "zdrop": 90,
            "kmer_per_seq_scale": 0.2,
            "adjust_kmer_len": 1,
            "threads": 1,
            "output": "/work/mmseqs_linclust",
        }
    ).startswith(
        "ln -sf reads.fasta.gz input.fasta.gz && "
        "mmseqs easy-linclust input.fasta.gz /work/mmseqs_linclust/result /work/mmseqs_linclust/tmp "
        "--zdrop 90 --kmer-per-seq-scale 0.2 --adjust-kmer-len 1 --dbtype 2"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "mmseqs2_easy_linclust_clustering" / "result_rep_seq.fasta",
        tmp_path / "mmseqs2_easy_linclust_clustering" / "result_all_seqs.fasta",
        tmp_path / "mmseqs2_easy_linclust_clustering" / "result_cluster.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"output_selection": ["file_all_seq"]}, tmp_path) == [
        tmp_path / "mmseqs2_easy_linclust_clustering" / "result_all_seqs.fasta",
    ]


def test_mmseqs2_easy_linsearch_renders_linear_search_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("mmseqs2_easy_linsearch")
    info = shared_builtin_registry().object_info()["mmseqs2_easy_linsearch"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["search_results"]
    assert "10.1038/nbt.3988" in info["citation_dois"]
    assert info["input"]["required"]["query_fasta"][0] == "FASTA"
    assert info["input"]["required"]["target_source"][1]["options"] == ["history", "cached"]
    assert info["input"]["optional"]["format_mode"][1]["options"] == ["0", "4", "2", "1", "3"]
    assert info["input"]["optional"]["format_fields"][1]["default"] == [
        "query",
        "target",
        "pident",
        "evalue",
        "bits",
    ]
    assert info["input"]["optional"]["kmer_per_seq"][1]["default"] == 21

    assert node_class.render_command(
        {
            "query_fasta": "query.fastq.gz",
            "target_source": "history",
            "target_fasta": "target.fasta",
            "dbtype": "1",
            "comp_bias_corr_scale": 0.6,
            "kmer_per_seq_scale": 0.2,
            "add_self_matches": 1,
            "mask": 0,
            "mask_prob": 0.7,
            "mask_lower_case": 1,
            "mask_n_repeat": 4,
            "convertalis": 1,
            "alignment_output_mode": 1,
            "wrapped_scoring": 1,
            "min_aln_len": 25,
            "seq_id_mode": 1,
            "alt_ali": 2,
            "score_bias": 0.2,
            "realign": 1,
            "realign_score_bias": -0.05,
            "realign_max_seqs": 4000,
            "corr_score_weight": 0.3,
            "alignment_mode": 2,
            "evalue": 1e-4,
            "min_seq_id": 0.75,
            "cov": 0.8,
            "cov_mode": 1,
            "max_rejected": 120,
            "max_accept": 80,
            "kmer_per_seq": 40,
            "id_offset": 9,
            "format_mode": "4",
            "format_fields": ["query", "target", "pident", "evalue", "qcov"],
            "search_type": 3,
            "threads": 12,
            "max_seq_len": 50000,
            "output": "/work/mmseqs_linsearch",
        }
    ) == (
        "ln -sf query.fastq.gz query.fastq.gz && ln -sf target.fasta target.fasta && "
        "mmseqs easy-linsearch query.fastq.gz target.fasta /work/mmseqs_linsearch/search_results.tsv /work/mmseqs_linsearch/tmp "
        "--comp-bias-corr-scale 0.6 --kmer-per-seq-scale 0.2 --add-self-matches 1 "
        "--mask 0 --mask-prob 0.7 --mask-lower-case 1 --mask-n-repeat 4 -a 1 --alignment-output-mode 1 "
        "--wrapped-scoring 1 --min-aln-len 25 --seq-id-mode 1 --alt-ali 2 --score-bias 0.2 --realign 1 "
        "--realign-score-bias -0.05 --realign-max-seqs 4000 --corr-score-weight 0.3 --alignment-mode 2 "
        "-e 0.0001 --min-seq-id 0.75 -c 0.8 --cov-mode 1 --max-rejected 120 --max-accept 80 "
        "--kmer-per-seq 40 --id-offset 9 --format-output query,target,pident,evalue,qcov --format-mode 4 "
        "--search-type 3 --threads 12 --max-seq-len 50000"
    )
    assert node_class.render_command(
        {
            "query_fasta": "reads.fa",
            "target_source": "cached",
            "target_database": "/indexes/mmseqs",
            "create_linindex": True,
            "dbtype": "2",
            "zdrop": 80,
            "kmer_per_seq_scale": 0.1,
            "adjust_kmer_len": 1,
            "format_mode": "1",
            "format_fields": [],
            "threads": 1,
            "output": "/work/mmseqs_linsearch",
        }
    ).startswith(
        "ln -sf reads.fa query.fa && cp -r /indexes/mmseqs/database* . && "
        "mmseqs createlinindex database /work/mmseqs_linsearch/tmp --search-type 0 && "
        "mmseqs easy-linsearch query.fa database /work/mmseqs_linsearch/search_results.sam /work/mmseqs_linsearch/tmp "
        "--zdrop 80 --kmer-per-seq-scale 0.1 --add-self-matches 0"
    )
    assert "--format-output" not in node_class.render_command(
        {
            "query_fasta": "reads.fa",
            "target_source": "cached",
            "target_database": "/indexes/mmseqs",
            "format_mode": "1",
            "format_fields": ["query", "target"],
            "output": "/work/mmseqs_linsearch",
        }
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "mmseqs2_easy_linsearch" / "search_results.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"format_mode": "1"}, tmp_path) == [
        tmp_path / "mmseqs2_easy_linsearch" / "search_results.sam",
    ]
    assert node_class.PLAN_OUTPUTS({"format_mode": "3"}, tmp_path) == [
        tmp_path / "mmseqs2_easy_linsearch" / "search_results.html",
    ]


def test_mmseqs2_easy_rbh_renders_reciprocal_best_hit_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("mmseqs2_easy_rbh")
    info = shared_builtin_registry().object_info()["mmseqs2_easy_rbh"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["search_results"]
    assert "10.1038/nbt.3988" in info["citation_dois"]
    assert info["input"]["required"]["query_fasta"][0] == "FASTA"
    assert info["input"]["required"]["target_source"][1]["options"] == ["history", "cached"]
    assert info["input"]["optional"]["spaced_kmer_mode"][1]["default"] == "1"
    assert info["input"]["optional"]["sensitivity"][1]["default"] == 5.7
    assert info["input"]["optional"]["chain_alignments"][1]["default"] == 0
    assert info["input"]["optional"]["merge_query"][1]["default"] == 1
    assert info["input"]["optional"]["strand"][1]["options"] == ["0", "1", "2"]
    assert info["input"]["optional"]["format_mode"][1]["options"] == ["0", "4", "2", "1", "3"]

    assert node_class.render_command(
        {
            "query_fasta": "query.fastq.gz",
            "target_source": "history",
            "target_fasta": "target.fasta",
            "dbtype": "1",
            "comp_bias_corr_scale": 0.7,
            "add_self_matches": 1,
            "kmer_length": 6,
            "mask": 0,
            "mask_prob": 0.7,
            "mask_lower_case": 1,
            "mask_n_repeat": 3,
            "spaced_kmer_mode": 0,
            "sensitivity": 7.5,
            "max_seqs": 500,
            "split": 2,
            "split_mode": 1,
            "diag_score": 0,
            "exact_kmer_matching": 1,
            "min_ungapped_score": 20,
            "convertalis": 1,
            "alignment_output_mode": 1,
            "wrapped_scoring": 1,
            "min_aln_len": 25,
            "seq_id_mode": 1,
            "alt_ali": 2,
            "score_bias": 0.2,
            "realign": 1,
            "realign_score_bias": -0.05,
            "realign_max_seqs": 4000,
            "corr_score_weight": 0.3,
            "alignment_mode": 2,
            "evalue": 1e-4,
            "min_seq_id": 0.8,
            "cov": 0.8,
            "cov_mode": 1,
            "max_rejected": 120,
            "max_accept": 80,
            "format_mode": "4",
            "format_fields": ["query", "target", "pident", "evalue", "qcov", "tcov"],
            "search_type": 2,
            "threads": 12,
            "max_seq_len": 50000,
            "filter_hits": 1,
            "sort_results": 1,
            "chain_alignments": 1,
            "merge_query": 0,
            "strand": 2,
            "output": "/work/mmseqs_rbh",
        }
    ) == (
        "ln -s query.fastq.gz query.fastq.gz && ln -s target.fasta target.fasta && "
        "mmseqs easy-rbh query.fastq.gz target.fasta /work/mmseqs_rbh/search_results.tsv /work/mmseqs_rbh/tmp "
        "--comp-bias-corr-scale 0.7 --dbtype 1 --add-self-matches 1 -k 6 --mask 0 "
        "--mask-prob 0.7 --mask-lower-case 1 --mask-n-repeat 3 --spaced-kmer-mode 0 "
        "-s 7.5 --max-seqs 500 --split 2 --split-mode 1 --diag-score 0 --exact-kmer-matching 1 "
        "--min-ungapped-score 20 -a 1 --alignment-output-mode 1 --wrapped-scoring 1 --min-aln-len 25 "
        "--seq-id-mode 1 --alt-ali 2 --score-bias 0.2 --realign 1 --realign-score-bias -0.05 "
        "--realign-max-seqs 4000 --corr-score-weight 0.3 --alignment-mode 2 -e 0.0001 --min-seq-id 0.8 "
        "-c 0.8 --cov-mode 1 --max-rejected 120 --max-accept 80 "
        "--format-output query,target,pident,evalue,qcov,tcov --format-mode 4 --search-type 2 "
        "--threads 12 --max-seq-len 50000 --filter-hits 1 --sort-results 1 --chain-alignments 1 "
        "--merge-query 0 --strand 2"
    )
    assert node_class.render_command(
        {
            "query_fasta": "reads.fa",
            "target_source": "cached",
            "target_database": "/indexes/mmseqs",
            "dbtype": "2",
            "zdrop": 80,
            "format_mode": "1",
            "format_fields": ["query", "target"],
            "threads": 1,
            "output": "/work/mmseqs_rbh",
        }
    ).startswith(
        "ln -s reads.fa query.fa && "
        "mmseqs easy-rbh query.fa /indexes/mmseqs/database /work/mmseqs_rbh/search_results.sam /work/mmseqs_rbh/tmp "
        "--zdrop 80 --dbtype 2"
    )
    assert "--format-output" not in node_class.render_command(
        {
            "query_fasta": "reads.fa",
            "target_source": "cached",
            "target_database": "/indexes/mmseqs",
            "format_mode": "1",
            "format_fields": ["query", "target"],
            "output": "/work/mmseqs_rbh",
        }
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "mmseqs2_easy_rbh" / "search_results.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"format_mode": "1"}, tmp_path) == [
        tmp_path / "mmseqs2_easy_rbh" / "search_results.sam",
    ]
    assert node_class.PLAN_OUTPUTS({"format_mode": "3"}, tmp_path) == [
        tmp_path / "mmseqs2_easy_rbh" / "search_results.html",
    ]
    # easy-rbh writes no lookup file, so the set columns would stay empty
    assert "qset" not in info["input"]["optional"]["format_fields"][1]["options"]


def test_mmseqs2_easy_taxonomy_renders_taxonomic_assignment_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("mmseqs2_easy_taxonomy")
    info = shared_builtin_registry().object_info()["mmseqs2_easy_taxonomy"]

    assert info["output"] == ["TSV", "TXT", "TSV", "TXT"]
    assert info["output_name"] == ["lca_results", "kraken_report", "top_hit_alignments", "top_hit_report"]
    assert "10.1093/bioinformatics/btab184" in info["citation_dois"]
    assert info["input"]["required"]["query_fasta"][0] == "FASTA"
    assert info["input"]["required"]["database_type"][1]["options"] == ["amino_acid_tax", "nucleotides_tax"]
    assert info["input"]["required"]["target_database"][0] == "FILE"
    assert info["input"]["optional"]["search_type"][1]["options"] == ["0", "1", "2", "3", "4"]
    assert info["input"]["optional"]["evalue"][1]["default"] == 1
    assert info["input"]["optional"]["max_rejected"][1]["default"] == 5
    assert info["input"]["optional"]["max_accept"][1]["default"] == 30
    assert info["input"]["optional"]["mask_profile"][1]["default"] == 1
    assert info["input"]["optional"]["lca_mode"][1]["default"] == "3"
    assert info["input"]["optional"]["output_selection"][1]["default"] == ["report"]

    assert node_class.render_command(
        {
            "query_fasta": "mystery.fastq.gz",
            "database_type": "amino_acid_tax",
            "target_database": "/indexes/uniprot",
            "download_tax_db": True,
            "dbtype": "1",
            "comp_bias_corr_scale": 0.7,
            "add_self_matches": 1,
            "kmer_length": 6,
            "mask": 0,
            "mask_prob": 0.7,
            "mask_lower_case": 1,
            "mask_n_repeat": 3,
            "spaced_kmer_mode": 0,
            "sensitivity": 7.5,
            "max_seqs": 500,
            "split": 2,
            "split_mode": 1,
            "diag_score": 0,
            "exact_kmer_matching": 1,
            "min_ungapped_score": 20,
            "convertalis": 1,
            "alignment_output_mode": 1,
            "wrapped_scoring": 1,
            "min_aln_len": 25,
            "seq_id_mode": 1,
            "alt_ali": 2,
            "score_bias": 0.2,
            "realign": 1,
            "realign_score_bias": -0.05,
            "realign_max_seqs": 4000,
            "corr_score_weight": 0.3,
            "alignment_mode": 2,
            "evalue": 1e-4,
            "min_seq_id": 0.8,
            "cov": 0.8,
            "cov_mode": 1,
            "max_rejected": 12,
            "max_accept": 8,
            "mask_profile": 0,
            "e_profile": 0.002,
            "wg": 1,
            "filter_msa": 0,
            "filter_min_enable": 10,
            "max_seq_id": 0.85,
            "qid": "0.15,0.30",
            "qsc": -10,
            "profile_cov": 0.2,
            "diff": 500,
            "pseudo_cnt_mode": 1,
            "exhaustive_search": 1,
            "lca_search": 1,
            "orf_filter_e": 50,
            "orf_filter_s": 3,
            "lca_mode": "1",
            "majority": 0.7,
            "vote_mode": "2",
            "tax_lineage": "1",
            "blacklist": "12908,28384",
            "taxon_list": "2,2157",
            "search_type": 2,
            "threads": 12,
            "max_seq_len": 50000,
            "filter_hits": 1,
            "sort_results": 1,
            "chain_alignments": 1,
            "merge_query": 0,
            "output": "/work/mmseqs_taxonomy",
        }
    ) == (
        "ln -s mystery.fastq.gz query.fastq.gz && cp -r /indexes/uniprot/database* . && "
        "mmseqs createtaxdb database /work/mmseqs_taxonomy/tmp && "
        "mmseqs easy-taxonomy query.fastq.gz database /work/mmseqs_taxonomy/result /work/mmseqs_taxonomy/tmp "
        "--comp-bias-corr-scale 0.7 --dbtype 1 --add-self-matches 1 -k 6 --mask 0 "
        "--mask-prob 0.7 --mask-lower-case 1 --mask-n-repeat 3 --spaced-kmer-mode 0 "
        "-s 7.5 --max-seqs 500 --split 2 --split-mode 1 --diag-score 0 --exact-kmer-matching 1 "
        "--min-ungapped-score 20 -a 1 --alignment-output-mode 1 --wrapped-scoring 1 --min-aln-len 25 "
        "--seq-id-mode 1 --alt-ali 2 --score-bias 0.2 --realign 1 --realign-score-bias -0.05 "
        "--realign-max-seqs 4000 --corr-score-weight 0.3 --alignment-mode 2 -e 0.0001 --min-seq-id 0.8 "
        "-c 0.8 --cov-mode 1 --max-rejected 12 --max-accept 8 --mask-profile 0 --e-profile 0.002 "
        "--wg 1 --filter-msa 0 --filter-min-enable 10 --max-seq-id 0.85 --qid 0.15,0.30 "
        "--qsc -10 --cov 0.2 --diff 500 --pseudo-cnt-mode 1 --exhaustive-search 1 --lca-search 1 "
        "--orf-filter-e 50 --orf-filter-s 3 --lca-mode 1 --majority 0.7 --vote-mode 2 --tax-lineage 1 "
        "--blacklist 12908,28384 --taxon-list 2,2157 --search-type 2 --threads 12 --max-seq-len 50000 "
        "--filter-hits 1 --sort-results 1 --chain-alignments 1 --merge-query 0"
    )
    assert node_class.render_command(
        {
            "query_fasta": "reads.fa",
            "database_type": "nucleotides_tax",
            "target_database": "/indexes/nt_tax",
            "dbtype": "2",
            "zdrop": 80,
            "search_type": 3,
            "output": "/work/mmseqs_taxonomy",
        }
    ).startswith(
        "ln -s reads.fa query.fa && "
        "mmseqs easy-taxonomy query.fa /indexes/nt_tax/database /work/mmseqs_taxonomy/result /work/mmseqs_taxonomy/tmp "
        "--zdrop 80 --dbtype 2"
    )
    command_without_tax_filters = node_class.render_command(
        {
            "query_fasta": "reads.fa",
            "target_database": "/indexes/nt_tax",
            "blacklist": "",
            "taxon_list": "",
            "output": "/work/mmseqs_taxonomy",
        }
    )
    assert "--blacklist" not in command_without_tax_filters
    assert "--taxon-list" not in command_without_tax_filters
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "mmseqs2_easy_taxonomy" / "result_lca.tsv",
        tmp_path / "mmseqs2_easy_taxonomy" / "result_report",
    ]
    assert node_class.PLAN_OUTPUTS({"output_selection": ["report", "tophit_aln", "tophit_report"]}, tmp_path) == [
        tmp_path / "mmseqs2_easy_taxonomy" / "result_lca.tsv",
        tmp_path / "mmseqs2_easy_taxonomy" / "result_report",
        tmp_path / "mmseqs2_easy_taxonomy" / "result_tophit_aln",
        tmp_path / "mmseqs2_easy_taxonomy" / "result_tophit_report",
    ]
    assert node_class.PLAN_OUTPUTS({"output_selection": []}, tmp_path) == [
        tmp_path / "mmseqs2_easy_taxonomy" / "result_lca.tsv",
    ]


def test_mmseqs2_taxonomy_assignment_renders_chained_taxonomy_pipeline_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("mmseqs2_taxonomy_assignment")
    info = shared_builtin_registry().object_info()["mmseqs2_taxonomy_assignment"]

    assert info["output"] == ["TSV", "TXT", "HTML"]
    assert info["output_name"] == ["taxonomy_tsv", "kraken_report", "krona_report"]
    assert "10.1093/bioinformatics/btab184" in info["citation_dois"]
    assert info["input"]["required"]["input_fasta"][0] == "FASTA"
    assert info["input"]["required"]["database_type"][1]["options"] == ["amino_acid_tax", "nucleotides_tax"]
    assert info["input"]["required"]["target_database"][0] == "FILE"
    assert info["input"]["optional"]["sensitivity"][1]["default"] == 2
    assert info["input"]["optional"]["alignment_mode"][1]["default"] == "1"
    assert info["input"]["optional"]["evalue"][1]["default"] == 1
    assert info["input"]["optional"]["max_rejected"][1]["default"] == 5
    assert info["input"]["optional"]["max_accept"][1]["default"] == 30
    assert info["input"]["optional"]["keep_kraken_report"][1]["default"] is True
    assert info["input"]["optional"]["keep_krona_report"][1]["default"] is True
    assert info["input"]["optional"]["first_seq_as_repr"][1]["default"] == 0

    assert node_class.render_command(
        {
            "input_fasta": "mystery.fastq.gz",
            "database_type": "amino_acid_tax",
            "target_database": "/indexes/uniprot",
            "download_tax_db": True,
            "filter_taxon_list": "2,2157",
            "dbtype": "1",
            "comp_bias_corr_scale": 0.7,
            "shuffle": 0,
            "add_self_matches": 1,
            "sensitivity": 5.7,
            "kmer_length": 6,
            "target_search_mode": 1,
            "max_seqs": 500,
            "split": 2,
            "split_mode": 1,
            "diag_score": 0,
            "exact_kmer_matching": 1,
            "mask": 0,
            "mask_prob": 0.7,
            "mask_lower_case": 1,
            "mask_n_repeat": 3,
            "min_ungapped_score": 20,
            "spaced_kmer_mode": 0,
            "convertalis": 1,
            "alignment_mode": 2,
            "alignment_output_mode": 1,
            "wrapped_scoring": 1,
            "evalue": 1e-4,
            "min_seq_id": 0.8,
            "min_aln_len": 25,
            "seq_id_mode": 1,
            "alt_ali": 2,
            "cov": 0.8,
            "cov_mode": 1,
            "max_rejected": 12,
            "max_accept": 8,
            "score_bias": 0.2,
            "realign": 1,
            "realign_score_bias": -0.05,
            "realign_max_seqs": 4000,
            "corr_score_weight": 0.3,
            "exhaustive_search_filter": 1,
            "mask_profile": 0,
            "e_profile": 0.002,
            "wg": 1,
            "filter_msa": 0,
            "filter_min_enable": 10,
            "max_seq_id": 0.85,
            "qid": "0.15,0.30",
            "qsc": -10,
            "profile_cov": 0.2,
            "diff": 500,
            "pseudo_cnt_mode": 1,
            "exhaustive_search": 1,
            "lca_search": 1,
            "orf_filter_e": 50,
            "orf_filter_s": 3,
            "lca_mode": "1",
            "majority": 0.7,
            "vote_mode": "2",
            "tax_lineage": "1",
            "blacklist": "12908,28384",
            "taxon_list": "!9606",
            "rescore_mode": "2",
            "allow_deletion": 1,
            "min_length": 45,
            "max_length": 10000,
            "max_gaps": 5,
            "contig_start_mode": "1",
            "contig_end_mode": "0",
            "orf_start_mode": "2",
            "forward_frames": "1,3",
            "reverse_frames": "2",
            "translation_table": "11",
            "translate": 1,
            "use_all_table_starts": 1,
            "id_offset": 10,
            "sequence_overlap": 3,
            "sequence_split_mode": "0",
            "headers_split_mode": "1",
            "search_type": 2,
            "prefilter_mode": "1",
            "threads": 12,
            "max_seq_len": 50000,
            "filter_hits": 1,
            "sort_results": 1,
            "chain_alignments": 1,
            "merge_query": 0,
            "first_seq_as_repr": 1,
            "target_column": 2,
            "full_header": 1,
            "idx_seq_src": "2",
            "keep_kraken_report": True,
            "keep_krona_report": False,
            "output": "/work/mmseqs_taxonomy_assignment",
        }
    ) == (
        "ln -s -f mystery.fastq.gz input.gz && "
        "mmseqs createdb input.gz /work/mmseqs_taxonomy_assignment/sequenceDB --dbtype 1 --shuffle 0 && "
        "cp -r /indexes/uniprot/database* . && "
        "mmseqs createtaxdb database /work/mmseqs_taxonomy_assignment/tmp && "
        "mmseqs filtertaxseqdb database /work/mmseqs_taxonomy_assignment/database_filtered --taxon-list 2,2157 && "
        "mmseqs taxonomy /work/mmseqs_taxonomy_assignment/sequenceDB /work/mmseqs_taxonomy_assignment/database_filtered "
        "/work/mmseqs_taxonomy_assignment/output_taxonomy /work/mmseqs_taxonomy_assignment/tmp "
        "--comp-bias-corr-scale 0.7 --add-self-matches 1 -s 5.7 -k 6 --target-search-mode 1 "
        "--max-seqs 500 --split 2 --split-mode 1 --diag-score 0 --exact-kmer-matching 1 --mask 0 "
        "--mask-prob 0.7 --mask-lower-case 1 --mask-n-repeat 3 --min-ungapped-score 20 --spaced-kmer-mode 0 "
        "-a 1 --alignment-mode 2 --alignment-output-mode 1 --wrapped-scoring 1 -e 0.0001 --min-seq-id 0.8 "
        "--min-aln-len 25 --seq-id-mode 1 --alt-ali 2 -c 0.8 --cov-mode 1 --max-rejected 12 "
        "--max-accept 8 --score-bias 0.2 --realign 1 --realign-score-bias -0.05 --realign-max-seqs 4000 "
        "--corr-score-weight 0.3 --exhaustive-search-filter 1 --mask-profile 0 --e-profile 0.002 --wg 1 "
        "--filter-msa 0 --filter-min-enable 10 --max-seq-id 0.85 --qid 0.15,0.30 --qsc -10 --cov 0.2 "
        "--diff 500 --pseudo-cnt-mode 1 --exhaustive-search 1 --lca-search 1 --orf-filter-e 50 "
        "--orf-filter-s 3 --lca-mode 1 --majority 0.7 --vote-mode 2 --tax-lineage 1 --blacklist 12908,28384 "
        "--taxon-list '!9606' --allow-deletion 1 --min-length 45 --max-length 10000 "
        "--max-gaps 5 --contig-start-mode 1 --contig-end-mode 0 --orf-start-mode 2 --forward-frames 1,3 "
        "--reverse-frames 2 --translation-table 11 --use-all-table-starts 1 --id-offset 10 "
        "--sequence-overlap 3 --sequence-split-mode 0 --headers-split-mode 1 --search-type 2 --prefilter-mode 1 "
        "--threads 12 --max-seq-len 50000 --filter-hits 1 --sort-results 1 --chain-alignments 1 --merge-query 0 && "
        "mmseqs createtsv /work/mmseqs_taxonomy_assignment/sequenceDB /work/mmseqs_taxonomy_assignment/output_taxonomy "
        "/work/mmseqs_taxonomy_assignment/taxo_result.tsv --first-seq-as-repr 1 --target-column 2 --full-header 1 "
        "--idx-seq-src 2 --threads 12 && "
        "mmseqs taxonomyreport /work/mmseqs_taxonomy_assignment/database_filtered "
        "/work/mmseqs_taxonomy_assignment/output_taxonomy /work/mmseqs_taxonomy_assignment/taxo_result.txt "
        "--report-mode 0 --threads 12"
    )

    command_without_optional_reports = node_class.render_command(
        {
            "input_fasta": "reads.fa",
            "database_type": "nucleotides_tax",
            "target_database": "/indexes/nt_tax",
            "filter_taxon_list": "",
            "blacklist": "",
            "taxon_list": "",
            "dbtype": "2",
            "zdrop": 80,
            "search_type": 3,
            "keep_kraken_report": False,
            "keep_krona_report": False,
            "output": "/work/mmseqs_taxonomy_assignment",
        }
    )
    assert command_without_optional_reports.startswith(
        "ln -s -f reads.fa input && "
        "mmseqs createdb input /work/mmseqs_taxonomy_assignment/sequenceDB --dbtype 2 --shuffle 1 && "
        "mmseqs taxonomy /work/mmseqs_taxonomy_assignment/sequenceDB /indexes/nt_tax/database "
        "/work/mmseqs_taxonomy_assignment/output_taxonomy /work/mmseqs_taxonomy_assignment/tmp --zdrop 80 "
    )
    assert "createtaxdb" not in command_without_optional_reports
    assert "filtertaxseqdb" not in command_without_optional_reports
    assert "--blacklist" not in command_without_optional_reports
    assert "--taxon-list" not in command_without_optional_reports
    assert "taxonomyreport" not in command_without_optional_reports

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "mmseqs2_taxonomy_assignment" / "taxo_result.tsv",
        tmp_path / "mmseqs2_taxonomy_assignment" / "taxo_result.txt",
        tmp_path / "mmseqs2_taxonomy_assignment" / "taxo_result.html",
    ]
    assert node_class.PLAN_OUTPUTS({"keep_krona_report": False}, tmp_path) == [
        tmp_path / "mmseqs2_taxonomy_assignment" / "taxo_result.tsv",
        tmp_path / "mmseqs2_taxonomy_assignment" / "taxo_result.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"keep_kraken_report": False, "keep_krona_report": False}, tmp_path) == [
        tmp_path / "mmseqs2_taxonomy_assignment" / "taxo_result.tsv",
    ]


def test_exonerate_renders_pairwise_alignment_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("exonerate")
    info = shared_builtin_registry().object_info()["exonerate"]
    helper = _galaxy_helper(tmp_path, "exonerategff_to_gff3.py") / "exonerategff_to_gff3.py"
    quoted = shlex.quote(str(helper))

    assert info["output"] == ["GFF", "GFF3", "TXT"]
    assert info["output_name"] == ["output_gff", "output_gff3", "output_ali"]
    assert info["input"]["required"]["query"][0] == "FASTA"
    assert info["input"]["optional"]["model"][1]["options"] == ["ungapped", "est2genome", "protein2genome", "coding2coding"]
    assert "10.1186/1471-2105-6-31" in info["citation_dois"]
    assert node_class.render_command(
        {
            "query": "transcriptome.fa",
            "target": "genome.fa",
            "model": "est2genome",
            "outformat": "targetgff",
            "score": 150,
            "percent": 70.5,
            "bestn": 3,
            "minintron": 100,
            "maxintron": 200,
            "threads": 6,
            "gff3_converter": str(helper),
            "output": "/work/exonerate",
        }
    ) == (
        "exonerate --query transcriptome.fa --target genome.fa --score 150 --percent 70.5 --bestn 3 --verbose 0 "
        "--model est2genome --querytype dna --targettype dna --minintron 100 --maxintron 200 "
        "--cores ${GALAXY_SLOTS:-6} --showalignment no --showvulgar no --showtargetgff yes --showquerygff no "
        f"> /work/exonerate/output.gff && python {quoted} "
        "/work/exonerate/output.gff > /work/exonerate/output.gff3"
    )
    assert node_class.render_command(
        {
            "query": "query.fa",
            "target": "target.fa",
            "model": "ungapped",
            "outformat": "alignment",
            "output": "/work/exonerate",
        }
    ) == (
        "exonerate --query query.fa --target target.fa --score 100 --percent 0.0 --bestn 0 --verbose 0 "
        "--cores ${GALAXY_SLOTS:-1} --showalignment yes --showvulgar no > /work/exonerate/output.txt"
    )
    assert node_class.render_command(
        {
            "query": "query.fa",
            "target": "target.fa",
            "model": "protein2genome",
            "outformat": "querygff",
            "gff3_converter": str(helper),
            "output": "/work/exonerate",
        }
    ) == (
        "exonerate --query query.fa --target target.fa --score 100 --percent 0.0 --bestn 0 --verbose 0 "
        "--model protein2genome --querytype protein --targettype dna --cores ${GALAXY_SLOTS:-1} "
        "--showalignment no --showvulgar no --showtargetgff no --showquerygff yes > /work/exonerate/output.gff "
        f"&& python {quoted} /work/exonerate/output.gff > /work/exonerate/output.gff3"
    )
    assert node_class.PLAN_OUTPUTS({"outformat": "targetgff", "gff3_converter": str(helper)}, tmp_path) == [
        tmp_path / "exonerate" / "output.gff",
        tmp_path / "exonerate" / "output.gff3",
    ]
    assert node_class.PLAN_OUTPUTS({"outformat": "targetgff"}, tmp_path) == [
        tmp_path / "exonerate" / "output.gff",
    ]
    assert node_class.PLAN_OUTPUTS({"outformat": "alignment"}, tmp_path) == [
        tmp_path / "exonerate" / "output.txt",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "query FASTA is required"
    assert node_class.VALIDATE_INPUTS({"query": "query.fa"}) == "target FASTA is required"
    assert node_class.VALIDATE_INPUTS({"query": "query.fa", "target": "target.fa", "model": "bad"}) == (
        "model must be one of: ungapped, est2genome, protein2genome, coding2coding"
    )
    assert node_class.VALIDATE_INPUTS({"query": "query.fa", "target": "target.fa", "outformat": "bad"}) == (
        "outformat must be one of: targetgff, querygff, alignment"
    )
    assert node_class.VALIDATE_INPUTS({"query": "query.fa", "target": "target.fa", "score": -1}) == "score must be >= 0"
    assert node_class.VALIDATE_INPUTS({"query": "query.fa", "target": "target.fa", "percent": 101}) == (
        "percent must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"query": "query.fa", "target": "target.fa", "model": "est2genome"}) is True


def test_bwa_mem2_index_type_has_a_file_extension() -> None:
    assert file_extension_for("BWA_MEM2_INDEX") == ".bwa_mem2_index"


def test_bowtie2_index_type_has_a_file_extension() -> None:
    assert file_extension_for("BOWTIE2_INDEX") == ".bowtie2_index"


def test_galaxy_diamond_takes_only_taxon_numbers_from_a_list_file(tmp_path: Path) -> None:
    listed = tmp_path / "ids.txt"
    inputs = {"query": "q.fa", "database": "nr.dmnd", "tax_select": "file", "taxonlist": str(listed), "output": "/work"}
    with pytest.raises(ValueError, match="cannot be read"):
        _node_class("bg_diamond").render_command(inputs)
    listed.write_text("9606\nHomo sapiens\n", encoding="utf-8")
    with pytest.raises(ValueError, match="one taxon number on each line"):
        _node_class("bg_diamond").render_command(inputs)
