from __future__ import annotations

from pathlib import Path

from bionodulo.environments.constants import EXECUTABLE_TO_CONDA_PACKAGE, PACKAGE_MIN_VERSIONS
from bionodulo.environments.plan import workflow_to_environment_plan
from bionodulo.nodes.builtin.annotation_family.funcotate_table import FuncotateTableNode
from bionodulo.nodes.registry import NodeRegistry
from tests.support.builtin_registry import builtin_node_class
from tests.support.paths import posix


def test_annovar_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["annovar"]
    assert node_info["display_name"] == "ANNOVAR"
    assert node_info["category"] == "annotation"
    assert node_info["description"].startswith("Comprehensive variant annotation")
    assert node_info["output"] == ["VCF", "TABULAR"]
    assert node_info["output_name"] == ["annotated_vcf", "multianno_table"]
    assert node_info["required_executables"] == ["table_annovar.pl"]
    assert node_info["required_conda_packages"] == []
    assert node_info["experimental"] is True
    assert "variant annotation" in node_info["search_aliases"]
    assert "clinical" in node_info["search_aliases"]
    assert "clinvar" in node_info["search_aliases"]
    assert "gnomad" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"vcf", "humandb_dir", "buildver", "protocol", "operation"}
    assert inputs["optional"] == {}


def test_annovar_renders_direct_table_annovar_vcf_command() -> None:
    node_class = builtin_node_class("annovar")

    cmd = node_class.render_command({
        "vcf": "variants.vcf.gz",
        "humandb_dir": "/refs/annovar/humandb",
        "buildver": "hg38",
        "protocol": "refGene,cytoBand,gnomad40_genome,clinvar_20220320",
        "operation": "g,r,f,f",
        "output": "/tmp/run/annovar",
    })

    assert posix(cmd) == [
        "table_annovar.pl",
        "variants.vcf.gz",
        "/refs/annovar/humandb",
        "-buildver",
        "hg38",
        "-out",
        "/tmp/run/annovar/annovar",
        "-remove",
        "-protocol",
        "refGene,cytoBand,gnomad40_genome,clinvar_20220320",
        "-operation",
        "g,r,f,f",
        "-nastring",
        ".",
        "-vcfinput",
        "-polish",
    ]


def test_annovar_uses_default_protocol_and_operation() -> None:
    node_class = builtin_node_class("annovar")

    cmd = node_class.render_command({
        "vcf": "variants.vcf",
        "humandb_dir": "/refs/annovar/humandb",
        "buildver": "hg38",
        "output": "/tmp/run/annovar",
    })

    assert "refGene,cytoBand,gnomad40_genome,clinvar_20220320" in cmd
    assert "g,r,f,f" in cmd
    assert cmd[cmd.index("-buildver") + 1] == "hg38"


