from __future__ import annotations

from pathlib import Path

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_adapter_removal_exposes_galaxy_aligned_outputs() -> None:
    info = shared_builtin_registry().object_info()["adapter_removal"]

    assert info["output"] == [
        "TEXT",
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ",
    ]
    assert info["output_name"] == [
        "output_settings",
        "output_truncated",
        "output_forward_truncated",
        "output_reverse_truncated",
        "output_interleaved_truncated",
        "output_singleton_truncated",
        "output_collapsed",
        "output_collapsed_truncated",
        "output_discarded",
    ]
    assert (
        info["citation_text"]
        == "AdapterRemoval v2: rapid adapter trimming, identification, and read merging."
    )
    # The manual of the pinned 2.3 series; the plain address opens that of 3.0.
    assert info["documentation_url"] == "https://adapterremoval.readthedocs.io/en/2.3.x/"


def test_adapter_removal_renders_single_read_defaults_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("adapter_removal")

    assert node_class.render_command(
        {
            "input_type": "single",
            "read1": "reads1.fastq.gz",
            "output": "/work/adapter_removal",
        }
    ) == (
        "ln -sf reads1.fastq.gz read1fastqsanger.gz && "
        "AdapterRemoval --file1 read1fastqsanger.gz --threads ${GALAXY_SLOTS:-8} "
        "--qualitybase 33 --qualitybase-output 33 --qualitymax 41 "
        "--adapter1 AGATCGGAAGAGCACACGTCTGAACTCCAGTCACNNNNNNATCTCGTATGCCGTCTTCTGCTTG "
        "--adapter2 AGATCGGAAGAGCGTCGTGTAGGGAAAGAGTGTAGATCTCGGTGGTCGCCGTATCATT "
        "--minadapteroverlap 0 --mm 3.0 --shift 2 --maxns 1000 --minquality 2 "
        "--minlength 15 --maxlength 4294967295 --minalignmentlength 11 "
        "--settings /work/adapter_removal/output_settings.txt "
        "--output1 /work/adapter_removal/output_truncated.fastq"
    )
    assert node_class.PLAN_OUTPUTS({"input_type": "single"}, tmp_path) == [
        tmp_path / "adapter_removal" / "output_settings.txt",
        tmp_path / "adapter_removal" / "output_truncated.fastq",
    ]


def test_adapter_removal_renders_paired_interleaved_command_and_optional_outputs(tmp_path: Path) -> None:
    node_class = _node_class("adapter_removal")

    assert node_class.render_command(
        {
            "input_type": "pair",
            "read1": "sample R1.fq.gz",
            "read2": "sample R2.fq.gz",
            "interleaved_output": "yes",
            "convert_uracils": True,
            "mask_degenerate_bases": True,
            "adapter_list": "adapters.tsv",
            "trim5p": True,
            "trim5p_mate1": 2,
            "trim5p_mate2": 3,
            "trim3p": True,
            "trim3p_mate1": 4,
            "trim3p_mate2": 5,
            "trimns": True,
            "trimqualities": True,
            "sliding_window": True,
            "window_size": 8,
            "collapse": True,
            "collapse_deterministic": True,
            "collapse_conservatively": True,
            "output_select": "output_singleton,output_collapsed,output_collapsed_truncated,output_discarded",
            "output": "/work/adapter_removal",
        }
    ) == (
        "ln -sf 'sample R1.fq.gz' read1fastqsanger.gz && "
        "ln -sf 'sample R2.fq.gz' read2fastqsanger.gz && "
        "AdapterRemoval --file1 read1fastqsanger.gz --file2 read2fastqsanger.gz "
        "--interleaved-output "
        "--threads ${GALAXY_SLOTS:-8} --qualitybase 33 --qualitybase-output 33 --qualitymax 41 "
        "--convert-uracils --mask-degenerate-bases "
        "--adapter-list adapters.tsv --minadapteroverlap 0 --mm 3.0 --shift 2 "
        "--trim5p 2 3 --trim3p 4 5 --trimns --maxns 1000 --trimqualities "
        "--trimwindows 8 --minquality 2 --minlength 15 --maxlength 4294967295 "
        "--collapse --minalignmentlength 11 --collapse-deterministic --collapse-conservatively "
        "--settings /work/adapter_removal/output_settings.txt "
        "--output1 /work/adapter_removal/output_interleaved_truncated.fastq "
        "--singleton /work/adapter_removal/output_singleton_truncated.fastq "
        "--outputcollapsed /work/adapter_removal/output_collapsed.fastq "
        "--outputcollapsedtruncated /work/adapter_removal/output_collapsed_truncated.fastq "
        "--discarded /work/adapter_removal/output_discarded.fastq"
    )
    assert node_class.PLAN_OUTPUTS(
        {
            "input_type": "pair",
            "interleaved_output": "yes",
            "output_select": [
                "output_singleton",
                "output_collapsed",
                "output_collapsed_truncated",
                "output_discarded",
            ],
        },
        tmp_path,
    ) == [
        tmp_path / "adapter_removal" / "output_settings.txt",
        tmp_path / "adapter_removal" / "output_interleaved_truncated.fastq",
        tmp_path / "adapter_removal" / "output_singleton_truncated.fastq",
        tmp_path / "adapter_removal" / "output_collapsed.fastq",
        tmp_path / "adapter_removal" / "output_collapsed_truncated.fastq",
        tmp_path / "adapter_removal" / "output_discarded.fastq",
    ]


