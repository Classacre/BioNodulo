"""AmpliCan amplicon-analysis wrapper contract."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.core.paths import file_name_refusal
from bionodulo.core.r_formula import r_number_literal, r_string_literal
from bionodulo.nodes.builtin._wrapped_tool_utils import *

from bionodulo.nodes.builtin.wrapped_phylogeny_assembly_family.evidence import pin_contract
from bionodulo.nodes.command_node import NodeConfigError


def _r_number(inputs: dict[str, Any], name: str, default: Any) -> str:
    try:
        return r_number_literal(inputs.get(name, default), input_name=name)
    except ValueError as exc:
        raise NodeConfigError(str(exc)) from None


class AmpliCanNode(CommandNode):
    """Analyze genome editing amplicon sequencing data with ampliCan."""

    NODE_ID = "amplican"
    DISPLAY_NAME = "AmpliCan"
    REQUIRED_CONDA_PACKAGES = ["bioconductor-amplican"]
    CATEGORY = "crispr"
    DESCRIPTION = "Analyze CRISPR and other genome editing amplicon sequencing experiments with ampliCan."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "AmpliCan",
        "amplican",
        "CRISPR editing analysis",
        "genome editing amplicons",
        "amplicon sequencing",
        "HDR repair",
        "base editing",
    ]
    RETURN_TYPES = ("CSV", "TSV", "HTML_REPORT", "TXT", "FILE", "FASTA", "TXT", "CSV", "CSV", "CSV", "CSV")
    RETURN_NAMES = (
        "config_summary",
        "barcode_reads",
        "output_html",
        "parameters",
        "alignments_rds",
        "alignments_fasta",
        "alignments_txt",
        "events_filtered_shifted",
        "events_filtered_shifted_normalized",
        "raw_events",
        "unassigned_reads",
    )
    OUTPUT_NAME_BY_BASENAME = {
        "config_summary.csv": "config_summary",
        "barcode_reads_filters.csv": "barcode_reads",
        "index.html": "output_html",
        "RunParameters.txt": "parameters",
        "AlignmentsExperimentSet.rds": "alignments_rds",
        "alignments.fasta": "alignments_fasta",
        "alignments.txt": "alignments_txt",
        "events_filtered_shifted.csv": "events_filtered_shifted",
        "events_filtered_shifted_normalized.csv": "events_filtered_shifted_normalized",
        "raw_events.csv": "raw_events",
        "unassigned_reads.csv": "unassigned_reads",
    }
    CACHE_VERSION = "outputs-by-name"
    REQUIRED_EXECUTABLES = ["Rscript"]
    DOCUMENTATION_URL = "https://bioconductor.org/packages/amplican"
    CITATION_DOIS = [AMPLICAN_CITATION_DOI]
    CITATION_URLS = [f"{DOI_URL}{AMPLICAN_CITATION_DOI}"]
    CITATION_TEXT = AMPLICAN_CITATION_TEXT
    VERSION = "1.14.0+galaxy1"
    SHELL = True

    OUTPUT_CHOICES = [
        "config_summary",
        "barcode_reads",
        "knit_reports",
        "parameters",
        "alignments_rds",
        "events_filtered_shifted",
        "events_filtered_shifted_normalized",
        "raw_events",
        "unassigned_reads",
    ]
    DEFAULT_OUTPUTS = [
        "config_summary",
        "barcode_reads",
        "knit_reports",
        "alignments_rds",
        "events_filtered_shifted",
        "events_filtered_shifted_normalized",
        "raw_events",
        "unassigned_reads",
    ]
    OUTPUT_FILES = {
        "config_summary": "output_folder/config_summary.csv",
        "barcode_reads": "output_folder/barcode_reads_filters.csv",
        "knit_reports": "output_folder/reports/index.html",
        "parameters": "output_folder/RunParameters.txt",
        "alignments_rds": "output_folder/alignments/AlignmentsExperimentSet.rds",
        "events_filtered_shifted": "output_folder/alignments/events_filtered_shifted.csv",
        "events_filtered_shifted_normalized": "output_folder/alignments/events_filtered_shifted_normalized.csv",
        "raw_events": "output_folder/alignments/raw_events.csv",
        "unassigned_reads": "output_folder/alignments/unassigned_reads.csv",
    }
    ALIGNMENT_FORMATS = ["None", "txt", "fasta"]

    @classmethod
    def _outputs(cls, inputs: dict[str, Any]) -> list[str]:
        outputs = _as_list(inputs.get("outputs"))
        return outputs if outputs else list(cls.DEFAULT_OUTPUTS)

    @classmethod
    def _fastq_files(cls, inputs: dict[str, Any]) -> list[str]:
        return _as_list(inputs.get("fastq_files"))

    @classmethod
    def _fastq_identifiers(cls, inputs: dict[str, Any], fastq_files: list[str]) -> list[str]:
        identifiers = _as_list(inputs.get("fastq_identifiers"))
        return [
            identifiers[index] if index < len(identifiers) and identifiers[index] else Path(fastq_file).name
            for index, fastq_file in enumerate(fastq_files)
        ]

    @classmethod
    def _r_bool(cls, value: Any, default: bool = True) -> str:
        if value in (None, ""):
            value = default
        if isinstance(value, str):
            return "FALSE" if value.lower() in {"false", "0", "no"} else "TRUE"
        return "TRUE" if bool(value) else "FALSE"

    @classmethod
    def _script_path(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/amplican_script.R"

    @classmethod
    def build_script(cls, inputs: dict[str, Any]) -> str:
        """The R script this node runs, as PREPARE_EXECUTION writes it.

        Paths and texts are R string literals and numbers are R numbers, so no
        value becomes R code; no shell reads the script.
        """
        out = _out(inputs)
        outputs = set(cls._outputs(inputs))
        write_alignment_format = str(inputs.get("write_alignment_format", "txt"))
        lines = [
            "options(show.error.messages = FALSE, error = function() { cat(geterrmessage(), file = stderr()); q(\"no\", 1, FALSE) })",
            'Sys.setlocale("LC_MESSAGES", "en_US.UTF-8")',
            'suppressPackageStartupMessages({ library("amplican") })',
            "amplicanPipeline(",
            f"  {r_string_literal(inputs.get('config_file', ''))},",
            f"  {r_string_literal(f'{out}/fastq_folder')},",
            f"  {r_string_literal(f'{out}/output_folder')},",
            f"  knit_reports = {'TRUE' if 'knit_reports' in outputs else 'FALSE'},",
            f"  write_alignments_format = {r_string_literal(write_alignment_format)},",
            f"  average_quality = {_r_number(inputs, 'average_quality', 0)},",
            f"  min_quality = {_r_number(inputs, 'min_quality', 20)},",
            "  use_parallel = FALSE,",
            "  scoring_matrix = Biostrings::nucleotideSubstitutionMatrix(",
            f"    match = {_r_number(inputs, 'match_scoring', 5)},",
            f"    mismatch = {_r_number(inputs, 'mismatch_scoring', -4)},",
            f"    baseOnly = {cls._r_bool(inputs.get('base_only'), True)},",
            f"    type = {r_string_literal(inputs.get('scoring_type', 'DNA'))}",
            "  ),",
            f"  gap_opening = {_r_number(inputs, 'gap_opening', 25)},",
            f"  gap_extension = {_r_number(inputs, 'gap_extension', 0)},",
            f"  fastqfiles = {_r_number(inputs, 'fastq_use', '0')},",
            f"  primer_mismatch = {_r_number(inputs, 'primer_mismatch', 0)},",
            f"  donor_mismatch = {_r_number(inputs, 'donor_mismatch', 3)},",
            f"  PRIMER_DIMER = {_r_number(inputs, 'primer_dimer', 30)},",
            f"  event_filter = {cls._r_bool(inputs.get('event_filter'), True)},",
            f"  cut_buffer = {_r_number(inputs, 'cut_buffer', 5)},",
            f"  promiscuous_consensus = {cls._r_bool(inputs.get('promiscuous_consensus'), True)},",
            '  normalize = c("guideRNA", "Group")',
            ")",
        ]
        return "\n".join(lines) + "\n"

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        script = Path(cls._script_path(inputs))
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(cls.build_script(inputs), encoding="utf-8", newline="\n")

    @classmethod
    def _identifier_refusal(cls, inputs: dict[str, Any]) -> str | None:
        """Why the FASTQ files cannot be linked into fastq_folder under their names, or None.

        Each file is linked as <output>/fastq_folder/<name>; '..' would put the
        link one folder up, next to the script this node writes, and two
        files under one name would be one file to ampliCan.
        """
        seen: set[str] = set()
        for identifier in cls._fastq_identifiers(inputs, cls._fastq_files(inputs)):
            refusal = file_name_refusal("fastq_identifiers", identifier)
            if refusal is not None:
                return refusal
            if identifier.casefold() in seen:
                return f"Input 'fastq_identifiers': two FASTQ files would be linked under the one name {identifier!r}"
            seen.add(identifier.casefold())
        return None

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        refusal = cls._identifier_refusal(inputs)
        if refusal is not None:
            raise NodeConfigError(refusal)
        out = _out(inputs)
        fastq_files = cls._fastq_files(inputs)
        identifiers = cls._fastq_identifiers(inputs, fastq_files)
        commands = [
            _shell_join(["mkdir", "-p", f"{out}/fastq_folder", f"{out}/output_folder"]),
        ]
        for fastq_file, identifier in zip(fastq_files, identifiers, strict=False):
            commands.append(_shell_join(["ln", "-s", fastq_file, f"{out}/fastq_folder/{identifier}"]))
        commands.append(_shell_join(["Rscript", cls._script_path(inputs)]))
        if "knit_reports" in cls._outputs(inputs):
            extra_files = f"{out}/output_html_extra_files"
            commands.append(_shell_join(["mkdir", "-p", extra_files]))
            for report in ["amplicon_report.html", "barcode_report.html", "group_report.html", "guide_report.html", "id_report.html"]:
                commands.append(_shell_join(["mv", f"{out}/output_folder/reports/{report}", extra_files]))
        return " && ".join(commands)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        outputs = [out / cls.OUTPUT_FILES[output] for output in cls._outputs(inputs) if output in cls.OUTPUT_FILES]
        write_alignment_format = str(inputs.get("write_alignment_format", "txt"))
        if write_alignment_format == "fasta":
            outputs.append(out / "output_folder" / "alignments" / "alignments.fasta")
        elif write_alignment_format == "txt":
            outputs.append(out / "output_folder" / "alignments" / "alignments.txt")
        return outputs

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("config_file", "")).strip():
            return "config_file is required"
        fastq_files = cls._fastq_files(inputs)
        if not fastq_files:
            return "at least one FASTQ file is required"
        identifiers = cls._fastq_identifiers(inputs, fastq_files)
        if any(not re.fullmatch(r"[\w\-.]+", identifier) for identifier in identifiers):
            return "fastq_identifiers may contain only letters, numbers, underscores, hyphens, and dots"
        refusal = cls._identifier_refusal(inputs)
        if refusal is not None:
            return refusal
        for name in ("average_quality", "min_quality"):
            value = int(inputs.get(name, {"average_quality": 0, "min_quality": 20}[name]))
            if value < 0 or value > 93:
                return f"{name} must be between 0 and 93"
        for name in ("gap_opening", "gap_extension", "primer_mismatch", "donor_mismatch"):
            value = int(inputs.get(name, {"gap_opening": 25, "gap_extension": 0, "primer_mismatch": 0, "donor_mismatch": 3}[name]))
            if value < 0 or value > 40:
                return f"{name} must be between 0 and 40"
        match_scoring = int(inputs.get("match_scoring", 5))
        if match_scoring < 0 or match_scoring > 20:
            return "match_scoring must be between 0 and 20"
        mismatch_scoring = int(inputs.get("mismatch_scoring", -4))
        if mismatch_scoring < -20 or mismatch_scoring > 0:
            return "mismatch_scoring must be between -20 and 0"
        if str(inputs.get("scoring_type", "DNA")) not in {"DNA", "RNA"}:
            return "scoring_type must be one of: DNA, RNA"
        if str(inputs.get("fastq_use", "0")) not in {"0", "0.5", "1", "2"}:
            return "fastq_use must be one of: 0, 0.5, 1, 2"
        primer_dimer = int(inputs.get("primer_dimer", 30))
        if primer_dimer < 0 or primer_dimer > 50:
            return "primer_dimer must be between 0 and 50"
        cut_buffer = int(inputs.get("cut_buffer", 5))
        if cut_buffer < 0 or cut_buffer > 30:
            return "cut_buffer must be between 0 and 30"
        if str(inputs.get("write_alignment_format", "txt")) not in cls.ALIGNMENT_FORMATS:
            return "write_alignment_format must be one of: None, txt, fasta"
        unsupported_outputs = [output for output in cls._outputs(inputs) if output not in cls.OUTPUT_CHOICES]
        if unsupported_outputs:
            return f"outputs contains unsupported values: {', '.join(unsupported_outputs)}"
        base_validation = super().VALIDATE_INPUTS(inputs)
        if base_validation is not True:
            return base_validation
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "config_file": ("TXT", {"description": "ampliCan configuration file"}),
                "fastq_files": (
                    "FASTQ_LIST",
                    {"multiple": True, "description": "FASTQ or FASTQ.GZ read files referenced by the configuration"},
                ),
            },
            "optional": {
                "fastq_identifiers": (
                    "STRING_LIST",
                    {"default": [], "multiple": True, "advanced": True, "description": "Galaxy element names for staged FASTQ files"},
                ),
                "average_quality": ("INT", {"default": 0, "min": 0, "max": 93, "description": "Minimum average read quality"}),
                "min_quality": ("INT", {"default": 20, "min": 0, "max": 93, "description": "Minimum per-base quality"}),
                "gap_opening": ("INT", {"default": 25, "min": 0, "max": 40, "description": "Alignment gap opening score"}),
                "gap_extension": ("INT", {"default": 0, "min": 0, "max": 40, "description": "Alignment gap extension score"}),
                "primer_mismatch": ("INT", {"default": 0, "min": 0, "max": 40, "description": "Allowed primer mismatches"}),
                "donor_mismatch": (
                    "INT",
                    {"default": 3, "min": 0, "max": 40, "description": "Allowed mismatch events when aligning to donor template"},
                ),
                "match_scoring": ("INT", {"default": 5, "min": 0, "max": 20, "description": "Scoring matrix match value"}),
                "mismatch_scoring": (
                    "INT",
                    {"default": -4, "min": -20, "max": 0, "description": "Scoring matrix mismatch value"},
                ),
                "base_only": ("BOOLEAN", {"default": True, "description": "Use base-only nucleotide substitution matrix"}),
                "scoring_type": ("STRING", {"default": "DNA", "options": ["DNA", "RNA"], "description": "Scoring matrix type"}),
                "fastq_use": (
                    "STRING",
                    {
                        "default": "0",
                        "options": ["0", "0.5", "1", "2"],
                        "option_labels": {
                            "0": "Both files",
                            "0.5": "Both files; a primer in one read is enough",
                            "1": "Forward file only",
                            "2": "Reverse file only",
                        },
                        "description": (
                            "Which FASTQ files count. Leave 0 for pairs of reads; 1 or 2 when one direction is "
                            "missing or of poor quality"
                        ),
                    },
                ),
                "primer_dimer": ("INT", {"default": 30, "min": 0, "max": 50, "description": "Primer dimer detection buffer"}),
                "event_filter": ("BOOLEAN", {"default": True, "description": "Enable off-target read detection"}),
                "cut_buffer": ("INT", {"default": 5, "min": 0, "max": 30, "description": "Bases around expected cut sites"}),
                "promiscuous_consensus": (
                    "BOOLEAN",
                    {"default": True, "description": "Allow promiscuous consensus rules for indel confirmation"},
                ),
                "write_alignment_format": (
                    "STRING",
                    {"default": "txt", "options": cls.ALIGNMENT_FORMATS, "description": "Optional alignment output format"},
                ),
                "outputs": (
                    "STRING_LIST",
                    {
                        "default": cls.DEFAULT_OUTPUTS,
                        "multiple": True,
                        "options": cls.OUTPUT_CHOICES,
                        "description": "Additional ampliCan outputs selected in the Galaxy wrapper",
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

pin_contract(AmpliCanNode)

__all__ = ["AmpliCanNode"]
