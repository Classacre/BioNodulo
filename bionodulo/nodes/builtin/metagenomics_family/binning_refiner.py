"""Focused binning refiner node contracts."""
# ruff: noqa: F403,F405
from __future__ import annotations

import re

from bionodulo.nodes.builtin._wrapped_tool_utils import *

from bionodulo.nodes.builtin._variant_assembly_contracts import pin_contract

class BinningRefinerNode(CommandNode):
    """Improve metagenome bins by combining outputs from multiple binning programs."""

    NODE_ID = "bin_refiner"
    DISPLAY_NAME = "Binning refiner"
    REQUIRED_CONDA_PACKAGES = ["binning_refiner"]
    CATEGORY = "metagenomics"
    DESCRIPTION = "Refine metagenome bins from the FASTA bin sets of two or more binning tools and report refined-bin membership and source lengths."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Binning refiner",
        "Binning_refiner",
        "Binning refiner metagenome bins",
        "bin_refiner",
        "genome bins",
        "metagenome bin refinement",
        "contamination reduction",
        "refined bins",
    ]
    RETURN_TYPES = ("DIRECTORY", "TSV", "TSV")
    RETURN_NAMES = ("refined_bins", "refined_contigs", "sources_and_length")
    REQUIRED_EXECUTABLES = ["Binning_refiner"]
    DOCUMENTATION_URL = "https://github.com/songweizhi/Binning_refiner"
    CITATION_DOIS = ["10.1093/bioinformatics/btx086"]
    CITATION_URLS = [f"{DOI_URL}10.1093/bioinformatics/btx086"]
    CITATION_TEXT = "Binning_refiner improves genome bins through the combination of different binning programs."
    VERSION = "1.4.3"
    SHELL = True
    RUN_IN_NODE_OUTPUT_DIR = True
    BIN_SETS = ("input_bins", "input_bins_2", "input_bins_3", "input_bins_4")

    @classmethod
    def _bin_sets(cls, inputs: dict[str, Any]) -> list[list[str]]:
        first = _as_list(inputs.get("input_bins", inputs.get("bins")))
        return [bins for bins in (first, *(_as_list(inputs.get(name)) for name in cls.BIN_SETS[1:])) if bins]

    @classmethod
    def _element_identifiers(cls, inputs: dict[str, Any], input_bins: list[str]) -> list[str]:
        identifiers = _as_list(inputs.get("element_identifiers", inputs.get("identifiers")))
        return [
            _safe_identifier(identifiers[index]) if index < len(identifiers) and identifiers[index] else _safe_name(input_bin)
            for index, input_bin in enumerate(input_bins)
        ]

    @classmethod
    def _staged_bins(cls, inputs: dict[str, Any]) -> list[tuple[str, str]]:
        """Every bin with its place under the input folder: one folder per bin set, all bins named .fasta.

        Binning_refiner stops without an error when a folder holds two extensions, and it splits the names of
        joined bins at three underscores.
        """
        bin_sets = cls._bin_sets(inputs)
        identifiers = iter(cls._element_identifiers(inputs, [path for bins in bin_sets for path in bins]))
        staged: list[tuple[str, str]] = []
        for number, bins in enumerate(bin_sets, start=1):
            for path in bins:
                name = re.sub(r"(\.(fasta|fas|fna|fa))?(\.gz)?$", "", next(identifiers), count=1, flags=re.IGNORECASE)
                staged.append((path, f"bins_{number}/{re.sub('_{3,}', '__', name)}.fasta"))
        return staged

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        out = _out(inputs)
        input_dir = f"{out}/input_bin_dir"
        output_root = f"{out}/refined_Binning_refiner_outputs"
        exts = _as_list(inputs.get("input_exts", inputs.get("exts")))
        folders = [f"{input_dir}/bins_{number}" for number in range(1, len(cls._bin_sets(inputs)) + 1)]
        commands = [_shell_join(["mkdir", "-p", *folders])]
        for index, (input_bin, name) in enumerate(cls._staged_bins(inputs)):
            staged = f"{input_dir}/{name}"
            if input_bin.lower().endswith(".gz") or (index < len(exts) and exts[index].endswith("gz")):
                commands.append(f"gunzip -c {shlex.quote(input_bin)} > {shlex.quote(staged)}")
            else:
                commands.append(_shell_join(["ln", "-s", input_bin, staged]))
        commands.extend(
            [
                _shell_join(["Binning_refiner", "-i", input_dir, "-p", "refined", "-m", str(inputs.get("m", 512))]),
                _shell_join(["mv", f"{output_root}/refined_contigs.txt", f"{out}/refined_contigs.tsv"]),
                _shell_join(["mv", f"{output_root}/refined_sources_and_length.txt", f"{out}/sources_and_length.tsv"]),
            ]
        )
        return " && ".join(commands)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        refined_bins = out / "refined_Binning_refiner_outputs" / "refined_refined_bins"
        refined_bins.mkdir(parents=True, exist_ok=True)
        return [refined_bins, out / "refined_contigs.tsv", out / "sources_and_length.tsv"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_bins": (
                    "FASTA_LIST",
                    {
                        "multiple": True,
                        "description": "Bins (FASTA or FASTA.GZ) of the first binning tool",
                    },
                ),
            },
            "optional": {
                "input_bins_2": (
                    "FASTA_LIST",
                    {"multiple": True, "description": "Bins of the second binning tool, made from the same contigs"},
                ),
                "input_bins_3": (
                    "FASTA_LIST",
                    {"multiple": True, "description": "Bins of a third binning tool"},
                ),
                "input_bins_4": (
                    "FASTA_LIST",
                    {"multiple": True, "description": "Bins of a fourth binning tool"},
                ),
                "m": (
                    "INT",
                    {"default": 512, "min": 1, "description": "Minimum size in Kbp for a refined bin to be retained"},
                ),
                "element_identifiers": (
                    "STRING",
                    {"default": [], "multiple": True, "advanced": True, "description": "Optional names of the bins, in the order of the bin sets"},
                ),
                "input_exts": (
                    "STRING",
                    {"default": [], "multiple": True, "advanced": True, "description": "Optional file types of the bins, in the same order; one that ends in gz is unpacked"},
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        bin_sets = cls._bin_sets(inputs)
        if not bin_sets:
            return "at least one binned FASTA is required"
        if len(bin_sets) < 2:
            return (
                "Binning_refiner compares the bins of at least two binning tools: connect the bins of each tool "
                "to an input of its own (input_bins, input_bins_2, input_bins_3, input_bins_4)"
            )
        names: set[str] = set()
        for path, name in cls._staged_bins(inputs):
            if name in names:
                return f"two bins of one binning tool are both named {Path(name).name}: rename {path} or set element_identifiers"
            names.add(name)
        if int(inputs.get("m", 512)) < 1:
            return "minimum refined bin size must be >= 1 Kbp"
        return super().VALIDATE_INPUTS(inputs)

pin_contract(BinningRefinerNode)

__all__ = ['BinningRefinerNode']