def test_adapter_removal_passes_the_paired_output_switches() -> None:
    command = _node_class("adapter_removal").render_command(
        {
            "input_type": "pair",
            "read1": "r1.fq",
            "read2": "r2.fq",
            "combined_output": True,
            "preserve5p": True,
            "output": "/work/adapter_removal",
        }
    )

    assert "--file2 read2fastqsanger --combined-output --threads" in command
    assert " --preserve5p " in command


def test_adapter_removal_identifies_adapters_in_a_run_of_its_own(tmp_path: Path) -> None:
    node_class = _node_class("adapter_removal")
    inputs = {
        "input_type": "interleaved",
        "read1": "pairs.fq",
        "identify_adapters": True,
        "output_select": "output_discarded",
        "output": "/work/adapter_removal",
    }

    assert node_class.VALIDATE_INPUTS(inputs) is True
    command = node_class.render_command(inputs)
    assert "--file1 read1fastqsanger --interleaved-input --identify-adapters --threads" in command
    assert command.endswith(" > /work/adapter_removal/output_settings.txt")
    assert "--settings" not in command and "--output1" not in command and "--discarded" not in command
    assert node_class.PLAN_OUTPUTS(inputs, tmp_path) == [tmp_path / "adapter_removal" / "output_settings.txt"]
    # With single reads the switch does nothing, as before.
    single = {"input_type": "single", "read1": "reads.fq", "identify_adapters": True, "output": "/work/adapter_removal"}
    assert "--identify-adapters" not in node_class.render_command(single)


def test_trimn_exposes_galaxy_metadata_and_citations() -> None:
    node_info = shared_builtin_registry().object_info()["trimn"]

    assert node_info["display_name"] == "TrimN"
    assert node_info["category"] == "trimming"
    assert node_info["description"].startswith("Trim N stretches")
    assert node_info["output"] == ["FASTA"]
    assert node_info["output_name"] == ["trimmed_fasta"]
    assert node_info["required_executables"] == [
        "remove_fake_cut_sites_DNAnexus.py",
        "trim_Ns_DNAnexus.py",
        "clip_regions_DNAnexus.py",
    ]
    assert node_info["required_conda_packages"] == ["trimns_vgp"]
    assert node_info["documentation_url"] == "https://github.com/VGP/vgp-assembly/tree/master/pipeline/bionano/trimNs"
    assert node_info["citation_dois"] == ["10.1101/2020.05.22.110833", "10.1101/2020.06.30.177956"]
    assert "https://doi.org/10.1101/2020.05.22.110833" in node_info["citation_urls"]
    assert "Vertebrate Genomes Project" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "trim_Ns_DNAnexus.py" in node_info["search_aliases"]