def test_annovar_plans_outputs() -> None:
    node_class = builtin_node_class("annovar")

    outputs = node_class.PLAN_OUTPUTS({}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == [
        "/tmp/run/annovar/annovar.hg38_multianno.vcf",
        "/tmp/run/annovar/annovar.hg38_multianno.txt",
    ]


def test_annovar_environment_metadata_is_declared(builtin_registry: NodeRegistry) -> None:
    assert EXECUTABLE_TO_CONDA_PACKAGE["table_annovar.pl"] == ""
    assert EXECUTABLE_TO_CONDA_PACKAGE["convert2annovar.pl"] == ""
    assert "annovar" not in PACKAGE_MIN_VERSIONS
    assert list(workflow_to_environment_plan({"nodes": [{"id": "annotate", "type": "annovar"}]}, builtin_registry).all_packages) == []


def test_funcotate_table_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["funcotate_table"]
    assert node_info["display_name"] == "Funcotate Table"
    assert node_info["category"] == "annotation"
    assert node_info["description"].startswith("Oncotator-style functional annotation")
    assert node_info["output"] == ["FILE"]
    assert node_info["output_name"] == ["annotated"]
    assert node_info["required_executables"] == ["gatk"]
    assert node_info["required_conda_packages"] == ["gatk4"]
    assert "funcotator" in node_info["search_aliases"]
    assert "cancer variants" in node_info["search_aliases"]
    assert "oncotator" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {
        "vcf",
        "vcf_index",
        "reference",
        "reference_index",
        "sequence_dictionary",
        "data_sources",
        "ref_version",
    }
    assert set(inputs["optional"]) == {
        "output_format",
        "transcript_selection_mode",
        "annotation_defaults",
        "annotation_overrides",
        "intervals",
    }


def test_funcotate_table_renders_gatk_funcotator_command() -> None:
    node_class = builtin_node_class("funcotate_table")

    cmd = node_class.render_command({
        "vcf": "somatic.vcf.gz",
        "vcf_index": "somatic.vcf.gz.tbi",
        "reference": "GRCh38.fa",
        "reference_index": "GRCh38.fa.fai",
        "sequence_dictionary": "GRCh38.dict",
        "data_sources": "/refs/funcotator",
        "ref_version": "hg38",
        "output_format": "MAF",
        "transcript_selection_mode": "CANONICAL",
        "annotation_defaults": "Center:BioNodulo,NCBI_Build:GRCh38",
        "annotation_overrides": "Tumor_Sample_Barcode:TUMOR",
        "intervals": "targets.interval_list",
        "output": "/tmp/run/funcotate_table",
    })

    assert posix(cmd) == [
        "gatk",
        "Funcotator",
        "-R",
        "GRCh38.fa",
        "-V",
        "somatic.vcf.gz",
        "-O",
        "/tmp/run/funcotate_table/annotated.maf",
        "--output-file-format",
        "MAF",
        "--data-sources-path",
        "/refs/funcotator",
        "--ref-version",
        "hg38",
        "--transcript-selection-mode",
        "CANONICAL",
        "--annotation-default",
        "Center:BioNodulo",
        "--annotation-default",
        "NCBI_Build:GRCh38",
        "--annotation-override",
        "Tumor_Sample_Barcode:TUMOR",
        "-L",
        "targets.interval_list",
    ]


def test_funcotate_table_supports_vcf_output_and_omits_empty_optional_flags() -> None:
    node_class = builtin_node_class("funcotate_table")

    cmd = node_class.render_command({
        "vcf": "germline.vcf.gz",
        "vcf_index": "germline.vcf.gz.tbi",
        "reference": "GRCh37.fa",
        "reference_index": "GRCh37.fa.fai",
        "sequence_dictionary": "GRCh37.dict",
        "data_sources": "/refs/funcotator",
        "ref_version": "hg19",
        "output_format": "VCF",
        "transcript_selection_mode": "",
        "annotation_defaults": "",
        "annotation_overrides": "",
        "intervals": "",
        "output": "/tmp/run/funcotate_table",
    })

    assert "--transcript-selection-mode" not in cmd
    assert "--annotation-default" not in cmd
    assert "--annotation-override" not in cmd
    assert "-L" not in cmd
    assert "/tmp/run/funcotate_table/annotated.vcf" in posix(cmd)


def test_funcotate_table_plans_outputs_by_format() -> None:
    node_class = builtin_node_class("funcotate_table")

    maf_outputs = node_class.PLAN_OUTPUTS({"output_format": "MAF"}, "/tmp/run")
    vcf_outputs = node_class.PLAN_OUTPUTS({"output_format": "VCF"}, "/tmp/run")

    assert [path.as_posix() for path in maf_outputs] == [
        "/tmp/run/funcotate_table/annotated.maf",
    ]
    assert [path.as_posix() for path in vcf_outputs] == [
        "/tmp/run/funcotate_table/annotated.vcf",
    ]


def test_funcotator_alias_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_class = builtin_registry.get("funcotator")
    assert node_class is not None
    assert issubclass(node_class, FuncotateTableNode)
    assert node_class.render_command.__func__ is FuncotateTableNode.render_command.__func__
    assert node_class.PLAN_OUTPUTS.__func__ is FuncotateTableNode.PLAN_OUTPUTS.__func__
    assert node_class.INPUT_TYPES.__func__ is FuncotateTableNode.INPUT_TYPES.__func__
    assert {"NODE_ID", "DISPLAY_NAME", "DESCRIPTION", "SEARCH_ALIASES"}.issubset(node_class.__dict__)

    node_info = info["funcotator"]
    assert node_info["display_name"] == "Funcotator"
    assert node_info["category"] == "annotation"
    assert node_info["description"] == "Annotate cancer variants with GATK Funcotator."
    assert node_info["output"] == ["FILE"]
    assert node_info["output_name"] == ["annotated"]
    assert node_info["required_executables"] == ["gatk"]
    assert node_info["required_conda_packages"] == ["gatk4"]
    assert {
        "funcotator",
        "funcotate",
        "gatk funcotator",
        "cancer variants",
        "somatic annotation",
        "oncotator",
    }.issubset(node_info["search_aliases"])


def test_funcotator_alias_renders_gatk_funcotator_command() -> None:
    node_class = builtin_node_class("funcotator")

    cmd = node_class.render_command({
        "vcf": "somatic.vcf.gz",
        "vcf_index": "somatic.vcf.gz.tbi",
        "reference": "GRCh38.fa",
        "reference_index": "GRCh38.fa.fai",
        "sequence_dictionary": "GRCh38.dict",
        "data_sources": "/refs/funcotator",
        "ref_version": "hg38",
        "output_format": "MAF",
        "transcript_selection_mode": "CANONICAL",
        "annotation_defaults": "Center:BioNodulo,NCBI_Build:GRCh38",
        "annotation_overrides": "Tumor_Sample_Barcode:TUMOR",
        "intervals": "targets.interval_list",
        "output": "/tmp/run/funcotator",
    })

    assert posix(cmd) == [
        "gatk",
        "Funcotator",
        "-R",
        "GRCh38.fa",
        "-V",
        "somatic.vcf.gz",
        "-O",
        "/tmp/run/funcotator/annotated.maf",
        "--output-file-format",
        "MAF",
        "--data-sources-path",
        "/refs/funcotator",
        "--ref-version",
        "hg38",
        "--transcript-selection-mode",
        "CANONICAL",
        "--annotation-default",
        "Center:BioNodulo",
        "--annotation-default",
        "NCBI_Build:GRCh38",
        "--annotation-override",
        "Tumor_Sample_Barcode:TUMOR",
        "-L",
        "targets.interval_list",
    ]


def test_funcotator_alias_plans_outputs_under_funcotator_directory() -> None:
    node_class = builtin_node_class("funcotator")

    maf_outputs = node_class.PLAN_OUTPUTS({"output_format": "MAF"}, "/tmp/run")
    vcf_outputs = node_class.PLAN_OUTPUTS({"output_format": "VCF"}, "/tmp/run")

    assert [path.as_posix() for path in maf_outputs] == [
        "/tmp/run/funcotator/annotated.maf",
    ]
    assert [path.as_posix() for path in vcf_outputs] == [
        "/tmp/run/funcotator/annotated.vcf",
    ]


def test_funcotate_table_environment_metadata_is_declared() -> None:
    assert EXECUTABLE_TO_CONDA_PACKAGE["gatk"] == "gatk4"
    assert PACKAGE_MIN_VERSIONS["gatk4"] == "4.6.2.0"


def test_bcftools_annotate_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["bcftools_annotate"]
    assert node_info["display_name"] == "BCFtools Annotate"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("Annotate and edit VCF/BCF records")
    assert node_info["output"] == ["VCF_GZ"]
    assert node_info["output_name"] == ["annotated_vcf"]
    assert node_info["required_executables"] == ["bcftools", "bgzip", "tabix"]
    assert node_info["required_conda_packages"] == ["bcftools", "htslib"]
    assert node_info["documentation_url"] == "https://samtools.github.io/bcftools/bcftools.html#annotate"
    assert node_info["citation_dois"] == ["10.1093/gigascience/giab008", "10.1093/bioinformatics/btp352"]
    assert "bcftools" in node_info["search_aliases"]
    assert "annotate" in node_info["search_aliases"]
    assert "custom annotation" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"input_file"}
    assert "annotations" in inputs["optional"]
    assert "columns" in inputs["optional"]
    assert "remove" in inputs["optional"]
    assert not {"vcf", "annotation_file", "annotation_columns"} & (inputs["required"].keys() | inputs["optional"].keys())


def test_bcftools_annotate_renders_custom_annotation_command() -> None:
    node_class = builtin_node_class("bcftools_annotate")

    cmd = node_class.render_command({
        "input_file": "variants.vcf.gz",
        "annotations": "genes.bed.gz",
        "columns": "CHROM,FROM,TO,GENE",
        "header_lines": "genes.hdr",
        "threads": 8,
        "output": "/tmp/run/bcftools_annotate",
    })

    assert cmd == [
        "set",
        "-o",
        "pipefail",
        "&&",
        "bgzip",
        "-dc",
        "genes.bed.gz",
        "|",
        "bgzip",
        "-c",
        ">",
        "/tmp/run/bcftools_annotate/annotations.bed.gz",
        "&&",
        "tabix",
        "-s",
        "1",
        "-b",
        "2",
        "-e",
        "3",
        "/tmp/run/bcftools_annotate/annotations.bed.gz",
        "&&",
        "bcftools",
        "annotate",
        "--columns",
        "CHROM,FROM,TO,GENE",
        "--annotations",
        "/tmp/run/bcftools_annotate/annotations.bed.gz",
        "--header-lines",
        "genes.hdr",
        "--output-type",
        "z",
        "--threads",
        "8",
        "variants.vcf.gz",
        ">",
        "/tmp/run/bcftools_annotate/annotated.vcf.gz",
    ]


