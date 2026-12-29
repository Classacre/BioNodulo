"""AMAS alignment manipulation wrapper contracts."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.core.paths import helper_folder, python_module_start
from bionodulo.nodes.builtin._wrapped_tool_utils import *
from bionodulo.nodes.command_node import NodeConfigError

from bionodulo.nodes.builtin.wrapped_phylogeny_assembly_family.evidence import pin_contract

AMAS_TOOL_DIR = "BIONODULO_AMAS_TOOL_DIR"
# The inputs are linked into this sub-folder of the step folder, never into the
# working folder itself: `python -m` puts the working folder first on the module
# path, so an input labelled like a module (argparse.py) would be imported as code.
AMAS_INPUT_DIR = "amas_inputs"
# Another step can still leave a module in the working folder itself:
# PYTHONSAFEPATH=1 leaves that folder off the module path from Python 3.11 on,
# python_module_start's code on every version.
AMAS_MODULE = ["PYTHONSAFEPATH=1", *python_module_start("amas.AMAS")]


def _plain_file_name(label: str) -> bool:
    """A label AMAS can stage under: one file name, not hidden, without path separators or control characters.

    The input is staged under `_safe_identifier(label)`, which strips surrounding
    whitespace first, so the leading-dot and empty checks read that staged name:
    ' ..' would otherwise pass and link the input into the working folder itself.
    """
    staged = _safe_identifier(label)
    return bool(staged) and not staged.startswith(".") and not any(
        character in "/\\" or ord(character) < 32 or ord(character) == 127 for character in label
    )


def _amas_command(parts: list[str]) -> str:
    """The AMAS call with its input format left for the shell to expand."""
    return _shell_join(parts).replace("'${IN_FORMAT}'", '"${IN_FORMAT}"')


class AMASSummaryNode(CommandNode):
    """Summarize sequence alignments with AMAS summary."""

    LEGACY_NODE_ID = "amas_summary"
    DISPLAY_NAME = "AMAS Summary"
    REQUIRED_CONDA_PACKAGES = ["amas"]
    CATEGORY = "phylogeny"
    DESCRIPTION = (
        "Calculate alignment summary statistics and optional per-taxon summaries with AMAS. "
        "Needs the helper check_interleaved.py from the Galaxy AMAS wrapper in a folder outside the "
        "workspace; give its path in the environment variable BIONODULO_AMAS_TOOL_DIR."
    )
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "AMAS",
        "amas summary",
        "alignment summary",
        "alignment manipulation",
        "phylogenomics",
        "missing data",
        "parsimony informative sites",
    ]
    RETURN_TYPES = ("TEXT", "DIRECTORY")
    RETURN_NAMES = ("summary_out", "taxon_summaries")
    REQUIRED_EXECUTABLES = ["python"]
    DOCUMENTATION_URL = "https://github.com/marekborowiec/AMAS"
    CITATION_DOIS = [AMAS_CITATION_DOI]
    CITATION_URLS = [f"{DOI_URL}{AMAS_CITATION_DOI}"]
    CITATION_TEXT = AMAS_CITATION_TEXT
    VERSION = "1.0+galaxy0"
    SHELL = True

    @classmethod
    def _input_format(cls, inputs: dict[str, Any]) -> str:
        input_format = str(inputs.get("input_format", "") or "")
        if input_format == "nex":
            return "nexus"
        if input_format in {"fasta", "phylip", "phylip-int", "nexus", "nexus-int"}:
            return input_format
        input_files = _as_list(inputs.get("input_files"))
        suffix = Path(input_files[0]).suffix.lower() if input_files else ""
        return {".nex": "nexus", ".nexus": "nexus", ".phy": "phylip", ".phylip": "phylip"}.get(
            suffix,
            "fasta",
        )

    @classmethod
    def _check_interleaved(cls, inputs: dict[str, Any]) -> str:
        """The Galaxy helper that tells interleaved from sequential alignments, from a folder set up on this machine."""
        folder = helper_folder(
            cls.NODE_ID,
            ["check_interleaved.py"],
            given=inputs.get("tool_directory"),
            input_name="tool_directory",
            environment=AMAS_TOOL_DIR,
            output=inputs.get("output"),
            error=NodeConfigError,
        )
        return str(folder / "check_interleaved.py")

    @classmethod
    def _labelled_inputs(cls, inputs: dict[str, Any]) -> list[tuple[str, str]]:
        """Each input's staging label with the input it came from."""
        files = _as_list(inputs.get("input_files"))
        labels = [("input_labels", label) for label in _as_list(inputs.get("input_labels"))]
        if not labels:
            labels = [("element_identifiers", label) for label in _as_list(inputs.get("element_identifiers"))]
        if not labels:
            labels = [("input_files", Path(path).name) for path in files]
        if len(labels) < len(files):
            labels.extend(("input_files", Path(path).name) for path in files[len(labels) :])
        return labels

    @classmethod
    def _safe_input_names(cls, inputs: dict[str, Any]) -> list[str]:
        return [_safe_identifier(label) for _, label in cls._labelled_inputs(inputs)]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        staged_names: set[str] = set()
        for name, label in cls._labelled_inputs(inputs):
            if not _plain_file_name(label):
                return (
                    f"Input '{name}': {label!r} is not a plain file name (no path separators, no leading dot, "
                    "no control characters); AMAS stages each input under its label"
                )
            staged = _safe_identifier(label)
            # Windows and macOS file systems ignore case: "Gene.fas" and
            # "gene.fas" are one file there.
            if staged.casefold() in staged_names:
                return (
                    f"Input '{name}': {label!r} is staged as {staged!r} like an earlier input; "
                    "AMAS needs a distinct name per input"
                )
            staged_names.add(staged.casefold())
        return True

    @classmethod
    def _stage_inputs(cls, files: list[str], safe_names: list[str]) -> list[str]:
        """Commands that link each input into the staging sub-folder, and the staged paths in the same order."""
        staged = [f"{AMAS_INPUT_DIR}/{safe_name}" for safe_name in safe_names]
        commands = [_shell_join(["mkdir", "-p", AMAS_INPUT_DIR])]
        commands.extend(
            _shell_join(["ln", "-sfn", path, target]) for path, target in zip(files, staged, strict=False)
        )
        return commands

    @classmethod
    def _in_format_command(cls, inputs: dict[str, Any], files: list[str], input_format: str) -> str:
        check = _shell_join(["python", cls._check_interleaved(inputs), *files, "--format", input_format])
        return f"IN_FORMAT=$({check})"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        files = _as_list(inputs.get("input_files"))
        safe_names = cls._safe_input_names(inputs)
        staged = [f"{AMAS_INPUT_DIR}/{safe_name}" for safe_name in safe_names]
        input_format = cls._input_format(inputs)
        parts = ["set -eu", cls._in_format_command(inputs, files, input_format), *cls._stage_inputs(files, safe_names)]

        amas_parts = [*AMAS_MODULE, "summary", "--summary-out", f"{_out(inputs)}/summary.txt"]
        if inputs.get("by_taxon"):
            amas_parts.append("--by-taxon")
        amas_parts.append("--in-files")
        amas_parts.extend(staged)
        amas_parts.extend(
            [
                "--in-format",
                "${IN_FORMAT}",
                "--data-type",
                str(inputs.get("data_type", "aa")),
                "--cores",
                str(inputs.get("threads", 1)),
            ]
        )
        if inputs.get("check_align"):
            amas_parts.append("--check-align")
        parts.append(_amas_command(amas_parts))

        if inputs.get("by_taxon"):
            taxon_dir = f"{_out(inputs)}/taxon_summaries"
            # AMAS writes a per-taxon summary next to each input as it was named.
            parts.extend(
                [
                    f"mkdir -p {shlex.quote(taxon_dir)}",
                    f"find {AMAS_INPUT_DIR} -maxdepth 1 -name '*-seq-summary.txt' "
                    f"-exec mv {{}} {shlex.quote(taxon_dir)}/ \\;",
                ]
            )
        return " && ".join(parts)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        outputs = [out / "summary.txt"]
        if inputs.get("by_taxon"):
            # The command makes this folder just before it moves AMAS's files into it.
            outputs.append(out / "taxon_summaries")
        return outputs

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_files": (
                    "ALIGNMENT",
                    {
                        "list": True,
                        "description": "One or more pre-aligned FASTA, PHYLIP, or NEXUS alignment files",
                    },
                ),
                "data_type": (
                    "STRING",
                    {"default": "aa", "options": ["aa", "dna"], "description": "Protein or nucleotide alignment"},
                ),
            },
            "optional": {
                "input_format": (
                    "STRING",
                    {
                        "default": "fasta",
                        "options": ["fasta", "phylip", "phylip-int", "nexus", "nexus-int", "nex"],
                        "description": "Input alignment format; NEXUS can be supplied as nex or nexus",
                    },
                ),
                "by_taxon": (
                    "BOOLEAN",
                    {"default": False, "description": "Also emit per-taxon summaries for each input alignment"},
                ),
                "check_align": (
                    "BOOLEAN",
                    {"default": False, "description": "Check that input sequences are aligned before summarising"},
                ),
                "input_labels": (
                    "STRING",
                    {
                        "default": "",
                        "list": True,
                        "description": "Optional Galaxy element identifiers used for safe symlink names",
                        "advanced": True,
                    },
                ),
                "threads": (
                    "INT",
                    {"default": 1, "min": 1, "max": 128, "description": "Number of cores AMAS may use"},
                ),
            },
            "hidden": {"output": ("STRING", {}), "tool_directory": ("STRING", {})},
        }

class AMASConcatNode(AMASSummaryNode):
    """Concatenate multiple sequence alignments with AMAS concat."""

    LEGACY_NODE_ID = "amas_concat"
    DISPLAY_NAME = "AMAS Concat"
    DESCRIPTION = (
        "Concatenate multiple pre-aligned sequence files and emit a partition map with AMAS. "
        "Needs the helper check_interleaved.py from the Galaxy AMAS wrapper in a folder outside the "
        "workspace; give its path in the environment variable BIONODULO_AMAS_TOOL_DIR."
    )
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "AMAS",
        "amas concat",
        "alignment concatenation",
        "supermatrix",
        "partition file",
        "phylogenomics",
        "RAxML partitions",
    ]
    RETURN_TYPES = ("ALIGNMENT", "TEXT")
    RETURN_NAMES = ("output", "partitions_out")

    @classmethod
    def _out_format(cls, inputs: dict[str, Any]) -> str:
        out_format = str(inputs.get("out_format", "fasta") or "fasta")
        return out_format if out_format in {"fasta", "phylip", "phylip-int", "nexus", "nexus-int"} else "fasta"

    @classmethod
    def _part_format(cls, inputs: dict[str, Any]) -> str:
        part_format = str(inputs.get("part_format", "unspecified") or "unspecified")
        return part_format if part_format in {"unspecified", "nexus", "raxml"} else "unspecified"

    @classmethod
    def _alignment_suffix(cls, inputs: dict[str, Any]) -> str:
        return {
            "fasta": ".fasta",
            "phylip": ".phy",
            "phylip-int": ".phy",
            "nexus": ".nex",
            "nexus-int": ".nex",
        }[cls._out_format(inputs)]

    @classmethod
    def _partition_suffix(cls, inputs: dict[str, Any]) -> str:
        return ".nex" if cls._part_format(inputs) == "nexus" else ".txt"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        files = _as_list(inputs.get("input_files"))
        safe_names = cls._safe_input_names(inputs)
        staged = [f"{AMAS_INPUT_DIR}/{safe_name}" for safe_name in safe_names]
        input_format = cls._input_format(inputs)
        parts = ["set -eu", cls._in_format_command(inputs, files, input_format), *cls._stage_inputs(files, safe_names)]

        amas_parts = [
            *AMAS_MODULE,
            "concat",
            "--concat-part",
            f"{_out(inputs)}/partitions{cls._partition_suffix(inputs)}",
            "--concat-out",
            f"{_out(inputs)}/concatenated{cls._alignment_suffix(inputs)}",
            "--part-format",
            cls._part_format(inputs),
            "--out-format",
            cls._out_format(inputs),
            "--in-files",
            *staged,
            "--in-format",
            "${IN_FORMAT}",
            "--data-type",
            str(inputs.get("data_type", "aa")),
            "--cores",
            str(inputs.get("threads", 1)),
        ]
        if inputs.get("check_align"):
            amas_parts.append("--check-align")
        parts.append(_amas_command(amas_parts))
        return " && ".join(parts)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [
            out / f"concatenated{cls._alignment_suffix(inputs)}",
            out / f"partitions{cls._partition_suffix(inputs)}",
        ]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_files": (
                    "ALIGNMENT",
                    {
                        "list": True,
                        "description": "Two or more pre-aligned FASTA, PHYLIP, or NEXUS alignment files",
                    },
                ),
                "out_format": (
                    "STRING",
                    {
                        "default": "fasta",
                        "options": ["fasta", "phylip", "phylip-int", "nexus", "nexus-int"],
                        "description": "Output format for the concatenated alignment",
                    },
                ),
                "part_format": (
                    "STRING",
                    {
                        "default": "unspecified",
                        "options": ["unspecified", "nexus", "raxml"],
                        "description": "Partition file format",
                    },
                ),
                "data_type": (
                    "STRING",
                    {"default": "aa", "options": ["aa", "dna"], "description": "Protein or nucleotide alignment"},
                ),
            },
            "optional": {
                "input_format": (
                    "STRING",
                    {
                        "default": "fasta",
                        "options": ["fasta", "phylip", "phylip-int", "nexus", "nexus-int", "nex"],
                        "description": "Input alignment format; NEXUS can be supplied as nex or nexus",
                    },
                ),
                "check_align": (
                    "BOOLEAN",
                    {"default": False, "description": "Check that input sequences are aligned before concatenating"},
                ),
                "input_labels": (
                    "STRING",
                    {
                        "default": "",
                        "list": True,
                        "description": "Optional Galaxy element identifiers used for safe symlink names",
                        "advanced": True,
                    },
                ),
                "threads": (
                    "INT",
                    {"default": 1, "min": 1, "max": 128, "description": "Number of cores AMAS may use"},
                ),
            },
            "hidden": {"output": ("STRING", {}), "tool_directory": ("STRING", {})},
        }

