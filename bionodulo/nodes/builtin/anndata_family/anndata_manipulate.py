"""Focused anndata manipulate node contracts."""
# ruff: noqa: F403,F405
from __future__ import annotations

import tempfile

from bionodulo.nodes.builtin._wrapped_tool_utils import *

from bionodulo.nodes.builtin.wrapped_core_data_family.evidence import pin_contract

class AnnDataManipulateNode(CommandNode):
    """Manipulate AnnData H5AD objects using the Galaxy IUC AnnData wrapper operations."""

    NODE_ID = "anndata_manipulate"
    DISPLAY_NAME = "Manipulate AnnData"
    REQUIRED_CONDA_PACKAGES = ["anndata", "scanpy", "loompy", "pandas"]
    CATEGORY = "single_cell"
    DESCRIPTION = "Manipulate AnnData H5AD objects by concatenating, renaming, annotating, copying, splitting, or transposing."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "AnnData",
        "anndata_manipulate",
        "Manipulate AnnData",
        "H5AD",
        "concatenate",
        "obs_names_make_unique",
        "var_names_make_unique",
        "rename_categories",
        "remove_keys",
        "flag_genes",
        "rename_obs",
        "rename_var",
        "strings_to_categoricals",
        "transpose",
        "add_annotation",
        "split_on_obs",
        "copy_obs",
        "copy_uns",
        "copy_embed",
        "copy_layers",
        "copy_X",
        "save_raw",
    ]
    RETURN_TYPES = ("H5AD", "DIRECTORY")
    RETURN_NAMES = ("anndata", "output_h5ad_split")
    OUTPUT_NAME_BY_BASENAME = {
        "anndata.h5ad": "anndata",
        "output_split": "output_h5ad_split",
    }
    CACHE_VERSION = "outputs-by-name"
    REQUIRED_EXECUTABLES = ["python"]
    DOCUMENTATION_URL = "https://anndata.readthedocs.io/en/latest/generated/anndata.AnnData.html"
    CITATION_DOIS = [ANNDATA_SCANPY_CITATION_DOI]
    CITATION_URLS = [f"{DOI_URL}{ANNDATA_SCANPY_CITATION_DOI}"]
    CITATION_TEXT = ANNDATA_SCANPY_CITATION_TEXT
    VERSION = "0.11.4+galaxy3"
    CACHE_VERSION = "0.11.4-copyx"
    SHELL = True

    FUNCTIONS = [
        "concatenate",
        "obs_names_make_unique",
        "var_names_make_unique",
        "rename_categories",
        "remove_keys",
        "flag_genes",
        "rename_obs",
        "rename_var",
        "strings_to_categoricals",
        "transpose",
        "add_annotation",
        "split_on_obs",
        "copy_obs",
        "copy_uns",
        "copy_embed",
        "copy_layers",
        "copy_X",
        "save_raw",
    ]
    JOIN_OPTIONS = ["-", "_", " ", "/"]
    CONCAT_JOIN_OPTIONS = ["inner", "outer"]
    UNS_MERGE_OPTIONS = ["None", "same", "unique", "first", "only"]
    ANNOTATION_TARGETS = ["var", "obs"]

    @classmethod
    def _function(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("function", "concatenate") or "concatenate")

    @classmethod
    def _concat_join(cls, inputs: dict[str, Any]) -> str:
        # The input is shared with the make_unique functions, whose separators mean no choice was made here.
        join = str(inputs.get("join", "") or "inner")
        return "inner" if join in cls.JOIN_OPTIONS else join

    @staticmethod
    def _bool_value(value: Any, default: bool = False) -> bool:
        if value is None:
            return default
        if isinstance(value, str):
            return value.lower() not in {"false", "0", "no", ""}
        return bool(value)

    @staticmethod
    def _repeat_dicts(value: Any) -> list[dict[str, Any]]:
        if value is None or value == "":
            return []
        if isinstance(value, dict):
            return [value]
        if isinstance(value, (list, tuple)):
            rows: list[dict[str, Any]] = []
            for item in value:
                if isinstance(item, dict):
                    rows.append(item)
                else:
                    rows.append({"source_key": item})
            return rows
        return [{"source_key": value}]

    SCRIPT_NAME = "anndata_manipulate.py"
    PARAMS_NAME = "anndata_manipulate.json"
    _COPY_CONTAINERS = {"copy_obs": "obs", "copy_uns": "uns", "copy_embed": "obsm", "copy_layers": "layers"}
    _COPY_LABELS = {"copy_obs": "Obs column", "copy_uns": "Uns key", "copy_embed": "Embedding key", "copy_layers": "Layer"}

    @classmethod
    def build_script(cls, inputs: dict[str, Any]) -> str:
        """The Python script this node runs, as PREPARE_EXECUTION writes it.

        The script is the node's own code for the chosen function; every value
        it works on is read from the JSON file given as its argument
        (:meth:`build_params`), never written into the code.
        """
        lines = [
            "import json",
            "import sys",
            "",
            "import anndata as ad",
            "",
            "with open(sys.argv[1], encoding='utf-8') as handle:",
            "    params = json.load(handle)",
            "adata = ad.read_h5ad(params['input'], backed='r')",
            *cls._branch_script(inputs),
        ]
        if cls._function(inputs) != "split_on_obs":
            lines.extend(["adata.write('anndata.h5ad', compression='gzip')", "print(adata)"])
        return "\n".join(lines) + "\n"

    @classmethod
    def build_params(cls, inputs: dict[str, Any]) -> dict[str, Any]:
        """The values the script of :meth:`build_script` reads, as plain JSON data."""
        function = cls._function(inputs)
        params: dict[str, Any] = {"input": str(inputs.get("input", ""))}
        if function == "concatenate":
            index_unique = str(inputs.get("index_unique", "-"))
            uns_merge = str(inputs.get("uns_merge", "None") or "None")
            params.update(
                other_adatas=_as_list(inputs.get("other_adatas")),
                join=cls._concat_join(inputs),
                index_unique=index_unique if index_unique != "" else None,
                uns_merge=uns_merge if uns_merge != "None" else None,
                batch_key=str(inputs.get("batch_key", "batch") or "batch"),
            )
        elif function in {"var_names_make_unique", "obs_names_make_unique"}:
            params["join"] = str(inputs.get("join", "-") or "-")
        elif function == "rename_categories":
            params.update(
                key=str(inputs.get("key", "")),
                key_name=str(inputs.get("key_name", "")),
                categories=cls._csv_values(inputs.get("categories")),
            )
        elif function == "remove_keys":
            params.update(obs_keys=cls._csv_values(inputs.get("obs_keys")), var_keys=cls._csv_values(inputs.get("var_keys")))
        elif function == "flag_genes":
            params["gene_flags"] = [
                {
                    "startswith": str(flag.get("startswith", "")),
                    "col_in": str(flag.get("col_in", "") or ""),
                    "col_out": str(flag.get("col_out", "")),
                }
                for flag in cls._repeat_dicts(inputs.get("gene_flags"))
            ]
        elif function in {"rename_obs", "rename_var"}:
            axis = function.removeprefix("rename_")
            params.update(from_key=str(inputs.get(f"from_{axis}", "")), to_key=str(inputs.get(f"to_{axis}", "")))
        elif function == "add_annotation":
            params["new_annot"] = str(inputs.get("new_annot", ""))
        elif function == "split_on_obs":
            key = str(inputs.get("key", ""))
            # The key also names the files; as a file name it keeps only letters,
            # digits, '.', '-' and '_', so a '/' cannot put a file elsewhere.
            params.update(key=key, file_stem=re.sub(r"[^A-Za-z0-9._-]", "_", key))
        elif function in cls._COPY_CONTAINERS:
            params.update(
                source_adata=str(inputs.get("source_adata", "")),
                keys=[
                    {
                        "source_key": str(row.get("source_key", "") or ""),
                        "target_key": str(row.get("target_key", "") or "") or str(row.get("source_key", "") or ""),
                    }
                    for row in cls._repeat_dicts(inputs.get("keys"))
                ],
            )
        elif function == "copy_X":
            params.update(
                source_adata=str(inputs.get("source_adata", "")),
                target_key=str(inputs.get("target_key", "") or ""),
            )
        return params

    @classmethod
    def _branch_script(cls, inputs: dict[str, Any]) -> list[str]:
        function = cls._function(inputs)
        if function == "concatenate":
            return [
                "adata = adata.to_memory()",
                "others = [ad.read_h5ad(path, backed='r').to_memory() for path in params['other_adatas']]",
                "adata = adata.concatenate(",
                "    *others,",
                "    join=params['join'],",
                "    index_unique=params['index_unique'],",
                "    uns_merge=params['uns_merge'],",
                "    batch_key=params['batch_key'])",
            ]
        if function == "var_names_make_unique":
            return ["adata.var_names_make_unique(join=params['join'])"]
        if function == "obs_names_make_unique":
            return ["adata.obs_names_make_unique(join=params['join'])"]
        if function == "rename_categories":
            return cls._rename_categories_script(inputs)
        if function == "remove_keys":
            return cls._remove_keys_script(inputs)
        if function == "flag_genes":
            return [
                "for flag in params['gene_flags']:",
                "    if flag['col_in']:",
                "        k_cat = adata.var[flag['col_in']].str.startswith(flag['startswith'])",
                "    else:",
                "        k_cat = adata.var_names.str.startswith(flag['startswith'])",
                "    if k_cat.sum() > 0:",
                "        adata.var[flag['col_out']] = k_cat",
                "    else:",
                "        print('No genes starting with', flag['startswith'], 'found.')",
            ]
        if function in {"rename_obs", "rename_var"}:
            axis = function.removeprefix("rename_")
            lines = [f"adata.{axis}[params['to_key']] = adata.{axis}[params['from_key']]"]
            if not cls._bool_value(inputs.get("keep_original"), default=False):
                lines.append(f"del adata.{axis}[params['from_key']]")
            return lines
        if function == "strings_to_categoricals":
            return ["adata.strings_to_categoricals()"]
        if function == "transpose":
            return ["adata = adata.to_memory()", "adata = adata.transpose()"]
        if function == "add_annotation":
            return cls._add_annotation_script(inputs)
        if function == "split_on_obs":
            return [
                "import os",
                "adata = adata.to_memory()",
                "res_dir = 'output_split'",
                "os.makedirs(res_dir, exist_ok=True)",
                "for s, field_value in enumerate(adata.obs[params['key']].unique()):",
                "    ad_s = adata[adata.obs[params['key']] == field_value].copy()",
                "    ad_s.write(os.path.join(res_dir, f\"{params['file_stem']}_{s}.h5ad\"), compression='gzip')",
            ]
        if function in cls._COPY_CONTAINERS:
            container = cls._COPY_CONTAINERS[function]
            label = cls._COPY_LABELS[function]
            return [
                "source_adata = ad.read_h5ad(params['source_adata'], backed='r')",
                "for row in params['keys']:",
                f"    if row['source_key'] in source_adata.{container}:",
                f"        adata.{container}[row['target_key']] = source_adata.{container}[row['source_key']]",
                "    else:",
                f"        print({label!r}, row['source_key'], 'not found in source AnnData.')",
            ]
        if function == "copy_X":
            source = "source_adata = ad.read_h5ad(params['source_adata'], backed='r')"
            if str(inputs.get("target_key", "") or ""):
                return [source, "adata.layers[params['target_key']] = source_adata.X"]
            # The matrix of a file opened for reading cannot be replaced.
            return ["adata = adata.to_memory()", source, "adata.X = source_adata.to_memory().X"]
        if function == "save_raw":
            return ["adata = adata.to_memory()", "adata.raw = adata"]
        return []

    @classmethod
    def _rename_categories_script(cls, inputs: dict[str, Any]) -> list[str]:
        lines = ["categories = params['categories']"]
        if str(inputs.get("new_key", "no") or "no") != "yes":
            lines.append("adata.rename_categories(key=params['key'], categories=categories)")
            return lines
        return [
            *lines,
            "key = params['key']",
            "key_name = params['key_name']",
            "if key in adata.obs:",
            "    print('changing key in obs')",
            "    adata.obs[key_name] = adata.obs[key]",
            "    adata.rename_categories(key=key_name, categories=categories)",
            "elif key in adata.var:",
            "    print('changing key in var')",
            "    adata.var[key_name] = adata.var[key]",
            "    adata.rename_categories(key=key_name, categories=categories)",
            "else:",
            "    raise KeyError(f'{key} is neither an observation nor a variable annotation')",
        ]

    @staticmethod
    def _csv_values(value: Any) -> list[str]:
        return [item.strip() for item in str(value or "").split(",") if item.strip()]

    @classmethod
    def _remove_keys_script(cls, inputs: dict[str, Any]) -> list[str]:
        lines: list[str] = []
        if cls._csv_values(inputs.get("obs_keys")):
            lines.append("adata.obs = adata.obs.drop(columns=params['obs_keys'])")
        if cls._csv_values(inputs.get("var_keys")):
            lines.append("adata.var = adata.var.drop(columns=params['var_keys'])")
        return lines

    @classmethod
    def _add_annotation_script(cls, inputs: dict[str, Any]) -> list[str]:
        axis = "obs" if str(inputs.get("var_obs", "var") or "var") == "obs" else "var"
        index = "adata.obs.index" if axis == "obs" else "adata.var_names"
        return [
            "import pandas as pd",
            "extra_annot_t = pd.read_csv(params['new_annot'], sep='\\t').reset_index(drop=True)",
            f"{axis}_index = {index}",
            f"{axis} = pd.concat([adata.{axis}.reset_index(drop=True), extra_annot_t], axis=1)",
            f"{axis}.index = {axis}_index",
            f"adata.{axis} = {axis}",
        ]

    # The prepared script and its values lie in a folder made for them in the step
    # folder, which holds nothing else, never in the step folder itself: Python puts
    # the folder of a script first on the module path (and before 3.11 ignores
    # PYTHONSAFEPATH), and a link another step left under the script's name there
    # would be written through. The folder is removed when the command ends.
    SCRIPT_FOLDER_KEY = "_script_folder"

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        out = Path(_out(inputs))
        out.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix=f".{Path(cls.SCRIPT_NAME).stem}-", dir=out))
        (folder / cls.SCRIPT_NAME).write_text(cls.build_script(inputs), encoding="utf-8", newline="\n")
        (folder / cls.PARAMS_NAME).write_text(
            json.dumps(cls.build_params(inputs), indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        inputs[cls.SCRIPT_FOLDER_KEY] = folder.name

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        out = _out(inputs)
        # Without preparation (a preview) the folder is not made yet.
        folder = str(inputs.get(cls.SCRIPT_FOLDER_KEY) or f".{Path(cls.SCRIPT_NAME).stem}-XXXXXXXX")
        return " && ".join(
            [
                _shell_join(["mkdir", "-p", out]),
                _shell_join(["cd", out]),
                f"trap {shlex.quote(f'rm -rf -- {shlex.quote(folder)}')} EXIT",
                "PYTHONSAFEPATH=1 python "
                f"{shlex.quote(f'{folder}/{cls.SCRIPT_NAME}')} {shlex.quote(f'{folder}/{cls.PARAMS_NAME}')}",
            ]
        )

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        if cls._function(inputs) == "split_on_obs":
            split_dir = out / "output_split"
            split_dir.mkdir(parents=True, exist_ok=True)
            return [split_dir]
        return [out / "anndata.h5ad"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("input", "")).strip():
            return "input is required"
        function = cls._function(inputs)
        if function not in cls.FUNCTIONS:
            return f"function must be one of: {', '.join(cls.FUNCTIONS)}"
        if function == "concatenate" and not _as_list(inputs.get("other_adatas")):
            return "other_adatas is required when function is concatenate"
        if function == "concatenate" and cls._concat_join(inputs) not in cls.CONCAT_JOIN_OPTIONS:
            return f"join is {str(inputs['join'])!r}, but concatenate takes only inner or outer"
        if function in {"obs_names_make_unique", "var_names_make_unique"}:
            if str(inputs.get("join", "-") or "-") not in cls.JOIN_OPTIONS:
                return f"join must be one of: {', '.join(cls.JOIN_OPTIONS)}"
        if function == "rename_categories":
            for key in ("key", "categories"):
                if not str(inputs.get(key, "")).strip():
                    return f"{key} is required when function is rename_categories"
            if str(inputs.get("new_key", "no") or "no") == "yes" and not str(inputs.get("key_name", "")).strip():
                return "key_name is required when new_key is yes"
        if function == "flag_genes":
            if not cls._repeat_dicts(inputs.get("gene_flags")):
                return "gene_flags is required when function is flag_genes"
        if function == "rename_obs":
            for key in ("from_obs", "to_obs"):
                if not str(inputs.get(key, "")).strip():
                    return f"{key} is required when function is rename_obs"
        if function == "rename_var":
            for key in ("from_var", "to_var"):
                if not str(inputs.get(key, "")).strip():
                    return f"{key} is required when function is rename_var"
        if function == "add_annotation":
            if str(inputs.get("var_obs", "var") or "var") not in cls.ANNOTATION_TARGETS:
                return f"var_obs must be one of: {', '.join(cls.ANNOTATION_TARGETS)}"
            if not str(inputs.get("new_annot", "")).strip():
                return "new_annot is required when function is add_annotation"
        if function == "split_on_obs" and not str(inputs.get("key", "")).strip():
            return "key is required when function is split_on_obs"
        if function in {"copy_obs", "copy_uns", "copy_embed", "copy_layers"}:
            if not str(inputs.get("source_adata", "")).strip():
                return f"source_adata is required when function is {function}"
            if not cls._repeat_dicts(inputs.get("keys")):
                return f"keys is required when function is {function}"
        if function == "copy_X" and not str(inputs.get("source_adata", "")).strip():
            return "source_adata is required when function is copy_X"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input": ("H5AD", {"description": "Annotated data matrix to manipulate"}),
            },
            "optional": {
                "function": ("STRING", {"default": "concatenate", "options": cls.FUNCTIONS}),
                "other_adatas": (
                    "H5AD",
                    {"default": "", "multiple": True, "description": "Additional AnnData matrices for concatenation"},
                ),
                "join": (
                    "STRING",
                    {
                        "default": "-",
                        "options": [*cls.JOIN_OPTIONS, *cls.CONCAT_JOIN_OPTIONS],
                        "description": "concatenate: inner keeps the shared variables, outer keeps all; "
                        "a separator means inner. make_unique functions: the separator before the number",
                    },
                ),
                "batch_key": ("STRING", {"default": "batch"}),
                "uns_merge": ("STRING", {"default": "None", "options": cls.UNS_MERGE_OPTIONS}),
                "index_unique": ("STRING", {"default": "-", "options": ["", *cls.JOIN_OPTIONS]}),
                "key": ("STRING", {"default": "", "description": "Observation or variable annotation key"}),
                "categories": ("STRING", {"default": "", "description": "Comma-separated replacement categories"}),
                "new_key": ("STRING", {"default": "no", "options": ["yes", "no"]}),
                "key_name": ("STRING", {"default": ""}),
                "obs_keys": ("STRING", {"default": "", "description": "Comma-separated obs columns to remove"}),
                "var_keys": ("STRING", {"default": "", "description": "Comma-separated var columns to remove"}),
                "gene_flags": (
                    "JSON",
                    {
                        "default": [],
                        "is_list": True,
                        "description": "Galaxy repeat-style flag definitions with startswith, col_in, and col_out",
                    },
                ),
                "from_obs": ("STRING", {"default": ""}),
                "to_obs": ("STRING", {"default": ""}),
                "from_var": ("STRING", {"default": ""}),
                "to_var": ("STRING", {"default": ""}),
                "keep_original": ("BOOLEAN", {"default": False}),
                "var_obs": ("STRING", {"default": "var", "options": cls.ANNOTATION_TARGETS}),
                "new_annot": ("TSV", {"default": "", "description": "Tabular annotations to append"}),
                "source_adata": ("H5AD", {"default": "", "description": "Source AnnData object for copy operations"}),
                "keys": (
                    "JSON",
                    {
                        "default": [],
                        "is_list": True,
                        "description": "Galaxy repeat-style key mappings with source_key and optional target_key",
                    },
                ),
                "target_key": (
                    "STRING",
                    {"default": "", "description": "copy_X: the layer to copy to; empty replaces the main matrix"},
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

pin_contract(AnnDataManipulateNode)

__all__ = ['AnnDataManipulateNode']
