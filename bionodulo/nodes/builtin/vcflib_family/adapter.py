"""Shared runtime contract for the vcflib operation nodes.

vcflib is unusual among the families here: it is not one binary with subcommands
but ~121 separate executables in a single package, each with its own interface
(``vcfcheck``, ``vcf2tsv``, ``vcffilter``, ``vcfwave``, ...). The nodes are
generated from each executable's own ``--help`` output by
``scripts/generate_vcflib_nodes.py``, which reuses the node emitter in
``generate_subcommand_nodes.py``.

The upstream help output comes in several dialects, and each one is a declaration
of a different quality:

- ``options:`` tables (26 tools) give short name, long name and metavar.
- ``INFO: required: t,target -- ...`` blocks (14 tools) additionally mark which
  flags are required, so no empirical probe is needed.
- ``Params:`` blocks with ``<TYPE>`` metavars (2 tools).
- 46 tools declare no flags at all. They are positional-only or use a ``Params:``
  block that does not survive being printed by ``--help``. Those nodes declare the
  data ports and write to stdout, and nothing more, which is the honest limit of
  what their own documentation supports.

Almost every vcflib tool writes VCF to stdout rather than to a named file, so the
nodes use ``STDOUT_OUTPUT_INDEX`` and let the executor capture stdout into the
planned output.

Citation verified against Crossref on 2026-09-28: the vcflib software paper in
PLOS Computational Biology (2022).

``vcfinfosummarize`` crashed (exit 139) with ``-f DP -i SUMM file.vcf`` when measured on
2026-09-28. Its source declares ``-f`` without a value and then reads one; the long
``--field``, which the node writes, is declared with a value. A run with ``--field`` was
not measured.
"""

from __future__ import annotations

import re
from itertools import takewhile
from pathlib import Path
from typing import Any, ClassVar

from bionodulo.nodes.command_node import NodeConfigError
from bionodulo.nodes.table_columns import UnpacksTablesNode, open_table

VCFLIB_VERSION = "1.0.15"
VCFLIB_DOCUMENTATION_URL = "https://github.com/vcflib/vcflib"
VCFLIB_CITATION_DOIS = ["10.1371/journal.pcbi.1009123"]
VCFLIB_CITATION_URLS = [f"https://doi.org/{doi}" for doi in VCFLIB_CITATION_DOIS]
VCFLIB_CITATION_TEXT = (
    "A spectrum of free software tools for processing the VCF variant call format: "
    "vcflib, bio-vcf, cyvcf2, hts-nim and slivar."
)
VCFLIB_KNOWLEDGE = {
    "schema_version": 1,
    "tool_id": "https://bio.tools/vcflib",
    "topics": [
        {"uri": "http://edamontology.org/topic_0199", "label": "Genetic variation"},
        {"uri": "http://edamontology.org/topic_2533", "label": "DNA mutation"},
    ],
    "citation_evidence": [
        {
            "identifier": VCFLIB_CITATION_DOIS[0],
            "source_url": "https://api.crossref.org/works/10.1371/journal.pcbi.1009123",
            "checked_at": "2026-09-28",
            "note": (
                "Crossref returns 'A spectrum of free software tools for processing "
                "the VCF variant call format: vcflib, bio-vcf, cyvcf2, hts-nim and "
                "slivar', PLOS Computational Biology 2022. This is the software paper "
                "covering vcflib, not a version-specific DOI for the pinned 1.0.15 "
                "runtime."
            ),
        }
    ],
    "reviewed_at": "2026-09-28",
}


def _sample_count(vcf: Path) -> int:
    """How many samples the header of *vcf* names, read as vcflib reads it."""
    count = 0
    with open_table(vcf, "vcflib", ("gzip",)) as lines:
        for line in takewhile(lambda line: line.startswith(b"#"), lines):
            if not line.startswith(b"##") and line.count(b"\t") >= 8:
                count = line.count(b"\t") - 8
    return count


