from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from bionodulo.environments.constants import EXECUTABLE_TO_CONDA_PACKAGE, PACKAGE_MIN_VERSIONS
from bionodulo.environments.plan import workflow_to_environment_plan
from bionodulo.execution.engine.inputs import resolve_inputs
from bionodulo.execution.posix_shell import posix_shell_program
from bionodulo.nodes.registry import NodeRegistry
from tests.support.builtin_registry import builtin_node_class
from tests.support.paths import posix


def test_sniffles2_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["sniffles2"]
    assert node_info["display_name"] == "Sniffles2 SV Caller"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("Long-read SV caller")
    assert node_info["output"] == ["VCF_GZ"]
    assert node_info["output_name"] == ["sv_vcf"]
    assert node_info["required_executables"] == ["sniffles"]
    assert node_info["required_conda_packages"] == ["sniffles"]
    assert "long-read sv" in node_info["search_aliases"]
    assert "nanopore sv" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"bam", "reference", "threads"}
    assert set(inputs["optional"]) == {
        "tandem_repeats",
        "minsvlen",
        "minsupport",
        "phase",
    }


def test_sniffles2_renders_long_read_sv_command() -> None:
    node_class = builtin_node_class("sniffles2")

    cmd = node_class.render_command({
        "bam": "sample.sorted.bam",
        "reference": "GRCh38.fa",
        "threads": 12,
        "tandem_repeats": "human_hs37d5.trf.bed",
        "minsvlen": 75,
        "minsupport": 6,
        "phase": True,
        "output": "/tmp/run/sniffles2",
    })

    assert cmd == [
        "sniffles",
        "--input",
        "sample.sorted.bam",
        "--vcf",
        "/tmp/run/sniffles2/sv_vcf.vcf.gz",
        "--reference",
        "GRCh38.fa",
        "--threads",
        "12",
        "--tandem-repeats",
        "human_hs37d5.trf.bed",
        "--minsvlen",
        "75",
        "--minsupport",
        "6",
        "--phase",
    ]


def test_sniffles2_plans_compressed_vcf_output() -> None:
    node_class = builtin_node_class("sniffles2")

    outputs = node_class.PLAN_OUTPUTS({}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == ["/tmp/run/sniffles2/sv_vcf.vcf.gz"]


def test_sniffles2_call_is_registered_for_workflow_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["sniffles2_call"]
    assert node_info["display_name"] == "Sniffles2 Call"
    assert node_info["category"] == "variant"
    assert node_info["output"] == ["VCF_GZ"]
    assert node_info["output_name"] == ["sv_vcf"]
    assert node_info["required_executables"] == ["sniffles"]
    assert node_info["required_conda_packages"] == ["sniffles"]
    assert "sniffles2" in node_info["search_aliases"]
    assert "sv caller" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"bam", "reference", "threads"}
    assert set(inputs["optional"]) == {"tandem_repeats", "minsvlen", "minsupport", "phase"}


def test_sniffles2_call_renders_workflow_compatible_command() -> None:
    node_class = builtin_node_class("sniffles2_call")

    cmd = node_class.render_command({
        "bam": "sample.sorted.bam",
        "reference": "GRCh38.fa",
        "threads": 8,
        "minsvlen": 50,
        "minsupport": 10,
        "phase": False,
        "output": "/tmp/run/sniffles2_call",
    })
    outputs = node_class.PLAN_OUTPUTS({}, "/tmp/run")

    assert cmd == [
        "sniffles",
        "--input",
        "sample.sorted.bam",
        "--vcf",
        "/tmp/run/sniffles2_call/sv_vcf.vcf.gz",
        "--reference",
        "GRCh38.fa",
        "--threads",
        "8",
        "--minsvlen",
        "50",
        "--minsupport",
        "10",
    ]
    assert [path.as_posix() for path in outputs] == ["/tmp/run/sniffles2_call/sv_vcf.vcf.gz"]


def test_sv_workflow_alias_environment_metadata_is_available(builtin_registry: NodeRegistry) -> None:
    assert list(workflow_to_environment_plan({"nodes": [{"id": "manta", "type": "manta_call"}]}, builtin_registry).all_packages) == ["manta"]
    manta_plan = workflow_to_environment_plan(
        {"nodes": [{"id": "manta", "type": "manta_call"}]},
        builtin_registry,
    )
    assert manta_plan.default_packages == ()
    assert manta_plan.named_environments == (("manta", ("manta",)),)
    assert list(workflow_to_environment_plan({"nodes": [{"id": "delly", "type": "delly_call"}]}, builtin_registry).all_packages) == [
        "bcftools",
        "delly",
        "htslib",
    ]
    # Sniffles 2.5.3 runs in an environment of its own, which asks for python
    # too: its package sets no ceiling, so a solver left free would give it the
    # newest interpreter instead of the app's.
    sniffles_plan = workflow_to_environment_plan(
        {"nodes": [{"id": "sniffles2", "type": "sniffles2_call"}]}, builtin_registry,
    )
    assert sniffles_plan.default_packages == ()
    assert sniffles_plan.named_environments == (("sniffles", ("python", "sniffles")),)


