"""Focused BCFtools annotate contract."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bionodulo.nodes.builtin._choice_names import REGION_OVERLAPS, WHICH_OVERLAP
from bionodulo.nodes.command_node import CommandNode

from .evidence import attach_evidence


DOI_URL = "https://doi.org/"
BCFTOOLS_CITATION_DOIS = ["10.1093/gigascience/giab008", "10.1093/bioinformatics/btp352"]
BCFTOOLS_CITATION_URLS = [f"{DOI_URL}{doi}" for doi in BCFTOOLS_CITATION_DOIS]
BCFTOOLS_CITATION_TEXT = (
    "Twelve years of SAMtools and BCFtools; "
    "The Sequence Alignment/Map format and SAMtools."
)


@attach_evidence
class BcftoolsAnnotateNode(CommandNode):
    """Annotate VCF records from BED, VCF, or TSV annotation files."""

    NODE_ID = "bcftools_annotate"
    DISPLAY_NAME = "BCFtools Annotate"
    CATEGORY = "variant"
    DESCRIPTION = (
        "Annotate and edit VCF/BCF records using BED, tabular, VCF, or BCF annotation sources."
    )
    SEARCH_ALIASES = [
        "BioNodulo builtin",
        "bcftools",
        "annotate",
        "annotate vcf",
        "edit vcf annotations",
        "custom annotation",
        "bed annotation",
        "remove annotations",
    ]
    RETURN_TYPES = ("VCF_GZ",)
    RETURN_NAMES = ("annotated_vcf",)
    REQUIRED_EXECUTABLES = ["bcftools", "bgzip", "tabix"]
    REQUIRED_CONDA_PACKAGES = ["bcftools", "htslib"]
    DOCUMENTATION_URL = "https://www.htslib.org/doc/bcftools.html#annotate"
    CITATION_DOIS = BCFTOOLS_CITATION_DOIS
    CITATION_URLS = BCFTOOLS_CITATION_URLS
    CITATION_TEXT = BCFTOOLS_CITATION_TEXT
    SHELL = True
    OUTPUT_TYPES = ["b", "u", "z", "v"]
    # "" reads the format from the file name of annotations.
    ANNOTATION_FORMATS = ["", "none", "vcf", "tab"]
    # An annotation source is no longer left out by the default "none".
    CACHE_VERSION = "1.24-annotations-used"

    @classmethod
    def _out(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("output", inputs.get("output_dir", ".")))

    @classmethod
    def _input_file(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("input_file", inputs.get("vcf", "")))

    @classmethod
    def _annotations(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("annotations") or inputs.get("annotation_file") or "")

    @classmethod
    def _columns(cls, inputs: dict[str, Any]) -> Any:
        return inputs.get("columns") or inputs.get("annotation_columns")

    @classmethod
    def _output_suffix(cls, inputs: dict[str, Any]) -> str:
        return {"b": ".bcf", "u": ".bcf", "z": ".vcf.gz", "v": ".vcf"}.get(
            str(inputs.get("output_type", "z") or "z"),
            ".vcf.gz",
        )

    @classmethod
    def _annotation_format(cls, inputs: dict[str, Any]) -> str:
        value = str(inputs.get("annotation_format", "") or "").strip()
        if value:
            return value
        annotations = cls._annotations(inputs)
        if not annotations:
            return "none"
        suffixes = "".join(Path(annotations).suffixes).lower()
        if suffixes.endswith((".vcf", ".vcf.gz", ".vcf.bgz", ".bcf")):
            return "vcf"
        return "tab"

    @classmethod
    def _add_if_value(cls, command: list[str], flag: str, value: Any) -> None:
        if value is not None and str(value) != "":
            command.extend([flag, str(value)])

    @classmethod
    def _annotation_prep(cls, inputs: dict[str, Any], out: str) -> tuple[list[str], str, str]:
        annotation_format = cls._annotation_format(inputs)
        annotations = cls._annotations(inputs)
        if annotation_format == "none":
            return [], "", ""
        if annotation_format == "vcf" and annotations.endswith(".bcf"):
            prepared = f"{out}/annotations.bcf"
            return (
                ["ln", "-s", annotations, prepared, "&&", "bcftools", "index", prepared, "&&"],
                prepared,
                "",
            )
        # A compressed source is unpacked first: bgzip -c alone would compress it twice,
        # and plain gzip cannot be indexed.
        if annotations.endswith((".gz", ".bgz")):
            compress = ["set", "-o", "pipefail", "&&", "bgzip", "-dc", annotations, "|", "bgzip", "-c"]
        else:
            compress = ["bgzip", "-c", annotations]
        if annotation_format == "vcf":
            prepared = f"{out}/annotations.vcf.gz"
            index = ["bcftools", "index", prepared]
        elif annotations.removesuffix(".gz").removesuffix(".bgz").endswith(".bed"):
            prepared = f"{out}/annotations.bed.gz"
            index = ["tabix", "-s", "1", "-b", "2", "-e", "3", prepared]
        else:
            prepared = f"{out}/annotations.tab.gz"
            index = ["tabix", "-s", "1", "-b", "2", "-e", "2", prepared]
        return [*compress, ">", prepared, "&&", *index, "&&"], prepared, ""

    @classmethod
    def _annotate_cmd(
        cls,
        inputs: dict[str, Any],
        prepared_annotations: str,
        header_path: str,
    ) -> list[str]:
        command = ["bcftools", "annotate"]
        columns = cls._columns(inputs)
        header_lines = str(inputs.get("header_lines", "") or "")
        header_file = header_path or inputs.get("header_file")
        if not header_file and header_lines and cls._inline_header_lines(inputs) is None:
            header_file = header_lines
        cls._add_if_value(command, "--columns", columns)
        cls._add_if_value(command, "--annotations", prepared_annotations)
        cls._add_if_value(command, "--header-lines", header_file)
        cls._add_if_value(command, "--set-id", inputs.get("set_id"))
        cls._add_if_value(command, "--mark-sites", inputs.get("mark_sites"))
        cls._add_if_value(command, "--min-overlap", inputs.get("min_overlap"))
        cls._add_if_value(command, "--rename-chrs", inputs.get("rename_chrs"))
        cls._add_if_value(command, "--remove", inputs.get("remove"))
        cls._add_if_value(command, "--rename-annots", inputs.get("rename_annots"))
        cls._add_if_value(command, "--collapse", inputs.get("collapse"))
        cls._add_if_value(command, "--regions", inputs.get("regions"))
        cls._add_if_value(command, "--regions-overlap", inputs.get("regions_overlap"))
        samples = inputs.get("samples")
        if samples is not None and str(samples) != "":
            prefix = "^" if inputs.get("invert_samples") else ""
            command.extend(["--samples", f"{prefix}{samples}"])
        samples_file = inputs.get("samples_file")
        if samples_file is not None and str(samples_file) != "":
            prefix = "^" if inputs.get("invert_samples_file") else ""
            command.extend(["--samples-file", f"{prefix}{samples_file}"])
        cls._add_if_value(command, "--include", inputs.get("include"))
        cls._add_if_value(command, "--exclude", inputs.get("exclude"))
        command.extend(["--output-type", str(inputs.get("output_type", "z") or "z")])
        threads = inputs.get("threads")
        if threads not in (None, "", 0, "0"):
            command.extend(["--threads", str(threads)])
        command.append(cls._input_file(inputs))
        command.extend([">", f"{cls._out(inputs)}/annotated{cls._output_suffix(inputs)}"])
        return command

    @classmethod
    def _inline_header_lines(cls, inputs: dict[str, Any]) -> list[str] | None:
        """The lines of an inline header_lines text, or None when header_lines names a file.

        Text that starts with '##' is header text even when a description in it
        holds a dot (which would read as a file suffix).
        """
        header_lines = str(inputs.get("header_lines", "") or "")
        if not header_lines or (not header_lines.startswith("##") and Path(header_lines).suffix):
            return None
        return [line for line in header_lines.splitlines() if line.strip()]

    @classmethod
    def _header_path(cls, inputs: dict[str, Any]) -> str:
        return f"{cls._out(inputs)}/annotation.hdr"

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        # Inline header text is written as data by Python; no shell reads it.
        lines = cls._inline_header_lines(inputs)
        if lines is None:
            return
        header = Path(cls._header_path(inputs))
        header.parent.mkdir(parents=True, exist_ok=True)
        header.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8", newline="\n")

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out = cls._out(inputs)
        prep, prepared_annotations, _ = cls._annotation_prep(inputs, out)
        header_path = cls._header_path(inputs) if cls._inline_header_lines(inputs) is not None else ""
        return [*prep, *cls._annotate_cmd(inputs, prepared_annotations, header_path)]

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        return [node_out / f"annotated{cls._output_suffix(inputs)}"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not cls._input_file(inputs).strip():
            return "input_file is required"
        annotation_format = cls._annotation_format(inputs)
        if annotation_format not in cls.ANNOTATION_FORMATS:
            return f"annotation_format must be empty or one of: {', '.join(cls.ANNOTATION_FORMATS[1:])}"
        if annotation_format == "none" and cls._annotations(inputs).strip():
            return (
                "annotation_format 'none' would leave the annotations file out; choose vcf or tab, "
                "leave annotation_format empty, or remove the file"
            )
        if annotation_format in {"vcf", "tab"} and not cls._annotations(inputs).strip():
            return f"annotations is required when annotation_format is {annotation_format}"
        columns = str(cls._columns(inputs) or "").strip()
        if annotation_format in {"vcf", "tab"} and not columns:
            return f"columns is required when annotation_format is {annotation_format}"
        for name in ("targets", "targets_overlap"):
            value = str(inputs.get(name, "") or "")
            if value:
                return (
                    f"{name} '{value}' cannot be used: bcftools annotate 1.24 has no targets options; "
                    "use regions and regions_overlap and leave this empty"
                )
        if str(inputs.get("include", "") or "") and str(inputs.get("exclude", "") or ""):
            return "include and exclude cannot be used together; bcftools takes only one of them"
        output_type = str(inputs.get("output_type", "z") or "z")
        if output_type not in cls.OUTPUT_TYPES:
            return f"output_type must be one of: {', '.join(cls.OUTPUT_TYPES)}"
        for line in cls._inline_header_lines(inputs) or []:
            if not line.startswith("##"):
                return (
                    "Input 'header_lines': every line of inline header text must be a VCF meta line "
                    f"starting with '##', not {line[:60]!r}"
                )
        base_validation = super().VALIDATE_INPUTS(inputs)
        if base_validation is not True:
            return base_validation
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_file": ("VCF", {"description": "VCF/BCF file to annotate or edit"}),
            },
            "optional": {
                "annotation_format": (
                    "STRING",
                    {
                        "default": "",
                        "options": cls.ANNOTATION_FORMATS,
                        "description": "Annotation source type; empty reads it from the name of the annotations file",
                    },
                ),
                "annotations": (
                    "FILE",
                    {"default": "", "description": "BED, tab-delimited, VCF, or BCF annotations"},
                ),
                "columns": (
                    "STRING",
                    {"default": "", "description": "Annotation columns such as CHROM,POS,REF,ALT,INFO/TAG"},
                ),
                "header_file": ("FILE", {"description": "Header lines file to append to the output VCF"}),
                "header_lines": ("STRING", {"default": "", "description": "Inline VCF header lines to append"}),
                "set_id": ("STRING", {"default": "", "description": "Set variant IDs from a bcftools expression"}),
                "mark_sites": (
                    "STRING",
                    {"default": "", "description": "Flag sites present or absent from the annotation file"},
                ),
                "min_overlap": ("STRING", {"default": "", "description": "Minimum overlap for annotation intersections"}),
                "rename_chrs": ("TSV", {"description": "Map old chromosome names to new names"}),
                "remove": (
                    "STRING",
                    {"default": "", "description": "Annotations to remove, such as INFO, FORMAT, or INFO/TAG"},
                ),
                "rename_annots": ("TSV", {"description": "Rename FILTER, INFO, or FORMAT annotations"}),
                "collapse": (
                    "STRING",
                    {"default": "", "options": ["", "snps", "indels", "both", "some", "any", "none", "id"]},
                ),
                "regions": ("STRING", {"default": "", "description": "Restrict to regions"}),
                "regions_overlap": (
                    "STRING",
                    {
                        "default": "",
                        "options": ["", "0", "1", "2"],
                        "option_labels": {"": "As 1 (default of BCFtools)", **REGION_OVERLAPS},
                        "description": f"Which records count as inside the regions. {WHICH_OVERLAP}",
                    },
                ),
                "targets": (
                    "STRING",
                    {"default": "", "description": "Not available in bcftools annotate 1.24; use regions", "advanced": True},
                ),
                "targets_overlap": (
                    "STRING",
                    {
                        "default": "",
                        "options": ["", "0", "1", "2"],
                        "description": "Not available in bcftools annotate 1.24; use regions_overlap",
                        "advanced": True,
                    },
                ),
                "samples": ("STRING", {"default": "", "description": "Comma-separated samples to include or exclude"}),
                "invert_samples": ("BOOLEAN", {"default": False, "description": "Exclude the samples listed in samples"}),
                "samples_file": ("TSV", {"description": "File of samples to include or exclude"}),
                "invert_samples_file": (
                    "BOOLEAN",
                    {"default": False, "description": "Exclude samples listed in samples_file"},
                ),
                "include": ("STRING", {"default": "", "description": "Include-expression filter"}),
                "exclude": ("STRING", {"default": "", "description": "Exclude-expression filter"}),
                "output_type": (
                    "STRING",
                    {"default": "z", "options": cls.OUTPUT_TYPES, "description": "BCFtools output type"},
                ),
                "threads": ("INT", {"default": 4, "min": 1, "max": 128, "display": "slider"}),
                "vcf": ("VCF_GZ", {"description": "Compatibility alias for input_file", "advanced": True}),
                "annotation_columns": (
                    "STRING",
                    {"default": "", "description": "Compatibility alias for columns", "advanced": True},
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }
