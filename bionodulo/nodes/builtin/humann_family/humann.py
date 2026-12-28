"""HUMAnN 3.9 functional profiling."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from bionodulo.nodes.builtin.metagenomics_family.adapter import (
    MetagenomicsCommandNode,
    add_flag,
    path_value,
    validate_choice,
    validate_int,
    validate_number,
)
from bionodulo.nodes.packed_files import tell_the_step

# So much of the profile is looked at: some twenty thousand lines. MetaPhlAn writes the species behind all higher ranks.
_PROFILE_START = 4 * 1024 * 1024
# So much of HUMAnN's log: it chooses the species before it searches, near the beginning.
_LOG_START = 4 * 1024 * 1024
_NONE_SELECTED = "No species were selected from the prescreen."
_NONE_IN_DATABASE = "None of the species selected from the prescreen were found in the ChocoPhlAn database."


def _is_number(columns: list[str], at: int) -> bool:
    try:
        float(columns[at])
    except (IndexError, ValueError):
        return False
    return True


def _place_humann_takes(columns: list[str], ended: bool) -> int:
    """Where HUMAnN 3.9 looks for the abundance in a line (get_abundance in humann/search/prescreen.py).

    It takes the last column if that holds only digits, "." and "e-", else the
    one before. It looks before it cuts the line end off, so that the last
    column counts only in a last line without one (not *ended*).
    """
    last = columns[-1].replace(".", "").replace("e-", "")
    return len(columns) - (1 if not ended and last.isdigit() else 2)


def _looks_like_tax_id(text: str) -> bool:
    """Whether *text* is a number or numbers with "|" between them, and neither a share of the reads nor nothing."""
    return re.fullmatch(r"\d[\d|]*", text) is not None and text != "0"


def _start_of(path: Path, size: int) -> str:
    """The first *size* characters of a text, without a line that they cut off."""
    with path.open(encoding="utf-8") as handle:
        text = handle.read(size)
        return text[: text.rfind("\n") + 1] if handle.read(1) else text


def _names_in(line: str) -> list[str]:
    """The names of the columns if *line* holds them. Some profiles have spaces between them, and tabs in the lines below."""
    text = line.lstrip("#")
    names = [name.strip() for name in (text.split("\t") if "\t" in text else text.split())]
    return names if names[:1] == ["clade_name"] else []


def _places_of_abundance(names: list[str], species: list[list[str]]) -> list[int | None]:
    """Where the abundance stands in each line of *species*: by the names, else by the shape. None in doubt."""
    named = names.index("relative_abundance") if "relative_abundance" in names else None
    # Without that name the names are those of samples, in a joined table. Its second column can hold whole numbers too.
    tax_ids = (
        "tax" in names[1].lower()
        if len(names) > 1
        else all(len(columns) > 1 and _looks_like_tax_id(columns[1]) for columns in species)
    )
    # The abundance, the coverage and the number of reads.
    read_statistics = not names and tax_ids and all(len(line) == 5 and line[4].isdigit() for line in species)

    def place(columns: list[str]) -> int | None:
        if named is not None and _is_number(columns, named):
            return named
        if len(columns) == 2 and _is_number(columns, 1):
            return 1
        if (read_statistics or (tax_ids and len(columns) == 3)) and _is_number(columns, 2):
            return 2
        return None

    return [place(columns) for columns in species]


def _misread(path: Path) -> str | None:
    """Why HUMAnN takes something else for the abundance of a species in this profile; None when it does not, or in doubt.

    HUMAnN reads every line that names a species, and never the names of the
    columns. A file that it cannot read as text ends its run with an error.
    """
    try:
        lines = _start_of(path, _PROFILE_START).split("\n")
    except (OSError, UnicodeDecodeError):
        return None
    names = next((found for line in lines if (found := _names_in(line))), [])
    at = [number for number, line in enumerate(lines) if "s__" in line and line[0] not in "#\t"]
    # Only the analysis type clade_profiles writes the names of the markers in a line above the numbers of each clade.
    if at and all(number and lines[number - 1].startswith("\t") for number in at):
        return (
            "it lists the markers of each clade and no abundances, and HUMAnN would take the number of a marker for the "
            "abundance of a species. Run MetaPhlAn with the analysis type rel_ab and use that profile"
        )
    species = [lines[number].split("\t") for number in at]
    for number, columns, place in zip(at, species, _places_of_abundance(names, species), strict=True):
        if place is None or place == _place_humann_takes(columns, ended=number < len(lines) - 1):
            continue
        if place == len(columns) - 1:
            return (
                "its lines end with the abundance, and HUMAnN would take the column before it, such as the tax id. Run "
                "MetaPhlAn with the analysis type rel_ab and without --use_group_representative and --legacy-output, and "
                "use that profile as it is"
            )
        return (
            "it has more columns after the abundance, as a profile with read statistics has, and HUMAnN would take one of "
            "them for the abundance, such as the coverage. Run MetaPhlAn with the analysis type rel_ab and use that profile"
        )
    return None


class HUMAnNNode(MetagenomicsCommandNode):
    """Profile gene families and pathways using explicit reference databases."""

    #: HUMAnN MUST NOT share an environment with anything that needs bowtie2.
    #: The bioconda `humann` package vendors bowtie2 2.2.3 binaries at the SAME
    #: file paths the real `bowtie2` package owns -- `bin/bowtie2-build-s` is
    #: listed in both conda-meta records of a solved env. Whichever unpacks last
    #: wins, so an env that locks bowtie2 2.5.5 can still expose 2.2.3 on PATH.
    #: That is how `bowtie2-build --threads` died as "Encountered internal
    #: Bowtie 2 exception (#1)": `--threads` did not exist until 2.3. Confirmed
    #: by reading conda-meta in the solved env, not inferred from the symptom.
    ENVIRONMENT = {"type": "pixi", "name": "humann"}

    NODE_ID = "humann"
    DISPLAY_NAME = "HUMAnN"
    DESCRIPTION = "Profile microbial gene families and pathways from reads plus an explicit taxonomic profile."
    SEARCH_ALIASES = ["BioNodulo builtin", "HUMAnN 3", "gene families", "pathways", "functional profiling"]
    RETURN_TYPES = ("HUMANN_OUTPUT", "TSV", "TSV", "TSV", "TXT")
    RETURN_NAMES = ("output_dir", "genefamilies", "pathabundance", "pathcoverage", "log")
    REQUIRED_EXECUTABLES = ["humann"]
    # `python` is listed so the 3.12 pin in PACKAGE_MIN_VERSIONS reaches this
    # environment: the bioconda humann build targets 3.12 but does not say so.
    # `metaphlan` is listed so the release HUMAnN can work with reaches it
    # (CLASS_NAMED_ENVIRONMENT_VERSIONS). HUMAnN asks it for its version before
    # every run, also when a profile is given, and MetaPhlAn 4.1.1 imports
    # distutils when it starts, which Python 3.12 has only through `setuptools`.
    REQUIRED_CONDA_PACKAGES = ["humann", "python", "metaphlan", "setuptools"]
    VERSION = "3.9"
    CACHE_VERSION = "3.9-species-of-the-profile"
    BIOCONDA_VERSION = VERSION
    BIOCONDA_CONSTRAINT = "humann=3.9"
    BIOCONDA_PACKAGE_URL = "https://anaconda.org/bioconda/humann/files?version=3.9"
    GIT_URL = "https://github.com/biobakery/humann.git"
    GIT_COMMIT = "9c6dfef873837c0ed281e1093718769d1aea98c9"
    UPSTREAM_TAG = "v3.9"
    UPSTREAM_SOURCE = "setup.py; humann/humann.py; humann/config.py; readme.md"
    SOURCE_PATHS = ("setup.py", "humann/humann.py", "humann/config.py", "readme.md")
    SOURCE_REVISION = GIT_COMMIT
    SOURCE_URL = f"{GIT_URL}/blob/{GIT_COMMIT}"
    AUDIT_STATUS = "contract-checked-no-binary-execution"
    DOCUMENTATION_URL = "https://github.com/biobakery/humann/blob/9c6dfef873837c0ed281e1093718769d1aea98c9/readme.md"
    CITATION_DOIS = ["10.7554/eLife.65088", "10.1371/journal.pcbi.1002358"]
    CITATION_URLS = [
        "https://doi.org/10.7554/eLife.65088",
        "https://doi.org/10.1371/journal.pcbi.1002358",
    ]
    CITATION_TEXT = "bioBakery 3 and the HUMAnN metabolic reconstruction framework."
    REQUIRED_PATH_INPUTS = ("input", "taxonomic_profile", "nucleotide_database", "protein_database")
    INPUT_FORMATS = ("fastq", "fastq.gz", "fasta", "fasta.gz")
    MEMORY_MODES = ("minimum", "maximum")
    SEARCH_MODES = ("uniref50", "uniref90")
    TRANSLATED_ALIGNERS = ("diamond", "rapsearch", "usearch")
    CHOCOPHLAN_RELEASE_TOKEN = "v201901_v31"
    CHOCOPHLAN_SEQUENCE_SUFFIXES = (".ffn", ".ffn.gz")
    CHOCOPHLAN_FILENAME_PREFIXES = ("g__",)
    UNIREF_RELEASE_TOKEN = "201901b"
    TRANSLATED_DATABASE_EXTENSIONS = {
        "diamond": ".dmnd",
        "rapsearch": ".info",
        "usearch": ".udb",
    }
    GENERATED_BOWTIE2_INDEX_SUFFIXES = (
        ".1.bt2",
        ".2.bt2",
        ".3.bt2",
        ".4.bt2",
        ".rev.1.bt2",
        ".rev.2.bt2",
    )
    SIDECAR_POLICY = (
        "For the raw-read contract, the nucleotide directory contains ChocoPhlAn "
        "v201901_v31 pangenome sequence members. HUMAnN merges the selected members and "
        "builds Bowtie2 indexes in its temporary output directory, so Bowtie2 index files "
        "are not input sidecars. The protein directory must contain a UniRef 201901b database "
        "formatted for the selected translated aligner (.dmnd for DIAMOND, .udb for USEARCH, "
        "or a RAPSearch basename plus .info sidecar)."
    )
    EXIT_SEMANTICS = (
        "HUMAnN exits nonzero for unreadable inputs, unavailable dependencies, incompatible databases, "
        "or output failures; BioNodulo additionally verifies the native output directory, tables, and log."
    )

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input": (
                    "FILE",
                    {"description": "One FASTA/FASTQ file; upstream requires paired reads to be concatenated first"},
                ),
                "taxonomic_profile": (
                    "METAPHLAN_PROFILE",
                    {
                        "description": (
                            "MetaPhlAn profile of the same sample. Only the species it lists at or above the "
                            "prescreen threshold are searched in the nucleotide database; reads that match none "
                            "of them go to the protein search. Make it with analysis type rel_ab: the step refuses "
                            "a profile in which HUMAnN would take another column for the abundance"
                        )
                    },
                ),
                "nucleotide_database": ("DIRECTORY", {"description": "ChocoPhlAn nucleotide database directory"}),
                "protein_database": ("DIRECTORY", {"description": "UniRef translated-search database directory"}),
            },
            "optional": {
                "threads": ("INT", {"default": 1, "min": 1}),
                "input_format": ("STRING", {"options": list(cls.INPUT_FORMATS)}),
                "search_mode": ("STRING", {"options": list(cls.SEARCH_MODES)}),
                "memory_use": ("STRING", {"default": "minimum", "options": list(cls.MEMORY_MODES)}),
                "prescreen_threshold": (
                    "FLOAT",
                    {
                        "default": 0.01,
                        "min": 0.0,
                        "max": 100.0,
                        "description": (
                            "Smallest abundance in the profile, in percent, for a species to be searched in the "
                            "nucleotide database. A higher value searches fewer species there and leaves more "
                            "reads to the protein search"
                        ),
                    },
                ),
                "translated_alignment": (
                    "STRING",
                    {"default": "diamond", "options": list(cls.TRANSLATED_ALIGNERS)},
                ),
                "output_max_decimals": ("INT", {"default": 10, "min": 0}),
                "remove_temp_output": ("BOOLEAN", {"default": False}),
                "remove_stratified_output": ("BOOLEAN", {"default": False}),
                "remove_column_description_output": ("BOOLEAN", {"default": False}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def results_dir(cls, inputs: dict[str, Any]) -> Path:
        return cls.output_dir(inputs) / "output"

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_dir = Path(output_dir) / cls.NODE_ID
        results_dir = node_dir / "output"
        return [
            results_dir,
            results_dir / "humann_genefamilies.tsv",
            results_dir / "humann_pathabundance.tsv",
            results_dir / "humann_pathcoverage.tsv",
            node_dir / "humann.log",
        ]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        if inputs.get("input_format") is not None:
            validation = validate_choice(inputs["input_format"], "input_format", cls.INPUT_FORMATS)
            if validation is not True:
                return validation
        if inputs.get("search_mode") is not None:
            validation = validate_choice(inputs["search_mode"], "search_mode", cls.SEARCH_MODES)
            if validation is not True:
                return validation
        for key, value, choices in (
            ("memory_use", inputs.get("memory_use", "minimum"), cls.MEMORY_MODES),
            ("translated_alignment", inputs.get("translated_alignment", "diamond"), cls.TRANSLATED_ALIGNERS),
        ):
            validation = validate_choice(value, key, choices)
            if validation is not True:
                return validation
        for key, default, minimum in (("threads", 1, 1), ("output_max_decimals", 10, 0)):
            validation = validate_int(inputs.get(key, default), key, minimum=minimum)
            if validation is not True:
                return validation
        return validate_number(
            inputs.get("prescreen_threshold", 0.01),
            "prescreen_threshold",
            minimum=0.0,
            maximum=100.0,
        )

    @classmethod
    def _misread_profile(cls, inputs: dict[str, Any]) -> str | None:
        profile = Path(path_value(inputs.get("taxonomic_profile")))
        why = _misread(profile) if profile.is_file() else None
        return why and f"HUMAnN cannot use the species profile {profile.name}: {why}"

    @classmethod
    def CHECK_FILES(cls, inputs: dict[str, Any]) -> None:
        super().CHECK_FILES(inputs)
        if (refusal := cls._misread_profile(inputs)) is not None:
            raise ValueError(refusal)

    @classmethod
    def IS_CHANGED(cls, inputs: dict[str, Any]) -> Any:
        """Nothing for a profile that HUMAnN reads right: only a result made from another one must not be used again."""
        return "a profile that HUMAnN misreads is refused" if cls._misread_profile(inputs) else None

    @classmethod
    def _materialized_database_entries(cls, inputs: dict[str, Any], key: str, label: str) -> list[Path] | None:
        """Return a materialized database directory's direct members, if available."""

        database = Path(path_value(inputs.get(key)))
        if not database.exists():
            # Staging can materialize a declared directory after node validation.
            return None
        if not database.is_dir():
            raise ValueError(f"HUMAnN {label} database must be a directory: {database}")
        entries = sorted(database.iterdir(), key=lambda path: path.name)
        if not entries:
            raise ValueError(f"HUMAnN {label} database is empty: {database}")
        return entries

    @classmethod
    def _validate_release_members(
        cls,
        entries: list[Path],
        release_token: str,
        label: str,
    ) -> None:
        """Mirror HUMAnN's requirement that one database directory contains one release."""

        wrong_release = [entry.name for entry in entries if release_token not in entry.name]
        if wrong_release:
            raise ValueError(
                f"HUMAnN {label} database has member(s) outside required release {release_token}: "
                + ", ".join(wrong_release)
            )

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Fail early when a staged HUMAnN database cannot satisfy the selected native mode."""

        nucleotide_entries = cls._materialized_database_entries(
            inputs,
            "nucleotide_database",
            "ChocoPhlAn nucleotide",
        )
        if nucleotide_entries is not None:
            cls._validate_release_members(
                nucleotide_entries,
                cls.CHOCOPHLAN_RELEASE_TOKEN,
                "ChocoPhlAn nucleotide",
            )
            invalid_members = [
                entry
                for entry in nucleotide_entries
                if not (
                    entry.is_file()
                    and entry.name.startswith(cls.CHOCOPHLAN_FILENAME_PREFIXES)
                    and entry.name.endswith(cls.CHOCOPHLAN_SEQUENCE_SUFFIXES)
                )
            ]
            if invalid_members:
                raise ValueError(
                    "HUMAnN ChocoPhlAn database contains non-pangenome sequence member(s); "
                    "expected release-matched g__*.ffn or g__*.ffn.gz files: "
                    + ", ".join(entry.name for entry in invalid_members)
                )

        protein_entries = cls._materialized_database_entries(
            inputs,
            "protein_database",
            "UniRef protein",
        )
        if protein_entries is None:
            return
        cls._validate_release_members(protein_entries, cls.UNIREF_RELEASE_TOKEN, "UniRef protein")
        aligner = str(inputs.get("translated_alignment", "diamond"))
        extension = cls.TRANSLATED_DATABASE_EXTENSIONS[aligner]
        formatted_members = [entry for entry in protein_entries if entry.is_file() and entry.name.endswith(extension)]
        if not formatted_members:
            raise ValueError(
                f"HUMAnN UniRef database is missing a release-matched {aligner} database member (*{extension})"
            )
        if aligner == "rapsearch":
            complete_members = [
                entry for entry in formatted_members if (entry.parent / entry.name[: -len(extension)]).is_file()
            ]
            if not complete_members:
                raise ValueError("HUMAnN RAPSearch database requires both each database basename and its .info sidecar")

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        node_dir = cls.output_dir(inputs)
        command = cls.checked_command(
            inputs,
            "humann",
            "--input",
            path_value(inputs.get("input")),
            "--output",
            str(node_dir / "output"),
            "--threads",
            str(inputs.get("threads", 1)),
            "--taxonomic-profile",
            path_value(inputs.get("taxonomic_profile")),
            "--nucleotide-database",
            path_value(inputs.get("nucleotide_database")),
            "--protein-database",
            path_value(inputs.get("protein_database")),
            "--prescreen-threshold",
            str(inputs.get("prescreen_threshold", 0.01)),
            "--memory-use",
            str(inputs.get("memory_use", "minimum")),
            "--translated-alignment",
            str(inputs.get("translated_alignment", "diamond")),
            "--output-basename",
            "humann",
            "--output-format",
            "tsv",
            "--output-max-decimals",
            str(inputs.get("output_max_decimals", 10)),
            "--o-log",
            str(node_dir / "humann.log"),
        )
        if inputs.get("input_format") is not None:
            command.extend(["--input-format", str(inputs["input_format"])])
        if inputs.get("search_mode") is not None:
            command.extend(["--search-mode", str(inputs["search_mode"])])
        add_flag(command, "--remove-temp-output", inputs.get("remove_temp_output"))
        add_flag(command, "--remove-stratified-output", inputs.get("remove_stratified_output"))
        add_flag(
            command,
            "--remove-column-description-output",
            inputs.get("remove_column_description_output"),
        )
        return command

    @classmethod
    def VERIFY_OUTPUTS(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Say when no species was searched. HUMAnN ends well then, and it can be right."""
        super().VERIFY_OUTPUTS(inputs, outputs)
        with outputs[-1].open(encoding="utf-8", errors="replace") as log:
            lines = set(log.read(_LOG_START).split("\n"))
        if _NONE_SELECTED in lines:
            why = f"none in it reaches the prescreen threshold of {inputs.get('prescreen_threshold', 0.01)} percent"
        elif _NONE_IN_DATABASE in lines:
            why = "none of those it selected is in the nucleotide database"
        else:
            return
        tell_the_step(
            "warn", f"HUMAnN used no species of the profile, because {why}. The result comes from the protein search alone"
        )
