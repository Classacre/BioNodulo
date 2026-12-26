"""Variant calling and manipulation nodes for BioNodulo.

Provides nodes for variant calling with bcftools, GATK, FreeBayes,
and filtering with bcftools and VCFtools.
"""
# ruff: noqa: E402,F401
from __future__ import annotations

import gzip
import shlex
import shutil
from pathlib import Path
from typing import Any

from bionodulo.core.files_read import ALIGNMENT_INDEX, REFERENCE_INDEX, beside, listed_in
from bionodulo.core.paths import PYTHON_WITHOUT_WORKING_FOLDER, python_code_start

from bionodulo.core.paths import file_name_refusal
from bionodulo.nodes.builtin._bam_index import validate_colocated_bam_index
from bionodulo.nodes.builtin._reference_sidecars import (
    validate_colocated_reference_index,
    validate_colocated_sequence_dictionary,
)
from bionodulo.nodes.builtin.variant_family.evidence import VariantEvidenceContract
from bionodulo.nodes.command_node import CommandNode, NodeConfigError


class _Sniffles2Contract(VariantEvidenceContract):
    """Call structural variants from long-read alignments with Sniffles2."""
    LEGACY_NODE_ID = "sniffles2"
    DISPLAY_NAME = "Sniffles2 SV Caller"
    CATEGORY = "variant"
    DESCRIPTION = (
        "Long-read SV caller for PacBio HiFi and ONT. Supports tandem repeat annotation and phased SV output."
    )
    SEARCH_ALIASES = [
        "sniffles2",
        "sniffles",
        "structural variant",
        "long-read sv",
        "nanopore sv",
        "pacbio sv",
        "hifi sv",
    ]
    FILES_BESIDE = {"bam": ALIGNMENT_INDEX}
    RETURN_TYPES = ("VCF_GZ",)
    RETURN_NAMES = ("sv_vcf",)
    REQUIRED_EXECUTABLES = ["sniffles"]
    REQUIRED_CONDA_PACKAGES = ["sniffles"]
    DOCUMENTATION_URL = "https://github.com/fritzsedlazeck/Sniffles"
    VERSION = "2.5.3"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        cmd = [
            "sniffles",
            "--input", str(inputs.get("bam", "")),
            "--vcf", f"{inputs.get('output', '.')}/sv_vcf.vcf.gz",
            "--reference", str(inputs.get("reference", "")),
            "--threads", str(inputs.get("threads", 4)),
        ]
        if inputs.get("tandem_repeats"):
            cmd.extend(["--tandem-repeats", str(inputs["tandem_repeats"])])
        if inputs.get("minsvlen"):
            cmd.extend(["--minsvlen", str(inputs["minsvlen"])])
        if inputs.get("minsupport"):
            cmd.extend(["--minsupport", str(inputs["minsupport"])])
        if inputs.get("phase"):
            cmd.append("--phase")
        return cmd

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bam": ("BAM", {"description": "Sorted, indexed BAM from a long-read aligner"}),
                "reference": ("FASTA", {"description": "Reference FASTA"}),
                "threads": ("INT", {"default": 4, "min": 1, "max": 64, "display": "slider"}),
            },
            "optional": {
                "tandem_repeats": ("BED", {"description": "Tandem repeat annotations", "advanced": True}),
                "minsvlen": ("INT", {"default": 50, "min": 20, "label": "Min SV Length"}),
                "minsupport": ("INT", {
                    "default": 0, "min": 0, "label": "Min Supporting Reads",
                    "description": "0 = automatic, from coverage",
                }),
                "phase": ("BOOLEAN", {"default": False, "description": "Output phased SVs"}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


class _Sniffles2CallContract(_Sniffles2Contract):
    """Workflow-compatible Sniffles2 structural variant caller alias."""

    LEGACY_NODE_ID = "sniffles2_call"
    DISPLAY_NAME = "Sniffles2 Call"
    DESCRIPTION = "Call structural variants with Sniffles2 for multi-caller SV workflows."
    SEARCH_ALIASES = [
        "sniffles2_call",
        "sniffles2",
        "sniffles",
        "structural variant",
        "sv caller",
        "long-read sv",
        "split-read sv",
    ]


class _PBSVContract(VariantEvidenceContract):
    """Call PacBio HiFi structural variants with pbsv."""
    LEGACY_NODE_ID = "pbsv"
    DISPLAY_NAME = "PBSV Caller"
    CATEGORY = "variant"
    DESCRIPTION = "PacBio structural variant caller for HiFi read alignments."
    SEARCH_ALIASES = [
        "pbsv",
        "pacbio",
        "hifi",
        "hifi sv",
        "structural variant",
        "sv caller",
        "discover",
        "call",
    ]
    RETURN_TYPES = ("VCF", "FILE")
    RETURN_NAMES = ("sv_vcf", "svsig")
    REQUIRED_EXECUTABLES = ["pbsv"]
    REQUIRED_CONDA_PACKAGES = ["pbsv"]
    DOCUMENTATION_URL = "https://github.com/PacificBiosciences/pbsv"
    VERSION = "2.10.0"
    SHELL = True

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        sample_name = cls._checked_sample_name(inputs)
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        return [
            node_out / f"{sample_name}.pbsv.vcf",
            node_out / f"{sample_name}.svsig.gz",
        ]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        if not cls._sample_name(inputs):
            return "Input 'sample_name' must not be empty"
        return file_name_refusal("sample_name", cls._sample_name(inputs)) or True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out_dir = str(inputs.get("output", "."))
        sample_name = cls._checked_sample_name(inputs)
        svsig = f"{out_dir}/{sample_name}.svsig.gz"
        vcf = f"{out_dir}/{sample_name}.pbsv.vcf"
        cmd = [
            "pbsv",
            "discover",
            str(inputs.get("bam", "")),
            svsig,
        ]
        if inputs.get("tandem_repeats"):
            cmd.extend(["--tandem-repeats", str(inputs["tandem_repeats"])])
        cmd.extend([
            "&&",
            "pbsv",
            "call",
        ])
        if inputs.get("ccs"):
            cmd.append("--ccs")
        cmd.extend([
            "-j",
            str(inputs.get("threads", 4)),
            str(inputs.get("reference", "")),
            svsig,
            vcf,
        ])
        return cmd

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bam": ("BAM", {"description": "PacBio HiFi BAM aligned to the reference"}),
                "reference": ("FASTA", {"description": "Reference FASTA"}),
                "sample_name": ("STRING", {"default": "sample"}),
                "threads": ("INT", {"default": 4, "min": 1, "max": 64, "display": "slider"}),
            },
            "optional": {
                "tandem_repeats": ("BED", {"description": "Tandem repeat annotations", "advanced": True}),
                "ccs": ("BOOLEAN", {"default": True, "description": "Optimize calling for PacBio CCS/HiFi reads"}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }

    @classmethod
    def _sample_name(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("sample_name", "sample")).strip()

    @classmethod
    def _checked_sample_name(cls, inputs: dict[str, Any]) -> str:
        """The sample name, which names pbsv's two files in the step's output folder."""
        sample_name = cls._sample_name(inputs)
        refusal = file_name_refusal("sample_name", sample_name)
        if refusal is not None:
            raise NodeConfigError(refusal)
        return sample_name


class _SVStatsContract(VariantEvidenceContract):
    """Compute summary statistics and size plots from structural-variant VCFs."""
    LEGACY_NODE_ID = "sv_stats"
    DISPLAY_NAME = "SV Stats"
    CATEGORY = "variant"
    DESCRIPTION = "Compute structural variant statistics, SVTYPE counts, size distribution, and quality summaries."
    SEARCH_ALIASES = [
        "sv stats",
        "structural variant statistics",
        "size distribution",
        "svtype counts",
        "vcf qc",
    ]
    RETURN_TYPES = ("JSON", "IMAGE")
    RETURN_NAMES = ("stats_json", "stats_plot")
    REQUIRED_EXECUTABLES = ["python"]
    REQUIRED_CONDA_PACKAGES = ["pysam", "matplotlib"]
    # "python -c" puts the working folder first on the module path, where another
    # step can leave a module: PYTHONSAFEPATH=1 leaves it out from Python 3.11 on,
    # python_code_start's code on every version.
    ENV_VARS = {"PYTHONSAFEPATH": "1"}
    DOCUMENTATION_URL = "https://pysam.readthedocs.io/en/latest/api.html#pysam.VariantFile"
    VERSION = "1.0"
    CACHE_VERSION = "1.0-unknown-length"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        output = str(inputs.get("output", "."))
        plot_format = str(inputs.get("plot_format", "png") or "png").lower()
        if plot_format not in {"png", "svg"}:
            plot_format = "png"
        script = r"""
import json
import sys
from collections import Counter

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pysam

sv_vcf, reference, stats_json, stats_plot, min_size, max_size = sys.argv[1:7]
min_size = int(min_size)
max_size = int(max_size)

counts = Counter()
sizes = []
qualities = []
total_records = 0
passing_records = 0
records_without_length = 0

with pysam.VariantFile(sv_vcf) as vcf:
    for record in vcf:
        total_records += 1
        svtype = record.info.get('SVTYPE', 'UNKNOWN')
        if isinstance(svtype, tuple):
            svtype = svtype[0] if svtype else 'UNKNOWN'
        svtype = str(svtype)

        svlen = record.info.get('SVLEN')
        if isinstance(svlen, tuple):
            svlen = svlen[0] if svlen else None
        if svlen is None and record.stop is not None and record.stop != record.pos:
            svlen = record.stop - record.pos
        if svlen is None and record.alts and set(record.alts[0].upper()) <= set('ACGTN'):
            svlen = len(record.alts[0]) - len(record.ref)
        try:
            size = abs(int(svlen)) if svlen is not None else None
        except (TypeError, ValueError):
            size = None
        # A breakend has no length: the size limits cannot apply to it.
        if svtype in ('BND', 'TRA'):
            size = None

        if size is None:
            records_without_length += 1
        elif size < min_size or (max_size > 0 and size > max_size):
            continue
        else:
            sizes.append(size)

        counts[svtype] += 1
        if record.qual is not None:
            qualities.append(float(record.qual))
        if not record.filter.keys() or set(record.filter.keys()) == {'PASS'}:
            passing_records += 1

summary = {
    'reference': reference,
    'total_records': total_records,
    'records_in_size_range': sum(counts.values()),
    'records_without_length': records_without_length,
    'passing_records': passing_records,
    'svtype_counts': dict(sorted(counts.items())),
    'size': {
        'min': min(sizes) if sizes else 0,
        'max': max(sizes) if sizes else 0,
        'mean': (sum(sizes) / len(sizes)) if sizes else 0,
    },
    'quality': {
        'min': min(qualities) if qualities else None,
        'max': max(qualities) if qualities else None,
        'mean': (sum(qualities) / len(qualities)) if qualities else None,
    },
}

with open(stats_json, 'w', encoding='utf-8') as handle:
    json.dump(summary, handle, indent=2, sort_keys=True)
    handle.write('\n')

fig, axes = plt.subplots(1, 2, figsize=(10, 4))
labels = list(summary['svtype_counts'].keys())
values = list(summary['svtype_counts'].values())
axes[0].bar(labels or ['none'], values or [0], color='#2f6f73')
axes[0].set_title('SVTYPE counts')
axes[0].set_ylabel('Records')
axes[0].tick_params(axis='x', rotation=35)
axes[1].hist(sizes or [0], bins=min(30, max(1, len(sizes))), color='#a84d3d')
axes[1].set_title('SV size distribution')
axes[1].set_xlabel('Absolute SVLEN')
axes[1].set_ylabel('Records')
fig.tight_layout()
fig.savefig(stats_plot)
plt.close(fig)
""".strip()
        return [
            *python_code_start(script),
            str(inputs.get("sv_vcf", "")),
            str(inputs.get("reference", "")),
            f"{output}/stats_json.json",
            f"{output}/stats_plot.{plot_format}",
            str(inputs.get("min_size", 50)),
            str(inputs.get("max_size", 0)),
        ]

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        output_dir = Path(output_dir)
        node_out = output_dir / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        plot_format = str(inputs.get("plot_format", "png") or "png").lower()
        if plot_format not in {"png", "svg"}:
            plot_format = "png"
        return [node_out / "stats_json.json", node_out / f"stats_plot.{plot_format}"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "sv_vcf": ("VCF_GZ", {"description": "Structural variant VCF or VCF.GZ"}),
                "reference": ("FASTA", {"description": "Reference FASTA used for the callset"}),
            },
            "optional": {
                "min_size": ("INT", {
                    "default": 50, "min": 0, "label": "Minimum SV Size",
                    "description": "Records without a length, such as breakends, are always counted",
                }),
                "max_size": ("INT", {"default": 0, "min": 0, "label": "Maximum SV Size", "description": "0 disables the upper size filter", "advanced": True}),
                "plot_format": ("STRING", {"default": "png", "options": ["png", "svg"], "label": "Plot Format", "advanced": True}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


class _VCFComparisonContract(VariantEvidenceContract):
    """Compare two VCF callsets with RTG vcfeval."""
    LEGACY_NODE_ID = "vcf_comparison"
    DISPLAY_NAME = "VCF Comparison"
    CATEGORY = "variant"
    DESCRIPTION = (
        "Compare variant callsets and report precision, recall, F1, and overlap metrics. "
        "The venn_plot output is a bar chart of TP, FP and FN."
    )
    SEARCH_ALIASES = [
        "vcf comparison",
        "benchmark",
        "precision recall",
        "rtg vcfeval",
        "variant evaluation",
    ]
    RETURN_TYPES = ("JSON", "IMAGE")
    RETURN_NAMES = ("comparison", "venn_plot")
    REQUIRED_EXECUTABLES = ["rtg"]
    REQUIRED_CONDA_PACKAGES = ["rtg-tools", "matplotlib"]
    DOCUMENTATION_URL = "https://realtimegenomics.github.io/rtg-tools/rtg_command_reference.html#vcfeval"
    VERSION = "3.12.1"
    CACHE_VERSION = "3.12.1-summary-table"
    SHELL = False

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        output = str(inputs.get("output", "."))
        plot_format = str(inputs.get("plot_format", "png") or "png").lower()
        if plot_format not in {"png", "svg"}:
            plot_format = "png"
        sample = str(inputs.get("sample", "") or "").strip()
        squash_ploidy = bool(inputs.get("squash_ploidy", False))
        reference = shlex.quote(str(inputs.get("reference", "")))
        vcf_a = shlex.quote(str(inputs.get("vcf_a", "")))
        vcf_b = shlex.quote(str(inputs.get("vcf_b", "")))
        out_dir = shlex.quote(output)
        comparison_json = shlex.quote(f"{output}/comparison.json")
        venn_plot = shlex.quote(f"{output}/venn_plot.{plot_format}")

        sample_arg = f" --sample {shlex.quote(sample)}" if sample else ""
        squash_arg = " --squash-ploidy" if squash_ploidy else ""
        script = f"""
set -euo pipefail
mkdir -p {out_dir}
if [ ! -d {out_dir}/reference.sdf ]; then
  rtg format -o {out_dir}/reference.sdf {reference}
fi
cp -f {vcf_a} {out_dir}/baseline.vcf.gz
cp -f {vcf_b} {out_dir}/calls.vcf.gz
rtg index -f vcf {out_dir}/baseline.vcf.gz
rtg index -f vcf {out_dir}/calls.vcf.gz
rtg vcfeval --baseline {out_dir}/baseline.vcf.gz --calls {out_dir}/calls.vcf.gz --template {out_dir}/reference.sdf --output {out_dir}/vcfeval{sample_arg}{squash_arg}
PYTHONSAFEPATH=1 python -u - {out_dir}/vcfeval/summary.txt {comparison_json} {venn_plot} <<'PY'
{PYTHON_WITHOUT_WORKING_FOLDER}import json
import math
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

summary_path, comparison_json, venn_plot = sys.argv[1:4]
with open(summary_path, encoding='utf-8') as handle:
    rows = [line.split() for line in handle if line.strip()]
header = rows[0] if rows else []
# The row "None" counts all calls; the other row keeps only those above the best score threshold.
total = next((row for row in rows[1:] if row[0] == 'None' and len(row) == len(header)), None)
if total is None:
    sys.exit('vcfeval gave no summary statistics: ' + ' '.join(word for row in rows for word in row))
metrics = {{name.lower().replace('-', '_'): value for name, value in zip(header, total)}}


def ratio(name):
    value = float(metrics[name])
    return value if math.isfinite(value) else 0


true_positive = int(metrics['true_pos_baseline'])
false_positive = int(metrics['false_pos'])
false_negative = int(metrics['false_neg'])
precision = ratio('precision')
recall = ratio('sensitivity')
f1 = ratio('f_measure')

summary = {{
    'metrics': metrics,
    'precision': precision,
    'recall': recall,
    'f1': f1,
    'true_positive': true_positive,
    'false_positive': false_positive,
    'false_negative': false_negative,
}}
with open(comparison_json, 'w', encoding='utf-8') as handle:
    json.dump(summary, handle, indent=2, sort_keys=True)
    handle.write('\\n')

fig, ax = plt.subplots(figsize=(5, 4))
labels = ['TP', 'FP', 'FN']
values = [true_positive, false_positive, false_negative]
ax.bar(labels, values, color=['#2f6f73', '#a84d3d', '#6d5f9a'])
ax.set_title('VCF comparison')
ax.set_ylabel('Variants')
fig.tight_layout()
fig.savefig(venn_plot)
plt.close(fig)
PY
""".strip()
        return ["bash", "-c", script]

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        output_dir = Path(output_dir)
        node_out = output_dir / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        plot_format = str(inputs.get("plot_format", "png") or "png").lower()
        if plot_format not in {"png", "svg"}:
            plot_format = "png"
        return [node_out / "comparison.json", node_out / f"venn_plot.{plot_format}"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "vcf_a": ("VCF_GZ", {"description": "Baseline/truth VCF, bgzip-compressed. The step indexes it"}),
                "vcf_b": ("VCF_GZ", {"description": "Calls VCF to evaluate, bgzip-compressed. The step indexes it"}),
                "reference": ("FASTA", {"description": "Reference FASTA used by both callsets"}),
            },
            "optional": {
                "sample": ("STRING", {"default": "", "description": "Optional sample name to compare", "advanced": True}),
                "squash_ploidy": ("BOOLEAN", {"default": False, "description": "Ignore zygosity differences (het and hom ALT count as a match)", "advanced": True}),
                "plot_format": ("STRING", {"default": "png", "options": ["png", "svg"], "label": "Plot Format", "advanced": True}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


# Python 2.7, the only Python that Strelka 2.9.10 runs with.
_STRELKA_SPLIT = PYTHON_WITHOUT_WORKING_FOLDER + """import gzip
import sys

calls, snv_vcf, indel_vcf = sys.argv[1:]
with gzip.open(calls, 'rb') as source, open(snv_vcf, 'wb') as snvs, open(indel_vcf, 'wb') as indels:
    for line in source:
        if line.startswith(b'#'):
            snvs.write(line)
            indels.write(line)
            continue
        ref, alts = line.split(b'\\t', 5)[3:5]
        # '.', '*' and names such as <DEL> are no sequence, so they have no length to compare.
        same_length = [len(alt) == len(ref) for alt in alts.split(b',') if not alt.startswith((b'.', b'*', b'<'))]
        if True in same_length:
            snvs.write(line)
        if False in same_length:
            indels.write(line)
"""


class _Strelka2Contract(VariantEvidenceContract):
    """Call germline or somatic small variants with Strelka2."""
    LEGACY_NODE_ID = "strelka2"
    DISPLAY_NAME = "Strelka2"
    CATEGORY = "variant"
    DESCRIPTION = "Call germline or somatic small variants with Strelka2."
    SEARCH_ALIASES = ["strelka2", "strelka", "small variant", "somatic", "germline", "snp", "indel"]
    FILES_BESIDE = {"bam": ALIGNMENT_INDEX, "normal_bam": ALIGNMENT_INDEX, "reference": REFERENCE_INDEX}
    RETURN_TYPES = ("VCF_GZ", "VCF_GZ")
    RETURN_NAMES = ("snv_vcf", "indel_vcf")
    REQUIRED_EXECUTABLES = ["configureStrelkaGermlineWorkflow.py"]
    REQUIRED_CONDA_PACKAGES = ["strelka"]
    DOCUMENTATION_URL = "https://github.com/Illumina/strelka"
    VERSION = "2.9.10"

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        somatic = str(inputs.get("mode", "") or "").lower() == "somatic"
        if somatic and not str(inputs.get("normal_bam", "") or "").strip():
            return "Somatic mode needs a matched normal BAM: connect normal_bam or set mode to germline"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        output = str(inputs.get("output", "."))
        run_dir = f"{output}/strelka_run"
        mode = str(inputs.get("mode", "germline") or "germline").lower()
        if mode not in {"germline", "somatic"}:
            mode = "germline"
        threads = int(inputs.get("threads", 4) or 4)
        reference = shlex.quote(str(inputs.get("reference", "")))
        run_dir_q = shlex.quote(run_dir)
        output_q = shlex.quote(output)

        if mode == "somatic":
            configure = [
                "configureStrelkaSomaticWorkflow.py",
                "--tumorBam", shlex.quote(str(inputs.get("bam", ""))),
                "--normalBam", shlex.quote(str(inputs.get("normal_bam", ""))),
                "--referenceFasta", reference,
                "--runDir", run_dir_q,
            ]
        else:
            configure = [
                "configureStrelkaGermlineWorkflow.py",
                "--bam", shlex.quote(str(inputs.get("bam", ""))),
                "--referenceFasta", reference,
                "--runDir", run_dir_q,
            ]

        if inputs.get("exome"):
            configure.append("--exome")
        if inputs.get("call_regions"):
            configure.extend(["--callRegions", shlex.quote(str(inputs["call_regions"]))])

        script = "set -euo pipefail\n" + " ".join(configure)
        script += f"\n{shlex.quote(run_dir)}/runWorkflow.py -m local -j {threads}"
        if mode == "somatic":
            for kind in ("snv", "indel"):
                source = shlex.quote(f"{run_dir}/results/variants/somatic.{kind}s.vcf.gz")
                script += f"\ncp {source} {output_q}/{kind}_vcf.vcf.gz"
        else:
            # The germline workflow writes one file with every type of variant. It is split with the Python
            # and the bgzip of the Strelka package: no current bcftools installs beside Python 2.7.
            script += (
                '\nstrelka_bin=$(dirname "$(readlink -f "$(command -v configureStrelkaGermlineWorkflow.py)")")'
                f"\npython2 -u - {run_dir_q}/results/variants/variants.vcf.gz {run_dir_q}/snv.vcf {run_dir_q}/indel.vcf"
                f" <<'PY'\n{_STRELKA_SPLIT}PY"
            )
            for kind in ("snv", "indel"):
                script += (
                    f'\n"$strelka_bin/../libexec/bgzip" -c {run_dir_q}/{kind}.vcf > {output_q}/{kind}_vcf.vcf.gz'
                )
            script += f"\nrm {run_dir_q}/snv.vcf {run_dir_q}/indel.vcf"
        return ["bash", "-c", script]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bam": ("BAM", {"description": "Tumor or germline BAM (sorted and indexed)"}),
                "reference": ("FASTA", {"description": "Reference FASTA (indexed)"}),
            },
            "optional": {
                "normal_bam": ("BAM", {"description": "Matched normal BAM for somatic mode", "advanced": True}),
                "mode": ("STRING", {"default": "germline", "options": ["germline", "somatic"]}),
                "threads": ("INT", {"default": 4, "min": 1, "max": 64, "display": "slider"}),
                "exome": ("BOOLEAN", {"default": False, "description": "Use exome-style calling parameters", "advanced": True}),
                "call_regions": ("BED", {"description": "Optional bgzip/tabix-indexed BED call regions", "advanced": True}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


class _GRIDSSContract(VariantEvidenceContract):
    """Call structural variants with GRIDSS assembly-based breakend detection."""

    LEGACY_NODE_ID = "gridss"
    DISPLAY_NAME = "GRIDSS SV Caller"
    CATEGORY = "variant"
    DESCRIPTION = "Call structural variants with GRIDSS assembly-based breakend detection."
    SEARCH_ALIASES = [
        "gridss",
        "breakend",
        "bnd",
        "assembly sv",
        "structural variant",
        "complex rearrangement",
    ]
    RETURN_TYPES = ("VCF_GZ", "BAM")
    RETURN_NAMES = ("sv_vcf", "assembly_bam")
    REQUIRED_EXECUTABLES = ["gridss"]
    REQUIRED_CONDA_PACKAGES = ["gridss"]
    DOCUMENTATION_URL = "https://github.com/PapenfussLab/gridss"
    VERSION = "2.13.2"

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        return [node_out / "sv_vcf.vcf.gz", node_out / "assembly_bam.bam"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        bams = cls._bam_inputs(inputs.get("bams"))
        if not bams:
            return "At least one BAM is required"
        if not str(inputs.get("reference", "")).strip():
            return "Input 'reference' must not be empty"
        if int(inputs.get("threads", 0) or 0) < 1:
            return "Input 'threads' must be at least 1"
        steps = str(inputs.get("steps") or "all")
        chosen = {step.strip() for step in steps.split(",")}
        if "all" not in chosen and not {"preprocess", "assemble", "call"} <= chosen:
            return f"GRIDSS steps '{steps}' does not write both the VCF and the assembly BAM: set steps to 'all'"
        labels = cls._label_inputs(inputs.get("labels"))
        if labels and len(labels) != len(bams):
            return "Number of GRIDSS labels must match number of BAM inputs"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        validation = cls.VALIDATE_INPUTS(inputs)
        if validation is not True:
            raise ValueError(str(validation))

        output = str(inputs.get("output", "."))
        cmd = [
            "gridss",
            "--reference",
            str(inputs.get("reference", "")),
            "--output",
            f"{output}/sv_vcf.vcf.gz",
            "--assembly",
            f"{output}/assembly_bam.bam",
            "--threads",
            str(inputs.get("threads", 4)),
            "--workingdir",
            f"{output}/gridss_working",
        ]
        if inputs.get("blacklist"):
            cmd.extend(["--blacklist", str(inputs["blacklist"])])
        if cls._label_inputs(inputs.get("labels")):
            cmd.extend(["--labels", ",".join(cls._label_inputs(inputs.get("labels")))])
        if inputs.get("steps"):
            cmd.extend(["--steps", str(inputs["steps"])])
        if inputs.get("gridss_jar"):
            cmd.extend(["--jar", str(inputs["gridss_jar"])])
        if inputs.get("jvm_heap"):
            cmd.extend(["--jvmheap", str(inputs["jvm_heap"])])
        cmd.extend(cls._bam_inputs(inputs.get("bams")))
        return cmd

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bams": ("BAM", {
                    "multiple": True,
                    "description": (
                        "One or more sorted, indexed BAM files, called together. "
                        "To connect several, join them with a Merge node first"
                    ),
                }),
                "reference": ("FASTA", {"description": "Reference FASTA"}),
                "threads": ("INT", {"default": 4, "min": 1, "max": 128, "display": "slider"}),
            },
            "optional": {
                "blacklist": ("BED", {"description": "Regions to exclude from calling", "advanced": True}),
                "labels": ("STRING", {"default": "", "description": "Comma-separated sample labels", "advanced": True}),
                "steps": ("STRING", {
                    "default": "all", "options": ["all"],
                    "description": "Only a run of all steps writes both outputs",
                }),
                "gridss_jar": ("FILE", {"description": "Optional GRIDSS jar override", "advanced": True}),
                "jvm_heap": ("STRING", {"default": "", "description": "Optional JVM heap setting such as 31g", "advanced": True}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }

    @classmethod
    def _bam_inputs(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, (list, tuple)):
            return [str(item).strip() for item in value if str(item).strip()]
        return [part.strip() for part in str(value).replace("\n", ",").split(",") if part.strip()]

    @classmethod
    def _label_inputs(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, (list, tuple)):
            return [str(item).strip() for item in value if str(item).strip()]
        return [part.strip() for part in str(value).replace("\n", ",").split(",") if part.strip()]


class _MELTMobileElementsContract(VariantEvidenceContract):
    """Call mobile element insertions with MELT Single mode."""

    LEGACY_NODE_ID = "melt_mobile_elements"
    DISPLAY_NAME = "MELT Mobile Elements"
    CATEGORY = "variant"
    DESCRIPTION = "Call mobile element insertions from BAM alignments with MELT Single mode."
    SEARCH_ALIASES = [
        "melt",
        "mobile element",
        "mei",
        "mobile element insertion",
        "transposable element",
        "retrotransposon",
    ]
    FILES_BESIDE = {"bam": ALIGNMENT_INDEX}
    RETURN_TYPES = ("DIRECTORY",)
    RETURN_NAMES = ("melt_output",)
    # MELT starts bowtie2 itself.
    REQUIRED_EXECUTABLES = ["java", "bowtie2"]
    REQUIRED_CONDA_PACKAGES = ["bowtie2"]
    DOCUMENTATION_URL = "https://melt.igs.umaryland.edu/"
    VERSION = "2"
    CACHE_VERSION = "2-exome-flag"

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_out = Path(output_dir) / cls.NODE_ID
        melt_output = node_out / cls._checked_output_prefix(inputs)
        melt_output.mkdir(parents=True, exist_ok=True)
        return [melt_output]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        for name in ("bam", "reference", "melt_jar", "mei_list", "genome_annotation", "output_prefix"):
            if not str(inputs.get(name, "")).strip():
                return f"Input '{name}' must not be empty"
        if int(inputs.get("coverage", 0) or 0) < 1:
            return "Input 'coverage' must be at least 1"
        return file_name_refusal("output_prefix", cls._output_prefix(inputs)) or True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        validation = cls.VALIDATE_INPUTS(inputs)
        if validation is not True:
            raise ValueError(str(validation))

        out_dir = Path(str(inputs.get("output", "."))) / cls._checked_output_prefix(inputs)
        return [
            "java",
            "-jar",
            str(inputs.get("melt_jar", "")),
            "Single",
            "-bamfile",
            str(inputs.get("bam", "")),
            "-h",
            str(inputs.get("reference", "")),
            "-n",
            str(inputs.get("genome_annotation", "")),
            "-t",
            str(inputs.get("mei_list", "")),
            "-c",
            str(inputs.get("coverage", 30)),
            "-w",
            str(out_dir),
            *(["-exome"] if inputs.get("exome", False) else []),
        ]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bam": ("BAM", {"description": "Input BAM file (sorted and indexed)"}),
                "reference": ("FASTA", {"description": "Reference FASTA"}),
                "melt_jar": ("FILE", {"description": "Path to MELT.jar"}),
                "mei_list": ("FILE", {"description": "MELT MEI list"}),
                "genome_annotation": ("BED", {"description": "MELT genome annotation file"}),
                "output_prefix": ("STRING", {"default": "sample", "description": "MELT sample/output prefix"}),
                "coverage": ("INT", {"default": 30, "min": 1, "max": 500, "display": "slider"}),
            },
            "optional": {
                "exome": ("BOOLEAN", {"default": False, "description": "Use MELT exome mode"}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }

    @classmethod
    def _output_prefix(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("output_prefix", "sample")).strip()

    @classmethod
    def _checked_output_prefix(cls, inputs: dict[str, Any]) -> str:
        """The prefix, which names MELT's working folder inside the step's output folder."""
        prefix = cls._output_prefix(inputs)
        refusal = file_name_refusal("output_prefix", prefix)
        if refusal is not None:
            raise NodeConfigError(refusal)
        return prefix


class _SURVIVORMergeContract(VariantEvidenceContract):
    """Merge structural variant callsets into a consensus VCF with SURVIVOR."""
    LEGACY_NODE_ID = "survivor_merge"
    DISPLAY_NAME = "SURVIVOR Merge"
    CATEGORY = "variant"
    DESCRIPTION = "Merge SV calls from multiple VCFs into a consensus callset for multi-caller pipelines."
    SEARCH_ALIASES = ["survivor", "merge sv", "consensus sv", "multi-caller", "structural variant merge"]
    RETURN_TYPES = ("VCF",)
    RETURN_NAMES = ("merged_sv",)
    REQUIRED_EXECUTABLES = ["SURVIVOR"]
    REQUIRED_CONDA_PACKAGES = ["survivor"]
    DOCUMENTATION_URL = "https://github.com/fritzsedlazeck/SURVIVOR"
    VERSION = "1.0.7"

    @classmethod
    def _listed_files(cls, inputs: dict[str, Any], out_dir: Path) -> list[tuple[str, str]]:
        """Each callset with the path SURVIVOR gets: it reads plain text only, so a .gz is listed unpacked."""
        vcf_files = inputs.get("vcf_files", [])
        if isinstance(vcf_files, str):
            vcf_files = [vcf_files]
        listed = []
        for number, vcf in enumerate(str(item) for item in vcf_files):
            packed = vcf.lower().endswith(".gz")
            listed.append((vcf, str(out_dir / "unpacked" / f"{number}_{Path(vcf).name[:-3]}") if packed else vcf))
        return listed

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        out_dir = Path(str(inputs.get("output") or outputs[0].parent))
        for source, listed in cls._listed_files(inputs, out_dir):
            if listed != source:
                Path(listed).parent.mkdir(parents=True, exist_ok=True)
                with gzip.open(source, "rb") as packed, open(listed, "wb") as plain:
                    shutil.copyfileobj(packed, plain)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out_dir = Path(str(inputs.get("output", ".")))
        out_dir.mkdir(parents=True, exist_ok=True)

        sample_list = out_dir / "sample_files.txt"
        sample_list.write_text(
            "".join(f"{listed}\n" for _, listed in cls._listed_files(inputs, out_dir)), encoding="utf-8"
        )

        return [
            "SURVIVOR",
            "merge",
            str(sample_list),
            str(inputs.get("max_distance", 1000)),
            str(inputs.get("min_callers", 1)),
            str(inputs.get("use_type", 1)),
            str(inputs.get("use_strand", 1)),
            # "Estimate distance from the SV size": SURVIVOR 1.0.7 needs the value but always reads it as off.
            "0",
            str(inputs.get("min_sv_size", 30)),
            str(out_dir / "merged_sv.vcf"),
        ]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "vcf_files": (("VCF_GZ", "VCF"), {
                    "multiple": True,
                    "description": "VCF files to merge. To connect several callsets, join them with a Merge node first",
                }),
                "max_distance": ("INT", {"default": 1000, "min": 0, "label": "Max Breakpoint Distance (bp)"}),
                "min_callers": ("INT", {"default": 1, "min": 1, "label": "Min Supporting Callers"}),
            },
            "optional": {
                "use_type": ("INT", {"default": 1, "min": 0, "max": 1}),
                "use_strand": (
                    "INT",
                    {
                        "default": 1,
                        "min": 0,
                        "max": 1,
                        "description": (
                            "Whether two variants must have the same strands to be merged: 1 yes, 0 no. Take 0 when "
                            "the callers do not all report strands; otherwise the same variant stays apart"
                        ),
                    },
                ),
                "min_sv_size": ("INT", {"default": 30, "min": 10}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


class _CuteSVContract(VariantEvidenceContract):
    """Call long-read structural variants with cuteSV."""
    LEGACY_NODE_ID = "cutesv"
    DISPLAY_NAME = "cuteSV Caller"
    CATEGORY = "variant"
    DESCRIPTION = "Efficient long-read SV caller for ONT and PacBio HiFi."
    SEARCH_ALIASES = [
        "cutesv",
        "cuteSV",
        "long-read sv",
        "nanopore sv",
        "pacbio sv",
        "structural variant",
    ]
    FILES_BESIDE = {"bam": ALIGNMENT_INDEX}
    RETURN_TYPES = ("VCF",)
    RETURN_NAMES = ("sv_vcf",)
    REQUIRED_EXECUTABLES = ["cuteSV"]
    REQUIRED_CONDA_PACKAGES = ["cutesv"]
    DOCUMENTATION_URL = "https://github.com/tjiangHIT/cuteSV"
    VERSION = "2.1.1"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out_dir = str(inputs.get("output", "."))
        cmd = [
            "cuteSV",
            "--threads",
            str(inputs.get("threads", 4)),
            "--sample",
            str(inputs.get("sample_name", "sample")),
        ]
        if inputs.get("max_cluster_bias_ins"):
            cmd.extend(["--max_cluster_bias_INS", str(inputs["max_cluster_bias_ins"])])
        if inputs.get("min_size"):
            cmd.extend(["--min_size", str(inputs["min_size"])])
        if inputs.get("max_size"):
            cmd.extend(["--max_size", str(inputs["max_size"])])
        # cuteSV takes the reference as a positional argument, not a flag:
        #   cuteSV [options] <sorted.bam> <reference.fa> <output.vcf> <work_dir>
        cmd.extend([
            str(inputs.get("bam", "")),
            str(inputs.get("reference", "")),
            f"{out_dir}/sv_vcf.vcf",
            out_dir,
        ])
        return cmd

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bam": ("BAM", {"description": "Input sorted, indexed BAM from a long-read aligner"}),
                "reference": ("FASTA", {"description": "Reference FASTA"}),
                "sample_name": ("STRING", {"default": "sample"}),
                "threads": ("INT", {"default": 4, "min": 1, "max": 64, "display": "slider"}),
            },
            "optional": {
                "max_cluster_bias_ins": ("INT", {"default": 1000, "min": 50, "label": "Max Cluster Bias INS", "description": "cuteSV suggests 1000 for PacBio HiFi and 100 for ONT and PacBio CLR; its own default is 100."}),
                "min_size": ("INT", {"default": 30, "min": 10, "label": "Min SV Size"}),
                "max_size": ("INT", {"default": 100000, "min": -1, "label": "Max SV Size", "description": "Largest SV to report; -1 reports every size."}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


class _SVIMContract(VariantEvidenceContract):
    """Call long-read structural variants with SVIM."""
    LEGACY_NODE_ID = "svim"
    DISPLAY_NAME = "SVIM SV Caller"
    CATEGORY = "variant"
    DESCRIPTION = "Long-read SV caller for PacBio and Oxford Nanopore reads."
    SEARCH_ALIASES = ["svim", "long-read sv", "nanopore sv", "structural variant"]
    FILES_BESIDE = {"bam": ALIGNMENT_INDEX}
    RETURN_TYPES = ("VCF",)
    RETURN_NAMES = ("sv_vcf",)
    REQUIRED_EXECUTABLES = ["svim"]
    REQUIRED_CONDA_PACKAGES = ["svim"]
    DOCUMENTATION_URL = "https://github.com/eldariont/svim"
    VERSION = "2.0.0"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out_dir = str(inputs.get("output", "."))
        cmd = [
            "svim",
            "alignment",
            "--sample",
            str(inputs.get("sample_name", "sample")),
        ]
        if inputs.get("min_sv_size"):
            cmd.extend(["--min_sv_size", str(inputs["min_sv_size"])])
        if inputs.get("max_sv_size"):
            cmd.extend(["--max_sv_size", str(inputs["max_sv_size"])])
        # Sequence alleles are SVIM's normal output: there is only the flag that turns them off.
        if inputs.get("symbolic_alleles") or inputs.get("sequence_alleles") is False:
            cmd.append("--symbolic_alleles")
        cmd.extend([
            "--interspersed_duplications_as_insertions",
            "--tandem_duplications_as_insertions",
            out_dir,
            str(inputs.get("bam", "")),
            str(inputs.get("reference", "")),
        ])
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        return [node_out / "variants.vcf"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bam": ("BAM", {"description": "Input sorted, indexed BAM from a long-read aligner"}),
                "reference": ("FASTA", {"description": "Reference FASTA (indexed)"}),
                "sample_name": ("STRING", {"default": "sample"}),
            },
            "optional": {
                "min_sv_size": ("INT", {"default": 50, "min": 20, "description": "SVIM's own default is 40"}),
                "max_sv_size": ("INT", {
                    "default": 50000, "min": 1000,
                    "description": (
                        "Longer deletions and inversions are called as translocations. SVIM's own default is 100000"
                    ),
                }),
                "sequence_alleles": ("BOOLEAN", {
                    "default": True,
                    "description": "Turn off to write symbolic alleles such as <DEL>, as symbolic_alleles does",
                }),
                "symbolic_alleles": ("BOOLEAN", {"default": False}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


class _SmooveContract(VariantEvidenceContract):
    """Call and genotype structural variants with smoove."""
    LEGACY_NODE_ID = "smoove"
    DISPLAY_NAME = "Smoove SV Caller"
    CATEGORY = "variant"
    DESCRIPTION = "Automated SV calling with smoove (LUMPY wrapper), genotyping, and quality filtering."
    SEARCH_ALIASES = ["smoove", "lumpy", "structural variant", "sv caller", "genotyped sv"]
    FILES_BESIDE = {"bam": ALIGNMENT_INDEX, "reference": REFERENCE_INDEX}
    RETURN_TYPES = ("VCF_GZ",)
    RETURN_NAMES = ("genotyped_sv",)
    REQUIRED_EXECUTABLES = ["smoove"]
    REQUIRED_CONDA_PACKAGES = ["smoove", "lumpy-sv", "svtyper"]
    DOCUMENTATION_URL = "https://github.com/brentp/smoove"
    VERSION = "0.2.8"

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        # smoove names its output files <outdir>/<name>-smoove...: the name is
        # part of one file name.
        return file_name_refusal("sample_name", str(inputs.get("sample_name", "sample"))) or True

    @classmethod
    def _checked_sample_name(cls, inputs: dict[str, Any]) -> str:
        sample_name = str(inputs.get("sample_name", "sample"))
        refusal = file_name_refusal("sample_name", sample_name)
        if refusal is not None:
            raise NodeConfigError(refusal)
        return sample_name

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        suffix = "genotyped.vcf.gz" if inputs.get("genotype") else "vcf.gz"
        name = f"{cls._checked_sample_name(inputs)}-smoove.{suffix}"
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        return [node_out / name]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        sample_name = cls._checked_sample_name(inputs)
        cmd = [
            "smoove",
            "call",
            "--name",
            sample_name,
            "--fasta",
            str(inputs.get("reference", "")),
            "-p",
            str(inputs.get("threads", 4)),
            "--outdir",
            str(inputs.get("output", ".")),
        ]
        if inputs.get("genotype"):
            cmd.append("--genotype")
        if inputs.get("exclude"):
            cmd.extend(["--exclude", str(inputs["exclude"])])
        cmd.append(str(inputs.get("bam", "")))
        return cmd

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bam": ("BAM", {"description": "Input BAM (sorted and indexed)"}),
                "reference": ("FASTA", {"description": "Reference FASTA (indexed)"}),
                "sample_name": ("STRING", {"default": "sample"}),
                "threads": ("INT", {"default": 4, "min": 1, "max": 64, "display": "slider"}),
            },
            "optional": {
                "exclude": ("BED", {"description": "Exclude regions BED", "advanced": True}),
                "genotype": ("BOOLEAN", {"default": True, "description": "Run svtyper genotyping"}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }
















class _CNVnatorContract(VariantEvidenceContract):
    """Call copy-number variants with CNVnator read-depth analysis."""
    LEGACY_NODE_ID = "cnvnator"
    DISPLAY_NAME = "CNVnator"
    CATEGORY = "variant"
    DESCRIPTION = (
        "Read-depth based CNV caller using mean-shift partitioning. "
        "Multi-step: tree -> hist -> stat -> partition -> call."
    )
    SEARCH_ALIASES = ["cnvnator", "cnv", "read depth", "mean-shift", "copy number"]
    RETURN_TYPES = ("FILE", "FILE")
    RETURN_NAMES = ("cnv_calls", "root_file")
    REQUIRED_EXECUTABLES = ["cnvnator"]
    REQUIRED_CONDA_PACKAGES = ["cnvnator"]
    DOCUMENTATION_URL = "https://github.com/abyzovlab/CNVnator"
    VERSION = "0.4.1"
    SHELL = True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out_dir = inputs.get("output", ".")
        bin_size = str(inputs.get("bin_size", 100))
        root_file = f"{out_dir}/cnvnator.root"
        bam = str(inputs.get("bam", ""))
        chrom_dir = str(inputs.get("chrom_dir", "") or "")
        fasta = f"{out_dir}/reference.fa"
        cmd: list[str] = []
        if not chrom_dir:
            # CNVnator ends a chromosome name at the first space, so each header line gets one.
            cmd.extend([
                "set", "-o", "pipefail", "&&",
                "gzip", "-cdf", str(inputs.get("reference", "")), "|",
                "sed", r"s/^>\([^[:space:]]*\).*/>\1 /", ">", fasta, "&&",
            ])
        cmd.extend(["cnvnator", "-root", root_file, "-tree", bam, "&&"])
        cmd.extend(["cnvnator", "-root", root_file, "-his", bin_size])
        if chrom_dir:
            cmd.extend(["-d", chrom_dir])
        else:
            cmd.extend(["-fasta", fasta, "&&", "rm", fasta])
        cmd.extend(["&&", "cnvnator", "-root", root_file, "-stat", bin_size, "&&"])
        cmd.extend(["cnvnator", "-root", root_file, "-partition", bin_size, "&&"])
        cmd.extend([
            "cnvnator",
            "-root",
            root_file,
            "-call",
            bin_size,
            ">",
            f"{out_dir}/cnv_calls.txt",
        ])
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        return [node_out / "cnv_calls.txt", node_out / "cnvnator.root"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bam": ("BAM", {"description": "Input sorted, indexed BAM"}),
                "reference": ("FASTA", {"description": "Reference FASTA, plain or gzipped; used when chrom_dir is empty"}),
                "bin_size": ("INT", {"default": 100, "min": 10}),
            },
            "optional": {
                "chrom_dir": ("DIRECTORY", {"description": "Folder with one FASTA file per chromosome; empty to use the reference FASTA"}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


class _ControlFREECContract(VariantEvidenceContract):
    """Call copy-number variants with Control-FREEC."""
    LEGACY_NODE_ID = "control_freec"
    DISPLAY_NAME = "Control-FREEC"
    CATEGORY = "variant"
    DESCRIPTION = (
        "Read-depth CNV caller for whole-genome data at a given ploidy, with or without a matched normal. "
        "It does not estimate tumor purity or ploidy and has no exome mode. The baf_profile output gets no "
        "file: that needs a SNP list, which this node does not take."
    )
    SEARCH_ALIASES = ["control-freec", "freec", "cnv", "copy number", "allelic imbalance"]
    RETURN_TYPES = ("FILE", "FILE")
    RETURN_NAMES = ("cnv_profile", "baf_profile")
    REQUIRED_EXECUTABLES = ["freec"]
    REQUIRED_CONDA_PACKAGES = ["control-freec"]
    DOCUMENTATION_URL = "http://boevalab.com/FREEC/"
    VERSION = "11.6"
    SHELL = True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out_dir = Path(str(inputs.get("output", ".")))
        out_dir.mkdir(parents=True, exist_ok=True)
        config_file = out_dir / "freec_config.txt"
        lines = [
            "[general]",
            f"chrLenFile = {inputs.get('chrom_lengths', '')}",
            f"ploidy = {inputs.get('ploidy', 2)}",
            f"window = {inputs.get('window', 50000)}",
            f"chrFiles = {inputs.get('chrom_dir', '')}",
            f"outputDir = {out_dir}",
            f"maxThreads = {inputs.get('threads', 4)}",
            "[sample]",
            f"mateFile = {inputs.get('tumor_bam', '')}",
            "inputFormat = BAM",
            "mateOrientation = FR",
        ]
        if inputs.get("normal_bam"):
            lines.extend([
                "[control]",
                f"mateFile = {inputs['normal_bam']}",
                "inputFormat = BAM",
                "mateOrientation = FR",
            ])
        config_file.write_text("\n".join(lines) + "\n")
        return ["freec", "-conf", str(config_file)]

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        # FREEC names its files after the sample's mateFile.
        sample = Path(str(inputs.get("tumor_bam", ""))).name or "sample"
        return [node_out / f"{sample}_CNVs", node_out / f"{sample}_BAF.txt"]

    @classmethod
    def REQUIRED_OUTPUT_PATHS(cls, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
        # The config has no [BAF] section, so FREEC writes no BAF file.
        return outputs[:1]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "tumor_bam": ("BAM", {"description": "Tumor BAM (sorted, indexed)"}),
                "chrom_lengths": ("FILE", {"description": "Chromosome length file"}),
                "chrom_dir": ("DIRECTORY", {"description": "Per-chromosome FASTA directory"}),
                "window": ("INT", {"default": 50000, "min": 1000}),
                "threads": ("INT", {"default": 4, "min": 1, "max": 64, "display": "slider"}),
            },
            "optional": {
                "normal_bam": ("BAM", {"description": "Normal BAM for matched analysis"}),
                "ploidy": ("INT", {"default": 2, "min": 1, "max": 8}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


class _BcftoolsIndexContract(VariantEvidenceContract):
    """Index a VCF/BCF file."""
    LEGACY_NODE_ID = "bcftools_index"
    DISPLAY_NAME = "bcftools Index"
    CATEGORY = "variant"
    DESCRIPTION = "Index a VCF.gz or BCF file for fast random access"
    SEARCH_ALIASES = ["bcftools", "index", "tbi", "csi"]
    RETURN_TYPES = ("VCF_INDEX",)
    RETURN_NAMES = ("index",)
    REQUIRED_EXECUTABLES = ["bcftools"]
    REQUIRED_CONDA_PACKAGES = ['bcftools']
    DOCUMENTATION_URL = "https://samtools.github.io/bcftools/bcftools.html"
    VERSION = "1.20"

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        vcf = str(inputs.get("vcf", ""))
        if inputs.get("tbi", True) and vcf.lower().endswith(".bcf"):
            return f"A TBI index cannot be made for the BCF file '{vcf}'; turn tbi off to make a CSI index."
        return True

    @classmethod
    def _index_name(cls, inputs: dict[str, Any]) -> str:
        # Other nodes look for an index under the data file's full name.
        name = Path(str(inputs.get("vcf", ""))).name or "index"
        return f"{name}.{'tbi' if inputs.get('tbi', True) else 'csi'}"

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        return [node_out / cls._index_name(inputs)]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        cmd = [
            "bcftools", "index",
            "--tbi" if inputs.get("tbi", True) else "--csi",
            "-f",
            "-o",
            f"{inputs.get('output', '.')}/{cls._index_name(inputs)}",
            str(inputs.get("vcf", "")),
        ]
        return cmd

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "vcf": ("VCF_GZ", {"description": "Compressed VCF or BCF file"}),
            },
            "optional": {
                "tbi": ("BOOLEAN", {"default": True, "description": "Use TBI format (vs CSI)"}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


class _PlatypusContract(VariantEvidenceContract):
    """Call haplotype-based variants with Platypus."""
    LEGACY_NODE_ID = "platypus"
    DISPLAY_NAME = "Platypus"
    CATEGORY = "variant"
    DESCRIPTION = "Call haplotype-based variants across SNPs, indels, and complex small variants with Platypus."
    SEARCH_ALIASES = ["platypus", "haplotype", "small variant", "snp", "indel", "variant caller"]
    FILES_BESIDE = {"bam": ALIGNMENT_INDEX, "reference": REFERENCE_INDEX}
    RETURN_TYPES = ("VCF_GZ",)
    RETURN_NAMES = ("vcf",)
    REQUIRED_EXECUTABLES = ["platypus"]
    REQUIRED_CONDA_PACKAGES = ["platypus-variant"]
    DOCUMENTATION_URL = "https://github.com/andyrimmer/Platypus"
    VERSION = "0.8.1"

    @classmethod
    def OTHER_FILES_READ(cls, inputs: dict[str, Any]) -> list[str]:
        """The alignments a list of BAM files names, one on each line, and their indexes."""
        listing = inputs.get("bam")
        if not isinstance(listing, str) or listing.lower().endswith((".bam", ".cram")):
            return []
        listed = listed_in(listing)
        return [*listed, *beside(listed, ALIGNMENT_INDEX)]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        bams = inputs.get("bam", "")
        if isinstance(bams, (list, tuple)):
            bam_arg = ",".join(str(bam) for bam in bams)
        else:
            bam_arg = str(bams)

        cmd = [
            "platypus",
            "callVariants",
            f"--bamFiles={bam_arg}",
            f"--refFile={inputs.get('reference', '')}",
            f"--output={inputs.get('output', '.')}/vcf.vcf.gz",
        ]
        if inputs.get("regions"):
            cmd.append(f"--regions={inputs['regions']}")
        if inputs.get("threads"):
            cmd.append(f"--nCPU={inputs['threads']}")
        if inputs.get("min_reads") is not None:
            cmd.append(f"--minReads={inputs['min_reads']}")
        if inputs.get("assemble") is not None:
            cmd.append(f"--assemble={1 if inputs['assemble'] else 0}")
        if inputs.get("filter_duplicates") is not None:
            cmd.append(f"--filterDuplicates={1 if inputs['filter_duplicates'] else 0}")
        return cmd

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bam": ("BAM", {"description": "Input BAM file or BAM list (sorted and indexed)"}),
                "reference": ("FASTA", {"description": "Reference FASTA (indexed)"}),
            },
            "optional": {
                "regions": ("BED", {"description": "Optional target regions BED", "advanced": True}),
                "threads": ("INT", {"default": 4, "min": 1, "max": 64, "display": "slider"}),
                "min_reads": ("INT", {"default": 2, "min": 1, "label": "Minimum Reads", "advanced": True}),
                "assemble": ("BOOLEAN", {"default": True, "description": "Enable local assembly", "advanced": True}),
                "filter_duplicates": ("BOOLEAN", {"default": True, "description": "Filter duplicate reads", "advanced": True}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


class _DeepVariantContract(VariantEvidenceContract):
    """Call small variants with DeepVariant."""
    LEGACY_NODE_ID = "deepvariant"
    DISPLAY_NAME = "DeepVariant"
    CATEGORY = "variant"
    DESCRIPTION = "Call small variants with DeepVariant, Google's deep learning-based variant caller."
    SEARCH_ALIASES = ["deepvariant", "deep learning", "small variant", "snp", "indel", "variant caller"]
    FILES_BESIDE = {"bam": ALIGNMENT_INDEX, "reference": REFERENCE_INDEX}
    # A list of regions may name BED files among them.
    FILES_IN_TEXT = {"regions": "words"}
    RETURN_TYPES = ("VCF_GZ",)
    RETURN_NAMES = ("vcf",)
    REQUIRED_EXECUTABLES = ["run_deepvariant"]
    REQUIRED_CONDA_PACKAGES = ["deepvariant"]
    DEPRECATED = True
    DEPRECATION_MESSAGE = (
        "No conda channel has the program run_deepvariant: the deepvariant package installs "
        "only dv_make_examples.py, dv_call_variants.py and dv_postprocess_variants.py, which take "
        "other options. The step works only on a computer where run_deepvariant was installed by hand."
    )
    DOCUMENTATION_URL = "https://github.com/google/deepvariant"
    VERSION = "1.6.0"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        cmd = [
            "run_deepvariant",
            f"--model_type={inputs.get('model_type', 'WGS')}",
            f"--ref={inputs.get('reference', '')}",
            f"--reads={inputs.get('bam', '')}",
            f"--output_vcf={inputs.get('output', '.')}/vcf.vcf.gz",
        ]
        if inputs.get("num_shards"):
            cmd.append(f"--num_shards={inputs['num_shards']}")
        if inputs.get("regions"):
            cmd.append(f"--regions={inputs['regions']}")
        if inputs.get("sample_name"):
            cmd.append(f"--sample_name={inputs['sample_name']}")
        if inputs.get("intermediate_results_dir"):
            cmd.append(f"--intermediate_results_dir={inputs['intermediate_results_dir']}")
        return cmd

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bam": ("BAM", {"description": "Input BAM file (sorted and indexed)"}),
                "reference": ("FASTA", {"description": "Reference FASTA (indexed)"}),
            },
            "optional": {
                "model_type": ("STRING", {"default": "WGS", "options": ["WGS", "WES", "PACBIO", "ONT_R104"]}),
                "regions": ("STRING", {"default": "", "description": "Optional region string or BED path", "advanced": True}),
                "num_shards": ("INT", {"default": 4, "min": 1, "max": 128, "display": "slider"}),
                "sample_name": ("STRING", {"default": "", "description": "Optional sample name override", "advanced": True}),
                "intermediate_results_dir": ("DIRECTORY", {"description": "Optional DeepVariant intermediate directory", "advanced": True}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


class _Clair3Contract(VariantEvidenceContract):
    """Call small variants from long-read alignments with Clair3."""

    LEGACY_NODE_ID = "clair3"
    DISPLAY_NAME = "Clair3"
    CATEGORY = "variant"
    DESCRIPTION = "Call small variants from long-read BAM files with Clair3 deep-learning models."
    SEARCH_ALIASES = [
        "clair3",
        "nanopore",
        "pacbio hifi",
        "deep learning",
        "long-read variant caller",
        "small variant",
        "snp",
        "indel",
    ]
    FILES_BESIDE = {"bam": ALIGNMENT_INDEX, "reference": REFERENCE_INDEX}
    RETURN_TYPES = ("VCF_GZ",)
    RETURN_NAMES = ("vcf",)
    REQUIRED_EXECUTABLES = ["run_clair3.sh"]
    REQUIRED_CONDA_PACKAGES = ["clair3"]
    DOCUMENTATION_URL = "https://github.com/HKU-BAL/Clair3"
    VERSION = "2.0.1"
    CACHE_VERSION = "2.0.1-phased"

    _PLATFORMS = {"ont", "hifi", "ilmn"}

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        base_validation = super().VALIDATE_INPUTS(inputs)
        if base_validation is not True:
            return base_validation
        platform = str(inputs.get("platform", "ont") or "ont").lower()
        if platform not in cls._PLATFORMS:
            return f"Unsupported Clair3 platform: {platform}"
        if int(inputs.get("threads", 4) or 0) <= 0:
            return "Clair3 threads must be greater than zero."
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        validation = cls.VALIDATE_INPUTS(inputs)
        if validation is not True:
            raise ValueError(str(validation))

        cmd = [
            "run_clair3.sh",
            f"--bam_fn={inputs.get('bam', '')}",
            f"--ref_fn={inputs.get('reference', '')}",
            f"--threads={inputs.get('threads', 4)}",
            f"--platform={str(inputs.get('platform', 'ont') or 'ont').lower()}",
            f"--model_path={inputs.get('model_path', '')}",
            f"--output={inputs.get('output', '.')}",
        ]
        if inputs.get("regions_bed"):
            cmd.append(f"--bed_fn={inputs['regions_bed']}")
        if inputs.get("candidate_vcf"):
            cmd.append(f"--vcf_fn={inputs['candidate_vcf']}")
        if inputs.get("contigs"):
            cmd.append(f"--ctg_name={inputs['contigs']}")
        if inputs.get("sample_name"):
            cmd.append(f"--sample_name={inputs['sample_name']}")
        if inputs.get("qual") is not None:
            cmd.append(f"--qual={inputs['qual']}")
        if inputs.get("chunk_size") is not None:
            cmd.append(f"--chunk_size={inputs['chunk_size']}")
        for key in (
            "include_all_ctgs",
            "pileup_only",
            "enable_phasing",
            "haploid_precise",
            "haploid_sensitive",
            "enable_dwell_time",
        ):
            if inputs.get(key):
                cmd.append(f"--{key}")
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        if inputs.get("pileup_only"):
            return [node_out / "pileup.vcf.gz"]
        if inputs.get("enable_phasing"):
            return [node_out / "phased_merge_output.vcf.gz"]
        return [node_out / "merge_output.vcf.gz"]

    @classmethod
    def REQUIRED_OUTPUT_PATHS(cls, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
        # With no calls to phase, Clair3 ends without a phased file; the empty call set stands for it.
        import gzip
        import shutil

        phased = outputs[0]
        merged = phased.with_name("merge_output.vcf.gz")
        if phased.name.startswith("phased_") and not phased.exists() and merged.is_file():
            with gzip.open(merged, "rt", encoding="utf-8", errors="replace") as handle:
                no_calls = all(line.startswith("#") for line in handle)
            if no_calls:
                shutil.copyfile(merged, phased)
                if Path(f"{merged}.tbi").is_file():
                    shutil.copyfile(f"{merged}.tbi", f"{phased}.tbi")
        return outputs

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bam": ("BAM", {"description": "Input BAM file (sorted and indexed)"}),
                "reference": ("FASTA", {"description": "Reference FASTA (indexed)"}),
                "model_path": ("DIRECTORY", {"description": "Clair3 model directory for the selected platform"}),
            },
            "optional": {
                "platform": ("STRING", {"default": "ont", "options": ["ont", "hifi", "ilmn"]}),
                "threads": ("INT", {"default": 4, "min": 1, "max": 128, "display": "slider"}),
                "regions_bed": ("BED", {"description": "Optional regions BED", "advanced": True}),
                "candidate_vcf": ("VCF_GZ", {"description": "Optional candidate VCF", "advanced": True}),
                "contigs": ("STRING", {"default": "", "description": "Optional comma-separated contig names", "advanced": True}),
                "sample_name": ("STRING", {"default": "", "description": "Optional sample name override", "advanced": True}),
                "qual": ("INT", {"default": 2, "min": 0, "advanced": True}),
                "chunk_size": ("INT", {"default": 5000000, "min": 1, "advanced": True}),
                "include_all_ctgs": ("BOOLEAN", {"default": False, "advanced": True}),
                "pileup_only": ("BOOLEAN", {"default": False, "description": "Stop after the pileup model and return its calls", "advanced": True}),
                "enable_phasing": ("BOOLEAN", {"default": False, "description": "Phase the calls with WhatsHap and return the phased VCF; no effect with pileup_only", "advanced": True}),
                "haploid_precise": ("BOOLEAN", {"default": False, "advanced": True}),
                "haploid_sensitive": ("BOOLEAN", {"default": False, "advanced": True}),
                "enable_dwell_time": ("BOOLEAN", {"default": False, "advanced": True}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }








class _VcfToolsFilterContract(VariantEvidenceContract):
    """Filter VCF with VCFtools."""
    LEGACY_NODE_ID = "vcftools_filter"
    DISPLAY_NAME = "VCFtools Filter"
    CATEGORY = "variant"
    DESCRIPTION = "Filter VCF files using VCFtools"
    SEARCH_ALIASES = ["vcftools", "filter", "vcf", "extract"]
    RETURN_TYPES = ("VCF",)
    RETURN_NAMES = ("filtered_vcf",)
    REQUIRED_EXECUTABLES = ["vcftools"]
    REQUIRED_CONDA_PACKAGES = ['vcftools']
    DOCUMENTATION_URL = "https://vcftools.github.io/index.html"
    VERSION = "0.1.17"
    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        vcf = str(inputs.get("vcf", ""))
        cmd = ["vcftools"]
        if vcf.endswith(".gz"):
            cmd.extend(["--gzvcf", vcf])
        else:
            cmd.extend(["--vcf", vcf])
        if inputs.get("maf") is not None and float(inputs.get("maf", 0)) > 0:
            cmd.extend(["--maf", str(inputs["maf"])])
        if inputs.get("min_qual") is not None:
            cmd.extend(["--minQ", str(inputs["min_qual"])])
        if inputs.get("min_dp") is not None:
            cmd.extend(["--min-meanDP", str(inputs["min_dp"])])
        if inputs.get("max_missing") is not None:
            cmd.extend(["--max-missing", str(inputs["max_missing"])])
        if inputs.get("recode_info_all"):
            cmd.append("--recode-INFO-all")
        cmd.extend([
            "--recode",
            "--out", f"{inputs.get('output', '.')}/filtered_vcf",
        ])
        return cmd

    async def run(self, **kwargs):
        import shutil
        from pathlib import Path
        result = await super().run(**kwargs)
        output_dir = kwargs.get("output_dir") or (kwargs.get("context") and getattr(kwargs["context"], "node_dir", "."))
        if output_dir:
            node_out = Path(output_dir) / self.__class__.NODE_ID
            actual = node_out / "filtered_vcf.recode.vcf"
            outputs = self.__class__.PLAN_OUTPUTS(kwargs, output_dir)
            if actual.exists() and outputs:
                target = outputs[0]
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(actual), str(target))
        return result

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "vcf": ("VCF", {"description": "Input VCF file"}),
            },
            "optional": {
                "maf": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01, "description": "Minor allele frequency threshold", "advanced": True}),
                "min_qual": ("INT", {"default": 30, "min": 0, "label": "Min Quality", "advanced": True}),
                "min_dp": ("INT", {"default": 10, "min": 0, "label": "Min Depth", "advanced": True}),
                "max_missing": ("FLOAT", {"default": 1.0, "min": 0.0, "max": 1.0, "step": 0.01, "label": "Max Missing", "advanced": True}),
                "recode_info_all": ("BOOLEAN", {"default": False, "description": "Recode all INFO fields", "advanced": True}),
            },
            "hidden": {
                "output": ("STRING", {}),
            },
        }


# Preserve historical imports while live ownership resides in focused modules.
from bionodulo.nodes.builtin.variant_family.delly import DellyNode
from bionodulo.nodes.builtin.variant_family.delly_call import DellyCallNode
from bionodulo.nodes.builtin.variant_family.freebayes import FreeBayesNode
from bionodulo.nodes.builtin.variant_family.gatk_apply_bqsr import GatkApplyBQSRNode
from bionodulo.nodes.builtin.variant_family.gatk_base_recalibrator import GatkBaseRecalibratorNode
from bionodulo.nodes.builtin.variant_family.gatk_genotype_gvcfs import GatkGenotypeGVCFsNode
from bionodulo.nodes.builtin.variant_family.gatk_haplotype_caller import GatkHaplotypeCallerNode
from bionodulo.nodes.builtin.variant_family.manta import MantaNode
from bionodulo.nodes.builtin.variant_family.manta_call import MantaCallNode
from bionodulo.nodes.builtin.variant_family.mutect2 import Mutect2Node