def test_trimn_renders_three_stage_pipeline_and_output(tmp_path: Path) -> None:
    node_class = _node_class("trimn")

    assert node_class.render_command(
        {
            "fasta_in": "assembly scaffolds.fa",
            "output": "/work/trimn",
        }
    ) == (
        "remove_fake_cut_sites_DNAnexus.py 'assembly scaffolds.fa' "
        "/work/trimn/step1_out.fasta /work/trimn/step1.log && "
        "trim_Ns_DNAnexus.py 'assembly scaffolds.fa' /work/trimn/step2_out.list && "
        "clip_regions_DNAnexus.py /work/trimn/step1_out.fasta /work/trimn/step2_out.list "
        "/work/trimn/final_out.fasta"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "trimn" / "final_out.fasta"]


def test_trimn_validates_required_fasta_input() -> None:
    node_class = _node_class("trimn")

    assert node_class.VALIDATE_INPUTS({"fasta_in": ""}) == "fasta_in is required"


def test_trimn_galaxy_id_exposes_existing_metadata() -> None:
    node_info = shared_builtin_registry().object_info()

    canonical_info = node_info["trimn"]
    galaxy_info = node_info["trimns"]

    assert galaxy_info["display_name"] == "TrimN (Galaxy)"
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
    assert "trimns" in galaxy_info["search_aliases"]


def test_trimn_galaxy_id_renders_three_stage_pipeline_and_output(tmp_path: Path) -> None:
    node_class = _node_class("trimns")

    assert node_class.render_command(
        {
            "fasta_in": "assembly scaffolds.fa",
            "output": "/work/trimns",
        }
    ) == (
        "remove_fake_cut_sites_DNAnexus.py 'assembly scaffolds.fa' "
        "/work/trimns/step1_out.fasta /work/trimns/step1.log && "
        "trim_Ns_DNAnexus.py 'assembly scaffolds.fa' /work/trimns/step2_out.list && "
        "clip_regions_DNAnexus.py /work/trimns/step1_out.fasta /work/trimns/step2_out.list "
        "/work/trimns/final_out.fasta"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "trimns" / "final_out.fasta"]


def test_trimn_galaxy_id_inherits_validation() -> None:
    node_class = _node_class("trimns")

    assert node_class.VALIDATE_INPUTS({"fasta_in": ""}) == "fasta_in is required"


def test_chopper_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["chopper"]

    assert node_info["display_name"] == "Chopper"
    assert node_info["category"] == "trimming"
    assert node_info["description"] == "Filter and trim long-read FASTQ data with Chopper."
    assert node_info["output"] == ["FASTQ"]
    assert node_info["output_name"] == ["fq_filt"]
    assert node_info["required_executables"] == ["chopper", "gzip"]
    assert node_info["required_conda_packages"] == ["chopper"]
    assert node_info["documentation_url"] == "https://github.com/wdecoster/chopper"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btad311"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btad311"]
    assert "NanoPack2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "NanoFilt" in node_info["search_aliases"]
    assert node_info["input"]["required"]["input"][0] == "FASTQ"
    assert node_info["input"]["optional"]["quality"][1]["default"] == 0
    assert node_info["input"]["optional"]["maxqual"][1]["max"] == 93
    assert node_info["input"]["optional"]["trim_approach"][1]["options"] == [
        "",
        "fixed-crop",
        "trim-by-quality",
        "best-read-segment",
        "split-by-low-quality",
    ]
    assert node_info["input"]["optional"]["inverse"][1]["default"] is False


def test_chopper_renders_default_filtering_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("chopper")

    assert node_class.render_command(
        {
            "input": "reads.fastq",
            "output": "/work/chopper",
        }
    ) == (
        "chopper --input reads.fastq --threads ${GALAXY_SLOTS:-1} "
        "--quality 0 --minlength 1 --mingc 0.0 --maxgc 1.0 "
        "> /work/chopper/fq_filt.fastq"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "chopper" / "fq_filt.fastq"]


def test_chopper_renders_contaminant_trim_split_inverse_and_gzip_output(tmp_path: Path) -> None:
    node_class = _node_class("chopper")

    assert node_class.render_command(
        {
            "input": "reads with spaces.fastq.gz",
            "contam": "contaminants.fa",
            "quality": 8,
            "maxqual": 55,
            "minlength": 50,
            "maxlength": 20000,
            "mingc": 0.25,
            "maxgc": 0.8,
            "trim_approach": "split-by-low-quality",
            "cutoff": 12,
            "split_window": 3,
            "inverse": True,
            "output": "/work/chopper",
        }
    ) == (
        "chopper --input 'reads with spaces.fastq.gz' --threads ${GALAXY_SLOTS:-1} "
        "--contam contaminants.fa --quality 8 --maxqual 55 --minlength 50 --maxlength 20000 "
        "--mingc 0.25 --maxgc 0.8 --trim-approach split-by-low-quality --cutoff 12 "
        "--split-window 3 --inverse | gzip > /work/chopper/fq_filt.fastq.gz"
    )
    assert node_class.PLAN_OUTPUTS({"input": "reads.fastq.gz"}, tmp_path) == [
        tmp_path / "chopper" / "fq_filt.fastq.gz",
    ]


def test_chopper_validates_input_ranges_and_trimming_modes() -> None:
    node_class = _node_class("chopper")

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "reads.fastq", "quality": 61}) == "quality must be between 0 and 60"
    assert node_class.VALIDATE_INPUTS({"input": "reads.fastq", "mingc": -0.1}) == "mingc must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"input": "reads.fastq", "minlength": 0}) == (
        "minlength must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "reads.fastq", "trim_approach": "bad"}) == (
        "trim_approach must be one of: , fixed-crop, trim-by-quality, best-read-segment, split-by-low-quality"
    )
    assert node_class.VALIDATE_INPUTS({"input": "reads.fastq", "trim_approach": "split-by-low-quality", "split_window": 0}) == (
        "split_window must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "reads.fastq", "trim_approach": "fixed-crop", "headcrop": 10}) is True


def test_filtlong_exposes_galaxy_metadata_inputs_outputs_and_github_citation() -> None:
    node_info = shared_builtin_registry().object_info()["filtlong"]

    assert node_info["display_name"] == "filtlong"
    assert node_info["category"] == "trimming"
    assert node_info["description"] == "Filter long reads by quality, length, and optional external references with Filtlong."
    assert node_info["output"] == ["FASTQ"]
    assert node_info["output_name"] == ["outfile"]
    assert node_info["required_executables"] == ["filtlong"]
    assert node_info["required_conda_packages"] == ["filtlong"]
    assert node_info["documentation_url"] == "https://github.com/rrwick/Filtlong"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/rrwick/Filtlong"]
    assert "Filtlong" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "long-read filtering" in node_info["search_aliases"]
    assert node_info["input"]["required"]["input_file"][0] == "FASTQ"
    assert node_info["input"]["optional"]["keep_percent"][1]["max"] == 100
    assert node_info["input"]["optional"]["length_weight"][1]["default"] == 1.0
    assert node_info["input"]["optional"]["trim"][1]["default"] is False
    assert node_info["input"]["optional"]["window_size"][1]["default"] == 250


def test_filtlong_renders_default_weighted_filtering_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("filtlong")

    assert node_class.render_command(
        {
            "input_file": "reads.fastq.gz",
            "output": "/work/filtlong",
        }
    ) == (
        "filtlong --length_weight 1 --mean_q_weight 1 --window_q_weight 1 "
        "--window_size 250 reads.fastq.gz > /work/filtlong/output.fastq"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "filtlong" / "output.fastq"]


def test_filtlong_renders_thresholds_references_trim_and_split() -> None:
    node_class = _node_class("filtlong")

    assert node_class.render_command(
        {
            "input_file": "long reads.fastq.gz",
            "target_bases": "500mb",
            "keep_percent": 90,
            "min_length": "1kb",
            "max_length": "100kb",
            "min_mean_q": 7.5,
            "min_window_q": 5,
            "assembly": "assembly.fa.gz",
            "short_1": "illumina R1.fastq.gz",
            "short_2": "illumina R2.fastq.gz",
            "length_weight": 10,
            "mean_q_weight": 0.5,
            "window_q_weight": 2,
            "trim": True,
            "split": "500",
            "window_size": 300,
            "output": "/work/filtlong",
        }
    ) == (
        "filtlong --target_bases 500mb --keep_percent 90 --min_length 1kb "
        "--min_mean_q 7.5 --min_window_q 5 --max_length 100kb --assembly assembly.fa.gz "
        "--short_1 'illumina R1.fastq.gz' --short_2 'illumina R2.fastq.gz' "
        "--length_weight 10 --mean_q_weight 0.5 --window_q_weight 2 --trim --split 500 "
        "--window_size 300 'long reads.fastq.gz' > /work/filtlong/output.fastq"
    )


def test_filtlong_validates_thresholds_weights_and_unit_suffixes() -> None:
    node_class = _node_class("filtlong")

    assert node_class.VALIDATE_INPUTS({}) == "input_file is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "reads.fastq", "keep_percent": 101}) == (
        "keep_percent must be above 0 and below 100"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "reads.fastq", "min_mean_q": -1}) == (
        "min_mean_q must be above 0 and at most 100 (a percent identity, not a Phred score)"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "reads.fastq", "length_weight": -0.1}) == (
        "length_weight must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "reads.fastq", "target_bases": "5xb"}) == (
        "target_bases must be a positive number with optional k/kb/m/mb/g/gb suffix"
    )
    # Filtlong reads a decimal before the unit: 0.5k is 500.
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "reads.fastq", "split": "0.5k", "assembly": "assembly.fa"}
    ) is True
    for wrong in ("0.0001k", "5b"):
        assert node_class.VALIDATE_INPUTS({"input_file": "reads.fastq", "min_length": wrong}) == (
            "min_length must be a positive number with optional k/kb/m/mb/g/gb suffix"
        )
    assert node_class.VALIDATE_INPUTS({"input_file": "reads.fastq", "min_length": "1000"}) is True


