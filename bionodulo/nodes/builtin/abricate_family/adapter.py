"""Shared ABRicate contracts for final owners."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.nodes.builtin._wrapped_tool_utils import *
from bionodulo.nodes.builtin._assembly_typing_contracts import (
    TOOLS_IUC_GIT_COMMIT,
    ToolsIUCCommandContract,
)


class ABRicateContractNode(ToolsIUCCommandContract):
    GIT_COMMIT = TOOLS_IUC_GIT_COMMIT
    SOURCE_URL = f"https://github.com/galaxyproject/tools-iuc/tree/{TOOLS_IUC_GIT_COMMIT}/tools/abricate"
    GALAXY_WRAPPER_SOURCE_URL = SOURCE_URL
    GALAXY_WRAPPER_VERSION = "1.4.0"
    PACKAGE_CONSTRAINT = "abricate==1.4.0"


class _ABRicateContract(ABRicateContractNode):
    """Mass screen contigs for antimicrobial resistance and virulence genes with ABRicate."""

    LEGACY_NODE_ID = "abricate"
    DISPLAY_NAME = "ABRicate"
    REQUIRED_CONDA_PACKAGES = ["abricate"]
    CATEGORY = "annotation"
    DESCRIPTION = "Mass screen contigs for antimicrobial resistance and virulence genes with ABRicate."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "ABRicate",
        "abricate",
        "antimicrobial resistance",
        "AMR genes",
        "virulence genes",
        "ResFinder",
        "CARD",
        "PlasmidFinder",
        "VFDB",
    ]
    RETURN_TYPES = ("TSV",)
    RETURN_NAMES = ("report",)
    REQUIRED_EXECUTABLES = ["abricate"]
    DOCUMENTATION_URL = ABRICATE_CITATION_URL
    CITATION_DOIS: list[str] = []
    CITATION_URLS = [ABRICATE_CITATION_URL]
    CITATION_TEXT = ABRICATE_CITATION_TEXT
    VERSION = "1.4.0"
    SHELL = True

    DATABASES = [
        "argannot",
        "card",
        "ecoh",
        "ncbi",
        "resfinder",
        "plasmidfinder",
        "vfdb",
        "megares",
        "ecoli_vf",
        "upec_expec_vf",
        "bacmet2",
        "victors",
    ]

    @classmethod
    def _output_path(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/report.tsv"

    @classmethod
    def _percent_range(cls, inputs: dict[str, Any], name: str, default: float) -> bool | str:
        try:
            value = float(inputs.get(name, default))
        except (TypeError, ValueError):
            return f"{name} must be a number"
        if value < 0 or value > 100:
            return f"{name} must be between 0 and 100"
        return True

    @classmethod
    def _format_number(cls, value: Any, default: float) -> str:
        parsed = float(value if value not in (None, "") else default)
        return str(int(parsed)) if parsed.is_integer() else str(parsed)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        sample_name = _safe_element_identifier(str(inputs.get("file_input", "")))
        cmd = ["abricate", sample_name]
        if inputs.get("no_header"):
            cmd.append("--noheader")
        cmd.append(f"--minid={cls._format_number(inputs.get('min_dna_id'), 80)}")
        cmd.append(f"--mincov={cls._format_number(inputs.get('min_cov'), 80)}")
        cmd.append(f"--db={str(inputs.get('db', 'ncbi') or 'ncbi')}")
        return (
            f"ln -sf {shlex.quote(str(inputs.get('file_input', '')))} {shlex.quote(sample_name)} && "
            f"{_shell_join(cmd)} > {shlex.quote(cls._output_path(inputs))}"
        )

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "report.tsv"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("file_input", "")).strip():
            return "file_input is required"
        db = str(inputs.get("db", "ncbi") or "ncbi")
        if db not in cls.DATABASES:
            return f"db must be one of: {', '.join(cls.DATABASES)}"
        for name in ["min_dna_id", "min_cov"]:
            result = cls._percent_range(inputs, name, 80)
            if result is not True:
                return result
        min_dna_id = inputs.get("min_dna_id")
        if min_dna_id is not None and str(min_dna_id) != "" and float(min_dna_id) == 0:
            return "min_dna_id must be above 0; ABRicate does not run with a minimum identity of 0"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "file_input": (
                    "FILE",
                    {"description": "FASTA, GenBank, or EMBL contigs to screen for AMR and virulence genes"},
                ),
            },
            "optional": {
                "db": (
                    "STRING",
                    {
                        "default": "ncbi",
                        "options": cls.DATABASES,
                        "description": "ABRicate AMR, plasmid, or virulence database to search",
                    },
                ),
                "no_header": (
                    "BOOLEAN",
                    {"default": False, "description": "Suppress the ABRicate tabular header"},
                ),
                "min_dna_id": (
                    "FLOAT",
                    {"default": 80, "min": 0, "max": 100, "description": "Minimum nucleotide percent identity, above 0"},
                ),
                "min_cov": (
                    "FLOAT",
                    {"default": 80, "min": 0, "max": 100, "description": "Minimum gene percent coverage"},
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

class _ABRicateListContract(ABRicateContractNode):
    """List ABRicate databases available in the local installation."""

    LEGACY_NODE_ID = "abricate_list"
    DISPLAY_NAME = "ABRicate List"
    REQUIRED_CONDA_PACKAGES = ["abricate"]
    CATEGORY = "annotation"
    DESCRIPTION = "List ABRicate databases available in the local installation."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "ABRicate",
        "abricate",
        "ABRicate databases",
        "abricate --list",
        "AMR database list",
        "ResFinder database",
    ]
    RETURN_TYPES = ("TXT",)
    RETURN_NAMES = ("report",)
    REQUIRED_EXECUTABLES = ["abricate"]
    DOCUMENTATION_URL = ABRICATE_CITATION_URL
    CITATION_DOIS: list[str] = []
    CITATION_URLS = [ABRICATE_CITATION_URL]
    CITATION_TEXT = ABRICATE_CITATION_TEXT
    VERSION = "1.4.0"
    SHELL = True

    @classmethod
    def _output_path(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/databases.txt"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        return f"abricate --list > {shlex.quote(cls._output_path(inputs))}"

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "databases.txt"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {},
            "optional": {},
            "hidden": {"output": ("STRING", {})},
        }

class _ABRicateSummaryContract(ABRicateContractNode):
    """Combine ABRicate reports into a gene presence and coverage matrix."""

    LEGACY_NODE_ID = "abricate_summary"
    DISPLAY_NAME = "ABRicate Summary"
    REQUIRED_CONDA_PACKAGES = ["abricate"]
    CATEGORY = "annotation"
    DESCRIPTION = "Combine ABRicate reports into a gene presence and coverage matrix."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "ABRicate",
        "abricate",
        "ABRicate Summary",
        "presence absence matrix",
        "gene coverage matrix",
        "abricate --summary",
        "AMR report summary",
    ]
    RETURN_TYPES = ("TSV",)
    RETURN_NAMES = ("summary",)
    REQUIRED_EXECUTABLES = ["abricate"]
    DOCUMENTATION_URL = ABRICATE_CITATION_URL
    CITATION_DOIS: list[str] = []
    CITATION_URLS = [ABRICATE_CITATION_URL]
    CITATION_TEXT = ABRICATE_CITATION_TEXT
    VERSION = "1.4.0"
    SHELL = True

    @classmethod
    def _output_path(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/summary.tsv"

    @classmethod
    def _reports_dir(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/reports"

    @classmethod
    def _reports(cls, inputs: dict[str, Any]) -> list[str]:
        return _as_list(inputs.get("abricate_reports"))

    @classmethod
    def _labels(cls, inputs: dict[str, Any], reports: list[str]) -> list[str]:
        labels = _as_list(inputs.get("abricate_report_labels"))
        if len(labels) != len(reports):
            return cls._distinct([_safe_element_identifier(report) for report in reports])
        return labels

    @classmethod
    def _distinct(cls, names: list[str]) -> list[str]:
        """The names with a number behind each one that came before: report.tsv, report_2.tsv."""
        distinct: list[str] = []
        for name in names:
            candidate, number = name, 2
            while candidate in distinct or (candidate != name and candidate in names):
                candidate = f"{Path(name).stem}_{number}{Path(name).suffix}"
                number += 1
            distinct.append(candidate)
        return distinct

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        reports = cls._reports(inputs)
        labels = cls._labels(inputs, reports)
        reports_dir = cls._reports_dir(inputs)
        commands = [f"mkdir -p {shlex.quote(reports_dir)}"]
        link_names = [_safe_element_identifier(label) for label in labels]
        for report, link_name in zip(reports, link_names):
            commands.append(
                f"ln -sf {shlex.quote(report)} {shlex.quote(f'{reports_dir}/{link_name}')}"
            )
        commands.append(
            f"cd {shlex.quote(reports_dir)} && {_shell_join(['abricate', '--summary', *link_names])} "
            f"> {shlex.quote(cls._output_path(inputs))}"
        )
        return " && ".join(commands)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "summary.tsv"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        reports = cls._reports(inputs)
        if not reports:
            return "at least one ABRicate report is required"
        labels = _as_list(inputs.get("abricate_report_labels"))
        if labels and len(labels) != len(reports):
            return "abricate_report_labels must match the number of reports"
        names = [_safe_element_identifier(label) for label in labels]
        repeated = next((name for name in names if names.count(name) > 1), None)
        if repeated is not None:
            return f"abricate_report_labels must differ from each other; {repeated} stands for more than one report"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "abricate_reports": (
                    "TSV_LIST",
                    {"multiple": True, "description": "ABRicate tabular reports to combine with abricate --summary"},
                ),
            },
            "optional": {
                "abricate_report_labels": (
                    "STRING_LIST",
                    {
                        "default": [],
                        "multiple": True,
                        "description": (
                            "Optional sample labels matching the report order; defaults to input filenames, "
                            "with a number behind a name that repeats (report.tsv, report_2.tsv)"
                        ),
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }
