from __future__ import annotations

from pathlib import Path

import pytest

from bionodulo.execution.engine.inputs import list_input_ports
from bionodulo.nodes.planned_outputs import outputs_by_name
from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_bax2bam_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["bax2bam"]

    assert node_info["display_name"] == "bax2bam"
    assert node_info["category"] == "conversion"
    assert node_info["description"] == "Convert PacBio basecall format bax.h5 files into BAM."
    assert node_info["output"] == ["BAM", "BAM", "BAM", "BAM", "BAM"]
    assert node_info["output_name"] == [
        "output_scrap",
        "output_subread",
        "output_hqregion",
        "output_lqregion",
        "output_polymeraseread",
    ]
    assert node_info["required_executables"] == ["bax2bam"]
    assert node_info["required_conda_packages"] == ["bax2bam"]
    assert node_info["documentation_url"] == "https://bioconda.github.io/recipes/bax2bam/README.html"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://bioconda.github.io/recipes/bax2bam/README.html"]
    assert "legacy PacBio basecall format" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "pulse features" in node_info["search_aliases"]
    assert node_info["input"]["required"]["files"][0] == "FILE"
    assert node_info["input"]["required"]["files"][1]["multiple"] is True
    assert node_info["input"]["optional"]["readtype"][1]["default"] == "--subread"
    assert node_info["input"]["optional"]["readtype"][1]["options"] == [
        "--hqregion",
        "--polymeraseread",
        "--subread",
    ]
    assert "DeletionQV" in node_info["input"]["optional"]["pulsefeatures"][1]["default"]
    assert "options" not in node_info["input"]["optional"]["pulsefeatures"][1]
    assert node_info["input"]["optional"]["losslessframes"][1]["default"] is False
    assert node_info["input"]["optional"]["internal"][1]["default"] is False


def test_bax2bam_renders_default_subread_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("bax2bam")

    assert node_class.render_command(
        {
            "files": ["set.3.bax.h5", "set.2.bax.h5", "set.1.bax.h5"],
            "output": "/work/bax2bam",
        }
    ) == (
        "bax2bam set.3.bax.h5 set.2.bax.h5 set.1.bax.h5 -o /work/bax2bam/output "
        "--subread --pulsefeatures=DeletionQV,DeletionTag,InsertionQV,IPD,MergeQV,PulseWidth,SubstitutionQV"
    )
    assert node_class.PLAN_OUTPUTS({"readtype": "--subread"}, tmp_path) == [
        tmp_path / "bax2bam" / "output.scraps.bam",
        tmp_path / "bax2bam" / "output.subreads.bam",
    ]


def test_bax2bam_renders_custom_pulse_features_and_boolean_flags() -> None:
    node_class = _node_class("bax2bam")

    assert node_class.render_command(
        {
            "files": ["movie part 1.bax.h5"],
            "readtype": "--polymeraseread",
            "pulsefeatures": ["SubstitutionTag"],
            "losslessframes": True,
            "internal": True,
            "output": "/work/bax2bam",
        }
    ) == (
        "bax2bam 'movie part 1.bax.h5' -o /work/bax2bam/output --polymeraseread "
        "--pulsefeatures=SubstitutionTag --losslessframes --internal"
    )


def test_bax2bam_plans_conditional_outputs_and_validates_options(tmp_path: Path) -> None:
    node_class = _node_class("bax2bam")

    assert node_class.PLAN_OUTPUTS({"readtype": "--hqregion"}, tmp_path) == [
        tmp_path / "bax2bam" / "output.hqregions.bam",
        tmp_path / "bax2bam" / "output.lqregions.bam",
    ]
    assert node_class.PLAN_OUTPUTS({"readtype": "--polymeraseread"}, tmp_path) == [
        tmp_path / "bax2bam" / "output.polymerase.bam",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "files is required"
    assert node_class.VALIDATE_INPUTS({"files": ["set.1.bax.h5"], "readtype": "bad"}) == (
        "readtype must be one of: --hqregion, --polymeraseread, --subread"
    )
    assert node_class.VALIDATE_INPUTS({"files": ["set.1.bax.h5"], "pulsefeatures": ["bad"]}) == (
        "pulsefeatures has no 'bad': write names from DeletionQV, DeletionTag, InsertionQV, IPD, MergeQV, "
        "PulseWidth, SubstitutionQV, SubstitutionTag, separated by commas"
    )
    assert node_class.VALIDATE_INPUTS({"files": ["set.1.bax.h5"], "readtype": "--subread"}) is True


@pytest.mark.parametrize(
    ("readtype", "ports"),
    [
        ("--subread", {"output_scrap": "output.scraps.bam", "output_subread": "output.subreads.bam"}),
        ("--hqregion", {"output_hqregion": "output.hqregions.bam", "output_lqregion": "output.lqregions.bam"}),
        ("--polymeraseread", {"output_polymeraseread": "output.polymerase.bam"}),
    ],
)
def test_bax2bam_hands_each_file_to_the_port_of_its_read_type(
    tmp_path: Path, readtype: str, ports: dict[str, str]
) -> None:
    node_class = _node_class("bax2bam")

    mapped = outputs_by_name(node_class, node_class.PLAN_OUTPUTS({"readtype": readtype}, tmp_path))

    assert mapped == {port: str(tmp_path / "bax2bam" / name) for port, name in ports.items()}


def test_bax2bam_takes_every_part_of_a_movie_linked_into_it() -> None:
    assert "files" in list_input_ports(shared_builtin_registry(), {"type": "bax2bam"})


def test_bbtools_bbduk_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["bbtools_bbduk"]

    assert node_info["display_name"] == "BBTools BBDuk"
    assert node_info["category"] == "trimming"
    assert node_info["description"].startswith("Filter, trim, and mask FASTQ reads")
    assert node_info["output"] == [
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "FASTQ",
        "TSV",
        "TSV",
        "TSV",
        "FASTA",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "STATS_FILE",
    ]
    assert node_info["output_name"] == [
        "forward_unmatched",
        "reverse_unmatched",
        "forward_matched",
        "reverse_matched",
        "singletons",
        "stats",
        "refstats",
        "rpkm",
        "dump",
        "base_composition_histogram",
        "quality_histogram",
        "quality_count_histogram",
        "average_quality_histogram",
        "boxplot_quality_histogram",
        "read_length_histogram",
        "polymer_length_histogram",
        "gc_histogram",
        "entropy_histogram",
        "log",
    ]
    assert node_info["required_executables"] == ["bbduk.sh"]
    assert node_info["required_conda_packages"] == ["bbmap", "samtools"]
    assert node_info["documentation_url"] == "https://jgi.doe.gov/data-and-tools/software-tools/bbtools/bb-tools-user-guide/bbduk-guide/"
    assert node_info["citation_dois"] == ["10.1371/journal.pone.0185056"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1371/journal.pone.0185056"]
    assert "Accurate paired shotgun read merging via overlap" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "entropy filtering" in node_info["search_aliases"]


def test_bbtools_bbduk_renders_filtering_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("bbtools_bbduk")

    assert node_class.render_command(
        {
            "input_type": "pair",
            "read1": "sample R1.fastq.gz",
            "read2": "sample R2.fastq.gz",
            "reference_type": "files",
            "reference": ["adapters.fa.gz", "phiX.fa"],
            "outputs_select": ["outu", "outm", "outs"],
            "output_stats_select": ["stats", "ref", "dump"],
            "output_hists_select": ["quhist", "lhist"],
            "ktrim": "r",
            "minlength": 30,
            "k": 23,
            "rcomp": False,
            "maskmiddle": False,
            "minkmerhits": 2,
            "minkmerfraction": 0.1,
            "mincovfraction": 0.2,
            "hammingdistance": 1,
            "qhdist": 1,
            "editdistance": 1,
            "forbidn": True,
            "trimfailures": True,
            "findbestmatch": True,
            "skipr1": True,
            "skipr2": False,
            "entropy": 0.9,
            "entropymask": "t",
            "entropywindow": 60,
            "entropyk": 6,
            "log_file": True,
            "threads": 12,
            "output": "/work/bbduk",
        }
    ) == (
        "ln -s 'sample R1.fastq.gz' /work/bbduk/forward.fastq.gz && "
        "ln -s 'sample R2.fastq.gz' /work/bbduk/reverse.fastq.gz && "
        "gunzip -c adapters.fa.gz > /work/bbduk/adapters.fa.gz.fa && "
        "ln -s phiX.fa /work/bbduk/phiX.fa.fa && "
        "bbduk.sh in=/work/bbduk/forward.fastq.gz in2=/work/bbduk/reverse.fastq.gz "
        "out=/work/bbduk/forward_unmatched.fastq out2=/work/bbduk/reverse_unmatched.fastq "
        "outm=/work/bbduk/forward_matched.fastq outm2=/work/bbduk/reverse_matched.fastq "
        "outs=/work/bbduk/singletons.fastq ref=/work/bbduk/adapters.fa.gz.fa,/work/bbduk/phiX.fa.fa "
        "k=23 ktrim=r minlength=30 rcomp=f maskmiddle=f minkmerhits=2 minkmerfraction=0.1 "
        "mincovfraction=0.2 hammingdistance=1 qhdist=1 editdistance=1 forbidn=t trimfailures=t "
        "findbestmatch=t skipr1=t skipr2=f entropy=0.9 entropymask=t entropywindow=60 entropyk=6 "
        "stats=/work/bbduk/stats.tsv refstats=/work/bbduk/refstats.tsv dump=/work/bbduk/kmer_dump.fasta "
        "qhist=/work/bbduk/quality_histogram.tsv lhist=/work/bbduk/read_length_histogram.tsv "
        "t=${GALAXY_SLOTS:-12} 2> >(tee /work/bbduk/bbduk.log >&2)"
    )
    assert node_class.render_command(
        {
            "input_type": "single",
            "read1": "reads.fastq",
            "reference_type": "keywords",
            "reference": ["adapters", "phix"],
            "outputs_select": "outu",
            "output": "/work/bbduk",
        }
    ) == (
        "ln -s reads.fastq /work/bbduk/forward.fastq && "
        "bbduk.sh in=/work/bbduk/forward.fastq out=/work/bbduk/forward_unmatched.fastq "
        "ref=adapters,phix k=27 rcomp=t maskmiddle=t minkmerhits=1 minkmerfraction=0 "
        "mincovfraction=0 hammingdistance=0 qhdist=0 editdistance=0 forbidn=f trimfailures=f "
        "findbestmatch=f skipr1=f skipr2=f t=${GALAXY_SLOTS:-4}"
    )
    assert node_class.PLAN_OUTPUTS(
        {
            "input_type": "pair",
            "outputs_select": ["outu", "outm", "outs"],
            "output_stats_select": ["stats", "ref", "dump"],
            "output_hists_select": ["quhist", "lhist"],
            "log_file": True,
        },
        tmp_path,
    ) == [
        tmp_path / "bbtools_bbduk" / "forward_unmatched.fastq",
        tmp_path / "bbtools_bbduk" / "reverse_unmatched.fastq",
        tmp_path / "bbtools_bbduk" / "forward_matched.fastq",
        tmp_path / "bbtools_bbduk" / "reverse_matched.fastq",
        tmp_path / "bbtools_bbduk" / "singletons.fastq",
        tmp_path / "bbtools_bbduk" / "stats.tsv",
        tmp_path / "bbtools_bbduk" / "refstats.tsv",
        tmp_path / "bbtools_bbduk" / "kmer_dump.fasta",
        tmp_path / "bbtools_bbduk" / "quality_histogram.tsv",
        tmp_path / "bbtools_bbduk" / "read_length_histogram.tsv",
        tmp_path / "bbtools_bbduk" / "bbduk.log",
    ]
    assert node_class.PLAN_OUTPUTS({"outputs_select": "outu"}, tmp_path) == [
        tmp_path / "bbtools_bbduk" / "forward_unmatched.fastq",
    ]
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": ""}) == "read1 FASTQ is required"
    assert node_class.VALIDATE_INPUTS({"input_type": "pair", "read1": "r1.fq", "read2": ""}) == "read2 FASTQ is required for paired input"
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq", "reference_type": "files"}) == (
        "at least one reference FASTA is required when reference_type is files"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_type": "single", "read1": "reads.fq", "outputs_select": "outu", "k": 0}
    ) == "k must be >= 1"
    assert node_class.VALIDATE_INPUTS(
        {"input_type": "single", "read1": "reads.fq", "outputs_select": "outu", "entropy": 2}
    ) == (
        "entropy must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq", "outputs_select": []}) == (
        "at least one read output must be selected"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq", "outputs_select": "outu"}) is True


def test_bbtools_bbduk_takes_its_own_references_or_files() -> None:
    node_class = _node_class("bbtools_bbduk")
    reads = {"input_type": "single", "read1": "reads.fq", "outputs_select": ["outu"], "output": "/work/bbduk"}

    # The editor offers the names as the only choices while reference_type is keywords, and a text field otherwise.
    spec = node_class.INPUT_TYPES()["optional"]["reference"][1]
    assert spec["options_when"] == {"reference_type": ["keywords"]}
    assert "phix" in spec["options"]

    files = {**reads, "reference_type": "files", "reference": ["/ref/a.fa", "/ref/b.fa"]}
    assert node_class.VALIDATE_INPUTS(files) is True
    assert "ref=/work/bbduk/a.fa.fa,/work/bbduk/b.fa.fa" in node_class.render_command(files)

    for held in (["adapters", "phix"], "adapters,phix", "PHIX", ["phix", "/ref/a.fa"], "/ref/a.fa"):
        assert node_class.VALIDATE_INPUTS({**reads, "reference_type": "keywords", "reference": held}) is True
    for held in ("phx", ["adapters", "phx"], "adapters,phx"):
        assert node_class.VALIDATE_INPUTS({**reads, "reference_type": "keywords", "reference": held}) == (
            "BBDuk has no reference named 'phx'; it knows adapters, artifacts, phix, lambda, pjet, mtst, kapa. "
            "For a FASTA file set reference_type to files"
        )


def test_bbtools_bbmerge_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["bbtools_bbmerge"]

    assert node_info["display_name"] == "BBTools BBMerge"
    assert node_info["category"] == "trimming"
    assert node_info["description"].startswith("Merge overlapping paired-end reads")
    assert node_info["output"] == ["FASTQ", "FASTQ", "TSV"]
    assert node_info["output_name"] == ["merged_reads", "unmerged_reads", "insert_length_histogram"]
    assert node_info["required_executables"] == ["bbmerge.sh"]
    assert node_info["required_conda_packages"] == ["bbmap", "samtools"]
    assert node_info["documentation_url"] == (
        "https://jgi.doe.gov/data-and-tools/software-tools/bbtools/bb-tools-user-guide/bbmerge-guide/"
    )
    assert node_info["citation_dois"] == ["10.1371/journal.pone.0185056"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1371/journal.pone.0185056"]
    assert "Accurate paired shotgun read merging via overlap" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "overlapping mates" in node_info["search_aliases"]


def test_bbtools_bbmerge_renders_merge_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("bbtools_bbmerge")

    assert node_class.render_command(
        {
            "input_type": "pair",
            "read1": "sample R1.fastq.gz",
            "read2": "sample R2.fastq.gz",
            "qtrim": "lr",
            "trimq": 12,
            "minlength_after_trim": 75,
            "qt_usequality": False,
            "ecco": True,
            "trimnonoverlapping": True,
            "mininsert": 40,
            "minoverlap": 14,
            "minq": 10,
            "maxq": 42,
            "entropy": False,
            "efilter": 7,
            "pfilter": 0.001,
            "kfilter": 0,
            "merge_usequality": False,
            "adapter1": "AAA",
            "adapter2": "TTT",
            "merge_mode": "Flat mode",
            "margin": 4,
            "mismatches": 2,
            "requireratiomatch": True,
            "strictness": "loose",
            "threads": 8,
            "memory_mb": 8192,
            "output": "/work/bbmerge",
        }
    ) == (
        "ln -s 'sample R1.fastq.gz' /work/bbmerge/forward.fastq.gz && "
        "ln -s 'sample R2.fastq.gz' /work/bbmerge/reverse.fastq.gz && "
        'if [[ "${_JAVA_OPTIONS}" != *-Xmx* && "${JAVA_TOOL_OPTIONS}" != *-Xmx* ]]; then '
        'export _JAVA_OPTIONS="${_JAVA_OPTIONS} -Xmx${GALAXY_MEMORY_MB:-8192}m -Xms256m"; fi && '
        'bbmerge.sh tmpdir="$TMPDIR" t="${GALAXY_SLOTS:-8}" '
        "in1=/work/bbmerge/forward.fastq.gz in2=/work/bbmerge/reverse.fastq.gz interleaved=f "
        "out=/work/bbmerge/merged.fastq outu=/work/bbmerge/unmerged.fastq "
        "ihist=/work/bbmerge/ihist.tabular touppercase=t qtrim=lr trimq=12 minlength=75 "
        "usejni=f nn=f ecco=t trimnonoverlapping=t mininsert=40 minoverlap=14 minq=10 maxq=42 "
        "entropy=f efilter=7 pfilter=0.001 kfilter=0 usequality=f adapter=AAA,TTT "
        "flatmode=t ratiomode=t margin=4 mismatches=2 requireratiomatch=t loose=t"
    )
    assert node_class.render_command(
        {
            "input_type": "single",
            "read1": "reads.fastq",
            "output": "/work/bbmerge",
        }
    ) == (
        "ln -s reads.fastq /work/bbmerge/forward.fastq && "
        'if [[ "${_JAVA_OPTIONS}" != *-Xmx* && "${JAVA_TOOL_OPTIONS}" != *-Xmx* ]]; then '
        'export _JAVA_OPTIONS="${_JAVA_OPTIONS} -Xmx${GALAXY_MEMORY_MB:-4096}m -Xms256m"; fi && '
        'bbmerge.sh tmpdir="$TMPDIR" t="${GALAXY_SLOTS:-2}" '
        "in=/work/bbmerge/forward.fastq interleaved=t out=/work/bbmerge/merged.fastq "
        "outu=/work/bbmerge/unmerged.fastq ihist=/work/bbmerge/ihist.tabular touppercase=t "
        "qtrim=f trimq=6 minlength=60 usejni=f nn=f ecco=f trimnonoverlapping=f "
        "mininsert=35 minoverlap=12 minq=9 maxq=41 entropy=t efilter=6 pfilter=0.00004 "
        "kfilter=41 usequality=t maxratio=0.09 ratiomargin=5.5 ratiooffset=0.55 "
        "maxmismatches=20 ratiominoverlapreduction=0 minsecondratio=0.1 default=t"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bbtools_bbmerge" / "merged.fastq",
        tmp_path / "bbtools_bbmerge" / "unmerged.fastq",
        tmp_path / "bbtools_bbmerge" / "ihist.tabular",
    ]
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": ""}) == "read1 FASTQ is required"
    assert node_class.VALIDATE_INPUTS({"input_type": "pair", "read1": "r1.fq", "read2": ""}) == (
        "read2 FASTQ is required for paired input"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "bad", "read1": "reads.fq"}) == (
        "input_type must be one of: single, pair, paired"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq", "threads": 0}) == (
        "threads must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq", "pfilter": -1}) == (
        "pfilter must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq"}) is True


