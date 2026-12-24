from __future__ import annotations

from pathlib import Path

import pytest

from bionodulo.execution.engine.dry_run import planned_output_map
from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_allegro_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["allegro"]

    assert info["display_name"] == "Allegro"
    assert info["category"] == "linkage"
    assert info["description"] == "Multipoint genetic linkage, haplotype, and IBD sharing analysis."
    assert info["input"]["required"]["inp_ped"][0] == "FILE"
    assert info["input"]["required"]["inp_dat"][0] == "FILE"
    assert info["input"]["optional"]["inp_map"][0] == "FILE"
    assert info["input"]["optional"]["analysis_mode"][1]["options"] == ["haplotypes", "linkage"]
    assert info["input"]["optional"]["linkage_type"][1]["options"] == ["defaults", "allele_sharing", "classical"]
    assert info["input"]["optional"]["steps_type"][1]["options"] == ["STEPS", "STEPFILE", "MAXSTEPLENGTH"]
    assert info["input"]["optional"]["pairwise_type"][1]["options"] == ["all", "genotyped", "affected", "informative"]
    assert info["output"] == ["FILE", "FILE", "FILE", "TXT", "TXT", "TXT", "TXT", "TXT"]
    assert info["output_name"] == [
        "haplotypes",
        "linkage",
        "descent",
        "linear_expression",
        "combined_crossovers",
        "combined_scores",
        "pairwise_prior",
        "pairwise_posterior",
    ]
    assert info["required_executables"] == ["allegro"]
    assert info["required_conda_packages"] == ["allegro"]
    assert info["documentation_url"] == "https://www.decode.com/software/allegro/"
    assert info["citation_dois"] == ["10.1038/ng1005-1015", "10.1038/75514"]
    assert "Allegro version 2" in info["citation_text"]
    assert "Allegro, a new computer program for multipoint linkage analysis" in info["citation_text"]
    assert "multipoint linkage analysis" in info["search_aliases"]


def test_allegro_renders_config_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("allegro")

    haplotype_inputs = {
        "inp_ped": "pedin.21",
        "inp_dat": "datain.21",
        "inp_map": "map.21",
        "analysis_mode": "haplotypes",
        "crossover": True,
        "entropy": True,
        "nplexactp": False,
        "sexspecific": True,
        "unit": "centimorgan",
        "output": "/work/allegro",
    }
    assert node_class.render_command(haplotype_inputs) == "mkdir -p /work/allegro && allegro /work/allegro/allegro.conf"
    haplotype_command = node_class.build_config(haplotype_inputs)
    assert haplotype_command.startswith("PREFILE pedin.21\nDATFILE datain.21\nMAPFILE map.21\n")
    assert "HAPLOTYPE haplo.out /work/allegro/haplotypes.ihaplo /work/allegro/descent.out inher.out\n" in haplotype_command
    assert "CROSSOVERRATE /work/allegro/combined_crossovers.txt fcombined.out\n" in haplotype_command
    assert haplotype_command.endswith("SEXSPECIFIC on\nENTROPY on\nNPLEXACTP off\nMAXMEMORY 102400\nUNIT centimorgan\nUNINFORMATIVE\n")

    linkage_command = node_class.build_config(
        {
            "inp_ped": "pedin.21",
            "inp_dat": "datain.21",
            "analysis_mode": "linkage",
            "linkage_mptspt": "spt",
            "linkage_type": "allele_sharing",
            "linkage_linexp": "lin",
            "linkage_scoring": "homoz",
            "weighting": "power:0.5",
            "steps_type": "MAXSTEPLENGTH",
            "max_step_length": 5,
            "pairwise": True,
            "pairwise_type": "affected",
            "output": "/work/allegro",
        }
    )
    assert (
        "MODEL spt lin homoz power:0.5 /work/allegro/combined_scores.txt /work/allegro/linear_expression.txt\n"
        in linkage_command
    )
    assert "MAXSTEPLENGTH 5\n" in linkage_command
    assert "PAIRWISEIBD spt affected\n" in linkage_command
    assert "SIMULATE" not in linkage_command

    assert node_class.PLAN_OUTPUTS({"analysis_mode": "haplotypes", "crossover": True}, tmp_path) == [
        tmp_path / "allegro" / "haplotypes.ihaplo",
        tmp_path / "allegro" / "descent.out",
        tmp_path / "allegro" / "combined_crossovers.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"analysis_mode": "linkage", "linkage_type": "allele_sharing"}, tmp_path) == [
        tmp_path / "allegro" / "linear_expression.txt",
        tmp_path / "allegro" / "combined_scores.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"analysis_mode": "linkage", "linkage_type": "defaults"}, tmp_path) == [
        tmp_path / "allegro" / "linkage.fparam",
        tmp_path / "allegro" / "combined_scores.txt",
    ]
    assert node_class.VALIDATE_INPUTS({"inp_ped": "", "inp_dat": "datain.21"}) == "Pedigree input is required"
    assert node_class.VALIDATE_INPUTS({"inp_ped": "pedin.21", "inp_dat": ""}) == "Recombination data input is required"
    assert node_class.VALIDATE_INPUTS(
        {"inp_ped": "pedin.21", "inp_dat": "datain.21", "analysis_mode": "bad"}
    ) == "analysis_mode must be one of: haplotypes, linkage"
    assert node_class.VALIDATE_INPUTS(
        {"inp_ped": "pedin.21", "inp_dat": "datain.21", "linkage_type": "bad"}
    ) == "linkage_type must be one of: defaults, allele_sharing, classical"
    assert node_class.VALIDATE_INPUTS(
        {
            "inp_ped": "pedin.21",
            "inp_dat": "datain.21",
            "analysis_mode": "linkage",
            "steps_type": "STEPFILE",
            "stepfile": "",
        }
    ) == "stepfile is required when steps_type is STEPFILE"
    assert node_class.VALIDATE_INPUTS(
        {
            "inp_ped": "pedin.21",
            "inp_dat": "datain.21",
            "analysis_mode": "linkage",
            "linkage_type": "classical",
            "custom_freqs": True,
            "par_freq": 1.2,
        }
    ) == "par_freq must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS(
        {"inp_ped": "pedin.21", "inp_dat": "datain.21", "analysis_mode": "linkage", "steps": 0}
    ) == "steps must be >= 1"
    assert node_class.VALIDATE_INPUTS({"inp_ped": "pedin.21", "inp_dat": "datain.21"}) is True


@pytest.mark.parametrize(
    ("inputs", "ports"),
    [
        ({"analysis_mode": "haplotypes"}, {"haplotypes": "haplotypes.ihaplo", "descent": "descent.out"}),
        (
            {"analysis_mode": "haplotypes", "crossover": True, "pairwise": True},
            {
                "haplotypes": "haplotypes.ihaplo",
                "descent": "descent.out",
                "combined_crossovers": "combined_crossovers.txt",
                "pairwise_prior": "prior.mpt",
                "pairwise_posterior": "posterior.mpt",
            },
        ),
        ({"linkage_type": "defaults"}, {"linkage": "linkage.fparam", "combined_scores": "combined_scores.txt"}),
        (
            {"linkage_type": "allele_sharing"},
            {"linear_expression": "linear_expression.txt", "combined_scores": "combined_scores.txt"},
        ),
    ],
)
def test_allegro_hands_each_file_to_its_own_port(
    tmp_path: Path, inputs: dict[str, object], ports: dict[str, str]
) -> None:
    node_class = _node_class("allegro")

    mapped = planned_output_map(node_class, node_class.PLAN_OUTPUTS(inputs, tmp_path))

    assert mapped == {port: str(tmp_path / "allegro" / name) for port, name in ports.items()}


def test_allegro_writes_the_words_its_option_file_takes() -> None:
    node_class = _node_class("allegro")
    base = {"inp_ped": "p.pre", "inp_dat": "d.dat", "output": "/w/allegro"}
    linkage = "/w/allegro/combined_scores.txt /w/allegro/linkage.fparam\n"

    # A saved "genotype" is Allegro's "genotyped"; a number for par_het is the word "het".
    saved = {**base, "pairwise": True, "pairwise_type": "genotype", "par_het": 0.5}
    assert node_class.VALIDATE_INPUTS(saved) is True
    config = node_class.build_config(saved)
    assert "PAIRWISEIBD mpt genotyped\n" in config
    assert f"MODEL mpt par  het {linkage}" in config

    classical = {**base, "linkage_type": "classical", "custom_freqs": True, "par_freq": 0.01}
    x_linked = {**classical, "xlinked": "X", "par_pen": "0.01/0.9/0.9/0.01/0.9"}
    assert node_class.VALIDATE_INPUTS(x_linked) is True
    assert f"MODEL mpt par X freq:0.01 pen:0.01/0.9/0.9/0.01/0.9 het {linkage}" in node_class.build_config(x_linked)

    weighted = {
        **base,
        "linkage_type": "allele_sharing",
        "linkage_linexp": "exp",
        "linkage_scoring": "ps:mm/mf/ff",
        "ps_weights": " 1 / 0 / 0.5 ",
    }
    assert node_class.VALIDATE_INPUTS(weighted) is True
    assert "MODEL mpt exp ps:1/0/0.5 equal /w/allegro/combined_scores.txt " in node_class.build_config(weighted)


def test_allegro_says_which_of_its_inputs_change_nothing() -> None:
    node_class = _node_class("allegro")
    optional = node_class.INPUT_TYPES()["optional"]

    for name in ("inp_map", "par_het", "sim_dloc", "sim_npre", "sim_rep", "sim_err", "sim_yield", "sim_het"):
        assert optional[name][1]["description"].startswith("No effect:"), name
    assert "male and female marker maps" in optional["sexspecific"][1]["description"]
    assert "exp model" in optional["nplexactp"][1]["description"]
    # Allegro names the prior and posterior files itself, so it has to run in the node's own folder.
    assert node_class.RUN_IN_NODE_OUTPUT_DIR is True


def test_angsd_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["angsd"]

    assert info["display_name"] == "ANGSD"
    assert info["category"] == "population_genetics"
    assert info["description"] == "Extract internal counts for ANGSD X-contamination analysis."
    assert info["input"]["required"]["input_bams"][0] == "BAM"
    assert info["input"]["required"]["input_bams"][1]["multiple"] is True
    assert info["input"]["required"]["region"][0] == "STRING"
    assert info["input"]["optional"]["bam_indices"][0] == "FILE"
    assert info["input"]["optional"]["bam_indices"][1]["multiple"] is True
    assert info["input"]["optional"]["min_mapq"][1]["default"] == 20
    assert info["input"]["optional"]["min_q"][1]["default"] == 20
    assert info["input"]["optional"]["threads"][1]["default"] == 1
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["internal_counts"]
    assert info["required_executables"] == ["angsd", "samtools"]
    assert info["required_conda_packages"] == ["angsd", "samtools", "python"]
    assert info["documentation_url"] == "http://www.popgen.dk/angsd/index.php/ANGSD"
    assert info["citation_dois"] == ["10.1186/s12859-014-0356-4", "10.7717/peerj.10947"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1186/s12859-014-0356-4",
        "https://doi.org/10.7717/peerj.10947",
    ]
    assert "ANGSD: Analysis of Next Generation Sequencing Data" in info["citation_text"]
    assert "nf-core/eager" in info["citation_text"]
    assert "ANGSD internal counts" in info["search_aliases"]


def test_angsd_renders_internal_counts_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("angsd")

    command = node_class.render_command(
        {
            "input_bams": ["sample A.bam", "sampleB.bam"],
            "bam_indices": ["sample A.bam.bai", "sampleB.bam.bai"],
            "min_mapq": 30,
            "min_q": 25,
            "region": "X:5000000-154900000",
            "threads": 4,
            "output": "/work/angsd",
        }
    )
    assert command == (
        "mkdir -p /work/angsd && touch /work/angsd/bam.filelist && "
        "ln -s 'sample A.bam' /work/angsd/sample_0.bam && "
        "ln -s 'sample A.bam.bai' /work/angsd/sample_0.bam.bai && "
        "echo /work/angsd/sample_0.bam >> /work/angsd/bam.filelist && "
        "ln -s sampleB.bam /work/angsd/sample_1.bam && "
        "ln -s sampleB.bam.bai /work/angsd/sample_1.bam.bai && "
        "echo /work/angsd/sample_1.bam >> /work/angsd/bam.filelist && "
        "angsd -bam /work/angsd/bam.filelist -out /work/angsd/output -nThreads ${GALAXY_SLOTS:-4} "
        "-doCounts 1 -iCounts 1 -minMapQ 30 -minQ 25 -r X:5000000-154900000"
    )

    command_without_indices = node_class.render_command(
        {
            "input_bams": ["sample.bam"],
            "min_mapq": 20,
            "min_q": 20,
            "region": "chr1",
            "output": "/work/angsd",
        }
    )
    assert "samtools index /work/angsd/sample_0.bam" in command_without_indices
    assert "-nThreads ${GALAXY_SLOTS:-1}" in command_without_indices

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "angsd" / "output.icnts.gz"]
    assert node_class.VALIDATE_INPUTS({"input_bams": [], "region": "chr1"}) == "at least one input BAM is required"
    assert node_class.VALIDATE_INPUTS({"input_bams": ["sample.bam"], "region": ""}) == "region is required"
    assert node_class.VALIDATE_INPUTS({"input_bams": ["sample.bam"], "region": "chr 1"}) == (
        "region format must be like 'chr' or 'chr:start-end'"
    )
    assert node_class.VALIDATE_INPUTS({"input_bams": ["sample.bam"], "region": "chr1", "min_mapq": -1}) == (
        "min_mapq must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_bams": ["sample.bam"], "region": "chr1", "min_q": -1}) == (
        "min_q must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_bams": ["sample.bam"], "region": "chr1", "threads": 0}) == (
        "threads must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_bams": ["sample.bam", "sample2.bam"], "bam_indices": ["sample.bam.bai"], "region": "chr1"}
    ) == "bam_indices must be empty or match input_bams length"
    assert node_class.VALIDATE_INPUTS({"input_bams": ["sample.bam"], "region": "chr1"}) is True


def test_angsd_contamination_exposes_galaxy_metadata_and_citation() -> None:
    info = shared_builtin_registry().object_info()["angsd_contamination"]

    assert info["display_name"] == "ANGSD X-Contamination"
    assert info["category"] == "population_genetics"
    assert info["description"] == "Estimate nuclear contamination on the X chromosome for biologically male samples."
    assert info["input"]["required"]["icnts_file"][0] == "FILE"
    assert info["input"]["required"]["hapmap_file"][0] == "FILE"
    assert info["input"]["optional"]["generate_json"][0] == "BOOLEAN"
    assert info["input"]["optional"]["generate_json"][1]["default"] is False
    assert info["output"] == ["TSV", "JSON"]
    assert info["output_name"] == ["contamination_report", "multiqc_json"]
    assert info["required_executables"] == ["contamination", "python3"]
    assert info["required_conda_packages"] == ["angsd", "samtools", "python"]
    assert info["documentation_url"] == "https://nf-co.re/modules/angsd_contamination/"
    assert info["citation_dois"] == ["10.1186/s12859-014-0356-4", "10.7717/peerj.10947"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1186/s12859-014-0356-4",
        "https://doi.org/10.7717/peerj.10947",
    ]
    assert "ANGSD: Analysis of Next Generation Sequencing Data" in info["citation_text"]
    assert "nf-core/eager" in info["citation_text"]
    assert "ANGSD X-Contamination" in info["search_aliases"]
    assert "nuclear contamination" in info["search_aliases"]