def test_flash_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["flash"]

    assert node_info["display_name"] == "FLASH"
    assert node_info["category"] == "trimming"
    assert node_info["description"].startswith("Merge paired-end reads")
    assert node_info["output"] == [
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "TSV",
        "STATS_FILE",
        "STATS_FILE",
        "TSV",
        "TSV",
        "STATS_FILE",
        "STATS_FILE",
    ]
    assert node_info["output_name"] == [
        "merged_reads",
        "unmerged_forward_reads",
        "unmerged_reverse_reads",
        "histogram_table",
        "raw_log",
        "histogram_text",
        "innie_histogram_table",
        "outie_histogram_table",
        "innie_histogram_text",
        "outie_histogram_text",
    ]
    assert node_info["required_executables"] == ["flash"]
    assert node_info["required_conda_packages"] == ["flash"]
    assert node_info["documentation_url"] == "https://ccb.jhu.edu/software/FLASH/"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btr507"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btr507"]
    assert "fast length adjustment of short reads" in node_info["citation_text"].lower()
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "read merging" in node_info["search_aliases"]


def test_flash_renders_individual_reads_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("flash")

    assert node_class.render_command(
        {
            "layout": "individual",
            "forward": "reads R1.fastq.gz",
            "reverse": "reads R2.fastq.gz",
            "min_overlap": 12,
            "max_overlap": 80,
            "max_mismatch_density": 0.15,
            "allow_outies": True,
            "generate_histogram": True,
            "save_log": True,
            "phred_offset": 33,
            "gzip": True,
            "threads": 8,
            "output": "/work/flash",
        }
    ) == [
        "flash",
        "--threads=8",
        "-m",
        "12",
        "-M",
        "80",
        "-x",
        "0.15",
        "--allow-outies",
        "reads R1.fastq.gz",
        "reads R2.fastq.gz",
        "-p",
        "33",
        "-z",
        "-d",
        "/work/flash",
        "-o",
        "out",
        ">",
        "/work/flash/flash.log",
    ]
    assert node_class.PLAN_OUTPUTS(
        {"allow_outies": True, "generate_histogram": True, "save_log": True, "gzip": True},
        tmp_path,
    ) == [
        tmp_path / "flash" / "out.extendedFrags.fastq.gz",
        tmp_path / "flash" / "out.notCombined_1.fastq.gz",
        tmp_path / "flash" / "out.notCombined_2.fastq.gz",
        tmp_path / "flash" / "out.hist",
        tmp_path / "flash" / "flash.log",
        tmp_path / "flash" / "out.histogram",
        tmp_path / "flash" / "out.hist.innie",
        tmp_path / "flash" / "out.hist.outie",
        tmp_path / "flash" / "out.histogram.innie",
        tmp_path / "flash" / "out.histogram.outie",
    ]


