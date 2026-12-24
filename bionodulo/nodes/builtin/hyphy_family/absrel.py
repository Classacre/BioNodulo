"""Focused owner for ``hyphy_absrel``."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.nodes.builtin._wrapped_tool_utils import *

from bionodulo.nodes.builtin.comparative_genomics_family.contracts import ToolsIUCCommandContract

# HyPhy takes its library of analyses (the files behind "absrel", and every file
# a batch file loads) from a folder "res" in the current folder when there is
# one, ahead of its installed library (getLibraryPath in HyPhy's src/mains/unix.cpp),
# and the current folder is the step folder, where another step can write. So the
# command looks up the installed library (HYPHY_PATH when the person set it, else
# share/hyphy next to the program) and names it with LIBPATH=, which overrides both.
# The other file HyPhy reads from its current folder, .hyphyinit, is refused by
# hyphy_start below, right before HyPhy starts.
def hyphy_library(program: str = "hyphy") -> str:
    """Shell text that sets hyphy_library to the library installed with ``program``, or stops the step.

    hyphy and HYPHYMPI are built from the same main() and installed side by
    side, with the library in share/hyphy under the same prefix. A missing
    program is named as such first: the library lookup would otherwise send the
    person to HYPHY_PATH, which cannot help.
    """
    return (
        f'{{ command -v {program} >/dev/null || '
        f'{{ echo "HyPhy\'s program {program} was not found on PATH; install HyPhy (the hyphy package)" >&2; '
        'exit 127; }; } && '
        f'hyphy_library="${{HYPHY_PATH:-$(dirname "$(command -v {program})")/../share/hyphy}}" && '
        '{ case "$hyphy_library" in /*) test -f "$hyphy_library/TemplateBatchFiles/files.lst" ;; *) false ;; esac || '
        '{ echo "HyPhy\'s installed library was not found at $hyphy_library; set HYPHY_PATH to the folder '
        'that holds TemplateBatchFiles" >&2; exit 1; }; }'
    )


HYPHY_LIBRARY = hyphy_library()
# Before any analysis, HyPhy also runs the file .hyphyinit of its current folder
# as a batch file when it can open one (main() in the same source file: prefFile
# is baseDir, the current folder unless USEPATH= is given, plus "/.hyphyinit";
# failing that, baseArgDir plus ".hyphyinit", where baseArgDir is by then the
# library LIBPATH= names, set when files.lst was read from it). So the first
# read is the step folder whatever LIBPATH= says, and the command stops, right
# before HyPhy starts, when the step folder holds a .hyphyinit (a link that
# leads nowhere included).
HYPHY_INIT_CHECK = (
    '{ test ! -e .hyphyinit && test ! -L .hyphyinit || '
    '{ echo "HyPhy would run .hyphyinit from its working folder as a batch file; remove it" >&2; exit 1; }; }'
)
HYPHY_LIBPATH = '"LIBPATH=$hyphy_library/"'


def hyphy_start(program: str = "hyphy", *, launcher: str = "") -> str:
    """The start of a HyPhy command: the .hyphyinit check, then ``launcher`` ``program`` with the library named.

    ``launcher`` is shell text the node wrote that goes right before the program
    (variable assignments, an mpirun prefix), ending in a space. The command
    runs after :func:`hyphy_library` has set the library.
    """
    return f"{HYPHY_INIT_CHECK} && {launcher}{program} {HYPHY_LIBPATH}"


HYPHY = hyphy_start()


def branch_selection_error(node_name: str, branch_sel: str) -> str:
    """The refusal of a branch choice that is not offered."""
    if branch_sel == "Unlabeled-branches":
        return "HyPhy has no branch choice 'Unlabeled-branches'; use 'Unlabeled branches' (with a space)"
    return f"Unsupported {node_name} branch selection: {branch_sel}"


def _site_numbers(value: Any) -> list[int] | None:
    """The sites a comma-separated list names, none for a blank one or "null"; None for any other text."""
    text = "" if value is None else str(value).strip()
    if text in ("", "null"):
        return []
    parts = [part.strip() for part in text.split(",") if part.strip()]
    if not parts or not all(part.isdecimal() and int(part) > 0 for part in parts):
        return None
    return [int(part) for part in parts]


def site_list_argument(value: Any) -> str:
    """``value`` as --limit-to-sites and --save-lf-for-sites take it: "null" for no sites, else ",5,10".

    HyPhy finds a site in the list only behind a comma, so the first site needs one too.
    """
    sites = _site_numbers(value)
    if sites is None:
        return str(value)
    return "".join(f",{site}" for site in sites) or "null"


def site_list_error(node_name: str, input_name: str, value: Any) -> str | None:
    """The refusal of a site list HyPhy would not read as written."""
    if _site_numbers(value) is None:
        return f"{node_name} {input_name} '{value}' is not a list of site numbers; write them like 5,6,7 (no ranges)"
    return None


# HyPhy 2.5.96 looks for ",<site>" in the list, so a site also matches where its number only begins a listed one.
SITE_LIST_NOTE = "HyPhy also takes a site whose number begins a listed one: 10 also selects site 1"


class HyPhyABSRELNode(ToolsIUCCommandContract):
    """Detect episodic diversifying selection with HyPhy aBSREL."""

    NODE_ID = "hyphy_absrel"
    DISPLAY_NAME = "HyPhy-aBSREL"
    REQUIRED_CONDA_PACKAGES = ["hyphy"]
    CATEGORY = "phylogeny"
    DESCRIPTION = "Detect episodic diversifying selection with adaptive Branch-Site Random Effects Likelihood."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "HyPhy",
        "aBSREL",
        "adaptive branch-site random effects likelihood",
        "episodic diversifying selection",
        "selection",
        "phylogenetics",
    ]
    RETURN_TYPES = ("TEXT", "JSON")
    RETURN_NAMES = ("absrel_md_report", "absrel_output")
    REQUIRED_EXECUTABLES = ["hyphy"]
    DOCUMENTATION_URL = "http://www.hyphy.org/methods/selection-methods/#absrel"
    CITATION_DOIS = HYPHY_ABSREL_CITATION_DOIS
    CITATION_URLS = [f"{DOI_URL}{doi}" for doi in HYPHY_ABSREL_CITATION_DOIS]
    CITATION_TEXT = HYPHY_ABSREL_CITATION_TEXT
    VERSION = "2.5.96"
    SHELL = True
    GENETIC_CODES = [
        "Universal",
        "Vertebrate-mtDNA",
        "Yeast-mtDNA",
        "Mold-Protozoan-mtDNA",
        "Invertebrate-mtDNA",
        "Ciliate-Nuclear",
        "Echinoderm-mtDNA",
        "Euplotid-Nuclear",
        "Alt-Yeast-Nuclear",
        "Ascidian-mtDNA",
        "Flatworm-mtDNA",
        "Blepharisma-Nuclear",
        "Chlorophycean-mtDNA",
        "Trematode-mtDNA",
        "Scenedesmus-obliquus-mtDNA",
        "Thraustochytrium-mtDNA",
        "Pterobranchia-mtDNA",
        "SR1-and-Gracilibacteria",
        "Pachysolen-Nuclear",
        "Mesodinium-Nuclear",
        "Peritrich-Nuclear",
        "Cephalodiscidae-mtDNA",
    ]
    BRANCH_SELECTIONS = ["All", "Internal", "Leaves", "Unlabeled branches", "specify"]
    MULTIPLE_HITS = ["None", "Double", "Double+Triple"]
    KILL_ZERO_LENGTHS = ["Yes", "Constrain", "No"]
    INPUT_EXTENSIONS = ["fasta", "fasta.gz", "nex"]

    @classmethod
    def _input_name(cls, inputs: dict[str, Any]) -> str:
        ext = str(inputs.get("input_ext", "fasta")).strip().lstrip(".") or "fasta"
        return f"input.{ext}"

    @classmethod
    def _branch_arg(cls, inputs: dict[str, Any]) -> str:
        branch_sel = str(inputs.get("branch_sel", "All") or "All")
        if branch_sel == "specify":
            return str(inputs.get("branch_label", "")).strip()
        return branch_sel

    @classmethod
    def _srv_enabled(cls, inputs: dict[str, Any]) -> bool:
        value = inputs.get("srv_enabled", True)
        if isinstance(value, str):
            return value.lower() in {"true", "yes", "1", "on"}
        return bool(value)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        out = _out(inputs)
        input_name = cls._input_name(inputs)
        commands: list[str] = [HYPHY_LIBRARY]
        if str(inputs.get("input_nhx", "")).strip():
            commands.append(_shell_join(["ln", "-s", str(inputs.get("input_nhx", "")), "input.nhx"]))
        commands.append(_shell_join(["ln", "-s", str(inputs.get("input_file", "")), input_name]))
        commands.append(_shell_join(["ln", "-s", f"{out}/absrel_output.json", f"{input_name}.aBSREL.json"]))

        cmd = [
            f"CPU={inputs.get('threads', 4)}",
            "absrel",
            "--alignment",
            f"./{input_name}",
        ]
        if str(inputs.get("input_nhx", "")).strip():
            cmd.extend(["--tree", "input.nhx"])
        cmd.extend(
            [
                "--code",
                str(inputs.get("gencodeid", "Universal") or "Universal"),
                "--branches",
                cls._branch_arg(inputs),
                "--output",
                f"{out}/absrel_output.json",
                "--multiple-hits",
                str(inputs.get("multiple_hits", "None") or "None"),
            ]
        )
        if cls._srv_enabled(inputs):
            cmd.extend(["--srv", "Yes", "--syn-rates", str(inputs.get("syn_rates", 3))])
        cmd.extend(
            [
                "--blb",
                str(inputs.get("blb", 1.0)),
                "--kill-zero-lengths",
                str(inputs.get("kill_zero_lengths", "Yes") or "Yes"),
                ">",
                f"{out}/absrel_stdout.md",
            ]
        )
        commands.append(f"{HYPHY} {_shell_join(cmd)}")
        return " && ".join(commands)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "absrel_stdout.md", out / "absrel_output.json"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("input_file", "")).strip():
            return "HyPhy-aBSREL alignment input is required"
        gencodeid = str(inputs.get("gencodeid", "Universal") or "Universal")
        if gencodeid not in cls.GENETIC_CODES:
            return f"Unsupported HyPhy genetic code: {gencodeid}"
        branch_sel = str(inputs.get("branch_sel", "All") or "All")
        if branch_sel not in cls.BRANCH_SELECTIONS:
            return branch_selection_error("HyPhy-aBSREL", branch_sel)
        if branch_sel == "specify" and not str(inputs.get("branch_label", "")).strip():
            return "HyPhy-aBSREL custom branch selection requires a branch label"
        multiple_hits = str(inputs.get("multiple_hits", "None") or "None")
        if multiple_hits not in cls.MULTIPLE_HITS:
            return f"Unsupported HyPhy-aBSREL multiple-hits mode: {multiple_hits}"
        if cls._srv_enabled(inputs):
            try:
                syn_rates = int(inputs.get("syn_rates", 3))
            except (TypeError, ValueError):
                return "HyPhy-aBSREL synonymous rate classes must be between 1 and 10"
            if syn_rates < 1 or syn_rates > 10:
                return "HyPhy-aBSREL synonymous rate classes must be between 1 and 10"
        kill_zero_lengths = str(inputs.get("kill_zero_lengths", "Yes") or "Yes")
        if kill_zero_lengths not in cls.KILL_ZERO_LENGTHS:
            return f"Unsupported HyPhy-aBSREL zero-length branch handling: {kill_zero_lengths}"
        try:
            threads = int(inputs.get("threads", 4))
        except (TypeError, ValueError):
            return "HyPhy-aBSREL threads must be a positive integer"
        if threads < 1:
            return "HyPhy-aBSREL threads must be a positive integer"
        try:
            blb = float(inputs.get("blb", 1.0))
        except (TypeError, ValueError):
            return "HyPhy-aBSREL BLB resampling value must be between 0.01 and 1"
        if not 0.01 <= blb <= 1:
            return f"HyPhy-aBSREL BLB resampling value must be between 0.01 and 1 (1 is no resampling), not {blb:g}"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_file": (
                    "FASTA",
                    {"description": "Codon alignment in FASTA, compressed FASTA, or NEXUS format"},
                ),
            },
            "optional": {
                "input_nhx": ("FILE", {"default": "", "description": "Optional Newick/NHX phylogenetic tree"}),
                "input_ext": (
                    "STRING",
                    {"default": "fasta", "options": cls.INPUT_EXTENSIONS, "advanced": True},
                ),
                "gencodeid": (
                    "STRING",
                    {
                        "default": "Universal",
                        "options": cls.GENETIC_CODES,
                        "description": "HyPhy genetic code for codon interpretation",
                    },
                ),
                "branch_sel": (
                    "STRING",
                    {
                        "default": "All",
                        "options": cls.BRANCH_SELECTIONS,
                        "description": "Branches to test for episodic diversifying selection",
                    },
                ),
                "branch_label": (
                    "STRING",
                    {"default": "", "description": "Custom branch label when branch selection is specify"},
                ),
                "multiple_hits": (
                    "STRING",
                    {
                        "default": "None",
                        "options": cls.MULTIPLE_HITS,
                        "description": "Multiple-hit correction mode",
                        "advanced": True,
                    },
                ),
                "blb": (
                    "FLOAT",
                    {
                        "default": 1.0,
                        "min": 0.01,
                        "max": 1,
                        "description": "Bag of little bootstrap resampling rate (1 is no resampling)",
                    },
                ),
                "srv_enabled": (
                    "BOOLEAN",
                    {"default": True, "description": "Enable synonymous rate variation modelling"},
                ),
                "syn_rates": (
                    "INT",
                    {"default": 3, "min": 1, "max": 10, "description": "Synonymous rate classes"},
                ),
                "kill_zero_lengths": (
                    "STRING",
                    {
                        "default": "Yes",
                        "options": cls.KILL_ZERO_LENGTHS,
                        "description": "Zero-length branch handling",
                        "advanced": True,
                    },
                ),
                "threads": ("INT", {"default": 4, "min": 1, "max": 128}),
            },
            "hidden": {"output": ("STRING", {})},
        }