class AMASSplitNode(AMASSummaryNode):
    """Split a concatenated alignment into partition alignments with AMAS split."""

    LEGACY_NODE_ID = "amas_split"
    DISPLAY_NAME = "AMAS Split"
    DESCRIPTION = (
        "Split a concatenated sequence alignment into per-partition alignment files with AMAS. "
        "Needs the helper check_interleaved.py from the Galaxy AMAS wrapper in a folder outside the "
        "workspace; give its path in the environment variable BIONODULO_AMAS_TOOL_DIR."
    )
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "AMAS",
        "amas split",
        "alignment splitting",
        "partition file",
        "concatenated alignment",
        "phylogenomics",
        "locus extraction",
    ]
    RETURN_TYPES = ("DIRECTORY",)
    RETURN_NAMES = ("split_alignments",)

    @classmethod
    def _out_format(cls, inputs: dict[str, Any]) -> str:
        out_format = str(inputs.get("out_format", "fasta") or "fasta")
        return out_format if out_format in {"fasta", "phylip", "phylip-int", "nexus", "nexus-int"} else "fasta"

    @classmethod
    def _input_format(cls, inputs: dict[str, Any]) -> str:
        input_format = str(inputs.get("input_format", "") or "")
        if input_format == "nex":
            return "nexus"
        if input_format in {"fasta", "phylip", "phylip-int", "nexus", "nexus-int"}:
            return input_format
        input_file = str(inputs.get("input_file", "") or "")
        suffix = Path(input_file).suffix.lower()
        return {".nex": "nexus", ".nexus": "nexus", ".phy": "phylip", ".phylip": "phylip"}.get(
            suffix,
            "fasta",
        )

    @classmethod
    def _labelled_inputs(cls, inputs: dict[str, Any]) -> list[tuple[str, str]]:
        label = str(inputs.get("input_label", "") or "")
        if label:
            return [("input_label", label)]
        labels = _as_list(inputs.get("input_labels"))
        if labels:
            return [("input_labels", labels[0])]
        label = str(inputs.get("element_identifier", "") or "")
        if label:
            return [("element_identifier", label)]
        return [("input_file", Path(str(inputs.get("input_file", "") or "input")).name)]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        input_file = str(inputs.get("input_file", ""))
        safe_names = cls._safe_input_names(inputs)
        staged = [f"{AMAS_INPUT_DIR}/{safe_name}" for safe_name in safe_names]
        input_format = cls._input_format(inputs)
        split_alignments_dir = f"{_out(inputs)}/split_alignments"
        parts = [
            "set -eu",
            cls._in_format_command(inputs, [input_file], input_format),
            *cls._stage_inputs([input_file], safe_names),
        ]

        amas_parts = [
            *AMAS_MODULE,
            "split",
            "--split-by",
            str(inputs.get("split_by", "")),
        ]
        if inputs.get("remove_empty"):
            amas_parts.append("--remove-empty")
        amas_parts.extend(
            [
                "--out-format",
                cls._out_format(inputs),
                "--in-files",
                *staged,
                "--in-format",
                "${IN_FORMAT}",
                "--data-type",
                str(inputs.get("data_type", "aa")),
                "--cores",
                str(inputs.get("threads", 1)),
            ]
        )
        if inputs.get("check_align"):
            amas_parts.append("--check-align")
        # AMAS names each split alignment after the input as it was named, so they land beside it.
        parts.extend(
            [
                _amas_command(amas_parts),
                f"mkdir -p {shlex.quote(split_alignments_dir)}",
                f"find {AMAS_INPUT_DIR} -maxdepth 1 -name '*-out.*' "
                f"-exec mv {{}} {shlex.quote(split_alignments_dir)}/ \\;",
            ]
        )
        return " && ".join(parts)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        # The command makes this folder just before it moves AMAS's files into it.
        return [out / "split_alignments"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_file": (
                    "ALIGNMENT",
                    {
                        "description": "Concatenated pre-aligned FASTA, PHYLIP, or NEXUS alignment file to split",
                    },
                ),
                "split_by": (
                    "TEXT",
                    {
                        "description": "Unspecified-format partitions file defining alignment coordinate ranges",
                    },
                ),
                "out_format": (
                    "STRING",
                    {
                        "default": "fasta",
                        "options": ["fasta", "phylip", "phylip-int", "nexus", "nexus-int"],
                        "description": "Output format for the split alignment files",
                    },
                ),
                "data_type": (
                    "STRING",
                    {"default": "aa", "options": ["aa", "dna"], "description": "Protein or nucleotide alignment"},
                ),
            },
            "optional": {
                "input_format": (
                    "STRING",
                    {
                        "default": "fasta",
                        "options": ["fasta", "phylip", "phylip-int", "nexus", "nexus-int", "nex"],
                        "description": "Input alignment format; NEXUS can be supplied as nex or nexus",
                    },
                ),
                "remove_empty": (
                    "BOOLEAN",
                    {"default": False, "description": "Remove taxa that are entirely missing within a partition"},
                ),
                "check_align": (
                    "BOOLEAN",
                    {"default": False, "description": "Check that input sequences are aligned before splitting"},
                ),
                "input_label": (
                    "STRING",
                    {
                        "default": "",
                        "description": "Optional Galaxy element identifier used for a safe symlink name",
                        "advanced": True,
                    },
                ),
                "threads": (
                    "INT",
                    {"default": 1, "min": 1, "max": 128, "description": "Number of cores AMAS may use"},
                ),
            },
            "hidden": {"output": ("STRING", {}), "tool_directory": ("STRING", {})},
        }