def test_bbtools_bbnorm_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["bbtools_bbnorm"]

    assert node_info["display_name"] == "BBTools BBNorm"
    assert node_info["category"] == "qc"
    assert node_info["description"].startswith("Normalize sequencing coverage")
    assert node_info["output"] == ["FASTQ", "FASTQ", "FASTQ_LIST", "FASTQ", "TSV", "TSV"]
    assert node_info["output_name"] == [
        "normalised_R1",
        "normalised_R2",
        "normalised_pair",
        "discarded_reads",
        "kmer_hist_input",
        "kmer_hist_output",
    ]
    assert node_info["required_executables"] == ["bbnorm.sh"]
    assert node_info["required_conda_packages"] == ["bbmap", "samtools"]
    assert node_info["documentation_url"] == "https://jgi.doe.gov/data-and-tools/software-tools/bbtools/bb-tools-user-guide/bbnorm-guide/"
    assert node_info["citation_dois"] == ["10.1371/journal.pone.0185056"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1371/journal.pone.0185056"]
    assert "Accurate paired shotgun read merging via overlap" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "coverage normalization" in node_info["search_aliases"]


def test_bbtools_bbnorm_renders_normalization_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("bbtools_bbnorm")

    assert node_class.render_command(
        {
            "input_type": "PE_2files",
            "read1": "sample R1.fastq.gz",
            "read2": "sample R2.fastq.gz",
            "target": 80,
            "maxdepth": 120,
            "mindepth": 8,
            "minkmers": 20,
            "percentile": 60,
            "uselowerdepth": False,
            "deterministic": False,
            "fixspikes": True,
            "passes": 3,
            "k": 29,
            "bits": 8,
            "hashes": 4,
            "prefilter": True,
            "prehashes": 3,
            "prefilterbits": 2,
            "prefiltersize": 0.25,
            "buildpasses": 2,
            "minq": 10,
            "minprob": 0.7,
            "rdk": False,
            "hdp": 91,
            "ldp": 20,
            "tossbadreads": True,
            "requirebothbad": True,
            "errordetectratio": 130,
            "highthresh": 13,
            "lowthresh": 4,
            "ecc": True,
            "ecclimit": 4,
            "errorcorrectratio": 150,
            "echighthresh": 24,
            "eclowthresh": 3,
            "eccmaxqual": 40,
            "meo": True,
            "mue": False,
            "overlap": True,
            "save_discarded_reads": True,
            "save_kmer_hists": True,
            "threads": 10,
            "memory_mb": 8192,
            "output": "/work/bbnorm",
        }
    ) == (
        "ln -s 'sample R1.fastq.gz' /work/bbnorm/forward.fastq.gz && "
        "ln -s 'sample R2.fastq.gz' /work/bbnorm/reverse.fastq.gz && "
        'if [[ "${_JAVA_OPTIONS}" != *-Xmx* && "${JAVA_TOOL_OPTIONS}" != *-Xmx* ]]; then '
        'export _JAVA_OPTIONS="${_JAVA_OPTIONS} -Xmx${GALAXY_MEMORY_MB:-8192}m -Xms256m"; fi && '
        'bbnorm.sh tmpdir="$TMPDIR" t="${GALAXY_SLOTS:-10}" '
        "in1=/work/bbnorm/forward.fastq.gz in2=/work/bbnorm/reverse.fastq.gz interleaved=f "
        "out=/work/bbnorm/normalised_R1.fastq out2=/work/bbnorm/normalised_R2.fastq "
        "outt=/work/bbnorm/discarded.fastq touppercase=t "
        "hist=/work/bbnorm/kmer_hist_input.tabular histout=/work/bbnorm/kmer_hist_output.tabular "
        "k=29 bits=8 hashes=4 prefilter=t prehashes=3 prefilterbits=2 prefiltersize=0.25 "
        "buildpasses=2 minq=10 minprob=0.7 rdk=f fixspikes=t target=80 maxdepth=120 "
        "mindepth=8 minkmers=20 percentile=60 uselowerdepth=f deterministic=f passes=3 "
        "hdp=91 ldp=20 tossbadreads=t requirebothbad=t errordetectratio=130 highthresh=13 lowthresh=4 "
        "ecc=t ecclimit=4 errorcorrectratio=150 echighthresh=24 eclowthresh=3 eccmaxqual=40 meo=t mue=f overlap=t"
    )
    assert node_class.render_command(
        {
            "input_type": "single_end",
            "read1": "reads.fastq",
            "output": "/work/bbnorm",
        }
    ) == (
        "ln -s reads.fastq /work/bbnorm/forward.fastq && "
        'if [[ "${_JAVA_OPTIONS}" != *-Xmx* && "${JAVA_TOOL_OPTIONS}" != *-Xmx* ]]; then '
        'export _JAVA_OPTIONS="${_JAVA_OPTIONS} -Xmx${GALAXY_MEMORY_MB:-4096}m -Xms256m"; fi && '
        'bbnorm.sh tmpdir="$TMPDIR" t="${GALAXY_SLOTS:-2}" '
        "in=/work/bbnorm/forward.fastq interleaved=f out=/work/bbnorm/normalised_R1.fastq "
        "touppercase=t k=31 bits=16 hashes=3 buildpasses=1 minq=6 minprob=0.5 rdk=t "
        "fixspikes=f target=100 maxdepth=-1 mindepth=5 minkmers=15 percentile=54 "
        "uselowerdepth=t deterministic=t passes=2 hdp=90 ldp=25 tossbadreads=f requirebothbad=f "
        "errordetectratio=125 highthresh=12 lowthresh=3"
    )
    assert node_class.PLAN_OUTPUTS(
        {"input_type": "PE_2files", "save_discarded_reads": True, "save_kmer_hists": True},
        tmp_path,
    ) == [
        tmp_path / "bbtools_bbnorm" / "normalised_R1.fastq",
        tmp_path / "bbtools_bbnorm" / "normalised_R2.fastq",
        tmp_path / "bbtools_bbnorm" / "discarded.fastq",
        tmp_path / "bbtools_bbnorm" / "kmer_hist_input.tabular",
        tmp_path / "bbtools_bbnorm" / "kmer_hist_output.tabular",
    ]
    assert node_class.PLAN_OUTPUTS({"input_type": "paired"}, tmp_path) == [
        tmp_path / "bbtools_bbnorm" / "normalised_R1.fastq",
        tmp_path / "bbtools_bbnorm" / "normalised_R2.fastq",
    ]
    assert node_class.VALIDATE_INPUTS({"input_type": "single_end", "read1": ""}) == "read1 FASTQ is required"
    assert node_class.VALIDATE_INPUTS({"input_type": "PE_2files", "read1": "r1.fq", "read2": ""}) == (
        "read2 FASTQ is required for paired input"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "bad", "read1": "reads.fq"}) == (
        "input_type must be one of: single_end, PE_1file, PE_2files, paired"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single_end", "read1": "reads.fq", "target": 0}) == (
        "target must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single_end", "read1": "reads.fq", "percentile": 101}) == (
        "percentile must be between 1 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single_end", "read1": "reads.fq"}) is True


def test_bbtools_tadpole_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["bbtools_tadpole"]

    assert node_info["display_name"] == "BBTools Tadpole"
    assert node_info["category"] == "assembly"
    assert node_info["description"].startswith("Assemble, extend, or correct reads")
    assert node_info["output"] == ["FASTQ", "FASTQ", "FASTA", "FASTA"]
    assert node_info["output_name"] == ["output", "reverse_output", "fastadump", "contigs"]
    assert node_info["required_executables"] == ["tadpole.sh"]
    assert node_info["required_conda_packages"] == ["bbmap", "samtools"]
    assert node_info["documentation_url"] == "https://bbmap.org/tools/tadpole"
    assert node_info["citation_dois"] == ["10.1371/journal.pone.0185056"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1371/journal.pone.0185056"]
    assert "Accurate paired shotgun read merging via overlap" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "kmer assembler" in node_info["search_aliases"]


def test_bbtools_tadpole_renders_mode_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("bbtools_tadpole")

    assert node_class.render_command(
        {
            "input_type": "pair",
            "read1": "sample R1.fastq.gz",
            "read2": "sample R2.fastq.gz",
            "mode": "correct",
            "fastadump": True,
            "mincounttodump": 3,
            "threads": 9,
            "output": "/work/tadpole",
        }
    ) == (
        "ln -s 'sample R1.fastq.gz' /work/tadpole/forward.fastq.gz && "
        "ln -s 'sample R2.fastq.gz' /work/tadpole/reverse.fastq.gz && "
        "tadpole.sh in=/work/tadpole/forward.fastq.gz in2=/work/tadpole/reverse.fastq.gz "
        "fastadump=t mincounttodump=3 dump=/work/tadpole/fastadump.fasta "
        "out=/work/tadpole/output.fastq out2=/work/tadpole/reverse_output.fastq "
        "mode=correct threads=${GALAXY_SLOTS:-9} overwrite=true"
    )
    assert node_class.render_command(
        {
            "input_type": "single",
            "read1": "reads.fastq",
            "mode": "contig",
            "fastadump": False,
            "output": "/work/tadpole",
        }
    ) == (
        "ln -s reads.fastq /work/tadpole/forward.fastq && "
        "tadpole.sh in=/work/tadpole/forward.fastq fastadump=f mincounttodump=1 "
        "out=/work/tadpole/contigs.fasta mode=contig threads=${GALAXY_SLOTS:-4} overwrite=true"
    )
    assert node_class.PLAN_OUTPUTS({"input_type": "pair", "mode": "correct", "fastadump": True}, tmp_path) == [
        tmp_path / "bbtools_tadpole" / "output.fastq",
        tmp_path / "bbtools_tadpole" / "reverse_output.fastq",
        tmp_path / "bbtools_tadpole" / "fastadump.fasta",
    ]
    contig_paths = node_class.PLAN_OUTPUTS({"input_type": "pair", "mode": "contig", "fastadump": True}, tmp_path)
    assert contig_paths == [
        tmp_path / "bbtools_tadpole" / "contigs.fasta",
        tmp_path / "bbtools_tadpole" / "fastadump.fasta",
    ]
    assert node_class.MAP_PLANNED_OUTPUTS(contig_paths) == {
        "contigs": contig_paths[0],
        "output": contig_paths[0],
        "fastadump": contig_paths[1],
    }
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": ""}) == "read1 FASTQ is required"
    assert node_class.VALIDATE_INPUTS({"input_type": "pair", "read1": "r1.fq", "read2": ""}) == (
        "read2 FASTQ is required for paired input"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq", "mode": "bad"}) == (
        "mode must be one of: contig, extend, correct"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq", "mincounttodump": 0}) == (
        "mincounttodump must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq"}) is True