def test_bcftools_annotate_omits_empty_optional_flags() -> None:
    node_class = builtin_node_class("bcftools_annotate")

    cmd = node_class.render_command({
        "input_file": "variants.vcf.gz",
        "annotations": "annotations.tsv.gz",
        "columns": "",
        "header_lines": "",
        "threads": 0,
        "output": "/tmp/run/bcftools_annotate",
    })

    assert "--columns" not in cmd
    assert "--header-lines" not in cmd
    assert "--threads" not in cmd
    assert cmd == [
        "set",
        "-o",
        "pipefail",
        "&&",
        "bgzip",
        "-dc",
        "annotations.tsv.gz",
        "|",
        "bgzip",
        "-c",
        ">",
        "/tmp/run/bcftools_annotate/annotations.tab.gz",
        "&&",
        "tabix",
        "-s",
        "1",
        "-b",
        "2",
        "-e",
        "2",
        "/tmp/run/bcftools_annotate/annotations.tab.gz",
        "&&",
        "bcftools",
        "annotate",
        "--annotations",
        "/tmp/run/bcftools_annotate/annotations.tab.gz",
        "--output-type",
        "z",
        "variants.vcf.gz",
        ">",
        "/tmp/run/bcftools_annotate/annotated.vcf.gz",
    ]


def test_bcftools_annotate_plans_outputs() -> None:
    node_class = builtin_node_class("bcftools_annotate")

    outputs = node_class.PLAN_OUTPUTS({}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == [
        "/tmp/run/bcftools_annotate/annotated.vcf.gz",
    ]


def test_bcftools_annotate_environment_metadata_is_declared() -> None:
    assert EXECUTABLE_TO_CONDA_PACKAGE["bcftools"] == "bcftools"
    assert PACKAGE_MIN_VERSIONS["bcftools"] == "1.24"


def test_annotate_vcf_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["annotate_vcf"]
    assert node_info["display_name"] == "Annotate VCF"
    assert node_info["category"] == "annotation"
    assert node_info["description"].startswith("Annotate VCF records with gene")
    assert node_info["output"] == ["VCF_GZ", "VCF_INDEX"]
    assert node_info["output_name"] == ["annotated_vcf", "annotated_vcf_index"]
    assert node_info["required_executables"] == ["vcfanno", "bcftools"]
    assert node_info["required_conda_packages"] == ["vcfanno", "bcftools", "htslib"]
    assert "multi-source annotation" in node_info["search_aliases"]
    assert "roadmap" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"vcf", "annotation_files", "annotation_indexes"}
    assert set(inputs["optional"]) == {
        "mode",
        "vcfanno_config",
        "columns",
        "header_lines",
        "output_name",
        "threads",
    }


def test_annotate_vcf_environment_metadata_is_declared() -> None:
    assert EXECUTABLE_TO_CONDA_PACKAGE["vcfanno"] == "vcfanno"
    assert PACKAGE_MIN_VERSIONS["vcfanno"] == "0.3.9"


