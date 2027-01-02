"""Focused ivar node contracts."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.nodes.builtin._samtools_sort import sort_threads
from bionodulo.nodes.builtin._wrapped_tool_utils import *
from bionodulo.nodes.scripts import script_path

from bionodulo.nodes.builtin._variant_assembly_contracts import pin_contract
from bionodulo.nodes.command_node import only_runs_its_command

# What the steps of this library call the BAM file they make, whatever went into them:
# a name that every sample gets.
NAMES_OF_NO_SAMPLE = frozenset({
    "Aligned.sortedByCoord.out", "aligned", "aligned_bam", "all_reads", "alnqual", "assembly_bam", "background", "bam",
    "bam_file", "basecalled_bam", "calmd", "clipped", "converted", "duplex_bam", "filtered", "fixmate_bam",
    "indelqual", "indexed_bam", "mapped_reads", "marked_bam", "merged", "merged_bam", "merged_dedup",
    "name_collated_bam", "output", "output.scraps", "output.sorted", "output.subreads", "output1", "paired",
    "phase_wrapper.0", "phase_wrapper.1", "phase_wrapper.chimera", "possorted_genome_bam", "realigned",
    "recalibrated", "reheadered", "removed_reads", "sample.primertrimmed.rg.sorted", "selected_barcode", "sliced",
    "sorted_bam", "tagged", "trimmed.sorted", "unmapped_reads",
})
# What the iVar steps put behind the name of the sample in the name of the BAM file they make.
_IVAR_ENDINGS = (".trimmed.sorted", ".removed_reads")


def _name_of(bam: Any) -> str:
    """The name of a BAM file without its ending and without what an iVar step put behind it."""
    name = _safe_identifier(Path(str(bam or "")).stem)
    while name.endswith(_IVAR_ENDINGS):
        name = next(name.removesuffix(ending) for ending in _IVAR_ENDINGS if name.endswith(ending))
    return name


def _named_after_sample(bam: Any, name: str) -> str:
    """*name* with the sample of *bam* before it, so the next step can still tell whose reads it holds."""
    sample = _name_of(bam)
    return name if not sample or sample in NAMES_OF_NO_SAMPLE else f"{sample}.{name}"


class IVarConsensusNode(CommandNode):
    """Call a viral amplicon consensus sequence from samtools mpileup using iVar."""

    LEGACY_NODE_ID = "ivar_consensus"
    DISPLAY_NAME = "iVar Consensus"
    REQUIRED_CONDA_PACKAGES = ["samtools", "ivar"]
    CATEGORY = "variant"
    DESCRIPTION = "Call a consensus FASTA from aligned viral amplicon reads with iVar consensus."
    SEARCH_ALIASES = [BIONODULO_BUILTIN_ALIAS, "ivar", "ivar consensus", "viral consensus", "amplicon consensus", "consensus fasta"]
    RETURN_TYPES = ("FASTA",)
    RETURN_NAMES = ("consensus_fasta",)
    REQUIRED_EXECUTABLES = ["samtools", "ivar"]
    DOCUMENTATION_URL = "https://andersen-lab.github.io/ivar/html/"
    CITATION_DOIS = ["10.1186/s13059-018-1618-7"]
    CITATION_URLS = [f"{DOI_URL}10.1186/s13059-018-1618-7"]
    CITATION_TEXT = "An amplicon-based sequencing framework for accurately measuring intrahost virus diversity using PrimalSeq and iVar."
    VERSION = "1.4.4"
    CACHE_VERSION = "1.4.4-sample-name"
    SHELL = True

    @classmethod
    def _sample_name(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("sample_name") or "").strip() or _name_of(inputs.get("input_bam"))

    @only_runs_its_command
    async def run(self, **kwargs: Any) -> Any:
        name = self._sample_name(kwargs)
        context = kwargs.get("context")
        if context is not None and name in NAMES_OF_NO_SAMPLE and not str(kwargs.get("sample_name") or "").strip():
            context.log(
                "warn",
                f"The sequence is called '{name}', a file name that every sample gets from the step before. "
                "Set sample_name, or the sequences of several samples cannot be told apart once they are joined",
            )
        return await super().run(**kwargs)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out = _out(inputs)
        # Without pipefail a failing mpileup would leave a result from only a part of the reads.
        cmd = [
            "set",
            "-o",
            "pipefail",
            "&&",
            "samtools",
            "mpileup",
            "-A",
            "-a",
            "-d",
            "0",
            "-Q",
            "0",
            str(inputs.get("input_bam", "")),
            "|",
            "ivar",
            "consensus",
            "-p",
            f"{out}/consensus",
            # Without -i the header is made from -p, which is the same for every sample.
            "-i",
            cls._sample_name(inputs),
            "-q",
            str(inputs.get("min_qual", 20)),
            "-t",
            str(inputs.get("min_freq", 0.0)),
            "-c",
            str(inputs.get("min_indel_freq", 0.8)),
            "-m",
            str(inputs.get("min_depth", 10)),
        ]
        depth_action = str(inputs.get("depth_action", "-n N") or "")
        if depth_action:
            cmd.extend(depth_action.split())
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "consensus.fa"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("sample_name") or "").strip().isprintable():
            return "sample_name must be one line of text: it becomes the FASTA header"
        return super().VALIDATE_INPUTS(inputs)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_bam": ("BAM", {"description": "Aligned BAM file"}),
                "min_qual": ("INT", {"default": 20, "min": 0, "max": 255}),
                "min_freq": ("FLOAT", {"default": 0.0, "min": 0, "max": 1}),
                "min_indel_freq": (
                    "FLOAT",
                    {
                        "default": 0.8,
                        "min": 0,
                        "max": 1,
                        "description": "Minimum insertion frequency (iVar -c); deletions are not affected",
                    },
                ),
                "min_depth": ("INT", {"default": 10, "min": 1}),
                "depth_action": ("STRING", {"default": "-n N", "options": ["-k", "-n N", "-n -"]}),
            },
            "optional": {
                "sample_name": (
                    "STRING",
                    {
                        "default": "",
                        "description": "Name of the sequence in the FASTA header. Empty takes the name of the BAM file, which "
                        "iVar Trim keeps. Most other steps call their BAM file the same for every sample, so give it there",
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

class IVarFilterVariantsNode(CommandNode):
    """Filter iVar variant TSV calls across replicates or samples."""

    LEGACY_NODE_ID = "ivar_filtervariants"
    DISPLAY_NAME = "iVar Filter Variants"
    REQUIRED_CONDA_PACKAGES = ["ivar"]
    CATEGORY = "variant"
    DESCRIPTION = "Intersect iVar variant TSV calls across replicates or samples aligned to the same reference."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "ivar",
        "ivar filtervariants",
        "replicate variants",
        "variant intersection",
        "viral variant filtering",
    ]
    RETURN_TYPES = ("TSV",)
    RETURN_NAMES = ("filtered_variants",)
    REQUIRED_EXECUTABLES = ["ivar"]
    DOCUMENTATION_URL = "https://andersen-lab.github.io/ivar/html/"
    CITATION_DOIS = ["10.1186/s13059-018-1618-7"]
    CITATION_URLS = [f"{DOI_URL}10.1186/s13059-018-1618-7"]
    CITATION_TEXT = "An amplicon-based sequencing framework for accurately measuring intrahost virus diversity using PrimalSeq and iVar."
    VERSION = "1.4.4"
    CACHE_VERSION = "1.4.4-19columns"
    SHELL = True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out = _out(inputs)
        # ivar 1.4.4 filtervariants knows 19 columns and skips a table with more, but its own
        # variants command writes a twentieth (POS_AA). The columns of the result are named after
        # the files it is given, so those are short names in the step folder.
        cmd = ["set", "-o", "pipefail", "&&"]
        tables: list[str] = []
        for number, table in enumerate(_as_list(inputs.get("inputs")), start=1):
            tables.append(f"{number}_{_safe_name(table)}")
            cmd.extend(["cut", "-f1-19", table, ">", f"{out}/{tables[-1]}", "&&"])
        cmd.extend(["cd", out, "&&", "ivar", "filtervariants"])
        _add_if_value(cmd, "-t", inputs.get("min_fraction", 1.0))
        cmd.extend(["-p", "filtered", *tables])
        # iVar leaves a table it cannot read out of the result and still succeeds.
        cmd.extend(["|", "awk", "/did not match/ { skipped = 1 } { print } END { exit skipped }"])
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "filtered.tsv"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "inputs": (
                    "TSV",
                    {
                        "list": True,
                        "description": (
                            "iVar variant TSV files for each replicate or sample. The result names its columns "
                            "after them, numbered as listed, and leaves out POS_AA, which iVar 1.4.4 cannot read here"
                        ),
                    },
                ),
            },
            "optional": {
                "min_fraction": (
                    "FLOAT",
                    {
                        "default": 1.0,
                        "min": 0,
                        "max": 1,
                        "description": "Minimum fraction of files required to contain the same variant",
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

class IVarTrimNode(CommandNode):
    """Soft-clip primers and quality-trim aligned amplicon reads with iVar."""

    LEGACY_NODE_ID = "ivar_trim"
    DISPLAY_NAME = "iVar Trim"
    REQUIRED_CONDA_PACKAGES = ["ivar", "viramp-hub", "samtools"]
    CATEGORY = "variant"
    DESCRIPTION = "Soft-clip primer sequences and quality-trim aligned viral amplicon reads with iVar trim."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "ivar",
        "ivar trim",
        "primer trimming",
        "quality trimming",
        "amplicon trimming",
        "soft clip primers",
    ]
    RETURN_TYPES = ("BAM",)
    RETURN_NAMES = ("trimmed_bam",)
    REQUIRED_EXECUTABLES = ["scheme-convert", "ivar", "samtools"]
    DOCUMENTATION_URL = "https://andersen-lab.github.io/ivar/html/"
    CITATION_DOIS = ["10.1186/s13059-018-1618-7"]
    CITATION_URLS = [f"{DOI_URL}10.1186/s13059-018-1618-7"]
    CITATION_TEXT = "An amplicon-based sequencing framework for accurately measuring intrahost virus diversity using PrimalSeq and iVar."
    VERSION = "1.4.4"
    CACHE_VERSION = "1.4.4-sample-name"
    SHELL = True

    @classmethod
    def _bam_name(cls, inputs: dict[str, Any]) -> str:
        return _named_after_sample(inputs.get("input_bam"), "trimmed.sorted.bam")

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out = _out(inputs)
        bed = f"{out}/ivar.bed"
        amplicon_info = f"{out}/amplicon_info.tsv"
        cmd = [
            "scheme-convert",
            "--to",
            "bed",
            "--bed-type",
            "ivar",
            "-o",
            bed,
            str(inputs.get("input_bed", "")),
        ]
        amplicon_mode = str(inputs.get("amplicon_mode", "none"))
        if amplicon_mode in {"computed", "provided"}:
            cmd.extend(["&&", "scheme-convert"])
            if amplicon_mode == "provided":
                cmd.extend(["-a", str(inputs.get("amplicon_info", ""))])
            cmd.extend(["--to", "amplicon-info", "-r", "outer", "-o", amplicon_info, bed])
        cmd.extend(
            [
                "&&",
                "ivar",
                "trim",
                "-i",
                str(inputs.get("input_bam", "")),
                "-b",
                bed,
            ]
        )
        if amplicon_mode in {"computed", "provided"}:
            cmd.extend(["-f", amplicon_info])
        cmd.extend(["-x", str(inputs.get("primer_pos_wiggle", 0))])
        if inputs.get("include_reads_without_primers"):
            cmd.append("-e")
        trimmed_length_filter = str(inputs.get("trimmed_length_filter", "auto"))
        min_len = {
            "off": "0",
            "auto": "-1",
            "custom": str(inputs.get("min_len", 30)),
        }.get(trimmed_length_filter, "-1")
        cmd.extend(
            [
                "-m",
                min_len,
                "-q",
                str(inputs.get("min_qual", 20)),
                "-s",
                str(inputs.get("window_width", 4)),
                "|",
                "samtools",
                "sort",
                "-@",
                sort_threads(inputs.get("threads", 1)),
                "-T",
                f"{out}/sort",
                "-o",
                f"{out}/{cls._bam_name(inputs)}",
                "-",
            ]
        )
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / cls._bam_name(inputs)]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_bam": ("BAM", {"description": "Aligned and sorted BAM to primer-trim"}),
                "input_bed": ("BED", {"description": "Six-column primer binding site BED"}),
                "amplicon_mode": (
                    "STRING",
                    {
                        "default": "none",
                        "options": ["none", "computed", "provided"],
                        "description": "Whether to drop reads not fully contained in known amplicons",
                    },
                ),
                "primer_pos_wiggle": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "description": "Wiggle room for read ends relative to primer binding sites",
                    },
                ),
                "include_reads_without_primers": (
                    "BOOLEAN",
                    {"default": False, "description": "Include reads that do not end in any primer binding site"},
                ),
                "min_qual": (
                    "INT",
                    {"default": 20, "min": 0, "max": 255, "description": "Sliding-window minimum base quality"},
                ),
                "window_width": (
                    "INT",
                    {"default": 4, "min": 0, "max": 255, "description": "Sliding-window width for quality trimming"},
                ),
                "trimmed_length_filter": (
                    "STRING",
                    {
                        "default": "auto",
                        "options": ["off", "auto", "custom"],
                        "description": "Minimum retained read length mode after trimming",
                    },
                ),
                "threads": (
                    "INT",
                    {"default": 1, "min": 1, "max": 128, "display": "slider", "description": "Threads for samtools sort, which uses at most 16"},
                ),
            },
            "optional": {
                "amplicon_info": (
                    "TSV",
                    {
                        "description": "Tab-separated primer names for each amplicon",
                        "displayOptions": {"show": {"amplicon_mode": ["provided"]}},
                    },
                ),
                "min_len": (
                    "INT",
                    {
                        "default": 30,
                        "min": 1,
                        "description": "Custom minimum trimmed read length",
                        "displayOptions": {"show": {"trimmed_length_filter": ["custom"]}},
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

class IVarRemoveReadsNode(CommandNode):
    """Remove reads from iVar-trimmed BAMs when primer binding sites are affected."""

    LEGACY_NODE_ID = "ivar_removereads"
    DISPLAY_NAME = "iVar Remove Reads"
    REQUIRED_CONDA_PACKAGES = ["ivar", "viramp-hub", "python"]
    CATEGORY = "variant"
    DESCRIPTION = "Remove reads from iVar-trimmed BAMs for amplicons whose primer binding sites overlap variants."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "ivar",
        "ivar removereads",
        "ivar getmasked",
        "primer mismatch",
        "remove primer-biased reads",
        "amplicon filtering",
    ]
    RETURN_TYPES = ("BAM",)
    RETURN_NAMES = ("filtered_bam",)
    REQUIRED_EXECUTABLES = ["scheme-convert", "ivar", "python"]
    DOCUMENTATION_URL = "https://andersen-lab.github.io/ivar/html/"
    CITATION_DOIS = ["10.1186/s13059-018-1618-7"]
    CITATION_URLS = [f"{DOI_URL}10.1186/s13059-018-1618-7"]
    CITATION_TEXT = "An amplicon-based sequencing framework for accurately measuring intrahost virus diversity using PrimalSeq and iVar."
    VERSION = "1.4.4"
    CACHE_VERSION = "1.4.4-sample-name"
    SHELL = True

    @classmethod
    def _bam_name(cls, inputs: dict[str, Any]) -> str:
        return _named_after_sample(inputs.get("input_bam"), "removed_reads.bam")

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out = _out(inputs)
        bed = f"{out}/ivar.bed"
        amplicon_info = f"{out}/amplicon_info.tsv"
        masked_primers = f"{out}/masked_primers"
        masked_primers_txt = f"{masked_primers}.txt"
        cmd = [
            "scheme-convert",
            "--to",
            "bed",
            "--bed-type",
            "ivar",
            "-o",
            bed,
            str(inputs.get("input_bed", "")),
            "&&",
            "scheme-convert",
        ]
        if str(inputs.get("amplicon_mode", "computed")) == "provided":
            cmd.extend(["-a", str(inputs.get("amplicon_info", ""))])
        cmd.extend(
            [
                "--to",
                "amplicon-info",
                "-o",
                amplicon_info,
                bed,
                "&&",
                "ivar",
                "getmasked",
                "-i",
                str(inputs.get("variants_tsv", "")),
                "-b",
                bed,
                "-f",
                amplicon_info,
                "-p",
                masked_primers,
                "&&",
                "python",
                # By its path: "python -m" would look for the module in the working folder first.
                str(script_path("ivar_complete_mask.py")),
                masked_primers_txt,
                amplicon_info,
                "&&",
                "ivar",
                "removereads",
                "-i",
                str(inputs.get("input_bam", "")),
                "-b",
                bed,
                "-p",
                f"{out}/{cls._bam_name(inputs)}",
                "-t",
                masked_primers_txt,
            ]
        )
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / cls._bam_name(inputs)]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_bam": ("BAM", {"description": "Aligned, sorted BAM preprocessed with iVar trim"}),
                "variants_tsv": (
                    "TSV",
                    {"description": "Variant TSV scanned for variants that affect primer binding sites"},
                ),
                "input_bed": ("BED", {"description": "Six-column primer binding site BED used for iVar trim"}),
                "amplicon_mode": (
                    "STRING",
                    {
                        "default": "computed",
                        "options": ["computed", "provided"],
                        "description": "Compute amplicon pairs from primer names or provide an amplicon-info table",
                    },
                ),
            },
            "optional": {
                "amplicon_info": (
                    "TSV",
                    {
                        "description": "Tab-separated primer names for each amplicon",
                        "displayOptions": {"show": {"amplicon_mode": ["provided"]}},
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

class IVarVariantsNode(CommandNode):
    """Call viral amplicon variants from samtools mpileup using iVar."""

    LEGACY_NODE_ID = "ivar_variants"
    DISPLAY_NAME = "iVar Variants"
    REQUIRED_CONDA_PACKAGES = ["samtools", "ivar", "python"]
    CATEGORY = "variant"
    DESCRIPTION = "Call iSNVs and indels from aligned viral amplicon reads with iVar variants."
    SEARCH_ALIASES = [BIONODULO_BUILTIN_ALIAS, "ivar", "ivar variants", "viral variants", "amplicon variants", "iSNV"]
    RETURN_TYPES = ("TSV", "VCF")
    RETURN_NAMES = ("variants_tsv", "variants_vcf")
    REQUIRED_EXECUTABLES = ["samtools", "ivar", "python"]
    DOCUMENTATION_URL = "https://andersen-lab.github.io/ivar/html/"
    CITATION_DOIS = ["10.1186/s13059-018-1618-7"]
    CITATION_URLS = [f"{DOI_URL}10.1186/s13059-018-1618-7"]
    CITATION_TEXT = "An amplicon-based sequencing framework for accurately measuring intrahost virus diversity using PrimalSeq and iVar."
    VERSION = "1.4.4"
    CACHE_VERSION = "1.4.4-pipefail"
    SHELL = True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out = _out(inputs)
        output_format = str(inputs.get("output_format", "tabular"))
        # Without pipefail a failing mpileup would leave a result from only a part of the reads.
        cmd = [
            "set",
            "-o",
            "pipefail",
            "&&",
            "samtools",
            "mpileup",
            "-A",
            "-d",
            "0",
            "--reference",
            str(inputs.get("ref", "")),
            "-B",
            "-Q",
            "0",
            str(inputs.get("input_bam", "")),
            "|",
            "ivar",
            "variants",
            "-p",
            f"{out}/variants",
            "-q",
            str(inputs.get("min_qual", 20)),
            "-t",
            str(inputs.get("min_freq", 0.03)),
        ]
        gtf = str(inputs.get("gtf", ""))
        if output_format in {"tabular", "tabular_and_vcf"} and gtf:
            cmd.extend(["-r", str(inputs.get("ref", "")), "-g", gtf])
        if output_format in {"vcf", "tabular_and_vcf"}:
            cmd.extend(["&&", "python", str(script_path("ivar_variants_to_vcf.py"))])
            if inputs.get("pass_only"):
                cmd.append("--pass_only")
            cmd.extend([f"{out}/variants.tsv", f"{out}/variants.vcf"])
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        output_format = str(inputs.get("output_format", "tabular"))
        outputs: list[Path] = []
        if output_format in {"tabular", "tabular_and_vcf"}:
            outputs.append(out / "variants.tsv")
        if output_format in {"vcf", "tabular_and_vcf"}:
            outputs.append(out / "variants.vcf")
        return outputs

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_bam": ("BAM", {"description": "Aligned BAM file"}),
                "ref": ("FASTA", {"description": "Reference FASTA used for alignment"}),
                "min_qual": ("INT", {"default": 20, "min": 0, "max": 255}),
                "min_freq": ("FLOAT", {"default": 0.03, "min": 0, "max": 1}),
                "output_format": ("STRING", {"default": "tabular", "options": ["tabular", "vcf", "tabular_and_vcf"]}),
            },
            "optional": {
                "gtf": ("GFF", {"description": "Optional ORF annotations for amino-acid effect columns"}),
                "pass_only": ("BOOLEAN", {"default": False, "description": "Only include PASS variants in VCF output"}),
            },
            "hidden": {"output": ("STRING", {})},
        }

pin_contract(IVarConsensusNode)
pin_contract(IVarFilterVariantsNode)
pin_contract(IVarTrimNode)
pin_contract(IVarRemoveReadsNode)
pin_contract(IVarVariantsNode)

__all__ = ['IVarConsensusNode', 'IVarFilterVariantsNode', 'IVarTrimNode', 'IVarRemoveReadsNode', 'IVarVariantsNode']