def test_sv_stats_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["sv_stats"]
    assert node_info["display_name"] == "SV Stats"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("Compute structural variant statistics")
    assert node_info["output"] == ["JSON", "IMAGE"]
    assert node_info["output_name"] == ["stats_json", "stats_plot"]
    assert node_info["required_executables"] == ["python"]
    assert node_info["required_conda_packages"] == ["pysam", "matplotlib"]
    assert "sv stats" in node_info["search_aliases"]
    assert "size distribution" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"sv_vcf", "reference"}
    assert set(inputs["optional"]) == {"min_size", "max_size", "plot_format"}


def test_sv_stats_renders_embedded_python_command() -> None:
    node_class = builtin_node_class("sv_stats")

    cmd = node_class.render_command({
        "sv_vcf": "calls.vcf.gz",
        "reference": "GRCh38.fa",
        "min_size": 50,
        "max_size": 100000,
        "plot_format": "png",
        "output": "/tmp/run/sv_stats",
    })

    assert cmd[:4] == ["python", "-u", "-c", cmd[3]]
    script = cmd[3]
    assert "import pysam" in script
    assert "matplotlib.use('Agg')" in script
    assert "SVTYPE" in script
    assert "SVLEN" in script
    assert "json.dump(summary" in script
    assert "fig.savefig(stats_plot)" in script
    assert cmd[4:] == [
        "calls.vcf.gz",
        "GRCh38.fa",
        "/tmp/run/sv_stats/stats_json.json",
        "/tmp/run/sv_stats/stats_plot.png",
        "50",
        "100000",
    ]


def test_sv_stats_plans_json_and_image_outputs() -> None:
    node_class = builtin_node_class("sv_stats")

    outputs = node_class.PLAN_OUTPUTS({}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == [
        "/tmp/run/sv_stats/stats_json.json",
        "/tmp/run/sv_stats/stats_plot.png",
    ]


def test_vcf_comparison_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["vcf_comparison"]
    assert node_info["display_name"] == "VCF Comparison"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("Compare variant callsets")
    assert node_info["output"] == ["JSON", "IMAGE"]
    assert node_info["output_name"] == ["comparison", "venn_plot"]
    assert node_info["required_executables"] == ["rtg"]
    assert node_info["required_conda_packages"] == ["rtg-tools", "matplotlib"]
    assert "benchmark" in node_info["search_aliases"]
    assert "precision recall" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"vcf_a", "vcf_b", "reference"}
    assert set(inputs["optional"]) == {"sample", "squash_ploidy", "plot_format"}


def test_vcf_comparison_renders_rtg_vcfeval_command() -> None:
    node_class = builtin_node_class("vcf_comparison")

    cmd = node_class.render_command({
        "vcf_a": "truth.vcf.gz",
        "vcf_b": "calls.vcf.gz",
        "reference": "GRCh38.fa",
        "sample": "tumor-01",
        "squash_ploidy": True,
        "plot_format": "png",
        "output": "/tmp/run/vcf_comparison",
    })

    assert cmd[:3] == ["bash", "-c", cmd[2]]
    script = cmd[2]
    assert "rtg format -o" in script
    assert "rtg vcfeval" in script
    assert "--squash-ploidy" in script
    assert "--sample tumor-01" in script
    assert "summary.txt" in script
    assert "comparison.json" in script
    assert "venn_plot.png" in script
    assert "truth.vcf.gz" in script
    assert "calls.vcf.gz" in script
    assert "GRCh38.fa" in script


def test_vcf_comparison_plans_json_and_image_outputs() -> None:
    node_class = builtin_node_class("vcf_comparison")

    outputs = node_class.PLAN_OUTPUTS({}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == [
        "/tmp/run/vcf_comparison/comparison.json",
        "/tmp/run/vcf_comparison/venn_plot.png",
    ]


def test_vcf_comparison_dependency_metadata_is_available() -> None:
    assert EXECUTABLE_TO_CONDA_PACKAGE["rtg"] == "rtg-tools"
    assert PACKAGE_MIN_VERSIONS["rtg-tools"] == ">=3.12"


def test_strelka2_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["strelka2"]
    assert node_info["display_name"] == "Strelka2"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("Call germline or somatic small variants")
    assert node_info["output"] == ["VCF_GZ", "VCF_GZ"]
    assert node_info["output_name"] == ["snv_vcf", "indel_vcf"]
    assert node_info["required_executables"] == ["configureStrelkaGermlineWorkflow.py"]
    assert node_info["required_conda_packages"] == ["strelka"]
    assert "small variant" in node_info["search_aliases"]
    assert "somatic" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"bam", "reference"}
    assert set(inputs["optional"]) == {"normal_bam", "mode", "threads", "exome", "call_regions"}