def test_flash_renders_collection_reads_command_and_validates_inputs(tmp_path: Path) -> None:
    node_class = _node_class("flash")

    assert node_class.render_command(
        {
            "layout": "collection",
            "reads": {"forward": "collection_R1.fastq", "reverse": "collection_R2.fastq"},
            "min_overlap": 10,
            "max_overlap": 65,
            "max_mismatch_density": 0.25,
            "allow_outies": False,
            "generate_histogram": False,
            "save_log": False,
            "phred_offset": 64,
            "gzip": False,
            "threads": 4,
            "output": "/work/flash",
        }
    ) == [
        "flash",
        "--threads=4",
        "-m",
        "10",
        "-M",
        "65",
        "-x",
        "0.25",
        "collection_R1.fastq",
        "collection_R2.fastq",
        "-p",
        "64",
        "-d",
        "/work/flash",
        "-o",
        "out",
    ]
    assert node_class.PLAN_OUTPUTS({"allow_outies": False, "generate_histogram": False, "save_log": False}, tmp_path) == [
        tmp_path / "flash" / "out.extendedFrags.fastq",
        tmp_path / "flash" / "out.notCombined_1.fastq",
        tmp_path / "flash" / "out.notCombined_2.fastq",
        tmp_path / "flash" / "out.hist",
    ]
    assert node_class.VALIDATE_INPUTS({"layout": "individual", "forward": "r1.fastq", "reverse": ""}) == (
        "forward and reverse reads are required"
    )
    assert node_class.VALIDATE_INPUTS({"layout": "collection", "reads": {"forward": "r1.fastq"}}) == (
        "paired collection requires forward and reverse reads"
    )


def test_iuc_pear_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["iuc_pear"]

    assert node_info["display_name"] == "Pear"
    assert node_info["category"] == "trimming"
    assert node_info["description"].startswith("Merge paired-end reads")
    assert node_info["input"]["required"]["library_type"][1]["options"] == ["paired", "paired_collection"]
    assert node_info["input"]["optional"]["phred_base"][1]["default"] == "33"
    assert node_info["input"]["optional"]["outputs"][1]["multiple"] is True
    assert node_info["input"]["optional"]["outputs"][1]["default"] == ["assembled"]
    assert node_info["output"] == ["FASTQ", "FASTQ", "FASTQ", "FASTQ"]
    assert node_info["output_name"] == [
        "assembled_reads",
        "unassembled_forward_reads",
        "unassembled_reverse_reads",
        "discarded_reads",
    ]
    assert node_info["required_executables"] == ["pear"]
    assert node_info["required_conda_packages"] == ["pear"]
    assert node_info["documentation_url"] == "https://sco.h-its.org/exelixis/web/software/pear/doc.html"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btt593"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btt593"]
    assert "PEAR: a fast and accurate Illumina Paired-End reAd mergeR." in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "PEAR paired-end read merger" in node_info["search_aliases"]


def test_iuc_pear_renders_default_paired_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("iuc_pear")

    assert node_class.render_command(
        {
            "library_type": "paired",
            "forward": "forward.fastq",
            "reverse": "reverse.fastq",
            "output": "/work/iuc_pear",
        }
    ) == (
        "pear -f forward.fastq -r reverse.fastq --phred-base 33 --output /work/iuc_pear/pear "
        "--p-value 0.01 --min-overlap 10 --min-asm-length 50 --min-trim-length 1 "
        "--quality-theshold 0 --max-uncalled-base 1.0 --test-method 1 "
        "--threads ${GALAXY_SLOTS:-8} --score-method 2 --cap 40"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "iuc_pear" / "pear.assembled.fastq",
    ]