class AMASRemoveNode(AMASConcatNode):
    """Remove selected taxa from one or more alignments with AMAS remove."""

    LEGACY_NODE_ID = "amas_remove"
    DISPLAY_NAME = "AMAS Remove"
    DESCRIPTION = (
        "Remove named taxa from one or more sequence alignments with AMAS. "
        "Needs the helper check_interleaved.py from the Galaxy AMAS wrapper in a folder outside the "
        "workspace; give its path in the environment variable BIONODULO_AMAS_TOOL_DIR."
    )
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "AMAS",
        "amas remove",
        "remove taxa",
        "taxon filtering",
        "alignment subset",
        "phylogenomics",
        "outgroup removal",
    ]
    RETURN_TYPES = ("DIRECTORY",)
    RETURN_NAMES = ("reduced_alignments",)

    @classmethod
    def _taxa_to_remove(cls, inputs: dict[str, Any]) -> list[str]:
        taxa = inputs.get("taxa_to_remove", "")
        if isinstance(taxa, (list, tuple)):
            return [str(taxon) for taxon in taxa if str(taxon)]
        return [taxon for taxon in str(taxa).split() if taxon]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        files = _as_list(inputs.get("input_files"))
        safe_names = cls._safe_input_names(inputs)
        staged = [f"{AMAS_INPUT_DIR}/{safe_name}" for safe_name in safe_names]
        input_format = cls._input_format(inputs)
        reduced_alignments_dir = f"{_out(inputs)}/reduced_alignments"
        parts = ["set -eu", cls._in_format_command(inputs, files, input_format), *cls._stage_inputs(files, safe_names)]

        amas_parts = [
            *AMAS_MODULE,
            "remove",
            "--taxa-to-remove",
            *cls._taxa_to_remove(inputs),
            "--out-format",
            cls._out_format(inputs),
            "--in-files",
            *staged,
            "--in-format",
            "${IN_FORMAT}",
            "--data-type",
            str(inputs.get("data_type", "aa")),
            "--cores",
            str(inputs.get("threads", 1)),
        ]
        if inputs.get("check_align"):
            amas_parts.append("--check-align")
        parts.extend(
            [
                _amas_command(amas_parts),
                f"mkdir -p {shlex.quote(reduced_alignments_dir)}",
                f"find . -maxdepth 1 -name '*-out.*' -exec mv {{}} {shlex.quote(reduced_alignments_dir)}/ \\;",
            ]
        )
        return " && ".join(parts)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        # The command makes this folder just before it moves AMAS's files into it.
        return [out / "reduced_alignments"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_files": (
                    "ALIGNMENT",
                    {
                        "list": True,
                        "description": "One or more pre-aligned FASTA, PHYLIP, or NEXUS alignment files",
                    },
                ),
                "taxa_to_remove": (
                    "STRING",
                    {
                        "description": "Space-separated taxon names to remove; use underscores for sequence-name spaces",
                    },
                ),
                "out_format": (
                    "STRING",
                    {
                        "default": "fasta",
                        "options": ["fasta", "phylip", "phylip-int", "nexus", "nexus-int"],
                        "description": "Output format for alignments with taxa removed",
                    },
                ),
                "data_type": (
                    "STRING",
                    {"default": "aa", "options": ["aa", "dna"], "description": "Protein or nucleotide alignment"},
                ),
            },
            "optional": {
                "input_format": (
                    "STRING",
                    {
                        "default": "fasta",
                        "options": ["fasta", "phylip", "phylip-int", "nexus", "nexus-int", "nex"],
                        "description": "Input alignment format; NEXUS can be supplied as nex or nexus",
                    },
                ),
                "check_align": (
                    "BOOLEAN",
                    {"default": False, "description": "Check that input sequences are aligned before removing taxa"},
                ),
                "input_labels": (
                    "STRING",
                    {
                        "default": "",
                        "list": True,
                        "description": "Optional Galaxy element identifiers used for safe symlink names",
                        "advanced": True,
                    },
                ),
                "threads": (
                    "INT",
                    {"default": 1, "min": 1, "max": 128, "description": "Number of cores AMAS may use"},
                ),
            },
            "hidden": {"output": ("STRING", {}), "tool_directory": ("STRING", {})},
        }

class AMASReplicateNode(AMASConcatNode):
    """Generate replicate alignments by sampling loci with AMAS replicate."""

    LEGACY_NODE_ID = "amas_replicate"
    DISPLAY_NAME = "AMAS Replicate"
    DESCRIPTION = (
        "Generate replicate alignment datasets by sampling loci from multiple alignments with AMAS. "
        "Needs the helper check_interleaved.py from the Galaxy AMAS wrapper in a folder outside the "
        "workspace; give its path in the environment variable BIONODULO_AMAS_TOOL_DIR."
    )
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "AMAS",
        "amas replicate",
        "alignment replicate",
        "phylogenetic jackknife",
        "loci sampling",
        "bootstrap loci",
        "phylogenomics",
    ]
    RETURN_TYPES = ("DIRECTORY",)
    RETURN_NAMES = ("replicate_alignments",)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        files = _as_list(inputs.get("input_files"))
        safe_names = cls._safe_input_names(inputs)
        staged = [f"{AMAS_INPUT_DIR}/{safe_name}" for safe_name in safe_names]
        input_format = cls._input_format(inputs)
        replicate_alignments_dir = f"{_out(inputs)}/replicate_alignments"
        parts = ["set -eu", cls._in_format_command(inputs, files, input_format), *cls._stage_inputs(files, safe_names)]

        amas_parts = [
            *AMAS_MODULE,
            "replicate",
            "--rep-aln",
            str(inputs.get("replicate_replicates", 10)),
            str(inputs.get("replicate_loci", 2)),
            "--out-format",
            cls._out_format(inputs),
            "--in-files",
            *staged,
            "--in-format",
            "${IN_FORMAT}",
            "--data-type",
            str(inputs.get("data_type", "aa")),
            "--cores",
            str(inputs.get("threads", 1)),
        ]
        if inputs.get("check_align"):
            amas_parts.append("--check-align")
        parts.extend(
            [
                _amas_command(amas_parts),
                f"mkdir -p {shlex.quote(replicate_alignments_dir)}",
                f"find . -maxdepth 1 -name '*-out.*' -exec mv {{}} {shlex.quote(replicate_alignments_dir)}/ \\;",
            ]
        )
        return " && ".join(parts)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        # The command makes this folder just before it moves AMAS's files into it.
        return [out / "replicate_alignments"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input_files": (
                    "ALIGNMENT",
                    {
                        "list": True,
                        "description": "Multiple pre-aligned FASTA, PHYLIP, or NEXUS alignment files, one per locus",
                    },
                ),
                "replicate_replicates": (
                    "INT",
                    {"default": 10, "min": 1, "description": "Number of replicate datasets to build"},
                ),
                "replicate_loci": (
                    "INT",
                    {"default": 2, "min": 1, "description": "Number of loci to sample per replicate"},
                ),
                "out_format": (
                    "STRING",
                    {
                        "default": "fasta",
                        "options": ["fasta", "phylip", "phylip-int", "nexus", "nexus-int"],
                        "description": "Output format for replicated alignments",
                    },
                ),
                "data_type": (
                    "STRING",
                    {"default": "aa", "options": ["aa", "dna"], "description": "Protein or nucleotide alignment"},
                ),
            },
            "optional": {
                "input_format": (
                    "STRING",
                    {
                        "default": "fasta",
                        "options": ["fasta", "phylip", "phylip-int", "nexus", "nexus-int", "nex"],
                        "description": "Input alignment format; NEXUS can be supplied as nex or nexus",
                    },
                ),
                "check_align": (
                    "BOOLEAN",
                    {"default": False, "description": "Check that input sequences are aligned before sampling loci"},
                ),
                "input_labels": (
                    "STRING",
                    {
                        "default": "",
                        "list": True,
                        "description": "Optional Galaxy element identifiers used for safe symlink names",
                        "advanced": True,
                    },
                ),
                "threads": (
                    "INT",
                    {"default": 1, "min": 1, "max": 128, "description": "Number of cores AMAS may use"},
                ),
            },
            "hidden": {"output": ("STRING", {}), "tool_directory": ("STRING", {})},
        }

pin_contract(AMASSummaryNode)
pin_contract(AMASConcatNode)
pin_contract(AMASSplitNode)
pin_contract(AMASRemoveNode)
pin_contract(AMASReplicateNode)

__all__ = ["AMASSummaryNode","AMASConcatNode","AMASSplitNode","AMASRemoveNode","AMASReplicateNode"]
