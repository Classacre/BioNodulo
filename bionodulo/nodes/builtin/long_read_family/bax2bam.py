"""Focused bax2bam node contracts."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.nodes.builtin._wrapped_tool_utils import *

from bionodulo.nodes.builtin.wrapped_core_data_family.evidence import pin_contract

class Bax2BamNode(CommandNode):
    """Convert legacy PacBio bax.h5 basecall files to BAM."""

    NODE_ID = "bax2bam"
    DISPLAY_NAME = "bax2bam"
    REQUIRED_CONDA_PACKAGES = ["bax2bam"]
    CATEGORY = "conversion"
    DESCRIPTION = "Convert PacBio basecall format bax.h5 files into BAM."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "bax2bam",
        "PacBio",
        "bax.h5",
        "basecall format",
        "BAM basecall",
        "subreads",
        "hqregion",
        "polymerase read",
        "scraps BAM",
        "pulse features",
        "Pacific Biosciences",
    ]
    RETURN_TYPES = ("BAM", "BAM", "BAM", "BAM", "BAM")
    RETURN_NAMES = (
        "output_scrap",
        "output_subread",
        "output_hqregion",
        "output_lqregion",
        "output_polymeraseread",
    )
    REQUIRED_EXECUTABLES = ["bax2bam"]
    DOCUMENTATION_URL = BAX2BAM_CITATION_URL
    CITATION_DOIS: list[str] = []
    CITATION_URLS = [BAX2BAM_CITATION_URL]
    CITATION_TEXT = BAX2BAM_CITATION_TEXT
    VERSION = "0.0.11+galaxy0"
    CACHE_VERSION = "0.0.11+galaxy0-ports"
    SHELL = True

    READTYPE_OPTIONS = ["--hqregion", "--polymeraseread", "--subread"]
    PULSEFEATURE_OPTIONS = [
        "DeletionQV",
        "DeletionTag",
        "InsertionQV",
        "IPD",
        "MergeQV",
        "PulseWidth",
        "SubstitutionQV",
        "SubstitutionTag",
    ]
    DEFAULT_PULSEFEATURES = [
        "DeletionQV",
        "DeletionTag",
        "InsertionQV",
        "IPD",
        "MergeQV",
        "PulseWidth",
        "SubstitutionQV",
    ]

    @classmethod
    def _readtype(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("readtype", "--subread") or "--subread")

    @classmethod
    def _pulsefeatures(cls, inputs: dict[str, Any]) -> list[str]:
        selected = inputs.get("pulsefeatures", cls.DEFAULT_PULSEFEATURES)
        return [name.strip() for value in _as_list(selected) for name in value.split(",") if name.strip()]

    @classmethod
    def _output_prefix(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/output"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        cmd = ["bax2bam"]
        cmd.extend(_as_list(inputs.get("files")))
        cmd.extend(["-o", cls._output_prefix(inputs), cls._readtype(inputs)])
        pulsefeatures = cls._pulsefeatures(inputs)
        if pulsefeatures:
            cmd.append(f"--pulsefeatures={','.join(pulsefeatures)}")
        if inputs.get("losslessframes"):
            cmd.append("--losslessframes")
        if inputs.get("internal"):
            cmd.append("--internal")
        return _shell_join(cmd)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        match cls._readtype(inputs):
            case "--hqregion":
                return [out / "output.hqregions.bam", out / "output.lqregions.bam"]
            case "--polymeraseread":
                return [out / "output.polymerase.bam"]
            case _:
                return [out / "output.scraps.bam", out / "output.subreads.bam"]

    @classmethod
    def MAP_PLANNED_OUTPUTS(cls, planned_paths: list[Path]) -> dict[str, Path]:
        # Each read type writes its own files, so a file goes to its port by name, not by place.
        ports = {
            "output.scraps.bam": "output_scrap",
            "output.subreads.bam": "output_subread",
            "output.hqregions.bam": "output_hqregion",
            "output.lqregions.bam": "output_lqregion",
            "output.polymerase.bam": "output_polymeraseread",
        }
        return {ports[Path(path).name]: Path(path) for path in planned_paths}

    async def run(self, **kwargs: Any) -> Any:
        planned = [Path(path) for path in await super().run(**kwargs)]
        return {"outputs": {name: str(path) for name, path in self.__class__.MAP_PLANNED_OUTPUTS(planned).items()}}

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not _as_list(inputs.get("files")):
            return "files is required"
        if cls._readtype(inputs) not in cls.READTYPE_OPTIONS:
            return f"readtype must be one of: {', '.join(cls.READTYPE_OPTIONS)}"
        unknown = [name for name in cls._pulsefeatures(inputs) if name not in cls.PULSEFEATURE_OPTIONS]
        if unknown:
            return (
                f"pulsefeatures has no '{unknown[0]}': write names from "
                f"{', '.join(cls.PULSEFEATURE_OPTIONS)}, separated by commas"
            )
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "files": (
                    "FILE",
                    {"multiple": True, "description": "PacBio bax.h5 files from the same movie"},
                ),
            },
            "optional": {
                "readtype": (
                    "STRING",
                    {
                        "default": "--subread",
                        "options": cls.READTYPE_OPTIONS,
                        "description": "Output read type to produce",
                    },
                ),
                "pulsefeatures": (
                    "STRING",
                    {
                        "default": ",".join(cls.DEFAULT_PULSEFEATURES),
                        "description": (
                            "Pulse features to keep in the output BAM, separated by commas: "
                            f"{', '.join(cls.PULSEFEATURE_OPTIONS)}. Empty leaves the choice to bax2bam"
                        ),
                    },
                ),
                "losslessframes": (
                    "BOOLEAN",
                    {"default": False, "description": "Store full 16-bit IPD and PulseWidth data"},
                ),
                "internal": (
                    "BOOLEAN",
                    {"default": False, "description": "Include non-sequencing ZMWs in the scraps BAM when applicable"},
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

pin_contract(Bax2BamNode)

__all__ = ['Bax2BamNode']