def test_annotate_vcf_renders_vcfanno_multi_source_command(tmp_path: Path) -> None:
    node_class = builtin_node_class("annotate_vcf")
    config = tmp_path / "annotation.toml"
    config.write_text(
        '[[annotation]]\nfile="genes.vcf.gz"\nfields=["GENE"]\nops=["self"]\n'
        '[[annotation]]\nfile="scores.bed.gz"\ncolumns=[4]\nnames=["SCORE"]\nops=["mean"]\n',
        encoding="utf-8",
    )

    cmd = node_class.render_command({
        "vcf": "variants.vcf.gz",
        "mode": "vcfanno",
        "vcfanno_config": str(config),
        "annotation_files": ["genes.vcf.gz", "scores.bed.gz"],
        "annotation_indexes": ["genes.vcf.gz.tbi", "scores.bed.gz.csi"],
        "threads": 6,
        "output": "/tmp/run/annotate_vcf",
        "output_name": "sample annotations",
    })

    assert posix(cmd) == [
        "set",
        "-euo",
        "pipefail",
        "&&",
        "cd",
        "/tmp/run/annotate_vcf/annotation_sources",
        "&&",
        "vcfanno",
        "-p",
        "6",
        "-base-path",
        "/tmp/run/annotate_vcf/annotation_sources",
        config.as_posix(),
        "variants.vcf.gz",
        "|",
        "bcftools",
        "view",
        "-Oz",
        "-o",
        "/tmp/run/annotate_vcf/sample_annotations.annotated.vcf.gz",
        "&&",
        "bcftools",
        "index",
        "-f",
        "-t",
        "/tmp/run/annotate_vcf/sample_annotations.annotated.vcf.gz",
    ]


def test_annotate_vcf_renders_bcftools_custom_annotation_command() -> None:
    node_class = builtin_node_class("annotate_vcf")

    cmd = node_class.render_command({
        "vcf": "variants.vcf.gz",
        "mode": "bcftools",
        "annotation_files": "genes.bed.gz\nclinvar.vcf.gz",
        "annotation_indexes": "genes.bed.gz.tbi\nclinvar.vcf.gz.csi",
        "columns": "CHROM,FROM,TO,GENE\nID,INFO/CLNSIG",
        "header_lines": "genes.hdr\nclinvar.hdr",
        "threads": 4,
        "output": "/tmp/run/annotate_vcf",
    })

    assert posix(cmd) == [
        "set",
        "-euo",
        "pipefail",
        "&&",
        "bcftools",
        "annotate",
        "-a",
        "genes.bed.gz",
        "-c",
        "CHROM,FROM,TO,GENE",
        "-h",
        "genes.hdr",
        "--threads",
        "4",
        "-Ou",
        "variants.vcf.gz",
        "|",
        "bcftools",
        "annotate",
        "-a",
        "clinvar.vcf.gz",
        "-c",
        "ID,INFO/CLNSIG",
        "-h",
        "clinvar.hdr",
        "--threads",
        "4",
        "-Oz",
        "-o",
        "/tmp/run/annotate_vcf/annotated_vcf.annotated.vcf.gz",
        "-",
        "&&",
        "bcftools",
        "index",
        "-f",
        "-t",
        "/tmp/run/annotate_vcf/annotated_vcf.annotated.vcf.gz",
    ]