def test_strelka2_renders_germline_workflow_command() -> None:
    node_class = builtin_node_class("strelka2")

    cmd = node_class.render_command({
        "bam": "sample.bam",
        "reference": "GRCh38.fa",
        "mode": "germline",
        "threads": 12,
        "exome": True,
        "call_regions": "targets.bed.gz",
        "output": "/tmp/run/strelka2",
    })

    assert cmd[:3] == ["bash", "-c", cmd[2]]
    script = cmd[2]
    assert "configureStrelkaGermlineWorkflow.py" in script
    assert "--bam sample.bam" in script
    assert "--referenceFasta GRCh38.fa" in script
    assert "--runDir /tmp/run/strelka2/strelka_run" in script
    assert "--exome" in script
    assert "--callRegions targets.bed.gz" in script
    assert "runWorkflow.py -m local -j 12" in script
    assert "results/variants/variants.vcf.gz" in script
    # Nothing beside the Strelka package: its Python 2.7 shares no environment with a current bcftools.
    assert "bcftools" not in script
    assert '"$strelka_bin/../libexec/bgzip" -c /tmp/run/strelka2/strelka_run/snv.vcf > /tmp/run/strelka2/snv_vcf.vcf.gz' in script
    assert (
        '"$strelka_bin/../libexec/bgzip" -c /tmp/run/strelka2/strelka_run/indel.vcf > /tmp/run/strelka2/indel_vcf.vcf.gz'
        in script
    )


def test_strelka2_renders_somatic_workflow_command() -> None:
    node_class = builtin_node_class("strelka2")

    cmd = node_class.render_command({
        "bam": "tumor.bam",
        "normal_bam": "normal.bam",
        "reference": "GRCh38.fa",
        "mode": "somatic",
        "threads": 4,
        "output": "/tmp/run/strelka2",
    })

    script = cmd[2]
    assert "configureStrelkaSomaticWorkflow.py" in script
    assert "--tumorBam tumor.bam" in script
    assert "--normalBam normal.bam" in script
    assert "somatic.snvs.vcf.gz" in script
    assert "somatic.indels.vcf.gz" in script


def test_strelka2_plans_small_variant_outputs() -> None:
    node_class = builtin_node_class("strelka2")

    outputs = node_class.PLAN_OUTPUTS({}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == [
        "/tmp/run/strelka2/snv_vcf.vcf.gz",
        "/tmp/run/strelka2/indel_vcf.vcf.gz",
    ]


def test_strelka2_dependency_metadata_is_available() -> None:
    assert EXECUTABLE_TO_CONDA_PACKAGE["configureStrelkaGermlineWorkflow.py"] == "strelka"
    assert EXECUTABLE_TO_CONDA_PACKAGE["configureStrelkaSomaticWorkflow.py"] == "strelka"
    assert PACKAGE_MIN_VERSIONS["strelka"] == ">=2.9.10"


def test_gridss_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["gridss"]
    assert node_info["display_name"] == "GRIDSS SV Caller"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("Call structural variants with GRIDSS")
    assert node_info["output"] == ["VCF_GZ", "BAM"]
    assert node_info["output_name"] == ["sv_vcf", "assembly_bam"]
    assert node_info["required_executables"] == ["gridss"]
    assert node_info["required_conda_packages"] == ["gridss"]
    assert "breakend" in node_info["search_aliases"]
    assert "assembly sv" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"bams", "reference", "threads"}
    assert set(inputs["optional"]) == {"blacklist", "labels", "steps", "gridss_jar", "jvm_heap"}


def test_gridss_renders_joint_calling_command_with_optional_flags() -> None:
    node_class = builtin_node_class("gridss")

    cmd = node_class.render_command({
        "bams": ["tumor.bam", "normal.bam"],
        "reference": "GRCh38.fa",
        "threads": 12,
        "blacklist": "encode_blacklist.bed",
        "labels": "tumor,normal",
        "steps": "all",
        "gridss_jar": "/opt/gridss/gridss.jar",
        "jvm_heap": "31g",
        "output": "/tmp/run/gridss",
    })

    assert cmd == [
        "gridss",
        "--reference",
        "GRCh38.fa",
        "--output",
        "/tmp/run/gridss/sv_vcf.vcf.gz",
        "--assembly",
        "/tmp/run/gridss/assembly_bam.bam",
        "--threads",
        "12",
        "--workingdir",
        "/tmp/run/gridss/gridss_working",
        "--blacklist",
        "encode_blacklist.bed",
        "--labels",
        "tumor,normal",
        "--steps",
        "all",
        "--jar",
        "/opt/gridss/gridss.jar",
        "--jvmheap",
        "31g",
        "tumor.bam",
        "normal.bam",
    ]


