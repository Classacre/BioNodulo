"""Focused genbank gff node contracts."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.nodes.builtin._wrapped_tool_utils import *

from bionodulo.nodes.builtin.wrapped_core_data_family.evidence import pin_contract

class BpGenbank2Gff3Node(CommandNode):
    """Convert GenBank flat files to GFF3 with BioPerl."""

    NODE_ID = "bp_genbank2gff3"
    DISPLAY_NAME = "Genbank to GFF3"
    REQUIRED_CONDA_PACKAGES = ["perl-bioperl"]
    CATEGORY = "annotation"
    DESCRIPTION = "Convert GenBank flat files to GFF3 with BioPerl."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "bp_genbank2gff3",
        "Genbank to GFF3",
        "GenBank",
        "GFF3",
        "BioPerl",
        "Unflattener",
        "Sequence Ontology",
        "Bio::Tools::GFF",
    ]
    RETURN_TYPES = ("GFF3",)
    RETURN_NAMES = ("gff3",)
    REQUIRED_EXECUTABLES = ["bp_genbank2gff3"]
    DOCUMENTATION_URL = "https://bioperl.org/"
    CITATION_DOIS = [BP_GENBANK2GFF3_CITATION_DOI]
    CITATION_URLS = [f"{DOI_URL}{BP_GENBANK2GFF3_CITATION_DOI}"]
    CITATION_TEXT = BP_GENBANK2GFF3_CITATION_TEXT
    VERSION = "1.1"
    SHELL = True

    SOFILE_OPTIONS = ["__none__", "url", "file"]
    ERROR_THRESHOLDS = ["0", "1", "2", "3"]
    MODELS = ["--CDS", "--noCDS"]

    @classmethod
    def _sofile(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("sofile", "__none__") or "__none__")

    @classmethod
    def _ethresh(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("ethresh", "1") or "1")

    @classmethod
    def _model(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("model", "--CDS") or "--CDS")

    @classmethod
    def _typesource(cls, inputs: dict[str, Any]) -> str:
        value = inputs.get("typesource", "contig")
        if value is None:
            return "contig"
        return str(value)

    @classmethod
    def _output_path(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/gff3.gff3"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        cmd = ["bp_genbank2gff3"]
        if inputs.get("infer_subfeatures", True) is False:
            cmd.append("--noinfer")
        sofile = cls._sofile(inputs)
        if sofile == "url":
            cmd.extend(["--sofile", str(inputs.get("so_url", ""))])
        elif sofile == "file":
            cmd.extend(["--sofile", str(inputs.get("so_file", ""))])
        cmd.extend(
            [
                "--outdir",
                "-",
                "--ethresh",
                cls._ethresh(inputs),
                cls._model(inputs),
                "--typesource",
                cls._typesource(inputs),
                str(inputs.get("genbank", "")),
                ">",
                cls._output_path(inputs),
            ]
        )
        return _shell_join(cmd)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "gff3.gff3"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("genbank", "")).strip():
            return "genbank is required"
        sofile = cls._sofile(inputs)
        if sofile == "live":
            return (
                "sofile 'live' cannot be used: its download address is retired and the script writes its "
                "messages into the GFF3; use __none__, or file with a downloaded so.obo in so_file"
            )
        if sofile not in cls.SOFILE_OPTIONS:
            return f"sofile must be one of: {', '.join(cls.SOFILE_OPTIONS)}"
        if sofile == "url":
            so_url = str(inputs.get("so_url", "")).strip()
            if not so_url:
                return "so_url is required when sofile is url"
            if "://" in so_url:
                return (
                    f"bp_genbank2gff3 cannot download '{so_url}'; download the OBO file, "
                    "set sofile to file and connect it to so_file"
                )
        so_file = str(inputs.get("so_file", "") or "").strip()
        if sofile == "file" and not so_file:
            return "so_file is required when sofile is file"
        if sofile != "file" and so_file:
            return f"so_file is read only when sofile is file, not '{sofile}'; set sofile to file or remove so_file"
        ethresh = cls._ethresh(inputs)
        if ethresh not in cls.ERROR_THRESHOLDS:
            return f"ethresh must be one of: {', '.join(cls.ERROR_THRESHOLDS)}"
        model = cls._model(inputs)
        if model not in cls.MODELS:
            return f"model must be one of: {', '.join(cls.MODELS)}"
        if not cls._typesource(inputs).strip():
            return "typesource is required"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "genbank": ("FILE", {"description": "GenBank flat file to convert to GFF3"}),
            },
            "optional": {
                "infer_subfeatures": (
                    "BOOLEAN",
                    {"default": True, "description": "Infer exon and mRNA subfeatures"},
                ),
                "sofile": (
                    "STRING",
                    {
                        "default": "__none__",
                        "options": cls.SOFILE_OPTIONS,
                        "description": "Sequence Ontology source: none, or a local OBO file",
                    },
                ),
                "so_url": (
                    "STRING",
                    {
                        "default": "",
                        "description": "Path of a local OBO file when sofile is url; web addresses cannot be read",
                    },
                ),
                "so_file": (
                    "FILE",
                    {"default": "", "description": "Sequence Ontology OBO file when sofile is file"},
                ),
                "ethresh": (
                    "STRING",
                    {
                        "default": "1",
                        "options": cls.ERROR_THRESHOLDS,
                        "option_labels": {"0": "Strict", "1": "Medium", "2": "Loose", "3": "Errors ignored"},
                        "description": (
                            "How many faults in the GenBank file are let through when genes, transcripts and CDS are "
                            "put together. Look at the genes of the result when you need 2 or 3: they may be joined "
                            "wrongly"
                        ),
                    },
                ),
                "model": (
                    "STRING",
                    {"default": "--CDS", "options": cls.MODELS, "description": "GFF3 gene model"},
                ),
                "typesource": (
                    "STRING",
                    {"default": "contig", "description": "Sequence Ontology type for the landmark feature"},
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

pin_contract(BpGenbank2Gff3Node)

__all__ = ['BpGenbank2Gff3Node']
