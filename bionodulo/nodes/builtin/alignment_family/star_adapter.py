"""Shared STAR 2.7.11b source identity and path helpers."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, ClassVar

from bionodulo.nodes.command_node import CommandNode
from bionodulo.nodes.in_shell import left_out_in_a_shell


STAR_INDEX_MARKERS = (
    "Genome",
    "SA",
    "SAindex",
    "chrName.txt",
    "genomeParameters.txt",
)

# What a genome that was built with an annotation holds, and STAR reads when it
# aligns (Genome_genomeLoad.cpp, Genome.cpp chrInfoLoad and loadSJDB,
# Transcriptome.cpp, sjdbInsertJunctions.cpp). None of these files is ever empty.
STAR_ANNOTATED_GENOME_FILES = (
    *STAR_INDEX_MARKERS,
    "chrLength.txt",
    "chrNameLength.txt",
    "chrStart.txt",
    "exonGeTrInfo.tab",
    "exonInfo.tab",
    "geneInfo.tab",
    "sjdbInfo.txt",
    "transcriptInfo.tab",
)
# Empty when no gene of the annotation has an intron.
STAR_JUNCTION_LIST = "sjdbList.out.tab"

# The values of genomeParameters.txt that are paths (genomeParametersWrite.cpp), with a name to put in their place.
_NAMES_FOR_PATHS = {
    b"genomeFastaFiles": b"genome.fa",
    b"genomeTransformVCF": b"variants.vcf",
    b"sjdbFileChrStartEnd": b"junctions.tab",
    b"sjdbGTFfile": b"genes.gtf",
}


def path_value(value: Any) -> str | None:
    try:
        path = os.fsdecode(os.fspath(value))
    except TypeError:
        return None
    return path if path.strip() else None


@left_out_in_a_shell(None)
def unfinished_star_genome(genome_dir: Path) -> str | None:
    """What a genome built with an annotation lacks, or None when it is whole.

    STAR writes the sizes of its two large files into genomeParameters.txt
    before it writes the files.
    """
    names = (*STAR_ANNOTATED_GENOME_FILES, STAR_JUNCTION_LIST)
    missing = [name for name in names if not (genome_dir / name).is_file()]
    if missing:
        return f"missing: {', '.join(missing)}"
    empty = [name for name in STAR_ANNOTATED_GENOME_FILES if (genome_dir / name).stat().st_size == 0]
    if empty:
        return f"empty: {', '.join(empty)}"
    for line in (genome_dir / "genomeParameters.txt").read_bytes().splitlines():
        key, *sizes = line.split() or [b""]
        if key == b"genomeFileSizes":
            for name, size in zip(("Genome", "SA"), sizes):
                found = (genome_dir / name).stat().st_size
                if size != str(found).encode():
                    return f"{name} has {found} of {size.decode(errors='replace')} bytes"
    return None


def star_genome_without_paths(genome_dir: Path) -> dict[str, bytes | None]:
    """The files of a STAR genome in which the paths of its builder stand, as others may have them.

    STAR notes its command and its input files in genomeParameters.txt, and
    moves its log into the folder. When it aligns it copies the command into
    its own log, reads each path into a variable it never looks at
    (Genome::genomeLoad takes the version, sizes and settings only), and does
    not open the log. A value has to stay: STAR refuses a name without one.
    """
    lines = []
    for line in (genome_dir / "genomeParameters.txt").read_bytes().split(b"\n"):
        key, tab, value = line.partition(b"\t")
        if line.startswith(b"###") and not line.startswith(b"### GstrandBit "):
            line = b"### STAR --runMode genomeGenerate"
        elif key in _NAMES_FOR_PATHS and value.strip() not in (b"", b"-"):
            line = key + tab + _NAMES_FOR_PATHS[key]
        lines.append(line)
    return {"genomeParameters.txt": b"\n".join(lines), "Log.out": None}


def read_paths(value: Any) -> list[str]:
    if isinstance(value, (str, bytes, os.PathLike)):
        values = [value]
    elif isinstance(value, (list, tuple)):
        values = list(value)
    else:
        return []
    paths: list[str] = []
    for item in values:
        path = path_value(item)
        if path is None:
            return []
        paths.append(path)
    return paths


def unpacking_options(read: str) -> list[str]:
    """How STAR reads a packed file; empty for one that is not packed.

    ``gunzip -c`` and not ``zcat``: the ``zcat`` of macOS opens .Z files only.
    """
    if read.endswith(".gz"):
        return ["--readFilesCommand", "gunzip", "-c"]
    if read.endswith(".bz2"):
        return ["--readFilesCommand", "bzcat"]
    return []


class STARCommandNode(CommandNode):
    CATEGORY = "alignment"
    REQUIRED_CONDA_PACKAGES = ["star"]
    REQUIRED_EXECUTABLES = ["STAR"]
    VERSION = "2.7.11b"
    GIT_URL = "https://github.com/alexdobin/STAR.git"
    GIT_COMMIT = "b1edc1208d91a53bf40ebae8669f71d50b994851"
    DOCUMENTATION_URL = (
        "https://github.com/alexdobin/STAR/blob/"
        f"{GIT_COMMIT}/doc/STARmanual.pdf"
    )
    CITATION_DOIS = ["10.1093/bioinformatics/bts635"]
    CITATION_URLS = ["https://doi.org/10.1093/bioinformatics/bts635"]
    CITATION_TEXT = "STAR: ultrafast universal RNA-seq aligner."
    SHELL = False
    UPSTREAM_SOURCE: ClassVar[str] = ""

    @staticmethod
    def validate_threads(inputs: dict[str, Any]) -> bool | str:
        threads = inputs.get("threads", 8)
        if isinstance(threads, bool) or not isinstance(threads, int):
            return "threads must be an integer"
        if not 1 <= threads <= 64:
            return "threads must be between 1 and 64"
        return True

    @staticmethod
    def output_dir(inputs: dict[str, Any]) -> Path:
        return Path(str(inputs.get("output", inputs.get("output_dir", "."))))


__all__ = [
    "STAR_INDEX_MARKERS",
    "STARCommandNode",
    "path_value",
    "read_paths",
    "star_genome_without_paths",
    "unfinished_star_genome",
]