def test_gridss_omits_optional_flags_for_single_sample_calling() -> None:
    node_class = builtin_node_class("gridss")

    cmd = node_class.render_command({
        "bams": "sample.bam",
        "reference": "GRCh38.fa",
        "threads": 4,
        "blacklist": "",
        "labels": "",
        "steps": "all",
        "gridss_jar": "",
        "jvm_heap": "",
        "output": "/tmp/run/gridss",
    })

    assert "--blacklist" not in cmd
    assert "--labels" not in cmd
    assert "--jar" not in cmd
    assert "--jvmheap" not in cmd
    assert cmd == [
        "gridss",
        "--reference",
        "GRCh38.fa",
        "--output",
        "/tmp/run/gridss/sv_vcf.vcf.gz",
        "--assembly",
        "/tmp/run/gridss/assembly_bam.bam",
        "--threads",
        "4",
        "--workingdir",
        "/tmp/run/gridss/gridss_working",
        "--steps",
        "all",
        "sample.bam",
    ]


def test_gridss_plans_vcf_and_assembly_bam_outputs() -> None:
    node_class = builtin_node_class("gridss")

    outputs = node_class.PLAN_OUTPUTS({}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == [
        "/tmp/run/gridss/sv_vcf.vcf.gz",
        "/tmp/run/gridss/assembly_bam.bam",
    ]


def test_gridss_rejects_empty_bams_reference_threads_and_mismatched_labels() -> None:
    node_class = builtin_node_class("gridss")

    assert (
        node_class.VALIDATE_INPUTS({"bams": [], "reference": "GRCh38.fa", "threads": 4})
        == "At least one BAM is required"
    )
    assert (
        node_class.VALIDATE_INPUTS({"bams": "sample.bam", "reference": "", "threads": 4})
        == "Input 'reference' must not be empty"
    )
    assert (
        node_class.VALIDATE_INPUTS({"bams": "sample.bam", "reference": "GRCh38.fa", "threads": 0})
        == "Input 'threads' must be at least 1"
    )
    assert (
        node_class.VALIDATE_INPUTS({
            "bams": ["tumor.bam", "normal.bam"],
            "reference": "GRCh38.fa",
            "threads": 4,
            "labels": "tumor",
        })
        == "Number of GRIDSS labels must match number of BAM inputs"
    )


def test_gridss_environment_metadata_is_available(builtin_registry: NodeRegistry) -> None:
    assert EXECUTABLE_TO_CONDA_PACKAGE["gridss"] == "gridss"
    assert PACKAGE_MIN_VERSIONS["gridss"] == ">=2.13.2"
    assert list(workflow_to_environment_plan({"nodes": [{"id": "gridss", "type": "gridss"}]}, builtin_registry).all_packages) == ["gridss"]


def test_melt_mobile_elements_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["melt_mobile_elements"]
    assert node_info["display_name"] == "MELT Mobile Elements"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("Call mobile element insertions")
    assert node_info["output"] == ["DIRECTORY"]
    assert node_info["output_name"] == ["melt_output"]
    assert node_info["required_executables"] == ["java", "bowtie2"]
    assert node_info["required_conda_packages"] == ["bowtie2"]
    assert "mobile element" in node_info["search_aliases"]
    assert "mei" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {
        "bam",
        "reference",
        "melt_jar",
        "mei_list",
        "genome_annotation",
        "output_prefix",
        "coverage",
    }
    assert set(inputs["optional"]) == {"exome"}


def test_melt_mobile_elements_renders_single_command() -> None:
    node_class = builtin_node_class("melt_mobile_elements")

    cmd = node_class.render_command({
        "bam": "sample.sorted.bam",
        "reference": "GRCh38.fa",
        "melt_jar": "/opt/MELT/MELT.jar",
        "mei_list": "/refs/melt/mei_list",
        "genome_annotation": "/refs/melt/Hg38.genes.bed",
        "output_prefix": "tumor-01",
        "coverage": 30,
        "exome": False,
        "output": "/tmp/run/melt_mobile_elements",
    })

    assert posix(cmd) == [
        "java",
        "-jar",
        "/opt/MELT/MELT.jar",
        "Single",
        "-bamfile",
        "sample.sorted.bam",
        "-h",
        "GRCh38.fa",
        "-n",
        "/refs/melt/Hg38.genes.bed",
        "-t",
        "/refs/melt/mei_list",
        "-c",
        "30",
        "-w",
        "/tmp/run/melt_mobile_elements/tumor-01",
    ]


def test_melt_mobile_elements_supports_exome_mode_and_plans_output_directory() -> None:
    node_class = builtin_node_class("melt_mobile_elements")

    cmd = node_class.render_command({
        "bam": "sample.sorted.bam",
        "reference": "GRCh38.fa",
        "melt_jar": "MELT.jar",
        "mei_list": "mei_list",
        "genome_annotation": "genes.bed",
        "output_prefix": "sample",
        "coverage": 8,
        "exome": True,
        "output": "/tmp/run/melt_mobile_elements",
    })
    outputs = node_class.PLAN_OUTPUTS({"output_prefix": "sample"}, "/tmp/run")

    assert cmd[-1] == "-exome"
    assert [path.as_posix() for path in outputs] == ["/tmp/run/melt_mobile_elements/sample"]


def test_melt_mobile_elements_rejects_empty_paths_prefix_and_invalid_threads() -> None:
    node_class = builtin_node_class("melt_mobile_elements")
    valid_inputs = {
        "bam": "sample.sorted.bam",
        "reference": "GRCh38.fa",
        "melt_jar": "MELT.jar",
        "mei_list": "mei_list",
        "genome_annotation": "genes.bed",
        "output_prefix": "sample",
        "coverage": 4,
    }

    assert node_class.VALIDATE_INPUTS(valid_inputs) is True
    assert node_class.VALIDATE_INPUTS(valid_inputs | {"bam": " "}) == "Input 'bam' must not be empty"
    assert node_class.VALIDATE_INPUTS(valid_inputs | {"reference": ""}) == "Input 'reference' must not be empty"
    assert node_class.VALIDATE_INPUTS(valid_inputs | {"melt_jar": "  "}) == "Input 'melt_jar' must not be empty"
    assert node_class.VALIDATE_INPUTS(valid_inputs | {"mei_list": ""}) == "Input 'mei_list' must not be empty"
    assert node_class.VALIDATE_INPUTS(valid_inputs | {"genome_annotation": ""}) == (
        "Input 'genome_annotation' must not be empty"
    )
    assert node_class.VALIDATE_INPUTS(valid_inputs | {"output_prefix": " "}) == (
        "Input 'output_prefix' must not be empty"
    )
    assert node_class.VALIDATE_INPUTS(valid_inputs | {"coverage": 0}) == "Input 'coverage' must be at least 1"


def test_melt_mobile_elements_environment_metadata_uses_java_without_fake_melt_package(builtin_registry: NodeRegistry) -> None:
    assert EXECUTABLE_TO_CONDA_PACKAGE["java"] == "openjdk"
    assert PACKAGE_MIN_VERSIONS["openjdk"] == ">=17"
    assert list(workflow_to_environment_plan({"nodes": [{"id": "melt", "type": "melt_mobile_elements"}]}, builtin_registry).all_packages) == ["bowtie2", "openjdk"]


def test_survivor_merge_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["survivor_merge"]
    assert node_info["display_name"] == "SURVIVOR Merge"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("Merge SV calls")
    assert node_info["output"] == ["VCF"]
    assert node_info["output_name"] == ["merged_sv"]
    assert node_info["required_executables"] == ["SURVIVOR"]
    assert node_info["required_conda_packages"] == ["survivor"]
    assert "consensus sv" in node_info["search_aliases"]
    assert "multi-caller" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"vcf_files", "max_distance", "min_callers"}
    assert set(inputs["optional"]) == {"use_type", "use_strand", "min_sv_size"}


def test_survivor_merge_writes_input_list_and_renders_command(tmp_path: Path) -> None:
    node_class = builtin_node_class("survivor_merge")
    output_dir = tmp_path / "survivor_merge"
    output_dir.mkdir()

    cmd = node_class.render_command({
        "vcf_files": ["manta.vcf.gz", "delly.vcf.gz", "sniffles.vcf.gz"],
        "max_distance": 500,
        "min_callers": 2,
        "use_type": 1,
        "use_strand": 0,
        "min_sv_size": 50,
        "output": str(output_dir),
    })

    sample_list = output_dir / "sample_files.txt"
    unpacked = output_dir / "unpacked"
    assert sample_list.read_text(encoding="utf-8") == "".join(
        f"{unpacked / name}\n" for name in ("0_manta.vcf", "1_delly.vcf", "2_sniffles.vcf")
    )
    assert cmd == [
        "SURVIVOR",
        "merge",
        str(sample_list),
        "500",
        "2",
        "1",
        "0",
        "0",
        "50",
        str(output_dir / "merged_sv.vcf"),
    ]


def test_survivor_merge_accepts_single_vcf_string(tmp_path: Path) -> None:
    node_class = builtin_node_class("survivor_merge")
    output_dir = tmp_path / "survivor_merge"
    output_dir.mkdir()

    cmd = node_class.render_command({
        "vcf_files": "sniffles.vcf.gz",
        "output": str(output_dir),
    })

    listed = output_dir / "unpacked" / "0_sniffles.vcf"
    assert (output_dir / "sample_files.txt").read_text(encoding="utf-8") == f"{listed}\n"
    assert cmd[2] == str(output_dir / "sample_files.txt")
    assert cmd[-1] == str(output_dir / "merged_sv.vcf")