def test_iuc_pear_renders_collection_command_optional_flags_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("iuc_pear")

    assert node_class.render_command(
        {
            "library_type": "paired_collection",
            "input_collection": {"forward": "reads R1.fastq", "reverse": "reads R2.fastq"},
            "phred_base": "64",
            "pvalue": 0.001,
            "min_overlap": 12,
            "max_assembly_length": 300,
            "min_assembly_length": 40,
            "min_trim_length": 2,
            "quality_threshold": 20,
            "max_uncalled_base": 0.2,
            "test_method": "2",
            "threads": 4,
            "score_method": "3",
            "cap": 45,
            "empirical_freqs": True,
            "nbase": True,
            "outputs": ["assembled", "unassembled_forward", "unassembled_reverse", "discarded"],
            "output": "/work/iuc_pear",
        }
    ) == (
        "pear -f 'reads R1.fastq' -r 'reads R2.fastq' --phred-base 64 --output /work/iuc_pear/pear "
        "--p-value 0.001 --min-overlap 12 --max-asm-length 300 --min-asm-length 40 "
        "--min-trim-length 2 --quality-theshold 20 --max-uncalled-base 0.2 --test-method 2 "
        "--threads ${GALAXY_SLOTS:-4} --score-method 3 --cap 45 --empirical-freqs --nbase"
    )
    assert node_class.PLAN_OUTPUTS(
        {"outputs": ["assembled", "unassembled_forward", "unassembled_reverse", "discarded"]},
        tmp_path,
    ) == [
        tmp_path / "iuc_pear" / "pear.assembled.fastq",
        tmp_path / "iuc_pear" / "pear.unassembled.forward.fastq",
        tmp_path / "iuc_pear" / "pear.unassembled.reverse.fastq",
        tmp_path / "iuc_pear" / "pear.discarded.fastq",
    ]
    assert node_class.VALIDATE_INPUTS({"library_type": "paired", "forward": "r1.fastq", "reverse": ""}) == (
        "forward and reverse reads are required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"library_type": "paired_collection", "input_collection": {"forward": "r1.fastq"}}
    ) == "paired collection requires forward and reverse reads"
    assert node_class.VALIDATE_INPUTS({"library_type": "paired", "forward": "r1.fastq", "reverse": "r2.fastq", "pvalue": 1.5}) == (
        "pvalue must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"library_type": "paired", "forward": "r1.fastq", "reverse": "r2.fastq", "min_overlap": -1}) == (
        "min_overlap must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS(
        {"library_type": "paired", "forward": "r1.fastq", "reverse": "r2.fastq", "max_uncalled_base": 1.5}
    ) == "max_uncalled_base must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"library_type": "paired", "forward": "r1.fastq", "reverse": "r2.fastq", "score_method": "9"}) == (
        "score_method must be one of: 1, 2, 3"
    )
    assert node_class.VALIDATE_INPUTS({"library_type": "paired", "forward": "r1.fastq", "reverse": "r2.fastq", "outputs": ["bogus"]}) == (
        "outputs contains unsupported values: bogus"
    )
    assert node_class.VALIDATE_INPUTS({"library_type": "paired", "forward": "r1.fastq", "reverse": "r2.fastq"}) is True


def test_prinseq_exposes_galaxy_aligned_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["prinseq"]

    assert info["output"] == [
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ_LIST",
        "FASTQ_LIST",
        "FASTQ_LIST",
    ]
    assert info["output_name"] == [
        "good_sequences",
        "rejected_sequences",
        "good_sequences_1",
        "good_sequences_1_singletons",
        "rejected_sequences_1",
        "good_sequences_2",
        "good_sequences_2_singletons",
        "rejected_sequences_2",
        "good_sequences_collection",
        "singletons_collection",
        "rejected_sequences_collection",
    ]
    assert info["citation_dois"] == ["10.1093/bioinformatics/btr026"]
    assert info["required_executables"] == ["prinseq-lite.pl"]
    assert info["required_conda_packages"] == ["prinseq"]


