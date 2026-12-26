"""Samtools sort node."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from bionodulo.core.older_inputs import OlderInput
from bionodulo.nodes.builtin._samtools_sort import sort_threads

from .adapter import SAMTOOLS_FORMAT_CITATION_EVIDENCE, SamtoolsCommandNode


_MEMORY_RE = re.compile(r"([0-9]+)([KMG]?)")
_MEMORY_MULTIPLIERS = {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30}


class SamtoolsSortNode(SamtoolsCommandNode):
    """Coordinate-sort SAM or BAM alignments."""

    NODE_ID = "samtools_sort"
    DISPLAY_NAME = "Samtools Sort"
    DESCRIPTION = "Sort a SAM or BAM file by genomic coordinate"
    SEARCH_ALIASES = ["samtools", "sort", "bam sort", "coordinate"]
    RETURN_TYPES = ("BAM",)
    RETURN_NAMES = ("sorted_bam",)
    OUTPUT_FILENAMES = ("sorted_bam.bam",)
    DOCUMENTATION_URL = "https://www.htslib.org/doc/samtools-sort.html"
    UPSTREAM_MANPAGE = "doc/samtools-sort.1"
    UPSTREAM_SOURCE = "bam_sort.c"
    OLDER_INPUTS = {"bam": OlderInput("alignment", ("BAM", {}))}
    KNOWLEDGE = {
        **SamtoolsCommandNode.KNOWLEDGE,
        "citation_evidence": [
            *SamtoolsCommandNode.KNOWLEDGE["citation_evidence"],
            SAMTOOLS_FORMAT_CITATION_EVIDENCE,
        ],
        "relations": [
            {
                "target_node_id": "samtools_index",
                "kind": "documented_successor",
                "source_port": "sorted_bam",
                "target_port": "bam",
                "evidence": {
                    "url": "https://www.htslib.org/doc/samtools-sort.html",
                    "checked_at": "2026-09-25",
                    "note": "The official manual says output intended for samtools index must use default coordinate sort; name and tag sort modes are incompatible. This node renders default coordinate sort and BAM output. The relation documents a possible next step, not a validated run.",
                },
            }
        ],
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "alignment": (
                    ("SAM", "BAM"),
                    {"description": "Input SAM or BAM alignment file"},
                ),
                "threads": (
                    "INT",
                    {"default": 4, "min": 1, "max": 64, "description": "CPU threads; samtools sort uses at most 16"},
                ),
            },
            "optional": {
                "memory_per_thread": (
                    "STRING",
                    {
                        "default": "768M",
                        "description": (
                            "Memory for each thread, such as 768M or 2G. The app gives the step the cores of the "
                            "machine, so the whole is up to 16 times this"
                        ),
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        base_validation = super().VALIDATE_INPUTS(inputs)
        if base_validation is not True:
            return base_validation
        memory = inputs.get("memory_per_thread", "768M")
        if not isinstance(memory, str):
            return "memory_per_thread must be a string"
        match = _MEMORY_RE.fullmatch(memory)
        if match is None:
            return "memory_per_thread must be bytes or ASCII digits with one K, M, or G suffix"
        value = int(match.group(1)) * _MEMORY_MULTIPLIERS[match.group(2)]
        if value < 1 << 20:
            return "memory_per_thread must be at least 1 MiB"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        output = Path(str(inputs.get("output", inputs.get("output_dir", "."))))
        return [
            "samtools",
            "sort",
            "-@",
            sort_threads(inputs.get("threads", 4)),
            "-m",
            str(inputs.get("memory_per_thread", "768M")),
            "-T",
            str(output / "tmp"),
            "-o",
            str(output / cls.OUTPUT_FILENAMES[0]),
            str(inputs.get("alignment", "")),
        ]