def test_bbtools_callvariants_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["bbtools_callvariants"]

    assert node_info["display_name"] == "BBTools CallVariants"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("Call variants from aligned BAM files")
    assert node_info["output"] == ["VCF", "TSV", "TSV", "TSV"]
    assert node_info["output_name"] == ["variants", "score_histogram", "zygosity_histogram", "quality_histogram"]
    assert node_info["required_executables"] == ["callvariants.sh"]
    assert node_info["required_conda_packages"] == ["bbmap", "samtools"]
    assert node_info["documentation_url"] == "https://bbmap.org/tools/callvariants"
    assert node_info["citation_dois"] == ["10.1371/journal.pone.0185056"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1371/journal.pone.0185056"]
    assert "Accurate paired shotgun read merging via overlap" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "variant caller" in node_info["search_aliases"]


def test_bbtools_callvariants_renders_variant_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("bbtools_callvariants")

    assert node_class.render_command(
        {
            "input": "sample alignments.bam",
            "reference": "reference genome.fa",
            "ploidy": 2,
            "output_format": "vcf",
            "output_variant_score_hist": True,
            "output_zygosity_hist": True,
            "output_quality_hist": True,
            "threads": 7,
            "output": "/work/callvariants",
        }
    ) == (
        "ln -s 'sample alignments.bam' /work/callvariants/sample_alignments.bam.bam && "
        "callvariants.sh in=/work/callvariants/sample_alignments.bam.bam threads=${GALAXY_SLOTS:-7} "
        "'ref=reference genome.fa' ploidy=2 shist=/work/callvariants/score_histogram.tsv "
        "zhist=/work/callvariants/zygosity_histogram.tsv qhist=/work/callvariants/quality_histogram.tsv "
        "vcf=out.vcf && mv out.vcf /work/callvariants/variants.vcf"
    )
    assert node_class.render_command(
        {
            "input": "mapped.bam",
            "reference": "ref.fa",
            "output_format": "gff",
            "output": "/work/callvariants",
        }
    ) == (
        "ln -s mapped.bam /work/callvariants/mapped.bam.bam && "
        "callvariants.sh in=/work/callvariants/mapped.bam.bam threads=${GALAXY_SLOTS:-4} "
        "ref=ref.fa ploidy=1 outgff=out.gff && mv out.gff /work/callvariants/variants.gff"
    )
    assert node_class.PLAN_OUTPUTS(
        {
            "output_format": "vcf",
            "output_variant_score_hist": True,
            "output_zygosity_hist": True,
            "output_quality_hist": True,
        },
        tmp_path,
    ) == [
        tmp_path / "bbtools_callvariants" / "variants.vcf",
        tmp_path / "bbtools_callvariants" / "score_histogram.tsv",
        tmp_path / "bbtools_callvariants" / "zygosity_histogram.tsv",
        tmp_path / "bbtools_callvariants" / "quality_histogram.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"output_format": "txt"}, tmp_path) == [
        tmp_path / "bbtools_callvariants" / "variants.txt",
    ]
    assert node_class.VALIDATE_INPUTS({"input": "", "reference": "ref.fa"}) == "input BAM is required"
    assert node_class.VALIDATE_INPUTS({"input": "mapped.bam", "reference": ""}) == "reference FASTA is required"
    assert node_class.VALIDATE_INPUTS({"input": "mapped.bam", "reference": "ref.fa", "ploidy": 0}) == (
        "ploidy must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "mapped.bam", "reference": "ref.fa", "output_format": "bad"}) == (
        "output_format must be one of: vcf, gff, txt"
    )
    assert node_class.VALIDATE_INPUTS({"input": "mapped.bam", "reference": "ref.fa"}) is True


def test_bbtools_bbmap_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["bbtools_bbmap"]

    assert node_info["display_name"] == "BBTools BBMap"
    assert node_info["category"] == "alignment"
    assert node_info["description"].startswith("Map short reads")
    assert node_info["output"] == ["BAM", "BAM", "BAM"]
    assert node_info["output_name"] == ["all_reads", "unmapped_reads", "mapped_reads"]
    assert node_info["required_executables"] == ["bbmap.sh", "samtools"]
    assert node_info["required_conda_packages"] == ["bbmap", "samtools"]
    assert node_info["documentation_url"] == "https://jgi.doe.gov/data-and-tools/software-tools/bbtools/bb-tools-user-guide/bbmap-guide/"
    assert node_info["citation_dois"] == ["10.1371/journal.pone.0185056"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1371/journal.pone.0185056"]
    assert "Accurate paired shotgun read merging via overlap" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "short-read aligner" in node_info["search_aliases"]


def test_bbtools_bbmap_idfilter_offers_every_percentage() -> None:
    declared = _node_class("bbtools_bbmap").INPUT_TYPES()["optional"]["idfilter"]

    # BBTools reads a value above 1 as percent; a maximum of 1 left only "off" and "identical".
    assert declared[0] == "INT"
    assert (declared[1]["min"], declared[1]["max"]) == (0, 100)


def test_bbtools_bbmap_renders_alignment_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("bbtools_bbmap")

    assert node_class.render_command(
        {
            "input_type": "pair",
            "read1": "sample R1.fastq.gz",
            "read2": "sample R2.fastq.gz",
            "reference": "reference genome.fa",
            "output_sort": "unsorted",
            "maxindel": 20000,
            "strictmaxindel": True,
            "minid": 0.85,
            "local": True,
            "ambiguous": "all",
            "qtrim": "lr",
            "trimq": 12,
            "secondary": True,
            "maxsites": 9,
            "idfilter": 1,
            "threads": 6,
            "output": "/work/bbmap",
        }
    ) == (
        "ln -s 'sample R1.fastq.gz' /work/bbmap/forward.fastq.gz && "
        "ln -s 'sample R2.fastq.gz' /work/bbmap/reverse.fastq.gz && "
        "bbmap.sh nodisk=f 'ref=reference genome.fa' k=13 usemodulo=f rebuild=f "
        "in=/work/bbmap/forward.fastq.gz in2=/work/bbmap/reverse.fastq.gz "
        "fastareadlen=500 unpigz=f touppercase=t reads=-1 samplerate=1 skipreads=0 "
        "maxindel=20000 strictmaxindel=t tipsearch=100 minid=0.85 minhits=1 local=t "
        "perfectmode=f semiperfectmode=f threads=${GALAXY_SLOTS:-6} ambiguous=all "
        "samestrandpairs=f requirecorrectstrand=t killbadpairs=f pairedonly=f rcomp=f rcompmate=f "
        "pairlen=32000 rescuedist=1200 rescuemismatches=32 averagepairdist=100 deterministic=f "
        "bandwidthratio=0 bandwidth=0 usejni=f maxsites2=800 ignorefrequentkmers=t excludefraction=0.03 "
        "greedy=t kfilter=0 qin=auto qout=auto qtrim=lr untrim=f trimq=12 mintrimlength=60 "
        "fakefastaquality=-1 ignorebadquality=f usequality=t minaveragequality=0 maqb=0 idfilter=1 "
        "subfilter=-1 insfilter=-1 delfilter=-1 indelfilter=-1 editfilter=-1 inslenfilter=-1 "
        "dellenfilter=-1 nfilter=-1 secondary=t maxsites=9 sssr=0.95 ssao=f quickmatch=f "
        "trimreaddescriptions=f machineout=f printunmappedcount=f renamebyinsert=f "
        "out=all_reads.bam outu=unmapped_reads.bam outm=mapped_reads.bam && "
        "mv all_reads.bam /work/bbmap/all_reads.bam && "
        "mv unmapped_reads.bam /work/bbmap/unmapped_reads.bam && "
        "mv mapped_reads.bam /work/bbmap/mapped_reads.bam"
    )
    coordinate_command = node_class.render_command(
        {
            "input_type": "single",
            "read1": "reads.fastq",
            "reference": "ref.fa",
            "output_sort": "coordinate",
            "output": "/work/bbmap",
        }
    )
    assert "samtools sort --no-PG -@${GALAXY_SLOTS:-4}" in coordinate_command
    assert "-o /work/bbmap/all_reads.bam all_reads.bam" in coordinate_command
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bbtools_bbmap" / "all_reads.bam",
        tmp_path / "bbtools_bbmap" / "unmapped_reads.bam",
        tmp_path / "bbtools_bbmap" / "mapped_reads.bam",
    ]
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "", "reference": "ref.fa"}) == (
        "read1 FASTQ is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "pair", "read1": "r1.fq", "read2": "", "reference": "ref.fa"}) == (
        "read2 FASTQ is required for paired input"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq", "reference": ""}) == (
        "reference FASTA is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq", "reference": "ref.fa", "output_sort": "bad"}) == (
        "output_sort must be one of: coordinate, name, unsorted"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "single", "read1": "reads.fq", "reference": "ref.fa"}) is True


def test_art_illumina_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["art_illumina"]

    assert node_info["display_name"] == "ART Illumina"
    assert node_info["category"] == "simulation"
    assert node_info["description"].startswith("Simulate Illumina sequencing reads")
    assert node_info["input"]["required"]["input_seq_file"][0] == "FASTA"
    assert node_info["input"]["required"]["generate_choice"][1]["options"] == [
        "single_end",
        "paired_end",
        "mate_pair",
    ]
    assert node_info["input"]["optional"]["rndSeed"][1]["default"] == -1
    assert node_info["output"] == ["FASTQ", "FASTQ", "FASTQ", "SAM", "TEXT", "TEXT", "TEXT"]
    assert node_info["output_name"] == [
        "output_fq1_single",
        "output_fq1_paired",
        "output_fq2_paired",
        "output_sam",
        "output_aln1_single",
        "output_aln1_paired",
        "output_aln2_paired",
    ]
    assert node_info["required_executables"] == ["art_illumina"]
    assert node_info["required_conda_packages"] == ["art"]
    assert node_info["documentation_url"] == "https://www.niehs.nih.gov/research/resources/software/biostatistics/art"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btr708"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btr708"]
    assert "ART: a next-generation sequencing read simulator" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "Illumina read simulator" in node_info["search_aliases"]


def test_art_illumina_renders_single_end_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("art_illumina")

    assert node_class.render_command(
        {
            "input_seq_file": "reference.fa",
            "fold_coverage": 20,
            "read_length": 200,
            "generate_choice": "single_end",
            "aln": True,
            "sam": True,
            "rndSeed": 42,
            "output": "/work/art_illumina",
        }
    ) == (
        "art_illumina --samout --in reference.fa --len 200 --fcov 20 --insRate 0.00009 "
        "--insRate2 0.00015 --delRate 0.00011 --delRate2 0.00023 --rndSeed 42 "
        "--out /work/art_illumina/output"
    )
    assert node_class.render_command(
        {
            "input_seq_file": "reference.fa",
            "fold_coverage": 20,
            "read_length": 100,
            "generate_choice": "single_end",
            "aln": False,
            "sam": False,
            "amplicon": True,
            "output": "/work/art_illumina",
        }
    ) == (
        "art_illumina --noALN --in reference.fa --len 100 --fcov 20 --amplicon "
        "--insRate 0.00009 --insRate2 0.00015 --delRate 0.00011 --delRate2 0.00023 "
        "--out /work/art_illumina/output"
    )
    assert node_class.PLAN_OUTPUTS({"generate_choice": "single_end", "aln": True, "sam": True}, tmp_path) == [
        tmp_path / "art_illumina" / "output.fq",
        tmp_path / "art_illumina" / "output.sam",
        tmp_path / "art_illumina" / "output.aln",
    ]


