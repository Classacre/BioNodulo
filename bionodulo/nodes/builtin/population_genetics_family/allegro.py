"""Allegro linkage-analysis wrapper contract."""
# ruff: noqa: F403,F405
from __future__ import annotations

import unicodedata

from bionodulo.core.r_formula import r_number
from bionodulo.nodes.builtin._wrapped_tool_utils import *

from bionodulo.nodes.builtin.wrapped_phylogeny_assembly_family.evidence import pin_contract
from bionodulo.nodes.command_node import NodeConfigError


def _fractions(value: Any, count: int) -> list[str] | None:
    """The ``count`` numbers from 0 to 1 that ``value`` holds with '/' between them, or None.

    Allegro reads anything that is not a number as 0 without a word.
    """
    parts = [part.strip(" ") for part in str(value).split("/")]
    numbers = [r_number(part) for part in parts]
    if len(parts) != count or any(number is None or not 0 <= number <= 1 for number in numbers):
        return None
    return parts


# Allegro reads its option file as one option per line, words separated by
# white space, with no quoting: a value is written as one word or refused.
def _word_problem(name: str, value: Any) -> str | None:
    """Why ``value`` cannot be one word of Allegro's option file, or None."""
    text = str(value)
    if not text or any(character.isspace() or unicodedata.category(character) == "Cc" for character in text):
        return (
            f"Input '{name}' must not be empty or hold white space or control characters: Allegro's option "
            f"file separates words by white space and options by lines; got {text!r}"
        )
    return None