def test_prinseq_renders_single_end_filter_and_trim_command(tmp_path: Path) -> None:
    node_class = _node_class("prinseq")

    assert node_class.render_command(
        {
            "input_singles": "reads.fastq.gz",
            "paired": False,
            "phred64": True,
            "min_len": 60,
            "min_qual_mean": 15,
            "ns_max_p": 2,
            "trim_qual_right": 20,
            "trim_qual_type": "min",
            "trim_qual_rule": "lt",
            "trim_qual_window": 1,
            "trim_qual_step": 1,
            "output": "/work/prinseq",
        }
    ) == (
        "set -eu && mkdir -p /work/prinseq/tmp && "
        "gunzip -c reads.fastq.gz > fwd.fastq && "
        "touch /work/prinseq/tmp/good_sequences.fastq /work/prinseq/tmp/rejected_sequences.fastq && "
        "prinseq-lite.pl -fastq fwd.fastq -phred64 -out_good /work/prinseq/tmp/good_sequences "
        "-out_bad /work/prinseq/tmp/rejected_sequences -min_len 60 -min_qual_mean 15 -ns_max_p 2 "
        "-trim_qual_right 20 -trim_qual_type min -trim_qual_rule lt -trim_qual_window 1 -trim_qual_step 1 && "
        "gzip -c /work/prinseq/tmp/good_sequences.fastq > /work/prinseq/good_sequences.fastq.gz && "
        "gzip -c /work/prinseq/tmp/rejected_sequences.fastq > /work/prinseq/rejected_sequences.fastq.gz"
    )

    assert node_class.PLAN_OUTPUTS({"paired": False, "input_singles": "reads.fastq.gz"}, tmp_path) == [
        tmp_path / "prinseq" / "good_sequences.fastq.gz",
        tmp_path / "prinseq" / "rejected_sequences.fastq.gz",
    ]


def test_prinseq_renders_paired_end_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("prinseq")

    assert node_class.render_command(
        {
            "input_mate1": "r1.fastq",
            "input_mate2": "r2.fastq",
            "paired": True,
            "min_len": 50,
            "min_qual_mean": 15,
            "ns_max_p": 2,
            "trim_qual_right": 20,
            "output": "/work/prinseq",
        }
    ) == (
        "set -eu && mkdir -p /work/prinseq/tmp && "
        "ln -sf r1.fastq fwd.fastq && ln -sf r2.fastq rev.fastq && "
        "touch /work/prinseq/tmp/good_sequences_1.fastq /work/prinseq/tmp/good_sequences_1_singletons.fastq "
        "/work/prinseq/tmp/rejected_sequences_1.fastq /work/prinseq/tmp/good_sequences_2.fastq "
        "/work/prinseq/tmp/good_sequences_2_singletons.fastq /work/prinseq/tmp/rejected_sequences_2.fastq && "
        "prinseq-lite.pl -fastq fwd.fastq -fastq2 rev.fastq -out_good /work/prinseq/tmp/good_sequences "
        "-out_bad /work/prinseq/tmp/rejected_sequences -min_len 50 -min_qual_mean 15 -ns_max_p 2 "
        "-trim_qual_right 20 && "
        "cp /work/prinseq/tmp/good_sequences_1.fastq /work/prinseq/good_sequences_1.fastq && "
        "cp /work/prinseq/tmp/good_sequences_1_singletons.fastq /work/prinseq/good_sequences_1_singletons.fastq && "
        "cp /work/prinseq/tmp/rejected_sequences_1.fastq /work/prinseq/rejected_sequences_1.fastq && "
        "cp /work/prinseq/tmp/good_sequences_2.fastq /work/prinseq/good_sequences_2.fastq && "
        "cp /work/prinseq/tmp/good_sequences_2_singletons.fastq /work/prinseq/good_sequences_2_singletons.fastq && "
        "cp /work/prinseq/tmp/rejected_sequences_2.fastq /work/prinseq/rejected_sequences_2.fastq"
    )

    assert node_class.PLAN_OUTPUTS({"paired": True, "compress_output": False}, tmp_path) == [
        tmp_path / "prinseq" / "good_sequences_1.fastq",
        tmp_path / "prinseq" / "good_sequences_1_singletons.fastq",
        tmp_path / "prinseq" / "rejected_sequences_1.fastq",
        tmp_path / "prinseq" / "good_sequences_2.fastq",
        tmp_path / "prinseq" / "good_sequences_2_singletons.fastq",
        tmp_path / "prinseq" / "rejected_sequences_2.fastq",
    ]