def test_art_illumina_renders_paired_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("art_illumina")

    assert node_class.render_command(
        {
            "input_seq_file": "reference genome.fa",
            "fold_coverage": 30,
            "read_length": 150,
            "generate_choice": "paired_end",
            "fragment_size": 350,
            "fragment_sd": 25,
            "aln": True,
            "sam": True,
            "amplicon": True,
            "insRate": 0.001,
            "insRate2": 0.002,
            "delRate": 0.003,
            "delRate2": 0.004,
            "rndSeed": 99,
            "output": "/work/art_illumina",
        }
    ) == (
        "art_illumina --samout --paired --mflen 350 --sdev 25 --in 'reference genome.fa' "
        "--len 150 --fcov 30 --amplicon --insRate 0.001 --insRate2 0.002 --delRate 0.003 "
        "--delRate2 0.004 --rndSeed 99 --out /work/art_illumina/output"
    )
    assert node_class.render_command(
        {
            "input_seq_file": "reference.fa",
            "fold_coverage": 20,
            "read_length": 100,
            "generate_choice": "mate_pair",
            "fragment_size": 500,
            "fragment_sd": 50,
            "aln": False,
            "sam": False,
            "rndSeed": -1,
            "output": "/work/art_illumina",
        }
    ) == (
        "art_illumina --noALN --matepair --mflen 500 --sdev 50 --in reference.fa --len 100 "
        "--fcov 20 --insRate 0.00009 --insRate2 0.00015 --delRate 0.00011 "
        "--delRate2 0.00023 --out /work/art_illumina/output"
    )
    assert node_class.PLAN_OUTPUTS({"generate_choice": "paired_end", "aln": True, "sam": True}, tmp_path) == [
        tmp_path / "art_illumina" / "output1.fq",
        tmp_path / "art_illumina" / "output2.fq",
        tmp_path / "art_illumina" / "output.sam",
        tmp_path / "art_illumina" / "output1.aln",
        tmp_path / "art_illumina" / "output2.aln",
    ]
    assert node_class.PLAN_OUTPUTS({"generate_choice": "mate_pair", "aln": False, "sam": False}, tmp_path) == [
        tmp_path / "art_illumina" / "output1.fq",
        tmp_path / "art_illumina" / "output2.fq",
    ]
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "", "generate_choice": "single_end"}) == (
        "input_seq_file is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "bad"}) == (
        "generate_choice must be one of: single_end, paired_end, mate_pair"
    )
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "single_end", "read_length": 0}) == (
        "read_length must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "single_end", "fold_coverage": 0}) == (
        "fold_coverage must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_seq_file": "ref.fa", "generate_choice": "paired_end", "fragment_size": 0}
    ) == "fragment_size must be >= 1 for paired_end input"
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "single_end"}) is True


def test_art_454_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["art_454"]

    assert node_info["display_name"] == "ART 454"
    assert node_info["category"] == "simulation"
    assert node_info["description"].startswith("Simulate Roche 454 pyrosequencing reads")
    assert node_info["input"]["required"]["input_seq_file"][0] == "FASTA"
    assert node_info["input"]["required"]["generate_choice"][1]["options"] == ["single_end", "paired_end"]
    assert node_info["input"]["optional"]["t"][1]["default"] is False
    assert node_info["input"]["optional"]["c"][1].get("default") is None
    assert node_info["input"]["optional"]["rndSeed"][1]["default"] == -1
    assert node_info["output"] == ["FASTQ", "FASTQ", "FASTQ", "SAM", "TEXT", "TEXT", "TEXT"]
    assert node_info["output_name"] == [
        "output_fq1_single",
        "output_fq1_paired",
        "output_fq2_paired",
        "output_sam",
        "output_aln1_single",
        "output_aln1_paired",
        "output_aln2_paired",
    ]
    assert node_info["required_executables"] == ["art_454"]
    assert node_info["required_conda_packages"] == ["art"]
    assert node_info["documentation_url"] == "https://www.niehs.nih.gov/research/resources/software/biostatistics/art"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btr708"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btr708"]
    assert "ART: a next-generation sequencing read simulator" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "454 pyrosequencing simulator" in node_info["search_aliases"]


def test_art_454_renders_single_end_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("art_454")

    assert node_class.render_command(
        {
            "input_seq_file": "reference.fa",
            "fold_coverage": 20,
            "generate_choice": "single_end",
            "aln": True,
            "sam": True,
            "t": True,
            "c": 200,
            "rndSeed": 42,
            "output": "/work/art_454",
        }
    ) == "art_454 -t -a -s -r 42 -c 200 reference.fa /work/art_454/output 20"
    assert node_class.render_command(
        {
            "input_seq_file": "reference.fa",
            "fold_coverage": 20,
            "generate_choice": "single_end",
            "amplicon": True,
            "reads_per_amplicon": 100,
            "aln": False,
            "sam": False,
            "rndSeed": -1,
            "output": "/work/art_454",
        }
    ) == "art_454 -A reference.fa /work/art_454/output 100"
    assert node_class.PLAN_OUTPUTS(
        {"generate_choice": "single_end", "aln": True, "sam": True},
        tmp_path,
    ) == [
        tmp_path / "art_454" / "output.fq",
        tmp_path / "art_454" / "output.sam",
        tmp_path / "art_454" / "output.aln",
    ]
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "", "generate_choice": "single_end"}) == (
        "input_seq_file is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "bad"}) == (
        "generate_choice must be one of: single_end, paired_end"
    )
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "single_end", "c": 0}) == (
        "c must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_seq_file": "ref.fa", "generate_choice": "single_end", "amplicon": True, "reads_per_amplicon": -1}
    ) == "reads_per_amplicon must be >= 1 when amplicon is on"


def test_art_454_renders_paired_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("art_454")

    assert node_class.render_command(
        {
            "input_seq_file": "reference genome.fa",
            "fold_coverage": 30,
            "generate_choice": "paired_end",
            "fragment_size": 350,
            "fragment_sd": 25,
            "amplicon": True,
            "read_pairs_per_amplicon": 75,
            "aln": True,
            "sam": True,
            "rndSeed": 99,
            "output": "/work/art_454",
        }
    ) == (
        "art_454 -a -s -r 99 -B 'reference genome.fa' /work/art_454/output 75"
    )
    assert node_class.render_command(
        {
            "input_seq_file": "reference.fa",
            "fold_coverage": 20,
            "generate_choice": "paired_end",
            "fragment_size": 500,
            "fragment_sd": 0,
            "aln": False,
            "sam": False,
            "rndSeed": -1,
            "output": "/work/art_454",
        }
    ) == "art_454 reference.fa /work/art_454/output 20 500 0"
    assert node_class.PLAN_OUTPUTS(
        {"generate_choice": "paired_end", "amplicon": True, "aln": True, "sam": True},
        tmp_path,
    ) == [
        tmp_path / "art_454" / "output.fq",
        tmp_path / "art_454" / "output2.fq",
        tmp_path / "art_454" / "output.sam",
        tmp_path / "art_454" / "output.aln",
        tmp_path / "art_454" / "output2.aln",
    ]
    assert node_class.PLAN_OUTPUTS(
        {"generate_choice": "paired_end", "amplicon": True, "aln": False, "sam": False},
        tmp_path,
    ) == [
        tmp_path / "art_454" / "output.fq",
        tmp_path / "art_454" / "output2.fq",
    ]
    assert node_class.PLAN_OUTPUTS(
        {"generate_choice": "paired_end", "amplicon": False, "aln": False, "sam": False},
        tmp_path,
    ) == [
        tmp_path / "art_454" / "output1.fq",
        tmp_path / "art_454" / "output2.fq",
    ]
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "paired_end", "fold_coverage": 0}) == (
        "fold_coverage must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_seq_file": "ref.fa", "generate_choice": "paired_end", "fragment_size": 0}
    ) == "fragment_size must be above 100 for paired_end input: art_454 refuses 0"
    assert node_class.VALIDATE_INPUTS(
        {"input_seq_file": "ref.fa", "generate_choice": "paired_end", "fragment_sd": -1}
    ) == "fragment_sd must be >= 0 for paired_end input"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_seq_file": "ref.fa",
            "generate_choice": "paired_end",
            "amplicon": True,
            "read_pairs_per_amplicon": -1,
        }
    ) == "read_pairs_per_amplicon must be >= 1 when amplicon is on"
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "paired_end"}) is True