def test_annotate_vcf_plans_named_outputs() -> None:
    node_class = builtin_node_class("annotate_vcf")

    outputs = node_class.PLAN_OUTPUTS({"output_name": "sample annotations"}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == [
        "/tmp/run/annotate_vcf/sample_annotations.annotated.vcf.gz",
        "/tmp/run/annotate_vcf/sample_annotations.annotated.vcf.gz.tbi",
    ]


def test_annotate_vcf_rejects_missing_mode_inputs_and_invalid_mode() -> None:
    node_class = builtin_node_class("annotate_vcf")
    paired = {
        "annotation_files": ["genes.bed.gz"],
        "annotation_indexes": ["genes.bed.gz.tbi"],
    }

    assert node_class.VALIDATE_INPUTS({"vcf": "variants.vcf.gz", "mode": "vcfanno", **paired}) == "vcfanno_config is required in vcfanno mode"
    assert (
        node_class.VALIDATE_INPUTS({"vcf": "variants.vcf.gz", "mode": "bcftools"})
        == "Required input 'annotation_files' is missing"
    )
    assert (
        node_class.VALIDATE_INPUTS({
            "vcf": "variants.vcf.gz",
            "mode": "bcftools",
            "annotation_files": "genes.bed.gz",
            "annotation_indexes": "genes.bed.gz.tbi",
        })
        == "columns is required in bcftools mode"
    )
    assert (
        node_class.VALIDATE_INPUTS({
            "vcf": "variants.vcf.gz",
            "mode": "bcftools",
            "annotation_files": "genes.bed.gz\nclinvar.vcf.gz",
            "annotation_indexes": "genes.bed.gz.tbi\nclinvar.vcf.gz.tbi",
            "columns": "CHROM,FROM,TO,GENE",
        })
        == "columns must provide one newline-separated entry per bcftools annotation file"
    )
    assert (
        node_class.VALIDATE_INPUTS({
            "vcf": "variants.vcf.gz",
            "mode": "bcftools",
            "annotation_files": "genes.bed.gz\nclinvar.vcf.gz",
            "annotation_indexes": "genes.bed.gz.tbi\nclinvar.vcf.gz.tbi",
            "columns": "CHROM,FROM,TO,GENE\nID,INFO/CLNSIG",
            "header_lines": "genes.hdr",
        })
        == "header_lines must provide one newline-separated entry per bcftools annotation file, using '-' to skip a source"
    )
    assert node_class.VALIDATE_INPUTS({"vcf": "variants.vcf.gz", "mode": "custom", **paired}) == "Unsupported annotation mode: custom"


def test_interproscan_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["interproscan"]
    assert node_info["display_name"] == "InterProScan"
    assert node_info["category"] == "annotation"
    assert node_info["description"].startswith("Scan proteins for domains")
    assert node_info["output"] == ["TSV", "JSON", "GFF"]
    assert node_info["output_name"] == ["ipr_matches", "ipr_json", "ipr_gff"]
    assert node_info["required_executables"] == ["interproscan.sh"]
    assert node_info["required_conda_packages"] == ["interproscan"]
    assert node_info["experimental"] is True
    assert "protein domain" in node_info["search_aliases"]
    assert "pfam" in node_info["search_aliases"]
    assert "go annotation" in node_info["search_aliases"]
    assert "interpro" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"fasta", "threads"}
    assert set(inputs["optional"]) == {"applications", "goterms", "iprlookup", "pathways"}


def test_interproscan_renders_command_with_annotation_flags() -> None:
    node_class = builtin_node_class("interproscan")

    cmd = node_class.render_command({
        "fasta": "proteins.faa",
        "threads": 8,
        "applications": "Pfam,Gene3D",
        "goterms": True,
        "iprlookup": True,
        "pathways": True,
        "output": "/tmp/run/interproscan",
    })

    assert cmd == [
        "interproscan.sh",
        "-i",
        "proteins.faa",
        "-b",
        "/tmp/run/interproscan/ipr",
        "-f",
        "TSV,JSON,GFF3",
        "-cpu",
        "8",
        "-appl",
        "Pfam,Gene3D",
        "-goterms",
        "-iprlookup",
        "-pa",
    ]


def test_interproscan_omits_disabled_optional_flags() -> None:
    node_class = builtin_node_class("interproscan")

    cmd = node_class.render_command({
        "fasta": "proteins.faa",
        "threads": 2,
        "applications": "",
        "goterms": False,
        "iprlookup": False,
        "pathways": False,
        "output": "/tmp/run/interproscan",
    })

    assert "-appl" not in cmd
    assert "-goterms" not in cmd
    assert "-iprlookup" not in cmd
    assert "-pa" not in cmd
    assert cmd == [
        "interproscan.sh",
        "-i",
        "proteins.faa",
        "-b",
        "/tmp/run/interproscan/ipr",
        "-f",
        "TSV,JSON,GFF3",
        "-cpu",
        "2",
    ]


