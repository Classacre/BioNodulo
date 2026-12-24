"""Focused celltypist node contracts."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.core.paths import script_folder_made
from bionodulo.nodes.builtin._wrapped_tool_utils import *

from bionodulo.nodes.builtin.wrapped_core_data_family.evidence import pin_contract

# The script imports celltypist, so it must not be called celltypist.py: Python
# would import the script itself from its folder instead of the package.
SCRIPT_NAME = "celltypist_annotate.py"

class CellTypistNode(CommandNode):
    """Annotate single-cell RNA-seq AnnData objects with CellTypist."""

    NODE_ID = "celltypist"
    DISPLAY_NAME = "CellTypist"
    REQUIRED_CONDA_PACKAGES = ["celltypist"]
    CATEGORY = "single_cell"
    DESCRIPTION = "Automated cell type annotation for scRNA-seq datasets."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "CellTypist",
        "celltypist",
        "automated cell type annotation",
        "scRNA-seq",
        "single-cell annotation",
        "immune populations",
        "Immune_All_High_v1",
        "prob match",
        "majority voting",
        "dotplot",
    ]
    RETURN_TYPES = ("H5AD", "IMAGE", "PDF_REPORT", "IMAGE")
    RETURN_NAMES = ("anndata_out", "out_png", "out_pdf", "out_svg")
    OUTPUT_NAME_BY_BASENAME = {
        "anndata.h5ad": "anndata_out",
        "majority_voting.png": "out_png",
        "predicted_labels.png": "out_png",
        "majority_voting.pdf": "out_pdf",
        "predicted_labels.pdf": "out_pdf",
        "majority_voting.svg": "out_svg",
        "predicted_labels.svg": "out_svg",
    }
    CACHE_VERSION = "outputs-by-name"
    REQUIRED_EXECUTABLES = ["python"]
    DOCUMENTATION_URL = "https://www.celltypist.org/"
    CITATION_DOIS = [CELLTYPIST_CITATION_DOI]
    CITATION_URLS = [f"{DOI_URL}{CELLTYPIST_CITATION_DOI}"]
    CITATION_TEXT = CELLTYPIST_CITATION_TEXT
    VERSION = "1.7.1+galaxy1"
    CACHE_VERSION = "1.7.1-transpose"
    SHELL = True

    DEFAULT_MODEL = "Immune_All_High.pkl"
    MODEL_SOURCES = ["cached", "history"]
    HISTORY_MODEL_SELECTS = ["select_model", "train_model"]
    MODES = ["best match", "prob match"]
    DOTPLOT_GENERATE_OPTIONS = ["no", "yes"]
    DOTPLOT_PREDICTIONS = ["majority_voting", "predicted_labels"]
    DOTPLOT_FORMATS = ["png", "pdf", "svg"]
    NAME_PATTERN = re.compile(r"[0-9a-zA-Z_]+")

    @classmethod
    def _bool_value(cls, value: Any, default: bool = False) -> bool:
        if value is None:
            return default
        if isinstance(value, str):
            return value.lower() not in {"false", "0", "no", ""}
        return bool(value)

    @classmethod
    def _model_source(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("model_source", "cached") or "cached")

    @classmethod
    def _history_model_select(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("history_model_select", "select_model") or "select_model")

    @classmethod
    def _dotplot_generate(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("dotplot_generate", "no") or "no")

    @classmethod
    def _dotplot_format(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("dotplot_format", "png") or "png")

    @classmethod
    def _dotplot_prediction(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("dotplot_prediction", "majority_voting") or "majority_voting")

    @classmethod
    def _cached_model(cls, inputs: dict[str, Any]) -> str:
        # Galaxy's name for the default model, which older workflows hold; CellTypist does not know it.
        model = str(inputs.get("cached_model", cls.DEFAULT_MODEL))
        return cls.DEFAULT_MODEL if model == "Immune_All_High_v1" else model

    @classmethod
    def _out_path(cls, inputs: dict[str, Any], filename: str) -> str:
        return f"{_out(inputs)}/{filename}"

    @classmethod
    def _script_body(cls, inputs: dict[str, Any]) -> str:
        lines = [
            "import scanpy as sc",
            "import celltypist",
            "from celltypist import models",
            f"adata = sc.read_h5ad({str(inputs.get('adata', ''))!r})",
        ]
        if cls._bool_value(inputs.get("transpose_input"), False):
            # annotate transposes only text files that it reads itself.
            lines.append("adata = adata.transpose()")
        if cls._model_source(inputs) == "history" and cls._history_model_select(inputs) == "train_model":
            mini_batch = cls._bool_value(inputs.get("mini_batch"), False)
            lines.extend(
                [
                    f"train_adata = sc.read_h5ad({str(inputs.get('train_anndata', ''))!r})",
                    "model = celltypist.train(X=train_adata,",
                    f"                    labels={str(inputs.get('labels', ''))!r},",
                    *(["                    use_SGD=True,", "                    mini_batch=True,"] if mini_batch else []),
                    f"                    batch_number={int(inputs.get('batch_number', 100))},",
                    f"                    batch_size={int(inputs.get('batch_size', 1000))},",
                    f"                    epochs={int(inputs.get('epochs', 10))},",
                    f"                    feature_selection={cls._bool_value(inputs.get('feature_selection'), False)},",
                    f"                    top_genes={int(inputs.get('top_genes', 300))})",
                ]
            )
        elif cls._model_source(inputs) == "history":
            lines.append(f"model = models.Model.load(model={str(inputs.get('history_model', ''))!r})")
        else:
            lines.append(f"model = models.Model.load(model={cls._cached_model(inputs)!r})")

        lines.extend(["predictions = celltypist.annotate(adata,", "                model=model,"])
        if cls._bool_value(inputs.get("majority_voting"), False):
            lines.append("                majority_voting=True,")
        lines.extend(
            [
                f"                mode={str(inputs.get('mode', 'best match') or 'best match')!r},",
                f"                p_thres={float(inputs.get('p_thres', 0.5))},",
                f"                min_prop={float(inputs.get('min_prop', 0))})",
                "adata = predictions.to_adata()",
                f"adata.write_h5ad({cls._out_path(inputs, 'anndata.h5ad')!r}, compression='gzip')",
            ]
        )
        if cls._dotplot_generate(inputs) == "yes":
            lines.append(
                "celltypist.dotplot("
                f"predictions, use_as_reference={str(inputs.get('dotplot_reference', 'cell_type') or 'cell_type')!r}, "
                f"use_as_prediction={cls._dotplot_prediction(inputs)!r}, "
                f"save='.{cls._dotplot_format(inputs)}', show=None)"
            )
        return "\n".join(lines)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        out = _out(inputs)
        # Python puts the folder of a script first on the module path, and before 3.11
        # it ignores PYTHONSAFEPATH: the script gets a folder made for it that holds
        # nothing else, never the step folder, where another step can write.
        return (
            f"mkdir -p {shlex.quote(out)} && cd {shlex.quote(out)} && "
            f"{script_folder_made('celltypist_annotate')}"
            f"cat > \"$script_folder/{SCRIPT_NAME}\" <<'PY' && "
            f'PYTHONSAFEPATH=1 python "$script_folder/{SCRIPT_NAME}"\n'
            f"{cls._script_body(inputs)}\n"
            "PY"
        )

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        outputs = [out / "anndata.h5ad"]
        if cls._dotplot_generate(inputs) == "yes":
            figures = out / "figures"
            figures.mkdir(parents=True, exist_ok=True)
            outputs.append(figures / f"CellTypist_dotplot_.{cls._dotplot_format(inputs)}")
        return outputs

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("adata", "")).strip():
            return "adata is required"
        model_source = cls._model_source(inputs)
        if model_source not in cls.MODEL_SOURCES:
            return f"model_source must be one of: {', '.join(cls.MODEL_SOURCES)}"
        if model_source == "cached" and "cached_model" in inputs and not str(inputs.get("cached_model", "")).strip():
            return "cached_model is required when model_source is cached"
        if model_source == "history":
            history_model_select = cls._history_model_select(inputs)
            if history_model_select not in cls.HISTORY_MODEL_SELECTS:
                return f"history_model_select must be one of: {', '.join(cls.HISTORY_MODEL_SELECTS)}"
            if history_model_select == "select_model" and not str(inputs.get("history_model", "")).strip():
                return "history_model is required when history_model_select is select_model"
            if history_model_select == "train_model":
                if not str(inputs.get("train_anndata", "")).strip():
                    return "train_anndata is required when history_model_select is train_model"
                labels = str(inputs.get("labels", "")).strip()
                if not labels:
                    return "labels is required when history_model_select is train_model"
                if cls.NAME_PATTERN.fullmatch(labels) is None:
                    return "labels must match [0-9a-zA-Z_]+"
        mode = str(inputs.get("mode", "best match") or "best match")
        if mode not in cls.MODES:
            return f"mode must be one of: {', '.join(cls.MODES)}"
        for name, default in {"p_thres": 0.5, "min_prop": 0}.items():
            try:
                value = float(inputs.get(name, default))
            except (TypeError, ValueError):
                return f"{name} must be numeric"
            if value < 0 or value > 1:
                return f"{name} must be between 0 and 1"
        dotplot_generate = cls._dotplot_generate(inputs)
        if dotplot_generate not in cls.DOTPLOT_GENERATE_OPTIONS:
            return f"dotplot_generate must be one of: {', '.join(cls.DOTPLOT_GENERATE_OPTIONS)}"
        if dotplot_generate == "yes":
            reference = str(inputs.get("dotplot_reference", "cell_type") or "cell_type")
            if cls.NAME_PATTERN.fullmatch(reference) is None:
                return "dotplot_reference must match [0-9a-zA-Z_]+"
            prediction = cls._dotplot_prediction(inputs)
            if prediction not in cls.DOTPLOT_PREDICTIONS:
                return f"dotplot_prediction must be one of: {', '.join(cls.DOTPLOT_PREDICTIONS)}"
            dotplot_format = cls._dotplot_format(inputs)
            if dotplot_format not in cls.DOTPLOT_FORMATS:
                return f"dotplot_format must be one of: {', '.join(cls.DOTPLOT_FORMATS)}"
            if prediction == "majority_voting" and not cls._bool_value(inputs.get("majority_voting"), False):
                return (
                    "dotplot_prediction is majority_voting, but majority_voting is off: "
                    "turn it on, or set dotplot_prediction to predicted_labels"
                )
        numeric_mins = {
            "batch_number": (0, 100),
            "batch_size": (1, 1000),
            "epochs": (1, 10),
            "top_genes": (1, 300),
        }
        for name, (minimum, default) in numeric_mins.items():
            try:
                value = int(inputs.get(name, default))
            except (TypeError, ValueError):
                return f"{name} must be numeric"
            if value < minimum:
                return f"{name} must be greater than or equal to {minimum}"
        if (
            model_source == "history"
            and cls._history_model_select(inputs) == "train_model"
            and cls._bool_value(inputs.get("mini_batch"), False)
            and int(inputs.get("batch_number", 100)) == 0
        ):
            return "batch_number is 0, but training with mini_batch needs at least one batch: use 1 or more"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "adata": ("H5AD", {"description": "Input AnnData H5AD file"}),
            },
            "optional": {
                "model_source": ("STRING", {"default": "cached", "options": cls.MODEL_SOURCES}),
                "cached_model": (
                    "STRING",
                    {
                        "default": cls.DEFAULT_MODEL,
                        "description": "File name of a CellTypist model. The first use downloads the models, "
                        "which needs the internet",
                    },
                ),
                "history_model_select": (
                    "STRING",
                    {"default": "select_model", "options": cls.HISTORY_MODEL_SELECTS},
                ),
                "history_model": ("FILE", {"default": ""}),
                "train_anndata": ("H5AD", {"default": ""}),
                "labels": ("STRING", {"default": ""}),
                "batch_number": (
                    "INT",
                    {
                        "default": 100,
                        "min": 0,
                        "description": "Batches in each epoch, 1 or more; used only with mini_batch",
                    },
                ),
                "batch_size": (
                    "INT",
                    {"default": 1000, "min": 1, "description": "Cells in each batch; used only with mini_batch"},
                ),
                "epochs": (
                    "INT",
                    {"default": 10, "min": 1, "description": "Rounds of training; used only with mini_batch"},
                ),
                "feature_selection": ("BOOLEAN", {"default": False}),
                "top_genes": ("INT", {"default": 300, "min": 1}),
                "majority_voting": ("BOOLEAN", {"default": False}),
                "transpose_input": (
                    "BOOLEAN",
                    {"default": False, "description": "Turn on when the rows of the input are genes, not cells"},
                ),
                "mode": ("STRING", {"default": "best match", "options": cls.MODES}),
                "p_thres": ("FLOAT", {"default": 0.5, "min": 0, "max": 1}),
                "min_prop": ("FLOAT", {"default": 0, "min": 0, "max": 1}),
                "dotplot_generate": ("STRING", {"default": "no", "options": cls.DOTPLOT_GENERATE_OPTIONS}),
                "dotplot_reference": ("STRING", {"default": "cell_type"}),
                "dotplot_prediction": (
                    "STRING",
                    {"default": "majority_voting", "options": cls.DOTPLOT_PREDICTIONS},
                ),
                "dotplot_format": ("STRING", {"default": "png", "options": cls.DOTPLOT_FORMATS}),
                "mini_batch": (
                    "BOOLEAN",
                    {"default": False, "description": "Train on batches of cells, for very large training sets"},
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

pin_contract(CellTypistNode)

__all__ = ['CellTypistNode']
