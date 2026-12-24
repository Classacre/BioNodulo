"""Focused anndata2ri node contracts."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.core.paths import helper_script, script_folder_made
from bionodulo.nodes.builtin._wrapped_tool_utils import *
from bionodulo.nodes.command_node import NodeConfigError

from bionodulo.nodes.builtin.wrapped_core_data_family.evidence import pin_contract

# The script imports anndata2ri, so it must not be called anndata2ri.py: Python
# would import the script itself from its folder instead of the package.
SCRIPT_NAME = "anndata2ri_convert.py"


class Anndata2RiNode(CommandNode):
    """Convert between AnnData H5AD and R SingleCellExperiment RDS objects."""

    NODE_ID = "anndata2ri"
    DISPLAY_NAME = "anndata2ri"
    REQUIRED_CONDA_PACKAGES = ["anndata2ri", "anndata", "bioconductor-singlecellexperiment"]
    ENVIRONMENT = {"type": "pixi", "name": "anndata2ri"}
    CATEGORY = "single_cell"
    DESCRIPTION = "Convert between AnnData and SingleCellExperiment objects."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "anndata2ri",
        "AnnData",
        "SingleCellExperiment",
        "SingleCellexperiment",
        "sce2anndata",
        "anndata2sce",
        "single-cell conversion",
        "H5AD",
        "RDS",
    ]
    RETURN_TYPES = ("H5AD", "FILE")
    RETURN_NAMES = ("output_anndata", "output_sce")
    OUTPUT_NAME_BY_BASENAME = {
        "outfile.h5ad": "output_anndata",
        "outfile.rds": "output_sce",
    }
    CACHE_VERSION = "outputs-by-name"
    REQUIRED_EXECUTABLES = ["python"]
    DOCUMENTATION_URL = ANNDATA2RI_CITATION_URL
    CITATION_DOIS: list[str] = []
    CITATION_URLS = [ANNDATA2RI_CITATION_URL]
    CITATION_TEXT = ANNDATA2RI_CITATION_TEXT
    VERSION = "1.3.2+galaxy1"
    SHELL = True

    DIRECTIONS = ["sce2anndata", "anndata2sce"]

    @classmethod
    def _direction(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("direction", "sce2anndata") or "sce2anndata")

    @classmethod
    def _output_name(cls, inputs: dict[str, Any]) -> str:
        return "outfile.rds" if cls._direction(inputs) == "anndata2sce" else "outfile.h5ad"

    @classmethod
    def _output_path(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/{cls._output_name(inputs)}"

    @classmethod
    def _script_body(cls, inputs: dict[str, Any]) -> str:
        input_object = str(inputs.get("input_object", ""))
        lines = [
            "import anndata as ad",
            "import anndata2ri",
            "import rpy2.robjects as ro",
            "from rpy2.rlike.container import OrdDict",
            "ro.r('suppressPackageStartupMessages(library(SingleCellExperiment))')",
        ]
        if cls._direction(inputs) == "anndata2sce":
            lines.extend(
                [
                    f"adata = ad.read_h5ad({input_object!r})",
                    "with ro.conversion.localconverter(ro.default_converter + anndata2ri.converter):",
                    "    sce = ro.conversion.py2rpy(adata)",
                    "ro.r('saveRDS')(sce, 'outfile.rds')",
                ]
            )
        else:
            lines.extend(
                [
                    "def plain(value):",
                    "    if isinstance(value, (OrdDict, dict)):",
                    "        return {k: plain(v) for k, v in value.items()}",
                    "    if isinstance(value, list):",
                    "        return [plain(v) for v in value]",
                    "    if isinstance(value, tuple):",
                    "        return tuple(plain(v) for v in value)",
                    "    return value",
                    f"sce = ro.r('readRDS')({input_object!r})",
                    "with ro.conversion.localconverter(ro.default_converter + anndata2ri.converter):",
                    "    adata = ro.conversion.rpy2py(sce)",
                    "adata.uns = plain(adata.uns)",
                    "adata.obs.index = adata.obs.index.astype(str)",
                    "adata.var.index = adata.var.index.astype(str)",
                    "adata.write('outfile.h5ad', compression='gzip')",
                ]
            )
        return "\n".join(lines)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        if str(inputs.get("script_path", "") or "").strip() in {"", "anndata2ri.py"}:
            out = shlex.quote(_out(inputs))
            # The script gets a folder made for it that holds nothing else, as in AnnDataExportNode.
            return (
                f"mkdir -p {out} && cd {out} && "
                f"{script_folder_made('anndata2ri_convert')}"
                f"cat > \"$script_folder/{SCRIPT_NAME}\" <<'PY' && "
                f'PYTHONSAFEPATH=1 python "$script_folder/{SCRIPT_NAME}"\n'
                f"{cls._script_body(inputs)}\nPY"
            )
        script = helper_script(
            cls.NODE_ID,
            "anndata2ri.py",
            given=inputs.get("script_path"),
            input_name="script_path",
            output=inputs.get("output"),
            error=NodeConfigError,
        )
        cmd = [
            "python",
            str(script),
            cls._direction(inputs),
            str(inputs.get("input_object", "")),
            cls._output_path(inputs),
        ]
        return _shell_join(cmd)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / cls._output_name(inputs)]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("input_object", "")).strip():
            return "input_object is required"
        direction = cls._direction(inputs)
        if direction not in cls.DIRECTIONS:
            return f"direction must be one of: {', '.join(cls.DIRECTIONS)}"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_object": (
                    "FILE",
                    {"description": "AnnData H5AD or SingleCellExperiment RDS object to convert"},
                ),
            },
            "optional": {
                "direction": (
                    "STRING",
                    {
                        "default": "sce2anndata",
                        "options": cls.DIRECTIONS,
                        "description": "Conversion direction: SingleCellExperiment to AnnData or AnnData to SingleCellExperiment",
                    },
                ),
                "script_path": (
                    "FILE",
                    {
                        "default": "anndata2ri.py",
                        "advanced": True,
                        "description": "Leave as it is to use the built-in conversion. To use your own Python script, "
                        "give its absolute path; it is called with the direction, the input and the output file",
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

pin_contract(Anndata2RiNode)

__all__ = ['Anndata2RiNode']