class VcflibBase(UnpacksTablesNode):
    """Pinned metadata shared by the vcflib operation nodes."""

    CATEGORY = "vcflib"
    # There is no binary called `vcflib`; the package installs ~121 executables and
    # each generated node declares its own (vcfcheck, vcf2tsv, ...). Left empty here
    # rather than filled with a name that does not resolve.
    REQUIRED_EXECUTABLES: ClassVar[list[str]] = []
    REQUIRED_CONDA_PACKAGES = ["vcflib"]
    CONDA_PACKAGE_CONSTRAINTS = {"vcflib": f"=={VCFLIB_VERSION}"}
    VERSION = VCFLIB_VERSION
    DOCUMENTATION_URL = VCFLIB_DOCUMENTATION_URL
    CITATION_DOIS = VCFLIB_CITATION_DOIS
    CITATION_URLS = VCFLIB_CITATION_URLS
    CITATION_TEXT = VCFLIB_CITATION_TEXT
    KNOWLEDGE = dict(VCFLIB_KNOWLEDGE)
    SHELL = False
    # The tools say on stderr that a block of the file could not be read, and end well with what came before it.
    PACKED_TABLE_TYPES = ("FILE",)

    OUTPUT_FILENAMES: ClassVar[tuple[str, ...]] = ()
    # Set by the scripts that join one file per region: how the names of those files end.
    REGION_FILE_ENDING: ClassVar[str] = ""
    # The inputs that list samples of the VCF by their number, counted from 0.
    SAMPLE_LISTS: ClassVar[tuple[str, ...]] = ()

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        if not cls.OUTPUT_FILENAMES:
            return [node_out]
        return [node_out / filename for filename in cls.OUTPUT_FILENAMES]

    @classmethod
    def CHECK_FILES(cls, inputs: dict[str, Any]) -> None:
        """Stop at a sample number that the VCF does not have.

        The tools leave such a number out, or crash, and take every entry that is no number for 0, an empty one too.
        """
        super().CHECK_FILES(inputs)
        path = Path(str(inputs.get("input")))
        if not cls.SAMPLE_LISTS or not path.is_file():
            return
        count = _sample_count(path)
        there = f"has {count} sample{'' if count == 1 else 's'}" if count else "names no samples in a line that starts with #CHROM"
        numbers = f"The samples are counted from 0, so 0 to {count - 1} are there" if count > 1 else (
            "The samples are counted from 0, so only 0 is there" if count else "Take a VCF with genotypes"
        )
        for name in cls.SAMPLE_LISTS:
            for entry in str(inputs.get(name) or "").split(","):
                if not re.fullmatch(r"[0-9]+", entry.strip()):
                    raise NodeConfigError(
                        f"{name} holds {entry.strip()!r}, which is no sample number, and vcflib would take it for another "
                        f"sample. Write numbers with commas between them, such as 0,1,2. {path.name} {there}. {numbers}"
                    )
                if int(entry) >= count:
                    raise NodeConfigError(
                        f"{path.name} {there}, so it has no sample {int(entry)}, which {name} asks for. {numbers}"
                    )

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        super().PREPARE_EXECUTION(inputs, outputs)
        if not cls.REGION_FILE_ENDING:
            return
        # The scripts take the header from the file of the first line and the records from the file of each word, and
        # go on without a file that is not there. A Windows line end is part of the name for them.
        folder = Path(str(inputs["directory"]))
        text = Path(str(inputs["input"])).read_bytes().decode("utf-8", "surrogateescape")
        regions = [text.split("\n")[0], *(name for name in re.split(r"[ \t\n]", text) if name)]
        missing = [name for name in dict.fromkeys(regions) if not Path(f"{folder}/{name}{cls.REGION_FILE_ENDING}").is_file()]
        if missing:
            raise NodeConfigError(
                f"The folder {folder.name} has no file [region]{cls.REGION_FILE_ENDING} for these names in the region file: "
                f"{', '.join(map(repr, missing))}. Each line of the region file holds one name, without blanks, and ends "
                "with a Unix line end"
            )