def test_angsd_contamination_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("angsd_contamination")

    command = node_class.render_command(
        {
            "icnts_file": "output.icnts.gz",
            "hapmap_file": "HapMap ChrX.gz",
            "generate_json": True,
            "script_path": "print_x_contamination.py",
            "output": "/work/angsd_contamination",
        }
    )
    assert command == (
        "mkdir -p /work/angsd_contamination && "
        "ln -s output.icnts.gz /work/angsd_contamination/counts.icnts.gz && "
        "ln -s 'HapMap ChrX.gz' /work/angsd_contamination/hapmap.gz && "
        "cd /work/angsd_contamination && "
        "contamination -a counts.icnts.gz -h hapmap.gz 2> contamination_report.out && "
        "python3 print_x_contamination.py contamination_report.out"
    )

    assert node_class.PLAN_OUTPUTS({"generate_json": False}, tmp_path) == [
        tmp_path / "angsd_contamination" / "nuclear_contamination.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"generate_json": True}, tmp_path) == [
        tmp_path / "angsd_contamination" / "nuclear_contamination.txt",
        tmp_path / "angsd_contamination" / "nuclear_contamination_mqc.json",
    ]
    assert node_class.VALIDATE_INPUTS({"icnts_file": "", "hapmap_file": "hapmap.gz"}) == "icnts_file is required"
    assert node_class.VALIDATE_INPUTS({"icnts_file": "counts.icnts.gz", "hapmap_file": ""}) == (
        "hapmap_file is required"
    )
    assert node_class.VALIDATE_INPUTS({"icnts_file": "counts.icnts", "hapmap_file": "hapmap.gz"}) == (
        "icnts_file must be a .gz file"
    )
    assert node_class.VALIDATE_INPUTS({"icnts_file": "counts.icnts.gz", "hapmap_file": "hapmap.txt"}) == (
        "hapmap_file must be a .gz file"
    )
    assert node_class.VALIDATE_INPUTS({"icnts_file": "counts.icnts.gz", "hapmap_file": "hapmap.gz"}) is True