def test_cutesv_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["cutesv"]
    assert node_info["display_name"] == "cuteSV Caller"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("Efficient long-read SV caller")
    assert node_info["output"] == ["VCF"]
    assert node_info["output_name"] == ["sv_vcf"]
    assert node_info["required_executables"] == ["cuteSV"]
    assert node_info["required_conda_packages"] == ["cutesv"]
    assert "long-read sv" in node_info["search_aliases"]
    assert "pacbio sv" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"bam", "reference", "sample_name", "threads"}
    assert set(inputs["optional"]) == {"max_cluster_bias_ins", "min_size", "max_size"}


def test_cutesv_renders_long_read_sv_command() -> None:
    node_class = builtin_node_class("cutesv")

    cmd = node_class.render_command({
        "bam": "sample.sorted.bam",
        "reference": "GRCh38.fa",
        "sample_name": "tumor-01",
        "threads": 16,
        "max_cluster_bias_ins": 750,
        "min_size": 40,
        "max_size": 50000,
        "output": "/tmp/run/cutesv",
    })

    assert cmd == [
        "cuteSV",
        "--threads",
        "16",
        "--sample",
        "tumor-01",
        "--max_cluster_bias_INS",
        "750",
        "--min_size",
        "40",
        "--max_size",
        "50000",
        "sample.sorted.bam",
        "GRCh38.fa",
        "/tmp/run/cutesv/sv_vcf.vcf",
        "/tmp/run/cutesv",
    ]


def test_cutesv_plans_vcf_output() -> None:
    node_class = builtin_node_class("cutesv")

    outputs = node_class.PLAN_OUTPUTS({}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == ["/tmp/run/cutesv/sv_vcf.vcf"]


def test_svim_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["svim"]
    assert node_info["display_name"] == "SVIM SV Caller"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("Long-read SV caller")
    assert node_info["output"] == ["VCF"]
    assert node_info["output_name"] == ["sv_vcf"]
    assert node_info["required_executables"] == ["svim"]
    assert node_info["required_conda_packages"] == ["svim"]
    assert "long-read sv" in node_info["search_aliases"]
    assert "nanopore sv" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"bam", "reference", "sample_name"}
    assert set(inputs["optional"]) == {
        "min_sv_size",
        "max_sv_size",
        "sequence_alleles",
        "symbolic_alleles",
    }


def test_svim_renders_long_read_sv_command() -> None:
    node_class = builtin_node_class("svim")

    cmd = node_class.render_command({
        "bam": "sample.sorted.bam",
        "reference": "GRCh38.fa",
        "sample_name": "tumor-01",
        "min_sv_size": 75,
        "max_sv_size": 250000,
        "sequence_alleles": True,
        "symbolic_alleles": True,
        "output": "/tmp/run/svim",
    })

    assert cmd == [
        "svim",
        "alignment",
        "--sample",
        "tumor-01",
        "--min_sv_size",
        "75",
        "--max_sv_size",
        "250000",
        "--symbolic_alleles",
        "--interspersed_duplications_as_insertions",
        "--tandem_duplications_as_insertions",
        "/tmp/run/svim",
        "sample.sorted.bam",
        "GRCh38.fa",
    ]


def test_svim_plans_vcf_output() -> None:
    node_class = builtin_node_class("svim")

    outputs = node_class.PLAN_OUTPUTS({}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == ["/tmp/run/svim/variants.vcf"]


def test_smoove_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["smoove"]
    assert node_info["display_name"] == "Smoove SV Caller"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("Automated SV calling")
    assert node_info["output"] == ["VCF_GZ"]
    assert node_info["output_name"] == ["genotyped_sv"]
    assert node_info["required_executables"] == ["smoove"]
    assert node_info["required_conda_packages"] == ["smoove", "lumpy-sv", "svtyper"]
    assert "lumpy" in node_info["search_aliases"]
    assert "genotyped sv" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"bam", "reference", "sample_name", "threads"}
    assert set(inputs["optional"]) == {"exclude", "genotype"}


def test_smoove_renders_structural_variant_command() -> None:
    node_class = builtin_node_class("smoove")

    cmd = node_class.render_command({
        "bam": "sample.sorted.bam",
        "reference": "GRCh38.fa",
        "sample_name": "tumor-01",
        "threads": 12,
        "exclude": "exclude.bed",
        "genotype": True,
        "output": "/tmp/run/smoove",
    })

    assert cmd == [
        "smoove",
        "call",
        "--name",
        "tumor-01",
        "--fasta",
        "GRCh38.fa",
        "-p",
        "12",
        "--outdir",
        "/tmp/run/smoove",
        "--genotype",
        "--exclude",
        "exclude.bed",
        "sample.sorted.bam",
    ]


def test_smoove_plans_genotyped_vcf_output() -> None:
    node_class = builtin_node_class("smoove")

    outputs = node_class.PLAN_OUTPUTS({"sample_name": "tumor-01", "genotype": True}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == ["/tmp/run/smoove/tumor-01-smoove.genotyped.vcf.gz"]


def _executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(0o755)


STAND_IN_STRELKA = """#!/bin/bash
while [ "$1" != --runDir ]; do shift; done
mkdir -p "$2/results/variants"
cp "$STRELKA_RESULT" "$2/results/variants/variants.vcf.gz"
printf '#!/bin/bash\\n' > "$2/runWorkflow.py"
chmod +x "$2/runWorkflow.py"
"""


def test_strelka2_splits_the_germline_calls_with_what_its_package_brings(tmp_path: Path) -> None:
    header = "##fileformat=VCFv4.1\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
    records = {
        name: f"chr1\t{position}\t.\t{ref}\t{alt}\t50\tPASS\t.\n"
        for position, (name, ref, alt) in enumerate(
            [
                ("snv", "A", "G"),
                ("two_snvs", "A", "G,T"),
                ("deletion", "ACT", "A"),
                ("insertion", "A", "ATT"),
                ("both", "AC", "A,GC"),
                ("no_variant", "A", "."),
            ],
            start=1,
        )
    }
    called = tmp_path / "called.vcf.gz"
    called.write_bytes(gzip.compress((header + "".join(records.values())).encode()))
    package = tmp_path / "share" / "strelka"
    _executable(package / "bin" / "configureStrelkaGermlineWorkflow.py", STAND_IN_STRELKA)
    _executable(package / "libexec" / "bgzip", '#!/bin/bash\n[ "$1" = -c ] && gzip -c "$2"\n')
    tools = tmp_path / "bin"
    _executable(tools / "python2", f'#!/bin/bash\nexec "{Path(sys.executable).as_posix()}" "$@"\n')
    folders = [str(tools)]
    try:
        (tools / "configureStrelkaGermlineWorkflow.py").symlink_to(
            package / "bin" / "configureStrelkaGermlineWorkflow.py"
        )
    except OSError:  # Windows without the right to make links
        folders.append(str(package / "bin"))
    output = tmp_path / "a run" / "strelka2"
    output.mkdir(parents=True)
    command = builtin_node_class("strelka2").render_command(
        {"bam": "s.bam", "reference": "ref.fa", "output": output.as_posix()}
    )

    ran = subprocess.run(
        [posix_shell_program(), *command[1:]],
        env={
            **os.environ,
            "PATH": os.pathsep.join([*folders, os.environ["PATH"]]),
            "STRELKA_RESULT": called.as_posix(),
        },
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert ran.returncode == 0, ran.stderr
    split = {kind: gzip.decompress((output / f"{kind}_vcf.vcf.gz").read_bytes()).decode() for kind in ("snv", "indel")}
    assert split["snv"] == header + records["snv"] + records["two_snvs"] + records["both"]
    assert split["indel"] == header + records["deletion"] + records["insertion"] + records["both"]
    assert not list((output / "strelka_run").glob("*.vcf"))


# What a node's own script makes of a result, run with stand-ins for the libraries it draws and reads with.

STAND_IN_PYPLOT = """
class _Anything:
    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class _Figure(_Anything):
    def savefig(self, path):
        open(path, "w").close()


def subplots(rows=1, columns=1, **kwargs):
    axes = [_Anything() for _ in range(columns)]
    return _Figure(), axes if columns > 1 else axes[0]


def close(figure):
    pass
"""


def _stand_in_modules(root: Path) -> Path:
    package = root / "matplotlib"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("def use(name):\n    pass\n", encoding="utf-8")
    (package / "pyplot.py").write_text(STAND_IN_PYPLOT, encoding="utf-8")
    return root


def _python(code: list[str], modules: Path, script: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(modules), "PYTHONSAFEPATH": "1"}
    return subprocess.run([sys.executable, *code], input=script, env=env, capture_output=True, text=True, timeout=120)


def _compare(tmp_path: Path, summary: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run the part of vcf_comparison that reads vcfeval's summary.txt."""
    node_class = builtin_node_class("vcf_comparison")
    script = node_class.render_command(
        {"vcf_a": "a.vcf.gz", "vcf_b": "b.vcf.gz", "reference": "ref.fa", "output": "out"}
    )[2]
    body = script.split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
    (tmp_path / "summary.txt").write_text(summary, encoding="utf-8")
    result = tmp_path / "comparison.json"
    ran = _python(
        ["-", str(tmp_path / "summary.txt"), str(result), str(tmp_path / "plot.png")],
        _stand_in_modules(tmp_path / "modules"),
        body,
    )
    return ran, result


def test_vcf_comparison_reads_the_counts_from_the_table_vcfeval_writes(tmp_path: Path) -> None:
    # RocContainer.writeSummary of RTG Tools 3.12.1: a space-aligned table, the
    # best score threshold first, then all calls ("None").
    ran, result = _compare(tmp_path, (
        "Threshold  True-pos-baseline  True-pos-call  False-pos  False-neg  Precision  Sensitivity  F-measure\n"
        "----------------------------------------------------------------------------------------------------\n"
        "    3.000                  6              7          1          4     0.8750       0.6000     0.7119\n"
        "     None                  8              9          3          2     0.7500       0.8000     0.7742\n"
    ))

    assert ran.returncode == 0, ran.stderr
    summary = json.loads(result.read_text(encoding="utf-8"))
    assert (summary["true_positive"], summary["false_positive"], summary["false_negative"]) == (8, 3, 2)
    assert (summary["precision"], summary["recall"], summary["f1"]) == (0.75, 0.8, 0.7742)


def test_vcf_comparison_fails_when_vcfeval_gives_no_statistics(tmp_path: Path) -> None:
    ran, result = _compare(tmp_path, "0 total baseline variants, no summary statistics available\n")

    assert ran.returncode != 0
    assert "0 total baseline variants" in ran.stderr
    assert not result.exists()


STAND_IN_PYSAM = """
from types import SimpleNamespace


def _record(svtype, pos, stop, ref="N", alt="<SV>", **info):
    return SimpleNamespace(info={"SVTYPE": svtype, **info}, pos=pos, stop=stop, ref=ref, alts=(alt,),
                           qual=None, filter={})


class VariantFile:
    def __init__(self, path):
        pass

    def __enter__(self):
        return [
            _record("BND", 100, 100, alt="N[chr2:500["),
            _record("TRA", 200, 200),
            _record("DEL", 1000, 1500, SVLEN=(-500,)),
            _record("INS", 2000, 2000, alt="<INS>"),
            _record("INS", 3000, 3000, ref="A", alt="ACGTACGTAC"),
            _record("DEL", 4000, 4010),
        ]

    def __exit__(self, *args):
        return False
"""


def test_sv_stats_counts_records_that_have_no_length(tmp_path: Path) -> None:
    modules = _stand_in_modules(tmp_path / "modules")
    (modules / "pysam.py").write_text(STAND_IN_PYSAM, encoding="utf-8")
    node_class = builtin_node_class("sv_stats")
    command = node_class.render_command(
        {"sv_vcf": "calls.vcf.gz", "reference": "ref.fa", "min_size": 50, "output": str(tmp_path)}
    )

    ran = _python(command[1:], modules)

    assert ran.returncode == 0, ran.stderr
    summary = json.loads((tmp_path / "stats_json.json").read_text(encoding="utf-8"))
    # The 9 bp insertion written out and the 10 bp deletion have a length below min_size.
    assert summary["svtype_counts"] == {"BND": 1, "DEL": 1, "INS": 1, "TRA": 1}
    assert summary["records_without_length"] == 3
    assert summary["records_in_size_range"] == summary["passing_records"] == 4
    assert summary["total_records"] == 6
    assert summary["size"] == {"min": 500, "max": 500, "mean": 500.0}


@pytest.mark.parametrize(("node_id", "port"), [("gridss", "bams"), ("survivor_merge", "vcf_files")])
def test_every_link_on_a_port_for_several_files_reaches_the_node(
    builtin_registry: NodeRegistry, node_id: str, port: str
) -> None:
    edges = [
        {"from": {"node": source, "output": "file"}, "to": {"node": "step", "input": port}}
        for source in ("tumor", "normal")
    ]

    resolved = resolve_inputs(
        builtin_registry, "step", {"id": "step", "type": node_id}, {"step": edges},
        {"tumor": {"file": "tumor"}, "normal": {"file": "normal"}},
    )

    assert resolved[port] == ["tumor", "normal"]


def test_survivor_merge_lists_an_unpacked_copy_of_a_compressed_vcf(tmp_path: Path) -> None:
    node_class = builtin_node_class("survivor_merge")
    text = "##fileformat=VCFv4.2\n#CHROM\tPOS\n1\t100\n"
    packed = tmp_path / "manta.vcf.gz"
    with gzip.open(packed, "wt", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    plain = tmp_path / "delly.vcf"
    plain.write_text(text, encoding="utf-8", newline="\n")
    outputs = node_class.PLAN_OUTPUTS({}, tmp_path / "run")
    inputs = {"vcf_files": [str(packed), str(plain)], "output": str(outputs[0].parent)}

    node_class.PREPARE_EXECUTION(inputs, outputs)
    node_class.render_command(inputs)

    listed = (outputs[0].parent / "sample_files.txt").read_text(encoding="utf-8").splitlines()
    assert listed[1] == str(plain)
    assert listed[0].endswith(".vcf")
    assert Path(listed[0]).read_bytes() == text.encode()
