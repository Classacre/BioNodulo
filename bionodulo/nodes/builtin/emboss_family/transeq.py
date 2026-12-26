"""EMBOSS transeq owner: translate a nucleotide CDS to protein."""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase

# EMBOSS transeq -frame accepts the three forward frames, the three reverse
# frames, and 6 for all six.  Reject anything else before it reaches the tool.
TRANSEQ_FRAMES = ("1", "2", "3", "-1", "-2", "-3", "6")
# transeq.acd lists its genetic codes one by one and leaves 7, 8 and 17 to 20 out,
# so those numbers stop the program instead of translating anything.
TRANSEQ_TABLES = (0, 1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 14, 15, 16, 21, 22, 23)


class EmbossTranseqNode(EmbossBase):
    """Translate a nucleotide sequence in one or all six reading frames."""

    NODE_ID = "emboss_transeq"
    DISPLAY_NAME = "EMBOSS Transeq"
    CATEGORY = "emboss"
    DESCRIPTION = "Translate a nucleotide CDS into a protein sequence in a chosen reading frame"
    SEARCH_ALIASES = ["emboss", "transeq", "translate", "translation", "cds", "protein", "six frame"]
    RETURN_TYPES = ("FASTA",)
    RETURN_NAMES = ("protein",)
    OUTPUT_FILENAMES = ("translated.fasta",)
    REQUIRED_EXECUTABLES = ["transeq"]
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/transeq.html"
    UPSTREAM_MANPAGE = "doc/manuals/emboss_doc/transeq.html"
    UPSTREAM_SOURCE = "emboss/emboss/transeq.c"
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": "https://bio.tools/transeq",
        "topics": [{"uri": "http://edamontology.org/topic_0203", "label": "Gene expression"}],
        "operations": [{"uri": "http://edamontology.org/operation_0371", "label": "DNA translation"}],
        "citation_evidence": [
            {
                "identifier": "10.1016/S0168-9525(00)02024-2",
                "source_url": "https://bio.tools/transeq",
                "checked_at": "2026-09-25",
                "note": (
                    "The bio.tools 'transeq' record lists the EMBOSS Trends in Genetics 2000 "
                    "software paper. This is the suite citation, not a version-specific DOI."
                ),
            }
        ],
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "sequence": (
                    ("FASTA", "FILE"),
                    {"description": "Input nucleotide sequence file (FASTA)"},
                ),
            },
            "optional": {
                "frame": (
                    "STRING",
                    {
                        "default": "1",
                        "options": list(TRANSEQ_FRAMES),
                        "option_labels": {
                            "1": "Forward, frame 1",
                            "2": "Forward, frame 2",
                            "3": "Forward, frame 3",
                            "-1": "Reverse, frame 1",
                            "-2": "Reverse, frame 2",
                            "-3": "Reverse, frame 3",
                            "6": "All six frames",
                        },
                        "description": (
                            "Reading frame: 1/2/3 forward, -1/-2/-3 reverse, 6 for all six. Take 1 for a sequence that "
                            "begins at its start codon, and 6 when you do not know where the gene lies"
                        ),
                    },
                ),
                "table": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 23,
                        "description": (
                            "EMBOSS/NCBI genetic code table number (0 = Standard); "
                            "0 to 6, 9 to 16 and 21 to 23. 11 for most bacteria; "
                            "NCBI Taxonomy names the code of every organism"
                        ),
                    },
                ),
                "trim": (
                    "BOOLEAN",
                    {"default": False, "description": "Remove trailing stop codons from the translation"},
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        table = inputs.get("table")
        if table not in (None, ""):
            try:
                code = int(table)
            except (TypeError, ValueError):
                code = None
            if code is not None and code not in TRANSEQ_TABLES:
                return (
                    f"table {code} is not a genetic code transeq knows; use 0 to 6, "
                    "9 to 16 or 21 to 23."
                )
        return super().VALIDATE_INPUTS(inputs)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = [
            "transeq",
            "-sequence",
            str(inputs.get("sequence", "")),
            "-outseq",
            str(cls.outseq_path(inputs)),
        ]
        frame = str(inputs.get("frame", "1") or "1")
        if frame != "1":
            command.extend(["-frame", frame])
        table = inputs.get("table")
        if table is not None and int(table) != 0:
            command.extend(["-table", str(int(table))])
        if inputs.get("trim"):
            command.append("-trim")
        return command