def test_bayescan_renders_population_selection_scan_command_outputs(tmp_path: Path) -> None:
    node_class = _node_class("bayescan")
    info = shared_builtin_registry().object_info()["bayescan"]

    assert info["output"] == ["TXT", "TXT", "TXT", "TXT", "TXT", "TXT", "TXT"]
    assert info["output_name"] == [
        "log",
        "selection",
        "mcmc_trace",
        "verification",
        "acceptance_rate",
        "pilot_runs",
        "allele_frequencies",
    ]
    assert "10.1534/genetics.108.092221" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input": "population genotypes.txt",
            "discard_loci_file": "discard loci.tsv",
            "snp_genotypes_matrix": True,
            "fstats": True,
            "threads": 6,
            "sample_size": 7000,
            "thinning_interval": 20,
            "num_pilot_runs": 25,
            "length_pilot_run": 6000,
            "burn": 55000,
            "prior_odds": 12,
            "lower_prior": 0.05,
            "higher_prior": 0.95,
            "threshold": 0.2,
            "pilot_runs": True,
            "allele_frequency": True,
            "output": "/work/bayescan",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/bayescan/output_dir",
        "&&",
        "bayescan_2.1",
        "population genotypes.txt",
        "-od",
        "/work/bayescan/output_dir",
        "-d",
        "discard loci.tsv",
        "-snp",
        "-fstat",
        "-out_pilot",
        "-out_freq",
        "-o",
        "bayescan",
        "-threads",
        "6",
        "-n",
        "7000",
        "-thin",
        "20",
        "-nbp",
        "25",
        "-pilot",
        "6000",
        "-burn",
        "55000",
        "-pr_odds",
        "12",
        "-lb_fis",
        "0.05",
        "-hb_fis",
        "0.95",
        "-aflp_pc",
        "0.2",
        ">",
        "/work/bayescan/bayescan.log",
    ]

    assert node_class.PLAN_OUTPUTS(
        {"pilot_runs": True, "allele_frequency": True},
        tmp_path,
    ) == [
        tmp_path / "bayescan" / "bayescan.log",
        tmp_path / "bayescan" / "output_dir" / "bayescan_fst.txt",
        tmp_path / "bayescan" / "output_dir" / "bayescan.sel",
        tmp_path / "bayescan" / "output_dir" / "bayescan_Verif.txt",
        tmp_path / "bayescan" / "output_dir" / "bayescan_AccRte.txt",
        tmp_path / "bayescan" / "output_dir" / "bayescan_prop.txt",
        tmp_path / "bayescan" / "output_dir" / "bayescan_freq.txt",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bayescan" / "bayescan.log",
        tmp_path / "bayescan" / "output_dir" / "bayescan_fst.txt",
        tmp_path / "bayescan" / "output_dir" / "bayescan.sel",
        tmp_path / "bayescan" / "output_dir" / "bayescan_Verif.txt",
        tmp_path / "bayescan" / "output_dir" / "bayescan_AccRte.txt",
    ]


def test_bayescan_galaxy_id_exposes_existing_metadata() -> None:
    node_info = shared_builtin_registry().object_info()

    canonical_info = node_info["bayescan"]
    galaxy_info = node_info["BayeScan"]

    assert galaxy_info["display_name"] == "BayeScan (Galaxy)"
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
    assert "BayeScan" in galaxy_info["search_aliases"]


def test_bayescan_galaxy_id_renders_population_selection_scan_command_outputs(tmp_path: Path) -> None:
    node_class = _node_class("BayeScan")

    assert node_class.render_command(
        {
            "input": "population genotypes.txt",
            "snp_genotypes_matrix": True,
            "fstats": True,
            "pilot_runs": True,
            "allele_frequency": True,
            "output": "/work/BayeScan",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/BayeScan/output_dir",
        "&&",
        "bayescan_2.1",
        "population genotypes.txt",
        "-od",
        "/work/BayeScan/output_dir",
        "-snp",
        "-fstat",
        "-out_pilot",
        "-out_freq",
        "-o",
        "bayescan",
        "-threads",
        "4",
        "-n",
        "5000",
        "-thin",
        "10",
        "-nbp",
        "20",
        "-pilot",
        "5000",
        "-burn",
        "50000",
        "-pr_odds",
        "10",
        "-lb_fis",
        "0.0",
        "-hb_fis",
        "1.0",
        "-aflp_pc",
        "0.1",
        ">",
        "/work/BayeScan/bayescan.log",
    ]
    assert node_class.PLAN_OUTPUTS({"pilot_runs": True, "allele_frequency": True}, tmp_path) == [
        tmp_path / "BayeScan" / "bayescan.log",
        tmp_path / "BayeScan" / "output_dir" / "bayescan_fst.txt",
        tmp_path / "BayeScan" / "output_dir" / "bayescan.sel",
        tmp_path / "BayeScan" / "output_dir" / "bayescan_Verif.txt",
        tmp_path / "BayeScan" / "output_dir" / "bayescan_AccRte.txt",
        tmp_path / "BayeScan" / "output_dir" / "bayescan_prop.txt",
        tmp_path / "BayeScan" / "output_dir" / "bayescan_freq.txt",
    ]
