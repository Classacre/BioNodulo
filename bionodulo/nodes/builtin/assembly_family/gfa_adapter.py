"""Shared GFA conversion contract for its final owner."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.core.paths import python_code_start
from bionodulo.nodes.builtin._wrapped_tool_utils import *
from bionodulo.nodes.builtin._assembly_typing_contracts import (
    TOOLS_IUC_GIT_COMMIT,
    ToolsIUCCommandContract,
)
from bionodulo.nodes.graph_files import readable_graph


# The converter of the Galaxy wrapper: the name of every S line and its sequence,
# which in GFA 2 stands behind its length.
GFA_TO_FASTA_CODE = """\
import sys
for line in sys.stdin:
    if line.startswith("S"):
        l, h, s, *more = line.strip().split("\\t")
        print(">" + h)
        print(more[0] if s.isdigit() else s)
"""


class GFAContractNode(ToolsIUCCommandContract):
    GIT_COMMIT = TOOLS_IUC_GIT_COMMIT
    SOURCE_URL = (
        f"https://github.com/galaxyproject/tools-iuc/tree/{TOOLS_IUC_GIT_COMMIT}/tools/gfa_to_fa"
    )
    GALAXY_WRAPPER_SOURCE_URL = SOURCE_URL
    GALAXY_WRAPPER_VERSION = "0.1.2"
    PACKAGE_CONSTRAINT = "python wrapper gfa_to_fa==0.1.2"


class _GfaToFaContract(GFAContractNode):
    """Convert GFA segment records to FASTA."""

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
    CACHE_VERSION = "0.1.2-unpacks"
    SHELL = True

    @classmethod
    def _output_path(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/out.fa"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        # Read packed, the lines hold no S, and the step would end well with an empty FASTA file.
        graph = readable_graph(inputs.get("in_gfa", ""), _out(inputs))
        cmd = [
            *graph.shell_start,
            "cat",
            graph.path,
            "|",
            *python_code_start(GFA_TO_FASTA_CODE),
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
                "in_gfa": ("GFA", {"description": "Input GFA file, plain or packed with gzip"}),
            },
            "optional": {
                "script_path": (
                    "FILE",
                    {
                        "default": "gfa_to_fa.py",
                        "advanced": True,
                        "description": "Has no effect: the conversion is built in, as in the Galaxy wrapper, which has no script file",
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }
