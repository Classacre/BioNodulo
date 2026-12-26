"""R 4.5.3 Rscript front-end contract."""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any

from bionodulo.environments.constants import conda_packages_for_r
from bionodulo.nodes.command_node import CommandNode

from .adapter import R_DOCUMENTATION_URL, R_GIT_COMMIT, R_GIT_URL, R_VERSION, path_value


class RScriptNode(CommandNode):
    """Run one caller-provided R script with separately tokenized arguments."""

    NODE_ID = "r_script"
    DISPLAY_NAME = "R Script"
    CATEGORY = "r"
    DESCRIPTION = (
        "Execute an R script with Rscript --vanilla and expose its working directory. The script has the packages of R "
        "itself; name any other it loads under r_packages."
    )
    SEARCH_ALIASES = ["BioNodulo builtin", "R", "Rscript", "custom script"]
    FILES_IN_TEXT = {"args": "words"}
    RETURN_TYPES = ("DIRECTORY",)
    RETURN_NAMES = ("output_dir",)
    REQUIRED_EXECUTABLES = ["Rscript"]
    REQUIRED_CONDA_PACKAGES = ["r-base"]
    CONDA_PACKAGE_CONSTRAINTS = {"r-base": R_VERSION}
    REQUIRED_R_PACKAGES: list[str] = []
    # The workflow's environment is planned with what a person names here.
    R_PACKAGES_INPUT = "r_packages"
    VERSION = R_VERSION
    GIT_URL = R_GIT_URL
    GIT_COMMIT = R_GIT_COMMIT
    DOCUMENTATION_URL = R_DOCUMENTATION_URL
    UPSTREAM_SOURCE = "src/unix/Rscript.c; src/library/utils/man/Rscript.Rd"
    SHELL = False
    RUN_IN_NODE_OUTPUT_DIR = True
    EXIT_SEMANTICS = "The Rscript process exit status is preserved; any non-zero exit fails the node."

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {"script": ("FILE", {"description": "R source file passed as Rscript's file argument"})},
            "optional": {
                "args": (
                    "STRING",
                    {"default": "", "description": "Shell-style argument string passed after the script path"},
                ),
                # Without a default: one would be part of the cache key of every stored workflow.
                "r_packages": (
                    "STRING",
                    {
                        "description": (
                            "R packages the script loads, separated by commas, such as ampvis2, DESeq2, data.table. "
                            "The app installs them beside R 4.5.3 with the tools of the workflow. Write a Bioconductor "
                            "package the app does not know as bioconductor-name. Type them here: a linked value comes "
                            "after the installation. Left empty, the script has R's own packages and those of steps "
                            "that share its environment (DESeq2, ggplot2, Seurat), but not those of steps with one of "
                            "their own (ampvis2, phyloseq, amplican, qqman)."
                        ),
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

    @staticmethod
    def _arguments(value: Any) -> list[str]:
        return shlex.split(str(value or ""), posix=True)

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        if not path_value(inputs.get("script")):
            return "Input 'script' must be a non-empty path-like value"
        try:
            cls._arguments(inputs.get("args", ""))
        except ValueError as exc:
            return f"Input 'args' is not valid shell-style syntax: {exc}"
        try:
            conda_packages_for_r(str(inputs.get(cls.R_PACKAGES_INPUT) or ""))
        except ValueError as exc:
            return f"Input 'r_packages': {exc}"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        validation = cls.VALIDATE_INPUTS(inputs)
        if validation is not True:
            raise ValueError(str(validation))
        return [
            "Rscript",
            "--vanilla",
            path_value(inputs.get("script")),
            *cls._arguments(inputs.get("args", "")),
        ]