class AllegroNode(CommandNode):
    """Run Allegro linkage, haplotype, and IBD sharing analysis."""

    NODE_ID = "allegro"
    DISPLAY_NAME = "Allegro"
    REQUIRED_CONDA_PACKAGES = ["allegro"]
    CATEGORY = "linkage"
    DESCRIPTION = "Multipoint genetic linkage, haplotype, and IBD sharing analysis."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Allegro",
        "allegro",
        "multipoint linkage analysis",
        "haplotype analysis",
        "IBD sharing",
        "parametric linkage",
        "allele sharing",
        "Genehunter",
    ]
    RETURN_TYPES = ("FILE", "FILE", "FILE", "TXT", "TXT", "TXT", "TXT", "TXT")
    RETURN_NAMES = (
        "haplotypes",
        "linkage",
        "descent",
        "linear_expression",
        "combined_crossovers",
        "combined_scores",
        "pairwise_prior",
        "pairwise_posterior",
    )
    REQUIRED_EXECUTABLES = ["allegro"]
    DOCUMENTATION_URL = "https://www.decode.com/software/allegro/"
    CITATION_DOIS = ALLEGRO_CITATION_DOIS
    CITATION_URLS = [f"{DOI_URL}{doi}" for doi in ALLEGRO_CITATION_DOIS]
    CITATION_TEXT = ALLEGRO_CITATION_TEXT
    VERSION = "3+galaxy0"
    CACHE_VERSION = "3+galaxy0-outputs"
    SHELL = True
    # PAIRWISEIBD names its own files (prior and posterior) in the working folder.
    RUN_IN_NODE_OUTPUT_DIR = True

    ANALYSIS_MODES = ["haplotypes", "linkage"]
    LINKAGE_TYPES = ["defaults", "allele_sharing", "classical"]
    LINKAGE_MPTSPT = ["mpt", "spt"]
    LINEXP_OPTIONS = ["lin", "exp"]
    SCORING_OPTIONS = ["pairs", "all", "homoz", "mnallele", "robdom", "ps:mm/mf/ff"]
    WEIGHTING_OPTIONS = ["equal", "power:0.5"]
    STEPS_TYPES = ["STEPS", "STEPFILE", "MAXSTEPLENGTH"]
    PAIRWISE_TYPES = ["all", "genotyped", "affected", "informative"]
    UNIT_OPTIONS = ["recombination", "centimorgan"]

    @classmethod
    def _out_dir(cls, inputs: dict[str, Any]) -> str:
        return _out(inputs)

    @classmethod
    def _output_paths(cls, inputs: dict[str, Any]) -> dict[str, str]:
        out = cls._out_dir(inputs)
        return {
            "haplotypes": f"{out}/haplotypes.ihaplo",
            "linkage": f"{out}/linkage.fparam",
            "descent": f"{out}/descent.out",
            "linear_expression": f"{out}/linear_expression.txt",
            "combined_crossovers": f"{out}/combined_crossovers.txt",
            "combined_scores": f"{out}/combined_scores.txt",
        }

    @classmethod
    def _is_true(cls, inputs: dict[str, Any], name: str, default: bool = False) -> bool:
        value = inputs.get(name, default)
        if isinstance(value, str):
            return value.lower() in {"true", "1", "yes", "on"}
        return bool(value)

    @classmethod
    def _analysis_mode(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("analysis_mode", "linkage") or "linkage")

    @classmethod
    def _linkage_type(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("linkage_type", "defaults") or "defaults")

    @classmethod
    def _choice(cls, inputs: dict[str, Any], name: str, default: str) -> str:
        return str(inputs.get(name, default) or default)

    @classmethod
    def _pairwise_type(cls, inputs: dict[str, Any]) -> str:
        value = cls._choice(inputs, "pairwise_type", "all")
        # Saved workflows hold the word the node offered before; Allegro's is "genotyped".
        return "genotyped" if value == "genotype" else value

    @classmethod
    def _custom_model(cls, inputs: dict[str, Any]) -> bool:
        """Whether the run writes its own disease allele frequency and penetrances."""
        return (
            cls._analysis_mode(inputs) == "linkage"
            and cls._linkage_type(inputs) == "classical"
            and cls._is_true(inputs, "custom_freqs")
        )

    @classmethod
    def _scoring(cls, inputs: dict[str, Any]) -> str:
        scoring = cls._choice(inputs, "linkage_scoring", "pairs")
        if scoring != "ps:mm/mf/ff":
            return scoring
        return f"ps:{'/'.join(_fractions(inputs.get('ps_weights', ''), 3) or [])}"

    @classmethod
    def _number(cls, inputs: dict[str, Any], name: str, default: Any) -> str:
        """A number checked by VALIDATE_INPUTS, written as one word."""
        return str(inputs.get(name, default)).strip(" ")

    @classmethod
    def _path_inputs(cls, inputs: dict[str, Any]) -> list[str]:
        names = ["inp_ped", "inp_dat"]
        if str(inputs.get("inp_map", "")).strip():
            names.append("inp_map")
        if cls._analysis_mode(inputs) != "haplotypes" and cls._choice(inputs, "steps_type", "STEPS") == "STEPFILE":
            names.append("stepfile")
        return names

    @classmethod
    def _config_lines(cls, inputs: dict[str, Any]) -> list[str]:
        paths = cls._output_paths(inputs)
        for path in paths.values():
            problem = _word_problem("output", path)
            if problem is not None:
                raise NodeConfigError(problem)
        lines = [
            f"PREFILE {inputs.get('inp_ped', '')}",
            f"DATFILE {inputs.get('inp_dat', '')}",
        ]
        if str(inputs.get("inp_map", "")).strip():
            lines.append(f"MAPFILE {inputs.get('inp_map')}")
        lines.append("")

        if cls._analysis_mode(inputs) == "haplotypes":
            lines.append(f"HAPLOTYPE haplo.out {paths['haplotypes']} {paths['descent']} inher.out")
            if cls._is_true(inputs, "crossover"):
                # The combined file comes first, the file for each family second.
                lines.append(f"CROSSOVERRATE {paths['combined_crossovers']} fcombined.out")
        else:
            linkage_mptspt = cls._choice(inputs, "linkage_mptspt", "mpt")
            linkage_type = cls._linkage_type(inputs)
            opt_xlinked = str(inputs.get("xlinked", "") or "")
            if linkage_type == "allele_sharing":
                lines.append(
                    "MODEL "
                    f"{linkage_mptspt} "
                    f"{cls._choice(inputs, 'linkage_linexp', 'lin')} "
                    f"{cls._scoring(inputs)} "
                    f"{cls._choice(inputs, 'weighting', 'equal')} "
                    f"{paths['combined_scores']} {paths['linear_expression']}"
                )
            else:
                suffix = ""
                if cls._custom_model(inputs):
                    penetrances = _fractions(inputs.get("par_pen", ""), 5 if opt_xlinked else 3) or []
                    suffix = f" freq:{cls._number(inputs, 'par_freq', 0)} pen:{'/'.join(penetrances)}"
                lines.append(
                    f"MODEL {linkage_mptspt} par {opt_xlinked}{suffix} het {paths['combined_scores']} {paths['linkage']}"
                )

            steps_type = cls._choice(inputs, "steps_type", "STEPS")
            if steps_type == "STEPFILE":
                lines.append(f"STEPFILE {inputs.get('stepfile', '')}")
            elif steps_type == "MAXSTEPLENGTH":
                lines.append(f"MAXSTEPLENGTH {cls._number(inputs, 'max_step_length', 2)}")
            else:
                lines.append(f"STEPS {cls._number(inputs, 'steps', 2)}")

        if cls._is_true(inputs, "sexspecific"):
            lines.append("SEXSPECIFIC on")
        lines.append(f"ENTROPY {'on' if cls._is_true(inputs, 'entropy') else 'off'}")
        lines.append(f"NPLEXACTP {'on' if cls._is_true(inputs, 'nplexactp') else 'off'}")

        if cls._is_true(inputs, "pairwise"):
            linkage_mptspt = cls._choice(inputs, "linkage_mptspt", "mpt")
            lines.append(f"PAIRWISEIBD {linkage_mptspt} {cls._pairwise_type(inputs)}")

        lines.extend(["MAXMEMORY 102400", f"UNIT {cls._choice(inputs, 'unit', 'recombination')}", "UNINFORMATIVE"])
        return lines

    @classmethod
    def build_config(cls, inputs: dict[str, Any]) -> str:
        """The option file this node hands to Allegro, as PREPARE_EXECUTION writes it."""
        return "\n".join(cls._config_lines(inputs)) + "\n"

    @classmethod
    def _config_path(cls, inputs: dict[str, Any]) -> str:
        return f"{cls._out_dir(inputs)}/allegro.conf"

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        validation = cls.VALIDATE_INPUTS(inputs)
        if validation is not True:
            raise NodeConfigError(str(validation))
        config = Path(cls._config_path(inputs))
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(cls.build_config(inputs), encoding="utf-8", newline="\n")

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        return " && ".join(
            [
                _shell_join(["mkdir", "-p", cls._out_dir(inputs)]),
                _shell_join(["allegro", cls._config_path(inputs)]),
            ]
        )

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        if cls._analysis_mode(inputs) == "haplotypes":
            outputs = [out / "haplotypes.ihaplo", out / "descent.out"]
            if cls._is_true(inputs, "crossover"):
                outputs.append(out / "combined_crossovers.txt")
        else:
            per_family = "linear_expression.txt" if cls._linkage_type(inputs) == "allele_sharing" else "linkage.fparam"
            outputs = [out / per_family, out / "combined_scores.txt"]
        if cls._is_true(inputs, "pairwise"):
            suffix = cls._choice(inputs, "linkage_mptspt", "mpt")
            outputs.extend([out / f"prior.{suffix}", out / f"posterior.{suffix}"])
        return outputs

    @classmethod
    def MAP_PLANNED_OUTPUTS(cls, planned_paths: list[Path]) -> dict[str, Path]:
        # Each mode writes its own files, so a file goes to its port by name, not by place.
        ports = {
            "haplotypes.ihaplo": "haplotypes",
            "linkage.fparam": "linkage",
            "descent.out": "descent",
            "linear_expression.txt": "linear_expression",
            "combined_crossovers.txt": "combined_crossovers",
            "combined_scores.txt": "combined_scores",
            "prior.mpt": "pairwise_prior",
            "prior.spt": "pairwise_prior",
            "posterior.mpt": "pairwise_posterior",
            "posterior.spt": "pairwise_posterior",
        }
        return {ports[Path(path).name]: Path(path) for path in planned_paths}

    async def run(self, **kwargs: Any) -> Any:
        planned = [Path(path) for path in await super().run(**kwargs)]
        return {"outputs": {name: str(path) for name, path in self.__class__.MAP_PLANNED_OUTPUTS(planned).items()}}

    @classmethod
    def _validate_choice(cls, inputs: dict[str, Any], name: str, default: str, options: list[str]) -> bool | str:
        value = str(inputs.get(name, default) or default)
        if value not in options:
            return f"{name} must be one of: {', '.join(options)}"
        return True

    @classmethod
    def _validate_min(cls, inputs: dict[str, Any], name: str, default: int | float, minimum: int | float) -> bool | str:
        value = r_number(inputs.get(name, default))
        if value is None:
            return f"{name} must be numeric"
        if value < minimum:
            return f"{name} must be >= {minimum:g}"
        return True

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("inp_ped", "")).strip():
            return "Pedigree input is required"
        if not str(inputs.get("inp_dat", "")).strip():
            return "Recombination data input is required"
        for name, default, options in [
            ("analysis_mode", "linkage", cls.ANALYSIS_MODES),
            ("linkage_mptspt", "mpt", cls.LINKAGE_MPTSPT),
            ("linkage_type", "defaults", cls.LINKAGE_TYPES),
            ("linkage_linexp", "lin", cls.LINEXP_OPTIONS),
            ("linkage_scoring", "pairs", cls.SCORING_OPTIONS),
            ("weighting", "equal", cls.WEIGHTING_OPTIONS),
            ("steps_type", "STEPS", cls.STEPS_TYPES),
            ("pairwise_type", "all", cls.PAIRWISE_TYPES),
            ("unit", "recombination", cls.UNIT_OPTIONS),
        ]:
            checked = {**inputs, "pairwise_type": cls._pairwise_type(inputs)}
            result = cls._validate_choice(checked, name, default, options)
            if result is not True:
                return result
        if str(inputs.get("steps_type", "STEPS") or "STEPS") == "STEPFILE" and not str(inputs.get("stepfile", "")).strip():
            return "stepfile is required when steps_type is STEPFILE"
        for name, default, minimum in [
            ("steps", 2, 1),
            ("sim_npre", 1, 1),
            ("sim_rep", 1, 1),
            ("sim_err", 0, 0),
            ("sim_yield", 1, 0),
            ("sim_het", 0, 0),
        ]:
            result = cls._validate_min(inputs, name, default, minimum)
            if result is not True:
                return result
        step = r_number(inputs.get("max_step_length", 2))
        if step is None:
            return "max_step_length must be numeric"
        if step <= 0:
            return f"max_step_length {step:g} is not possible: give an interval in cM above 0"
        xlinked = str(inputs.get("xlinked", "") or "")
        if xlinked not in {"", "X"}:
            return "xlinked must be one of: '' (autosomal), X"
        if xlinked and not cls._custom_model(inputs):
            return (
                "xlinked 'X' takes effect only in a classical linkage run with custom_freqs and five penetrances: "
                "set those, or leave xlinked empty and mark the data as sex-linked in the data file"
            )
        if cls._custom_model(inputs):
            par_freq = r_number(inputs.get("par_freq", 0))
            if par_freq is None:
                return "par_freq must be numeric"
            if not 0 <= par_freq <= 1:
                return "par_freq must be between 0 and 1"
            if par_freq == 0:
                return "par_freq 0 describes no disease allele: give its frequency, above 0 and at most 1"
            count, example = (5, "0.01/0.9/0.9/0.01/0.9") if xlinked else (3, "0.01/0.9/0.9")
            penetrances = str(inputs.get("par_pen", ""))
            if _fractions(penetrances, count) is None:
                return (
                    f"par_pen '{penetrances}' must be {count} numbers between 0 and 1 separated by '/', "
                    f"such as {example}"
                )
        if (
            cls._analysis_mode(inputs) == "linkage"
            and cls._linkage_type(inputs) == "allele_sharing"
            and cls._choice(inputs, "linkage_scoring", "pairs") == "ps:mm/mf/ff"
            and _fractions(inputs.get("ps_weights", ""), 3) is None
        ):
            return (
                f"ps_weights '{inputs.get('ps_weights', '')}' must be three numbers between 0 and 1 for the scoring "
                "choice ps:mm/mf/ff, such as 1/0/0.5"
            )
        if inputs.get("par_het") and r_number(inputs.get("par_het")) is None:
            return "par_het must be numeric"
        if str(inputs.get("sim_dloc", "")).strip():
            result = cls._validate_min(inputs, "sim_dloc", 0, 0)
            if result is not True:
                return result
        if cls._is_true(inputs, "simulate"):
            return (
                "simulate is not available: Allegro cannot simulate in a run that also analyses, "
                "so switch simulate off"
            )
        for name in cls._path_inputs(inputs):
            problem = _word_problem(name, inputs.get(name, ""))
            if problem is not None:
                return problem
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "inp_ped": ("FILE", {"description": "Linkage pedigree input file"}),
                "inp_dat": ("FILE", {"description": "Linkage data/recombination frequency input file"}),
            },
            "optional": {
                "inp_map": (
                    "FILE",
                    {
                        "default": "",
                        "description": (
                            "No effect: Allegro 2 reads a map file only with its deCODE input files; "
                            "here the marker positions come from the data file"
                        ),
                    },
                ),
                "analysis_mode": (
                    "STRING",
                    {"default": "linkage", "options": cls.ANALYSIS_MODES, "description": "Run haplotype reconstruction or linkage analysis"},
                ),
                "crossover": ("BOOLEAN", {"default": False, "description": "Report combined crossover rates for haplotypes"}),
                "linkage_mptspt": (
                    "STRING",
                    {"default": "mpt", "options": cls.LINKAGE_MPTSPT, "description": "Use multipoint or single-point IBD probabilities"},
                ),
                "linkage_type": (
                    "STRING",
                    {"default": "defaults", "options": cls.LINKAGE_TYPES, "description": "Galaxy linkage analysis type"},
                ),
                "linkage_linexp": (
                    "STRING",
                    {"default": "lin", "options": cls.LINEXP_OPTIONS, "description": "Linear or exponential allele-sharing model"},
                ),
                "linkage_scoring": (
                    "STRING",
                    {
                        "default": "pairs",
                        "options": cls.SCORING_OPTIONS,
                        "description": "Allele-sharing scoring function; ps:mm/mf/ff takes its weights from ps_weights",
                    },
                ),
                "weighting": (
                    "STRING",
                    {"default": "equal", "options": cls.WEIGHTING_OPTIONS, "description": "Allele-sharing weighting function"},
                ),
                "custom_freqs": (
                    "BOOLEAN",
                    {"default": False, "description": "Set your own allele frequency and penetrances (classical linkage)"},
                ),
                "par_freq": (
                    "FLOAT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 1,
                        "description": "Disease allele frequency, above 0 (needed with custom_freqs)",
                    },
                ),
                "par_pen": (
                    "STRING",
                    {
                        "default": "",
                        "description": (
                            "Penetrances from 0 to 1 separated by '/' (needed with custom_freqs): three, such as "
                            "0.01/0.9/0.9, or five with xlinked X (three female, then two male)"
                        ),
                    },
                ),
                "par_het": (
                    "FLOAT",
                    {
                        "default": "",
                        "description": (
                            "No effect: Allegro takes no heterogeneity value; the parametric model always "
                            "estimates heterogeneity itself"
                        ),
                    },
                ),
                "steps_type": (
                    "STRING",
                    {"default": "STEPS", "options": cls.STEPS_TYPES, "description": "Marker interval calculation mode"},
                ),
                "steps": ("INT", {"default": 2, "min": 1, "description": "Calculations between adjacent markers"}),
                "stepfile": ("FILE", {"default": "", "description": "Positions file for STEPFILE mode"}),
                "max_step_length": ("FLOAT", {"default": 2, "min": 0, "description": "Periodic cM interval above 0 for MAXSTEPLENGTH mode"}),
                "xlinked": (
                    "STRING",
                    {
                        "default": "",
                        "options": ["", "X"],
                        "description": (
                            "X-linked disease model: only for classical linkage with custom_freqs and five "
                            "penetrances. Otherwise the sex-linked flag in the data file decides"
                        ),
                    },
                ),
                "entropy": ("BOOLEAN", {"default": False, "description": "Calculate entropy"}),
                "nplexactp": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "description": (
                            "Exact non-parametric p-values: only allele-sharing runs with the exp model compute them"
                        ),
                    },
                ),
                "pairwise": ("BOOLEAN", {"default": False, "description": "Pairwise IBD analysis, with prior and posterior files"}),
                "pairwise_type": (
                    "STRING",
                    {"default": "all", "options": cls.PAIRWISE_TYPES, "description": "Pairwise IBD weighting mode"},
                ),
                "simulate": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "description": (
                            "Not available: Allegro cannot simulate in a run that also analyses, "
                            "so a run with this on is refused"
                        ),
                    },
                ),
                "sim_dloc": ("FLOAT", {"default": "", "min": 0, "description": "No effect: simulate is not available"}),
                "sim_npre": ("INT", {"default": 1, "min": 1, "description": "No effect: simulate is not available"}),
                "sim_rep": ("INT", {"default": 1, "min": 1, "description": "No effect: simulate is not available"}),
                "sim_err": ("FLOAT", {"default": 0, "min": 0, "description": "No effect: simulate is not available"}),
                "sim_yield": ("FLOAT", {"default": 1, "min": 0, "description": "No effect: simulate is not available"}),
                "sim_het": ("FLOAT", {"default": 0, "min": 0, "description": "No effect: simulate is not available"}),
                "sexspecific": ("BOOLEAN", {"default": False, "description": "Use separate male and female marker maps (the data file then needs a second line of distances, male first)"}),
                "unit": (
                    "STRING",
                    {"default": "recombination", "options": cls.UNIT_OPTIONS, "description": "Distance unit used in the data file"},
                ),
                "ps_weights": (
                    "STRING",
                    {
                        "default": "",
                        "description": (
                            "The three weights (mm/mf/ff, from 0 to 1) of the scoring choice ps:mm/mf/ff, "
                            "such as 1/0/0.5"
                        ),
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

pin_contract(AllegroNode)

__all__ = ["AllegroNode"]