def test_art_solid_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["art_solid"]

    assert node_info["display_name"] == "ART SOLiD"
    assert node_info["category"] == "simulation"
    assert node_info["description"].startswith("Simulate SOLiD sequencing reads")
    assert node_info["input"]["required"]["input_seq_file"][0] == "FASTA"
    assert node_info["input"]["required"]["generate_choice"][1]["options"] == [
        "single_end",
        "paired_end",
        "mate_pair",
    ]
    assert node_info["input"]["optional"]["LEN_READ"][1]["default"] == 35
    assert node_info["input"]["optional"]["LEN_READ_F3"][1]["default"] == 35
    assert node_info["input"]["optional"]["LEN_READ_F5"][1]["default"] == 35
    assert node_info["input"]["optional"]["rndSeed"][1]["default"] == -1
    assert node_info["output"] == ["FASTQ", "FASTQ", "FASTQ", "FASTQ", "FASTQ", "SAM"]
    assert node_info["output_name"] == [
        "output_fq1_single",
        "output_fq1_paired",
        "output_fq2_paired",
        "output_fq1_mate",
        "output_fq2_mate",
        "output_sam",
    ]
    assert node_info["required_executables"] == ["art_SOLiD"]
    assert node_info["required_conda_packages"] == ["art"]
    assert node_info["documentation_url"] == "https://www.niehs.nih.gov/research/resources/software/biostatistics/art"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btr708"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btr708"]
    assert "ART: a next-generation sequencing read simulator" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "SOLiD read simulator" in node_info["search_aliases"]


def test_art_solid_renders_single_end_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("art_solid")

    assert node_class.render_command(
        {
            "input_seq_file": "reference.fa",
            "fold_coverage": 10,
            "generate_choice": "single_end",
            "LEN_READ": 25,
            "sam": True,
            "rndSeed": 42,
            "output": "/work/art_solid",
        }
    ) == "art_SOLiD -s -r 42 reference.fa /work/art_solid/output 25 10"
    assert node_class.render_command(
        {
            "input_seq_file": "reference.fa",
            "fold_coverage": 20,
            "generate_choice": "single_end",
            "LEN_READ": 35,
            "amplicon": True,
            "reads_per_amplicon": 80,
            "sam": False,
            "rndSeed": -1,
            "output": "/work/art_solid",
        }
    ) == "art_SOLiD -A s reference.fa /work/art_solid/output 35 80"
    assert node_class.PLAN_OUTPUTS({"generate_choice": "single_end", "sam": True}, tmp_path) == [
        tmp_path / "art_solid" / "output.fq",
        tmp_path / "art_solid" / "output.sam",
    ]
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "", "generate_choice": "single_end"}) == (
        "input_seq_file is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "bad"}) == (
        "generate_choice must be one of: single_end, paired_end, mate_pair"
    )
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "single_end", "LEN_READ": 0}) == (
        "LEN_READ must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_seq_file": "ref.fa", "generate_choice": "single_end", "amplicon": True, "reads_per_amplicon": -1}
    ) == "reads_per_amplicon must be >= 1 when amplicon is on"


def test_art_solid_renders_paired_and_mate_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("art_solid")

    assert node_class.render_command(
        {
            "input_seq_file": "reference genome.fa",
            "fold_coverage": 20,
            "generate_choice": "paired_end",
            "LEN_READ_F3": 50,
            "LEN_READ_F5": 45,
            "fragment_size": 75,
            "fragment_sd": 10,
            "amplicon": True,
            "read_pairs_per_amplicon": 120,
            "sam": True,
            "rndSeed": 42,
            "output": "/work/art_solid",
        }
    ) == (
        "art_SOLiD -s -r 42 -A p 'reference genome.fa' /work/art_solid/output "
        "50 45 120"
    )
    assert node_class.render_command(
        {
            "input_seq_file": "reference.fa",
            "fold_coverage": 30,
            "generate_choice": "mate_pair",
            "LEN_READ": 60,
            "fragment_size": 500,
            "fragment_sd": 25,
            "amplicon": True,
            "read_pairs_per_amplicon": 90,
            "sam": False,
            "rndSeed": -1,
            "output": "/work/art_solid",
        }
    ) == "art_SOLiD -A m reference.fa /work/art_solid/output 60 90"
    assert node_class.PLAN_OUTPUTS({"generate_choice": "paired_end", "sam": True}, tmp_path) == [
        tmp_path / "art_solid" / "output_F3.fq",
        tmp_path / "art_solid" / "output_F5.fq",
        tmp_path / "art_solid" / "output.sam",
    ]
    assert node_class.PLAN_OUTPUTS({"generate_choice": "mate_pair", "sam": False}, tmp_path) == [
        tmp_path / "art_solid" / "output_F3.fq",
        tmp_path / "art_solid" / "output_R3.fq",
    ]
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "paired_end", "fold_coverage": 0}) == (
        "fold_coverage must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "paired_end", "LEN_READ_F3": 0}) == (
        "LEN_READ_F3 must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "paired_end", "LEN_READ_F5": 0}) == (
        "LEN_READ_F5 must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_seq_file": "ref.fa", "generate_choice": "mate_pair", "fragment_size": 0}
    ) == "fragment_size must be >= 1 for mate_pair input"
    assert node_class.VALIDATE_INPUTS(
        {"input_seq_file": "ref.fa", "generate_choice": "paired_end", "fragment_sd": -1}
    ) == "fragment_sd must be >= 0 for paired_end input"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_seq_file": "ref.fa",
            "generate_choice": "mate_pair",
            "amplicon": True,
            "read_pairs_per_amplicon": -1,
        }
    ) == "read_pairs_per_amplicon must be >= 1 when amplicon is on"
    assert node_class.VALIDATE_INPUTS({"input_seq_file": "ref.fa", "generate_choice": "mate_pair"}) is True
