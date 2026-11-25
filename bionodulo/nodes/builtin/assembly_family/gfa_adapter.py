"""Shared GFA conversion contract for its final owner."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.core.paths import helper_script
from bionodulo.nodes.builtin._wrapped_tool_utils import *
from bionodulo.nodes.builtin._assembly_typing_contracts import (
    TOOLS_IUC_GIT_COMMIT,
    ToolsIUCCommandContract,
)
from bionodulo.nodes.command_node import NodeConfigError


class GFAContractNode(ToolsIUCCommandContract):
    GIT_COMMIT = TOOLS_IUC_GIT_COMMIT
    SOURCE_URL = (
        f"https://github.com/galaxyproject/tools-iuc/tree/{TOOLS_IUC_GIT_COMMIT}/tools/gfa_to_fa"
    )
    GALAXY_WRAPPER_SOURCE_URL = SOURCE_URL
    GALAXY_WRAPPER_VERSION = "0.1.2"
    PACKAGE_CONSTRAINT = "python wrapper gfa_to_fa==0.1.2"


class _GfaToFaContract(GFAContractNode):
    """Convert GFA segment records to FASTA with Galaxy's helper script."""

    LEGACY_NODE_ID = "gfa_to_fa"
    DISPLAY_NAME = "GFA to FASTA"
    REQUIRED_CONDA_PACKAGES = ["python"]
    CATEGORY = "assembly"
    DESCRIPTION = "Convert Graphical Fragment Assembly files to FASTA format."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "gfa_to_fa",
        "GFA to FASTA",
        "Graphical Fragment Assembly",
        "assembly graph conversion",
        "GFA v1",
        "FASTA conversion",
    ]
    RETURN_TYPES = ("FASTA",)
    RETURN_NAMES = ("out_fa",)
    REQUIRED_EXECUTABLES = ["python"]
    DOCUMENTATION_URL = GFA_TO_FA_CITATION_URL
    CITATION_DOIS: list[str] = []
    CITATION_URLS = [GFA_TO_FA_CITATION_URL]
    CITATION_TEXT = GFA_TO_FA_CITATION_TEXT
    VERSION = "0.1.2"
    SHELL = True

    @classmethod
    def _output_path(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/out.fa"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        script = helper_script(
            cls.NODE_ID,
            "gfa_to_fa.py",
            given=inputs.get("script_path"),
            input_name="script_path",
            output=inputs.get("output"),
            error=NodeConfigError,
        )
        cmd = [
            "cat",
            str(inputs.get("in_gfa", "")),
            "|",
            "python",
            str(script),
            ">",
            cls._output_path(inputs),
        ]
        return _shell_join(cmd)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "out.fa"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("in_gfa", "")).strip():
            return "in_gfa is required"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "in_gfa": ("GFA", {"description": "Input GFA file"}),
            },
            "optional": {
                "script_path": (
                    "FILE",
                    {
                        "default": "gfa_to_fa.py",
                        "advanced": True,
                        "description": "Path to the Galaxy gfa_to_fa helper script",
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }
