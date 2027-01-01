"""Shared runtime contract for the csvtk 0.31.0 tabular operation nodes.

csvtk is a cross-platform CSV/TSV toolkit. Generated operations name an output
file explicitly. Hand-written stdout operations inherit ``CsvtkStdoutNode``;
their ``OUTPUT_FILENAMES`` names the captured stream.

The delimiter is deliberately exposed as an input rather than inferred from the
filename: ``delimiter="tab"`` renders ``-t`` (tab input) and ``-T`` (tab output),
``delimiter="comma"`` renders neither and therefore uses csvtk's default comma
in/out. This was verified against the pinned image, not assumed.
"""

from __future__ import annotations

import asyncio
import csv
import gzip
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, ClassVar

from bionodulo.nodes.builtin._generated_inputs import paths
from bionodulo.nodes.command_node import CommandNode, only_runs_its_command

from ._rewritten_cells import quotes_written_anew
from ._round_cells import PackedTableError


CSVTK_VERSION = "0.31.0"
CSVTK_GIT_URL = "https://github.com/shenwei356/csvtk.git"
CSVTK_GIT_TAG = "v0.31.0"
CSVTK_GIT_COMMIT = "4818152b6fb38954203ec1a570836949dea84091"
CSVTK_DOCUMENTATION_URL = "https://bioinf.shenwei.me/csvtk/usage/"
CSVTK_PACKAGE_CONSTRAINT = f"csvtk=={CSVTK_VERSION}"
CSVTK_CITATION_URLS = ["https://github.com/shenwei356/csvtk"]
CSVTK_CITATION_TEXT = (
    "csvtk: a cross-platform, efficient and practical CSV/TSV toolkit (Wei Shen). "
    "The project publishes no peer-reviewed paper or DOI."
)

# ``delimiter`` input value -> global csvtk flags. ``-t`` selects tab input and,
# in the pinned release, tab output as well; ``-T`` is passed to make the output
# delimiter explicit rather than incidental.
DELIMITER_MODES = ("tab", "comma")
# The texts of the hand-written nodes that read a table with its comment lines left out.
TABLE_DESCRIPTION = "Input delimited text file. Lines that start with '#' are skipped, a header too; see comment_char"
# What a step that hands on cells says about them; scripts/node_corrections/csvtk_1.py has the same for the others.
QUOTES_DESCRIPTION = (
    "csvtk writes the quotes of a table anew: every cell keeps its value, but \"NA\" becomes NA. It stops at a quote "
    "inside a cell, as in a GTF file, unless csvtk fix-quotes runs before it and csvtk del-quotes after it"
)
COMMENT_CHAR_INPUT: tuple[str, dict[str, Any]] = (
    "STRING",
    {
        "default": "#",
        "description": "character that marks a line to skip. Give one the table does not use, such as $, when its "
                       "header starts with '#'",
    },
)
DELIMITER_FLAGS: dict[str, tuple[str, ...]] = {
    "tab": ("-t", "-T"),
    "comma": (),
}

# csvtk 0.31.0 ``summary`` operations, copied from the pinned binary's
# ``csvtk summary --help`` output.
SUMMARY_OPERATIONS = (
    "argmax",
    "argmin",
    "collapse",
    "count",
    "countn",
    "countuniq",
    "countunique",
    "entropy",
    "first",
    "last",
    "max",
    "mean",
    "median",
    "min",
    "prod",
    "q1",
    "q2",
    "q3",
    "rand",
    "stdev",
    "sum",
    "uniq",
    "unique",
    "variance",
)

# EDAM labels below were read from the pinned EDAM release
# (reports/biotools_registry/ontology-and-snapshot-pins.json,
# release 1.25-20260626T1230Z, EDAM.csv sha256 cac8ca5d...), never from memory.
CSVTK_TOPIC_DATA_ARCHITECTURE = {
    "uri": "http://edamontology.org/topic_3365",
    "label": "Data architecture, analysis and design",
}
CSVTK_OPERATION_STATISTICAL_CALCULATION = {
    "uri": "http://edamontology.org/operation_2238",
    "label": "Statistical calculation",
}
CSVTK_OPERATION_FEATURE_SELECTION = {
    "uri": "http://edamontology.org/operation_3936",
    "label": "Feature selection",
}

# csvtk has no bio.tools accession: a case-insensitive search of the pinned
# registry snapshot (reports/biotools_registry/current/registry.jsonl) returns
# nothing, and the live bio.tools API reports zero results for "csvtk". The
# schema makes ``tool_id`` optional, so it is omitted rather than invented.
CSVTK_KNOWLEDGE: dict[str, Any] = {
    "schema_version": 1,
    "topics": [CSVTK_TOPIC_DATA_ARCHITECTURE],
    "reviewed_at": "2026-09-25",
}


class CsvtkBase(CommandNode):
    """Pinned metadata and validation shared by the csvtk operation nodes."""

    # Group operations by tool, matching the samtools and emboss families,
    # so this suite remains easy to find as the catalog grows.
    CATEGORY = "csvtk"
    REQUIRED_EXECUTABLES = ["csvtk"]
    REQUIRED_CONDA_PACKAGES = ["csvtk"]
    CONDA_PACKAGE_CONSTRAINTS = {"csvtk": f"=={CSVTK_VERSION}"}
    PACKAGE_CONSTRAINTS = (CSVTK_PACKAGE_CONSTRAINT,)
    PACKAGE_CONSTRAINT = CSVTK_PACKAGE_CONSTRAINT
    VERSION = CSVTK_VERSION
    GIT_URL = CSVTK_GIT_URL
    GIT_TAG = CSVTK_GIT_TAG
    GIT_COMMIT = CSVTK_GIT_COMMIT
    RUNTIME_VERSION = CSVTK_VERSION
    RUNTIME_GIT_URL = CSVTK_GIT_URL
    RUNTIME_GIT_COMMIT = CSVTK_GIT_COMMIT
    DOCUMENTATION_URL = CSVTK_DOCUMENTATION_URL
    CITATION_DOIS: ClassVar[list[str]] = []
    CITATION_URLS = list(CSVTK_CITATION_URLS)
    CITATION_TEXT = CSVTK_CITATION_TEXT
    KNOWLEDGE = dict(CSVTK_KNOWLEDGE)
    SHELL = False

    OUTPUT_FILENAMES: ClassVar[tuple[str, ...]] = ()
    REQUIRED_PATH_INPUTS: ClassVar[tuple[str, ...]] = ("table",)
    # Whether the command writes cells of its table anew, or only those of the columns that keep their name.
    HANDS_ON_CELLS: ClassVar[bool] = True
    HANDS_ON_NAMED_COLUMNS: ClassVar[bool] = False

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_dir = Path(output_dir) / cls.NODE_ID
        node_dir.mkdir(parents=True, exist_ok=True)
        return [node_dir / filename for filename in cls.OUTPUT_FILENAMES]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        for key in cls.REQUIRED_PATH_INPUTS:
            validation = cls.require_path(inputs, key)
            if validation is not True:
                return validation
        mode = inputs.get("delimiter", "tab")
        if mode in (None, ""):
            mode = "tab"
        return cls.validate_choice(mode, DELIMITER_MODES, "delimiter")

    @only_runs_its_command
    async def run(self, **kwargs: Any) -> Any:
        result = await super().run(**kwargs)
        # The tables are read again: off the event loop, which serves the app meanwhile.
        notes = await asyncio.to_thread(self._changed_cells, kwargs, result)
        context = kwargs.get("context")
        if hasattr(context, "log"):
            for note in notes:
                context.log("warn", note)
        return result

    @classmethod
    def _changed_cells(cls, inputs: Mapping[str, Any], result: Any) -> list[str]:
        """What to say about each table with a cell that csvtk wrote otherwise."""
        delimiter = cls.delimiter(inputs)
        comment = str(inputs.get("comment_char") or "#")
        tables = paths(inputs.get("table"))
        notes: list[str] = []
        for table in tables:
            of_several = f"{Path(table).name}: " if len(tables) > 1 else ""
            try:
                note = cls.changed_cells(Path(table), delimiter, comment, result)
            except (OSError, EOFError, ValueError, csv.Error, PackedTableError):
                note = "This table could not be read again to look for cells whose quotes csvtk changes"
            if note:
                notes.append(of_several + note)
        return notes

    @classmethod
    def changed_cells(cls, table: Path, delimiter: str, comment: str, result: Any) -> str | None:
        """What to say about a cell of *table* that csvtk wrote otherwise, or None. Raises where the *result* is wrong."""
        if not cls.HANDS_ON_CELLS:
            return None
        columns: list[str] | None = None
        if cls.HANDS_ON_NAMED_COLUMNS:
            with Path(result[0]).open(encoding="utf-8", errors="surrogateescape", newline="") as written:
                columns = next(csv.reader(written, delimiter="\t" if cls.RETURN_TYPES == ("TSV",) else delimiter), [])
        return quotes_written_anew(table, delimiter, comment, columns)

    @staticmethod
    def path_value(value: Any) -> str:
        try:
            result = os.fsdecode(os.fspath(value))
        except TypeError:
            return ""
        return result if result.strip() else ""

    @classmethod
    def require_path(cls, inputs: Mapping[str, Any], key: str) -> bool | str:
        path = cls.path_value(inputs.get(key))
        if not path:
            return f"Input '{key}' must be a non-empty path-like value"
        if path == "-":
            return f"Input '{key}' must be a file path; this node has no stdin port"
        return True

    @classmethod
    def header_line(cls, inputs: Mapping[str, Any]) -> str | None:
        """The first line csvtk reads of the table, or None when it cannot be read as text here."""
        path = cls.path_value(inputs.get("table"))
        comment = str(inputs.get("comment_char") or "#")
        try:
            opener = gzip.open if path.endswith(".gz") else open
            with opener(path, "rt", encoding="utf-8-sig", errors="replace") as handle:
                for line in handle:
                    if line.strip("\r\n") and not line.startswith(comment):
                        return None if "\ufffd" in line or "\x00" in line else line.rstrip("\r\n")
        except (OSError, EOFError):
            return None
        return None

    @classmethod
    def commas_read_as_tabs(cls, inputs: Mapping[str, Any]) -> bool:
        """Whether a .csv file that is separated by commas would be read with tabs, each line as one field."""
        if (inputs.get("delimiter") or "tab") != "tab":
            return False
        if not cls.path_value(inputs.get("table")).lower().endswith((".csv", ".csv.gz")):
            return False
        line = cls.header_line(inputs) or ""
        return "," in line and "\t" not in line

    @staticmethod
    def delimiter(inputs: Mapping[str, Any]) -> str:
        """The character between two columns of the table."""
        return "," if inputs.get("delimiter") == "comma" else "\t"

    @classmethod
    def delimiter_flags(cls, inputs: Mapping[str, Any]) -> list[str]:
        mode = inputs.get("delimiter", "tab") or "tab"
        if mode not in DELIMITER_FLAGS:
            raise ValueError(f"Unsupported delimiter: {mode}")
        return list(DELIMITER_FLAGS[mode])

    @staticmethod
    def comment_flags(inputs: Mapping[str, Any]) -> list[str]:
        """The option for a comment character other than the tool's own '#'."""
        value = str(inputs.get("comment_char") or "#")
        return [] if value == "#" else ["--comment-char", value]

    @staticmethod
    def validate_choice(value: Any, choices: Sequence[str], key: str) -> bool | str:
        allowed = tuple(choices)
        if str(value) not in allowed:
            return f"Input '{key}' must be one of: {', '.join(allowed)}"
        return True

    @staticmethod
    def validate_int(
        value: Any,
        key: str,
        *,
        minimum: int | None = None,
        maximum: int | None = None,
    ) -> bool | str:
        if isinstance(value, bool) or not isinstance(value, int):
            return f"Input '{key}' must be an integer"
        if minimum is not None and value < minimum:
            return f"Input '{key}' must be at least {minimum}"
        if maximum is not None and value > maximum:
            return f"Input '{key}' must be at most {maximum}"
        return True

    @staticmethod
    def split_fields(value: Any) -> list[str]:
        if value is None:
            return []
        items = [str(item) for item in value] if isinstance(value, (list, tuple)) else [str(value)]
        return [part.strip() for item in items for part in item.split(",") if part.strip()]


class CsvtkStdoutNode(CsvtkBase):
    """csvtk operation whose declared primary artifact is written to stdout."""

    STDOUT_OUTPUT_INDEX = 0
