"""Focused ampvis2 diversity and depth-analysis nodes."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.nodes.builtin._wrapped_tool_utils import *

from bionodulo.nodes.builtin.wrapped_amplicon_trimming_family.evidence import pin_contract

from .io_adapter import (
    _UNUSED_METADATA_LIST,
    Ampvis2Script,
    _ggsave_options,
    _given,
    _metadata_name_problem,
    _number,
    _r_name,
    _r_num,
    _r_text,
    _r_texts,
)

class Ampvis2AlphaDiversityNode(Ampvis2Script, CommandNode):
    """Calculate ampvis2 alpha-diversity tables and plots."""

    LEGACY_NODE_ID = "ampvis2_alpha_diversity"
    DISPLAY_NAME = "ampvis2 alpha diversity"
    REQUIRED_CONDA_PACKAGES = ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    CATEGORY = "metagenomics"
    DESCRIPTION = "Calculate alpha-diversity indices for samples in an ampvis2 RDS dataset."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "ampvis2",
        "ampvis2 alpha diversity",
        "amp_alphadiv",
        "alpha-diversity indices",
        "microbiome alpha diversity",
        "vegan diversity",
        "rarefaction",
    ]
    RETURN_TYPES = ("TSV", "IMAGE")
    RETURN_NAMES = ("alphadiv", "alphadiv_plot")
    REQUIRED_EXECUTABLES = ["Rscript"]
    DOCUMENTATION_URL = "https://kasperskytte.github.io/ampvis2/reference/amp_alphadiv.html"
    CITATION_DOIS = AMPVIS2_CITATION_DOIS
    CITATION_URLS = [f"{DOI_URL}{doi}" for doi in AMPVIS2_CITATION_DOIS]
    CITATION_TEXT = AMPVIS2_CITATION_TEXT
    VERSION = "2.8.11+galaxy2"
    CACHE_VERSION = "2.8.11-cm"
    SHELL = True
    SCRIPT_NAME = "alpha_diversity.R"

    MEASURE_OPTIONS = ["uniqueotus", "shannon", "simpson", "invsimpson"]
    DEFAULT_MEASURES = ["uniqueotus", "shannon", "simpson", "invsimpson"]
    OUT_FORMATS = ["pdf", "png", "svg"]

    @classmethod
    def _measures(cls, inputs: dict[str, Any]) -> list[str]:
        measures = _as_list(inputs.get("measure"))
        return measures if measures else cls.DEFAULT_MEASURES.copy()

    @classmethod
    def _r_bool(cls, value: Any, default: bool = False) -> str:
        if value in (None, ""):
            value = default
        if isinstance(value, str):
            return "FALSE" if value.lower() in {"false", "0", "no"} else "TRUE"
        return "TRUE" if bool(value) else "FALSE"

    @classmethod
    def _out_format(cls, inputs: dict[str, Any]) -> str:
        out_format = str(inputs.get("out_format", "pdf") or "pdf")
        return out_format if out_format in cls.OUT_FORMATS else "pdf"

    @classmethod
    def _script_body(cls, inputs: dict[str, Any], out: str) -> str:
        measures = _r_texts(cls._measures(inputs))
        rarefy = inputs.get("rarefy")
        rarefy_line = f"\n    , rarefy = {_r_num(rarefy, 'rarefy')}" if rarefy not in (None, "") else ""
        out_format = cls._out_format(inputs)
        plot_group_by = _r_name(inputs.get("group_by", ""), "group_by")
        # Without the line amp_alphadiv shows all samples as one group; "" would be read as a column name.
        group_line = f"    plot_group_by = {_r_text(plot_group_by)},\n" if plot_group_by else ""
        return "\n".join(
            [
                "library(ampvis2, quietly = TRUE)",
                "",
                f'd <- readRDS({_r_text(inputs.get("data", ""))})',
                "table <- amp_alphadiv(d,",
                f"    measure = {measures},",
                f"    richness = {cls._r_bool(inputs.get('richness'), False)}{rarefy_line}",
                ")",
                "plot <- amp_alphadiv(d,",
                f"    measure = {measures},",
                f"    richness = {cls._r_bool(inputs.get('richness'), False)}{rarefy_line},",
                "    plot = TRUE,",
                f"{group_line}    plot_scatter = {cls._r_bool(inputs.get('plot_scatter'), False)}",
                ")",
                f"write.table(table, file={_r_text(f'{out}/alphadiv.tsv')}, quote=FALSE, sep='\\t', row.names=FALSE)",
                f'ggsave({_r_text(f"{out}/alphadiv_plot.{out_format}")},',
                "    plot = plot,",
                ",\n".join(_ggsave_options(inputs, out_format)),
                ")",
            ]
        )

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "alphadiv.tsv", out / f"alphadiv_plot.{cls._out_format(inputs)}"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("data", "")).strip():
            return "data is required"
        measures = _as_list(inputs.get("measure"))
        if "measure" in inputs and not measures:
            return "at least one alpha-diversity measure is required"
        unsupported_measures = [measure for measure in measures if measure not in cls.MEASURE_OPTIONS]
        if unsupported_measures:
            return f"measure contains unsupported values: {', '.join(unsupported_measures)}"
        out_format = str(inputs.get("out_format", "pdf") or "pdf")
        if out_format not in cls.OUT_FORMATS:
            return f"out_format must be one of: {', '.join(cls.OUT_FORMATS)}"
        name_problem = _metadata_name_problem(inputs, ("group_by",))
        if name_problem is not None:
            return name_problem
        for name, minimum, default in (
            ("rarefy", 0, None),
            ("plot_width", 1, None),
            ("plot_height", 1, None),
        ):
            raw = inputs.get(name, default)
            if raw in (None, ""):
                continue
            try:
                value = _number(raw)
            except (TypeError, ValueError):
                return f"{name} must be a number"
            if value < minimum:
                return f"{name} must be >= {minimum}"
            if name == "rarefy" and not float(value).is_integer():
                return "rarefy must be an integer"
        base_validation = super().VALIDATE_INPUTS(inputs)
        if base_validation is not True:
            return base_validation
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "data": ("FILE", {"description": "Ampvis2 RDS dataset generated with ampvis2: load"}),
            },
            "optional": {
                "measure": (
                    "STRING_LIST",
                    {
                        "default": cls.DEFAULT_MEASURES.copy(),
                        "multiple": True,
                        "options": cls.MEASURE_OPTIONS,
                        "description": "Alpha-diversity measures to include",
                    },
                ),
                "richness": ("BOOLEAN", {"default": False, "description": "Calculate Chao1 and ACE sample richness estimates"}),
                "rarefy": (
                    "INT",
                    {"default": "", "min": 0, "description": "Rarefy species richness to this value before calculating indices"},
                ),
                "group_by": ("STRING", {"default": "", "description": "Metadata field for grouping the plot"}),
                "plot_scatter": ("BOOLEAN", {"default": False, "description": "Generate a scatter plot instead of a boxplot"}),
                "out_format": (
                    "STRING",
                    {"default": "pdf", "options": cls.OUT_FORMATS, "description": "Plot output format"},
                ),
                "plot_width": ("FLOAT", {"default": "", "min": 1, "description": "Optional plot width in cm"}),
                "plot_height": ("FLOAT", {"default": "", "min": 1, "description": "Optional plot height in cm"}),
            },
            "hidden": {"output": ("STRING", {})},
        }

class Ampvis2CoreNode(Ampvis2Script, CommandNode):
    """Create ampvis2 core community plots."""

    LEGACY_NODE_ID = "ampvis2_core"
    DISPLAY_NAME = "ampvis2 core community analysis"
    REQUIRED_CONDA_PACKAGES = ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    CATEGORY = "metagenomics"
    DESCRIPTION = "Create core-community plots for grouped ampvis2 samples."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "ampvis2",
        "ampvis2 core community analysis",
        "amp_core",
        "core community plot",
        "core taxa",
        "abundant OTUs",
        "microbiome core community",
    ]
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("plot",)
    REQUIRED_EXECUTABLES = ["Rscript"]
    DOCUMENTATION_URL = "https://kasperskytte.github.io/ampvis2/reference/amp_core.html"
    CITATION_DOIS = [AMPVIS2_CITATION_DOIS[0]]
    CITATION_URLS = [f"{DOI_URL}{AMPVIS2_CITATION_DOIS[0]}"]
    CITATION_TEXT = AMPVIS2_CITATION_TEXT
    VERSION = "2.8.11+galaxy2"
    CACHE_VERSION = "2.8.11-cm"
    SHELL = True
    SCRIPT_NAME = "core.R"

    MARGIN_PLOT_OPTIONS = ["x", "y", "xy", ""]
    OUT_FORMATS = ["pdf", "png", "svg"]

    @classmethod
    def _r_vector(cls, values: list[str]) -> str:
        return _r_texts(values)

    @classmethod
    def _out_format(cls, inputs: dict[str, Any]) -> str:
        out_format = str(inputs.get("out_format", "pdf") or "pdf")
        return out_format if out_format in cls.OUT_FORMATS else "pdf"

    @classmethod
    def _script_body(cls, inputs: dict[str, Any], out: str) -> str:
        out_format = cls._out_format(inputs)
        group_by = [_r_name(name, "group_by") for name in _as_list(inputs.get("group_by"))]
        return "\n".join(
            [
                "library(ampvis2, quietly = TRUE)",
                f'data <- readRDS({_r_text(inputs.get("data", ""))})',
                "plot <- amp_core(",
                "    data,",
                f"    group_by = {cls._r_vector(group_by)},",
                f"    core_pct = {_r_num(_given(inputs, 'core_pct', 80), 'core_pct')},",
                f'    margin_plots = {_r_text(inputs.get("margin_plots", "xy") if inputs.get("margin_plots", "xy") is not None else "xy")},',
                f"    margin_plot_values_size = {_r_num(_given(inputs, 'margin_plot_values_size', 3), 'margin_plot_values_size')},",
                f"    widths = c({_r_num(_given(inputs, 'widths', 5), 'widths')}, 1),",
                f"    heights = c(1, {_r_num(_given(inputs, 'heights', 5), 'heights')})",
                ")",
                f'ggsave({_r_text(f"{out}/plot.{out_format}")},',
                "    print(plot),",
                ",\n".join(_ggsave_options(inputs, out_format)),
                ")",
            ]
        )

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / f"plot.{cls._out_format(inputs)}"]

    @classmethod
    def _validate_number(
        cls,
        inputs: dict[str, Any],
        name: str,
        minimum: int | float,
        default: Any,
        maximum: int | float | None = None,
    ) -> bool | str:
        raw = inputs.get(name, default)
        if raw in (None, ""):
            return True
        try:
            value = _number(raw)
        except (TypeError, ValueError):
            return f"{name} must be a number"
        if value < minimum or (maximum is not None and value > maximum):
            if maximum is not None:
                return f"{name} must be between {minimum} and {maximum}"
            return f"{name} must be >= {minimum}"
        return True

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("data", "")).strip():
            return "data is required"
        if not _as_list(inputs.get("group_by")):
            return "at least one group_by metadata variable is required"
        name_problem = _metadata_name_problem(inputs, ("group_by",))
        if name_problem is not None:
            return name_problem
        margin_plots = str(inputs.get("margin_plots", "xy") or "")
        if margin_plots not in cls.MARGIN_PLOT_OPTIONS:
            return f"margin_plots must be one of: {', '.join(cls.MARGIN_PLOT_OPTIONS)}"
        out_format = str(inputs.get("out_format", "pdf") or "pdf")
        if out_format not in cls.OUT_FORMATS:
            return f"out_format must be one of: {', '.join(cls.OUT_FORMATS)}"
        for name, minimum, default, maximum in (
            ("core_pct", 0, 80, 100),
            ("margin_plot_values_size", 0, 3, None),
            ("widths", 1, 5, None),
            ("heights", 1, 5, None),
            ("plot_width", 1, None, None),
            ("plot_height", 1, None, None),
        ):
            validation = cls._validate_number(inputs, name, minimum, default, maximum)
            if validation is not True:
                return validation
        base_validation = super().VALIDATE_INPUTS(inputs)
        if base_validation is not True:
            return base_validation
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "data": ("FILE", {"description": "Ampvis2 RDS dataset generated with ampvis2: load"}),
                "group_by": (
                    "STRING_LIST",
                    {
                        "multiple": True,
                        "description": "Metadata variables containing the desired grouping of samples",
                    },
                ),
            },
            "optional": {
                "metadata_list": ("TSV", {"default": "", "description": _UNUSED_METADATA_LIST}),
                "core_pct": (
                    "FLOAT",
                    {"default": 80, "min": 0, "max": 100, "description": "Percent threshold for defining abundant core OTUs"},
                ),
                "margin_plots": (
                    "STRING",
                    {"default": "xy", "options": cls.MARGIN_PLOT_OPTIONS, "description": "Margin plots to show"},
                ),
                "margin_plot_values_size": (
                    "INT",
                    {"default": 3, "min": 0, "description": "Value label size in margin plots; 0 disables labels"},
                ),
                "widths": ("INT", {"default": 5, "min": 1, "description": "Relative width of main and y margin plots"}),
                "heights": ("INT", {"default": 5, "min": 1, "description": "Relative height of main and x margin plots"}),
                "out_format": ("STRING", {"default": "pdf", "options": cls.OUT_FORMATS, "description": "Plot output format"}),
                "plot_width": ("FLOAT", {"default": "", "min": 1, "description": "Optional plot width in cm"}),
                "plot_height": ("FLOAT", {"default": "", "min": 1, "description": "Optional plot height in cm"}),
            },
            "hidden": {"output": ("STRING", {})},
        }

class Ampvis2OctaveNode(Ampvis2Script, CommandNode):
    """Generate ampvis2 octave plots for sequencing-depth assessment."""

    LEGACY_NODE_ID = "ampvis2_octave"
    DISPLAY_NAME = "ampvis2 octave plot"
    REQUIRED_CONDA_PACKAGES = ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    CATEGORY = "metagenomics"
    DESCRIPTION = "Generate octave plots to assess alpha diversity sequencing depth."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "ampvis2",
        "ampvis2 octave plot",
        "amp_octave",
        "octave plot",
        "alpha diversity",
        "sequencing depth",
        "read count bins",
        "microbiome diversity",
    ]
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("plot",)
    REQUIRED_EXECUTABLES = ["Rscript"]
    DOCUMENTATION_URL = "https://kasperskytte.github.io/ampvis2/reference/amp_octave.html"
    CITATION_DOIS = [AMPVIS2_CITATION_DOIS[0]]
    CITATION_URLS = [f"{DOI_URL}{AMPVIS2_CITATION_DOIS[0]}"]
    CITATION_TEXT = AMPVIS2_CITATION_TEXT
    VERSION = "2.8.11+galaxy2"
    CACHE_VERSION = "2.8.11-cm"
    SHELL = True
    SCRIPT_NAME = "octave.R"

    TAX_LEVELS = ["OTU", "Species", "Genus", "Family", "Order", "Class", "Phylum", "Kingdom"]
    SCALE_OPTIONS = ["fixed", "free", "free_x", "free_y"]
    OUT_FORMATS = ["pdf", "png", "svg"]

    @classmethod
    def _out_format(cls, inputs: dict[str, Any]) -> str:
        out_format = str(inputs.get("out_format", "pdf") or "pdf")
        return out_format if out_format in cls.OUT_FORMATS else "pdf"

    @classmethod
    def _script_body(cls, inputs: dict[str, Any], out: str) -> str:
        out_format = cls._out_format(inputs)
        lines = [
            "library(ampvis2, quietly = TRUE)",
            f'd <- readRDS({_r_text(inputs.get("data", ""))})',
            "plot <- amp_octave(",
            "    d,",
            f'    tax_aggregate = {_r_text(inputs.get("tax_aggregate", "OTU") or "OTU")},',
        ]
        if str(inputs.get("group_by", "")).strip():
            lines.append(f'    group_by = {_r_text(_r_name(inputs.get("group_by"), "group_by"))},')
        lines.extend(
            [
                # There are panels without group_by too: one per sample.
                f'    scales = {_r_text(inputs.get("scales", "fixed") or "fixed")},',
                "    num_threads = 1",
                ")",
                f'ggsave({_r_text(f"{out}/plot.{out_format}")},',
                "    print(plot),",
                ",\n".join(_ggsave_options(inputs, out_format)),
                ")",
            ]
        )
        return "\n".join(lines)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / f"plot.{cls._out_format(inputs)}"]

    @classmethod
    def _validate_choice(cls, inputs: dict[str, Any], name: str, options: list[str], default: str) -> bool | str:
        value = str(inputs.get(name, default) or default)
        if value not in options:
            return f"{name} must be one of: {', '.join(options)}"
        return True

    @classmethod
    def _validate_number(cls, inputs: dict[str, Any], name: str, minimum: int | float) -> bool | str:
        raw = inputs.get(name)
        if raw in (None, ""):
            return True
        try:
            value = _number(raw)
        except (TypeError, ValueError):
            return f"{name} must be a number"
        if value < minimum:
            return f"{name} must be >= {minimum}"
        return True

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("data", "")).strip():
            return "data is required"
        name_problem = _metadata_name_problem(inputs, ("group_by",))
        if name_problem is not None:
            return name_problem
        for name, options, default in (
            ("tax_aggregate", cls.TAX_LEVELS, "OTU"),
            ("scales", cls.SCALE_OPTIONS, "fixed"),
            ("out_format", cls.OUT_FORMATS, "pdf"),
        ):
            validation = cls._validate_choice(inputs, name, options, default)
            if validation is not True:
                return validation
        for name in ("plot_width", "plot_height"):
            validation = cls._validate_number(inputs, name, 1)
            if validation is not True:
                return validation
        base_validation = super().VALIDATE_INPUTS(inputs)
        if base_validation is not True:
            return base_validation
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "data": ("FILE", {"description": "Ampvis2 RDS dataset generated with ampvis2: load"}),
            },
            "optional": {
                "metadata_list": ("TSV", {"default": "", "description": _UNUSED_METADATA_LIST}),
                "tax_aggregate": (
                    "STRING",
                    {"default": "OTU", "options": cls.TAX_LEVELS, "description": "Taxonomic level used to aggregate OTUs"},
                ),
                "group_by": ("STRING", {"default": "", "description": "Discrete metadata variable used to group samples"}),
                "scales": (
                    "STRING",
                    {"default": "fixed", "options": cls.SCALE_OPTIONS, "description": "Axis scaling of the panels, one per sample or per group"},
                ),
                "out_format": ("STRING", {"default": "pdf", "options": cls.OUT_FORMATS, "description": "Plot output format"}),
                "plot_width": ("FLOAT", {"default": "", "min": 1, "description": "Optional plot width in cm"}),
                "plot_height": ("FLOAT", {"default": "", "min": 1, "description": "Optional plot height in cm"}),
            },
            "hidden": {"output": ("STRING", {})},
        }

class Ampvis2RankAbundanceNode(Ampvis2Script, CommandNode):
    """Generate ampvis2 rank-abundance curves by sample group."""

    LEGACY_NODE_ID = "ampvis2_rankabundance"
    DISPLAY_NAME = "ampvis2 rank abundance plot"
    REQUIRED_CONDA_PACKAGES = ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    CATEGORY = "metagenomics"
    DESCRIPTION = "Generate rank-abundance curves from grouped ampvis2 samples."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "ampvis2",
        "ampvis2 rank abundance plot",
        "amp_rankabundance",
        "rank abundance curve",
        "cumulative read abundance",
        "OTU rank abundance",
        "microbiome diversity",
    ]
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("plot",)
    REQUIRED_EXECUTABLES = ["Rscript"]
    DOCUMENTATION_URL = "https://kasperskytte.github.io/ampvis2/reference/amp_rankabundance.html"
    CITATION_DOIS = [AMPVIS2_CITATION_DOIS[0]]
    CITATION_URLS = [f"{DOI_URL}{AMPVIS2_CITATION_DOIS[0]}"]
    CITATION_TEXT = AMPVIS2_CITATION_TEXT
    VERSION = "2.8.11+galaxy2"
    CACHE_VERSION = "2.8.11-cm"
    SHELL = True
    SCRIPT_NAME = "rankabundance.R"

    OUT_FORMATS = ["pdf", "png", "svg"]

    @classmethod
    def _r_bool(cls, value: Any, default: bool = False) -> str:
        if value in (None, ""):
            value = default
        if isinstance(value, str):
            return "FALSE" if value.lower() in {"false", "0", "no"} else "TRUE"
        return "TRUE" if bool(value) else "FALSE"

    @classmethod
    def _out_format(cls, inputs: dict[str, Any]) -> str:
        out_format = str(inputs.get("out_format", "pdf") or "pdf")
        return out_format if out_format in cls.OUT_FORMATS else "pdf"

    @classmethod
    def _script_body(cls, inputs: dict[str, Any], out: str) -> str:
        out_format = cls._out_format(inputs)
        return "\n".join(
            [
                "library(ampvis2, quietly = TRUE)",
                f'data <- readRDS({_r_text(inputs.get("data", ""))})',
                "plot <- amp_rankabundance(",
                "    data,",
                f'    group_by = {_r_text(_r_name(inputs.get("group_by", ""), "group_by"))},',
                f"    showSD = {cls._r_bool(inputs.get('showSD'), True)},",
                f"    log10_x = {cls._r_bool(inputs.get('log10_x'), True)}",
                ")",
                f'ggsave({_r_text(f"{out}/plot.{out_format}")},',
                "    print(plot),",
                ",\n".join(_ggsave_options(inputs, out_format)),
                ")",
            ]
        )

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / f"plot.{cls._out_format(inputs)}"]

    @classmethod
    def _validate_number(cls, inputs: dict[str, Any], name: str, minimum: int | float) -> bool | str:
        raw = inputs.get(name)
        if raw in (None, ""):
            return True
        try:
            value = _number(raw)
        except (TypeError, ValueError):
            return f"{name} must be a number"
        if value < minimum:
            return f"{name} must be >= {minimum}"
        return True

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("data", "")).strip():
            return "data is required"
        if not str(inputs.get("group_by", "")).strip():
            return "group_by is required"
        name_problem = _metadata_name_problem(inputs, ("group_by",))
        if name_problem is not None:
            return name_problem
        out_format = str(inputs.get("out_format", "pdf") or "pdf")
        if out_format not in cls.OUT_FORMATS:
            return f"out_format must be one of: {', '.join(cls.OUT_FORMATS)}"
        for name in ("plot_width", "plot_height"):
            validation = cls._validate_number(inputs, name, 1)
            if validation is not True:
                return validation
        base_validation = super().VALIDATE_INPUTS(inputs)
        if base_validation is not True:
            return base_validation
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "data": ("FILE", {"description": "Ampvis2 RDS dataset generated with ampvis2: load"}),
                "group_by": ("STRING", {"description": "Discrete metadata variable used to group samples"}),
            },
            "optional": {
                "metadata_list": ("TSV", {"default": "", "description": _UNUSED_METADATA_LIST}),
                "showSD": ("BOOLEAN", {"default": True, "description": "Show standard deviation from mean intervals"}),
                "log10_x": (
                    "BOOLEAN",
                    {"default": True, "description": "Log10-transform the x axis to emphasize abundant OTUs"},
                ),
                "out_format": ("STRING", {"default": "pdf", "options": cls.OUT_FORMATS, "description": "Plot output format"}),
                "plot_width": ("FLOAT", {"default": "", "min": 1, "description": "Optional plot width in cm"}),
                "plot_height": ("FLOAT", {"default": "", "min": 1, "description": "Optional plot height in cm"}),
            },
            "hidden": {"output": ("STRING", {})},
        }

class Ampvis2RarecurveNode(Ampvis2Script, CommandNode):
    """Generate ampvis2 rarefaction curves for observed OTUs per sample."""

    LEGACY_NODE_ID = "ampvis2_rarecurve"
    DISPLAY_NAME = "ampvis2 rarefaction curve"
    REQUIRED_CONDA_PACKAGES = ["r-ampvis2", "r-readr", "bioconductor-phyloseq"]
    CATEGORY = "metagenomics"
    DESCRIPTION = "Generate rarefaction curves showing reads versus observed OTUs for ampvis2 samples."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "ampvis2",
        "ampvis2 rarefaction curve",
        "amp_rarecurve",
        "amp_rarefaction_curve",
        "rarefaction curve",
        "observed OTUs",
        "reads versus observed OTUs",
        "microbiome rarefaction",
    ]
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("plot",)
    REQUIRED_EXECUTABLES = ["Rscript"]
    DOCUMENTATION_URL = "https://kasperskytte.github.io/ampvis2/reference/amp_rarecurve.html"
    CITATION_DOIS = [AMPVIS2_CITATION_DOIS[0]]
    CITATION_URLS = [f"{DOI_URL}{AMPVIS2_CITATION_DOIS[0]}"]
    CITATION_TEXT = AMPVIS2_CITATION_TEXT
    VERSION = "2.8.11+galaxy2"
    CACHE_VERSION = "2.8.11-cm"
    SHELL = True
    SCRIPT_NAME = "rarecurve.R"

    FACET_SCALE_OPTIONS = ["fixed", "free", "free_x", "free_y"]
    OUT_FORMATS = ["pdf", "png", "svg"]

    @classmethod
    def _out_format(cls, inputs: dict[str, Any]) -> str:
        out_format = str(inputs.get("out_format", "pdf") or "pdf")
        return out_format if out_format in cls.OUT_FORMATS else "pdf"

    @classmethod
    def _script_body(cls, inputs: dict[str, Any], out: str) -> str:
        out_format = cls._out_format(inputs)
        args = [
            "    data",
            f"    stepsize = {_r_num(_given(inputs, 'stepsize', 1000), 'stepsize')}",
        ]
        if str(inputs.get("color_by", "") or "").strip():
            args.append(f'    color_by = {_r_text(_r_name(inputs.get("color_by"), "color_by"))}')
        if str(inputs.get("facet_by", "") or "").strip():
            args.append(f'    facet_by = {_r_text(_r_name(inputs.get("facet_by"), "facet_by"))}')
            if str(inputs.get("facet_scales", "") or "").strip():
                args.append(f'    facet_scales = {_r_text(inputs.get("facet_scales"))}')
        lines = [
            "library(ampvis2, quietly = TRUE)",
            f'data <- readRDS({_r_text(inputs.get("data", ""))})',
            "plot <- amp_rarecurve(",
            ",\n".join(args),
        ]
        lines.extend(
            [
                ")",
                f'ggsave({_r_text(f"{out}/plot.{out_format}")},',
                "    print(plot),",
                ",\n".join(_ggsave_options(inputs, out_format)),
                ")",
            ]
        )
        return "\n".join(lines)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / f"plot.{cls._out_format(inputs)}"]

    @classmethod
    def _validate_number(cls, inputs: dict[str, Any], name: str, minimum: int | float, default: Any = None) -> bool | str:
        raw = inputs.get(name, default)
        if raw in (None, ""):
            return True
        try:
            value = _number(raw)
        except (TypeError, ValueError):
            return f"{name} must be a number"
        if value < minimum:
            return f"{name} must be >= {minimum}"
        return True

    @classmethod
    def _validate_choice(cls, inputs: dict[str, Any], name: str, options: list[str], default: str) -> bool | str:
        value = str(inputs.get(name, default) or default)
        if value not in options:
            return f"{name} must be one of: {', '.join(options)}"
        return True

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("data", "")).strip():
            return "data is required"
        name_problem = _metadata_name_problem(inputs, ("color_by", "facet_by"))
        if name_problem is not None:
            return name_problem
        for name, options, default in (
            ("facet_scales", cls.FACET_SCALE_OPTIONS, "fixed"),
            ("out_format", cls.OUT_FORMATS, "pdf"),
        ):
            validation = cls._validate_choice(inputs, name, options, default)
            if validation is not True:
                return validation
        for name, minimum, default in (
            ("stepsize", 1, 1000),
            ("plot_width", 1, None),
            ("plot_height", 1, None),
        ):
            validation = cls._validate_number(inputs, name, minimum, default)
            if validation is not True:
                return validation
        base_validation = super().VALIDATE_INPUTS(inputs)
        if base_validation is not True:
            return base_validation
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "data": ("FILE", {"description": "Ampvis2 RDS dataset generated with ampvis2: load"}),
            },
            "optional": {
                "metadata_list": ("TSV", {"default": "", "description": _UNUSED_METADATA_LIST}),
                "stepsize": ("INT", {"default": 1000, "min": 1, "description": "Read-count increment between rarefaction points"}),
                "color_by": ("STRING", {"default": "", "description": "Metadata variable used to color sample curves"}),
                "facet_by": ("STRING", {"default": "", "description": "Metadata variable used to split curves into panels"}),
                "facet_scales": (
                    "STRING",
                    {
                        "default": "fixed",
                        "options": cls.FACET_SCALE_OPTIONS,
                        "description": "Axis scaling mode for faceted panels",
                    },
                ),
                "out_format": ("STRING", {"default": "pdf", "options": cls.OUT_FORMATS, "description": "Plot output format"}),
                "plot_width": ("FLOAT", {"default": "", "min": 1, "description": "Optional plot width in cm"}),
                "plot_height": ("FLOAT", {"default": "", "min": 1, "description": "Optional plot height in cm"}),
            },
            "hidden": {"output": ("STRING", {})},
        }


pin_contract(Ampvis2AlphaDiversityNode)
pin_contract(Ampvis2CoreNode)
pin_contract(Ampvis2OctaveNode)
pin_contract(Ampvis2RankAbundanceNode)
pin_contract(Ampvis2RarecurveNode)