def test_interproscan_plans_outputs() -> None:
    node_class = builtin_node_class("interproscan")

    outputs = node_class.PLAN_OUTPUTS({}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == [
        "/tmp/run/interproscan/ipr.tsv",
        "/tmp/run/interproscan/ipr.json",
        "/tmp/run/interproscan/ipr.gff3",
    ]


def test_interproscan_environment_metadata_is_declared() -> None:
    assert EXECUTABLE_TO_CONDA_PACKAGE["interproscan.sh"] == "interproscan"
    assert PACKAGE_MIN_VERSIONS["interproscan"] == "5.59_91.0"


def test_pbsv_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    node_info = info["pbsv"]
    assert node_info["display_name"] == "PBSV Caller"
    assert node_info["category"] == "variant"
    assert node_info["description"].startswith("PacBio structural variant caller")
    assert node_info["output"] == ["VCF", "FILE"]
    assert node_info["output_name"] == ["sv_vcf", "svsig"]
    assert node_info["required_executables"] == ["pbsv"]
    assert node_info["required_conda_packages"] == ["pbsv"]
    assert "pacbio" in node_info["search_aliases"]
    assert "hifi sv" in node_info["search_aliases"]
    assert "structural variant" in node_info["search_aliases"]

    inputs = node_info["input"]
    assert set(inputs["required"]) == {"bam", "reference", "sample_name", "threads"}
    assert set(inputs["optional"]) == {"tandem_repeats", "ccs"}


def test_pbsv_renders_discover_and_call_command() -> None:
    node_class = builtin_node_class("pbsv")

    cmd = node_class.render_command({
        "bam": "aligned.bam",
        "reference": "ref.fa",
        "sample_name": "HG002",
        "threads": 8,
        "tandem_repeats": "repeats.bed",
        "ccs": True,
        "output": "/tmp/run/pbsv",
    })

    assert cmd == [
        "pbsv",
        "discover",
        "aligned.bam",
        "/tmp/run/pbsv/HG002.svsig.gz",
        "--tandem-repeats",
        "repeats.bed",
        "&&",
        "pbsv",
        "call",
        "--ccs",
        "-j",
        "8",
        "ref.fa",
        "/tmp/run/pbsv/HG002.svsig.gz",
        "/tmp/run/pbsv/HG002.pbsv.vcf",
    ]


def test_pbsv_omits_disabled_optional_flags() -> None:
    node_class = builtin_node_class("pbsv")

    cmd = node_class.render_command({
        "bam": "aligned.bam",
        "reference": "ref.fa",
        "sample_name": "sample",
        "threads": 2,
        "tandem_repeats": "",
        "ccs": False,
        "output": "/tmp/run/pbsv",
    })

    assert "--tandem-repeats" not in cmd
    assert "--ccs" not in cmd
    assert cmd == [
        "pbsv",
        "discover",
        "aligned.bam",
        "/tmp/run/pbsv/sample.svsig.gz",
        "&&",
        "pbsv",
        "call",
        "-j",
        "2",
        "ref.fa",
        "/tmp/run/pbsv/sample.svsig.gz",
        "/tmp/run/pbsv/sample.pbsv.vcf",
    ]


def test_pbsv_plans_outputs() -> None:
    node_class = builtin_node_class("pbsv")

    outputs = node_class.PLAN_OUTPUTS({"sample_name": "HG002"}, "/tmp/run")

    assert [path.as_posix() for path in outputs] == [
        "/tmp/run/pbsv/HG002.pbsv.vcf",
        "/tmp/run/pbsv/HG002.svsig.gz",
    ]


def test_pbsv_rejects_empty_sample_name() -> None:
    node_class = builtin_node_class("pbsv")

    validation = node_class.VALIDATE_INPUTS({
        "bam": "aligned.bam",
        "reference": "ref.fa",
        "sample_name": "   ",
        "threads": 4,
    })

    assert validation == "Input 'sample_name' must not be empty"


def test_pbsv_environment_metadata_is_declared() -> None:
    assert EXECUTABLE_TO_CONDA_PACKAGE["pbsv"] == "pbsv"
    assert PACKAGE_MIN_VERSIONS["pbsv"] == ">=2.10.0"


def test_annotate_vcf_writes_the_lua_file_vcfanno_asks_for(tmp_path: Path) -> None:
    node_class = builtin_node_class("annotate_vcf")
    for name in ("db.vcf.gz", "db.vcf.gz.tbi"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    config = tmp_path / "config.toml"
    inputs = {
        "mode": "vcfanno",
        "annotation_files": [str(tmp_path / "db.vcf.gz")],
        "annotation_indexes": [str(tmp_path / "db.vcf.gz.tbi")],
        "vcfanno_config": str(config),
    }
    block = '[[annotation]]\nfile="db.vcf.gz"\nfields=["AF"]\nnames=["af"]\n'

    config.write_text(block + 'ops=["self"]\n', encoding="utf-8")
    node_class.PREPARE_EXECUTION(dict(inputs), [tmp_path / "plain" / "out.vcf.gz"])
    assert not (tmp_path / "plain" / "annotation_sources" / "functions.lua").exists()

    config.write_text(block + 'ops=["lua:vals[1]"]\n', encoding="utf-8")
    node_class.PREPARE_EXECUTION(dict(inputs), [tmp_path / "lua" / "out.vcf.gz"])
    assert (tmp_path / "lua" / "annotation_sources" / "functions.lua").read_text(encoding="utf-8").startswith("--")
