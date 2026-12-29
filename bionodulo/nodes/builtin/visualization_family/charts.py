"""Focused charts node contracts."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.core.paths import helper_script
from bionodulo.nodes.builtin._wrapped_tool_utils import *
from bionodulo.nodes.command_node import NodeConfigError

from bionodulo.nodes.builtin.wrapped_core_data_family.evidence import pin_contract

class ChartsNode(CommandNode):
    """Generate tabular chart data with Galaxy Charts R modules."""

    NODE_ID = "charts"
    DISPLAY_NAME = "Charts"
    REQUIRED_CONDA_PACKAGES = ["r-getopt", "r-matrix"]
    ENVIRONMENT = {"type": "pixi", "name": "charts"}
    CATEGORY = "visualization"
    DESCRIPTION = "Generate tabular chart data from tabular inputs with Galaxy Charts R modules."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Charts",
        "charts",
        "Chart Utilities",
        "boxplot",
        "heatmap",
        "histogram",
        "histogramdiscrete",
        "R chart modules",
        "tabular visualization",
    ]
    RETURN_TYPES = ("TSV",)
    RETURN_NAMES = ("output",)
    REQUIRED_EXECUTABLES = ["Rscript"]
    DOCUMENTATION_URL = CHARTS_CITATION_URL
    CITATION_URLS = [CHARTS_CITATION_URL]
    CITATION_TEXT = CHARTS_CITATION_TEXT
    VERSION = "1.0.1"
    SHELL = True

    MODULES = ["boxplot", "heatmap", "histogram", "histogramdiscrete"]

    @classmethod
    def _column_keys(cls, inputs: dict[str, Any]) -> list[str]:
        """The names charts.r finds in ``columns``: the entries of the form key: column."""
        keys: dict[str, None] = {}
        for entry in re.sub(r"\s", "", str(inputs.get("columns", "") or "")).split(","):
            pair = entry.split(":")
            if pair[-1] == "":
                pair.pop()
            if len(pair) == 2:
                keys[pair[0]] = None
        return list(keys)

    @classmethod
    def _module(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("module", "boxplot") or "boxplot")

    @classmethod
    def _script(cls, inputs: dict[str, Any]) -> str:
        script = helper_script(
            cls.NODE_ID,
            "charts.r",
            given=inputs.get("charts_script"),
            input_name="charts_script",
            output=inputs.get("output"),
            error=NodeConfigError,
        )
        return str(script)

    @classmethod
    def _workdir(cls, inputs: dict[str, Any]) -> str:
        """The folder charts.r reads its modules from, ending in a slash as charts.r joins it to the name."""
        folder = str(inputs.get("charts_workdir", "") or "")
        if folder in {"", "./"}:
            folder = Path(cls._script(inputs)).parent.as_posix()
        return folder if folder.endswith("/") else f"{folder}/"

    @classmethod
    def _output_path(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/output.tsv"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        out = _out(inputs)
        cmd = [
            "Rscript",
            cls._script(inputs),
            "-w",
            cls._workdir(inputs),
            "-m",
            cls._module(inputs),
            "-i",
            str(inputs.get("input", "")),
            "-c",
            str(inputs.get("columns", "")),
            "-s",
            str(inputs.get("settings", "")),
            "-o",
            cls._output_path(inputs),
        ]
        return f"{_shell_join(['mkdir', '-p', out])} && cd {shlex.quote(out)} && {_shell_join(cmd)}"

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "output.tsv"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("input", "")).strip():
            return "input is required"
        if cls._module(inputs) not in cls.MODULES:
            return f"module must be one of: {', '.join(cls.MODULES)}"
        keys = cls._column_keys(inputs)
        columns = str(inputs.get("columns", "") or "")
        if not keys:
            return f"columns '{columns}' names no column: write pairs such as key1: 2, key2: 3"
        if cls._module(inputs) == "heatmap" and len(keys) % 3:
            return (
                f"columns '{columns}' names {len(keys)} columns: heatmap takes them in groups of three "
                "(row labels, column labels, values)"
            )
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input": ("TSV", {"description": "Input tabular dataset"}),
            },
            "optional": {
                "module": ("STRING", {"default": "boxplot", "options": cls.MODULES}),
                "columns": (
                    "STRING",
                    {
                        "default": "",
                        "description": (
                            "Columns to use, such as key1: 2, key2: 3 (counting from 1). Heatmap takes them in "
                            "groups of three: row labels, column labels, values"
                        ),
                    },
                ),
                "settings": (
                    "STRING",
                    {
                        "default": "",
                        "description": (
                            "No effect on the chart: none of the four modules reads it; it is only copied into "
                            "the header of the result"
                        ),
                    },
                ),
                "charts_script": ("FILE", {"default": "charts.r", "advanced": True}),
                "charts_workdir": (
                    "STRING",
                    {
                        "default": "./",
                        "advanced": True,
                        "description": "Folder of the R modules; ./ means the folder of charts.r",
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

pin_contract(ChartsNode)

__all__ = ['ChartsNode']
