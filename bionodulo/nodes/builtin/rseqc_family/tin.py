"""RSeQC transcript-integrity node pinned to the 5.0.3 sdist."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bionodulo.core.older_inputs import OlderInput

from .adapter import RSeQCCommandNode


class RSeQCTINNode(RSeQCCommandNode):
    """Calculate per-transcript TIN files for one or more indexed BAMs."""

    NODE_ID = "rseqc_tin"
    DISPLAY_NAME = "RSeQC Transcript Integrity Number"
    DESCRIPTION = "Calculate transcript integrity numbers from sorted and indexed BAM alignments."
    SEARCH_ALIASES = [
        "BioNodulo builtin",
        "RSeQC",
        "tin.py",
        "TIN",
        "Transcript Integrity Number",
        "RNA integrity",
        "RNA degradation",
        "RNA-seq QC",
    ]
    RETURN_TYPES = ("DIRECTORY",)
    RETURN_NAMES = ("tin_results",)
    REQUIRED_EXECUTABLES = ["tin.py"]
    UPSTREAM_SCRIPT = "scripts/tin.py"
    UPSTREAM_SOURCE = "scripts/tin.py"
    UPSTREAM_OUTPUT_SOURCE = "scripts/tin.py:main"
    DOCUMENTATION_URL = "https://rseqc.sourceforge.net/#tin-py"
    CITATION_DOIS = ["10.1186/s12859-016-0922-z", "10.1093/bioinformatics/bts356"]
    CITATION_URLS = [
        "https://doi.org/10.1186/s12859-016-0922-z",
        "https://doi.org/10.1093/bioinformatics/bts356",
    ]
    CITATION_TEXT = "Measure transcript integrity using RNA-seq data; RSeQC: quality control of RNA-seq experiments."
    RUN_IN_NODE_OUTPUT_DIR = True
    REQUIRED_PATH_LIST_INPUTS = ("input", "bam_indexes")
    REQUIRED_PATH_INPUTS = ("refgene",)
    OLDER_INPUTS = {
        "inputs": OlderInput("input", ("BAM_LIST", {"default": None, "multiple": True})),
        "minCov": OlderInput("min_cov", ("INT", {"default": None})),
        "samplesize": OlderInput("sample_size", ("INT", {"default": None})),
        "subtractbackground": OlderInput("subtract_background", ("BOOLEAN", {"default": None})),
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input": (
                    "BAM_LIST",
                    {
                        "multiple": True,
                        "description": "Sorted and indexed BAM alignment files",
                    },
                ),
                "bam_indexes": (
                    "FILE_LIST",
                    {
                        "multiple": True,
                        "description": "One exact colocated <bam>.bai index per BAM",
                    },
                ),
                "refgene": (
                    "BED",
                    {"description": "Standard 12-column BED gene model"},
                ),
            },
            "optional": {
                "min_cov": (
                    "INT",
                    {
                        "default": 10,
                        "min": 1,
                        "description": "Minimum reads mapped to a transcript",
                    },
                ),
                "sample_size": (
                    "INT",
                    {
                        "default": 100,
                        "min": 1,
                        "description": "Equal-spaced mRNA positions sampled per transcript",
                    },
                ),
                "subtract_background": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "description": "Subtract intronic background noise",
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_dir = Path(output_dir) / cls.NODE_ID
        node_dir.mkdir(parents=True, exist_ok=True)
        return [node_dir]

    @classmethod
    def _options(cls, inputs: dict[str, Any]) -> dict[str, Any]:
        defaults = {"min_cov": 10, "sample_size": 100, "subtract_background": False}
        return {name: default if inputs.get(name) is None else inputs[name] for name, default in defaults.items()}

    @staticmethod
    def _source_output_names(bams: list[str]) -> list[str]:
        names: list[str] = []
        for bam in bams:
            prefix = Path(bam).name.replace("bam", "")
            names.extend([f"{prefix}summary.txt", f"{prefix}tin.xls"])
        return names

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation

        bams = cls.path_list(inputs.get("input"))
        indexes = cls.path_list(inputs.get("bam_indexes"))
        if len(bams) != len(indexes):
            return "Input 'bam_indexes' must contain one exact index for each BAM in 'input'"
        for bam in bams:
            if not bam.lower().endswith(".bam"):
                return f"Input 'input' contains a non-BAM path: {bam}"
            if "," in bam:
                return "Input 'input' BAM paths cannot contain commas"
        output_names = cls._source_output_names(bams)
        if len(output_names) != len(set(output_names)):
            return "Input 'input' BAM basenames must be unique because tin.py writes basename-derived outputs"
        validation = cls.validate_bam_indexes(
            inputs,
            bams_key="input",
            indexes_key="bam_indexes",
        )
        if validation is not True:
            return validation

        options = cls._options(inputs)
        validation = cls.validate_int(options["min_cov"], "min_cov", minimum=1)
        if validation is not True:
            return validation
        validation = cls.validate_int(options["sample_size"], "sample_size", minimum=1)
        if validation is not True:
            return validation
        if not isinstance(options["subtract_background"], bool):
            return "Input 'subtract_background' must be a boolean"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        validation = cls.VALIDATE_INPUTS(inputs)
        if validation is not True:
            raise ValueError(str(validation))
        options = cls._options(inputs)
        command = [
            "tin.py",
            "-i",
            ",".join(cls.path_list(inputs["input"])),
            "-r",
            cls.path_value(inputs["refgene"]),
            "-c",
            str(options["min_cov"]),
            "-n",
            str(options["sample_size"]),
        ]
        if options["subtract_background"]:
            command.append("-s")
        return command

    async def run(self, **kwargs: Any) -> tuple[str]:
        result = await super().run(**kwargs)
        output_dir = Path(result[0])
        bams = self.path_list(kwargs["input"])
        missing = [name for name in self.__class__._source_output_names(bams) if not (output_dir / name).is_file()]
        if missing:
            raise RuntimeError(f"tin.py did not create expected output(s): {', '.join(missing)}")
        return result
