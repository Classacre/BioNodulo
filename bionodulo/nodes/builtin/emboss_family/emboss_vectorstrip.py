"""EMBOSS vectorstrip: Remove vectors from the ends of nucleotide sequence(s).

Generated from the suite's own ACD definition for vectorstrip in the pinned
emboss==6.6.0 image. ACD SHA-256: 8bb1c251b2ab6c98bf8cc9b17274ab841afd8ae0c031fbc79c81563e3790804d

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossVectorstripNode(EmbossBase):
    """Remove vectors from the ends of nucleotide sequence(s)"""

    NODE_ID = 'emboss_vectorstrip'
    DISPLAY_NAME = 'EMBOSS vectorstrip'
    CATEGORY = "emboss"
    DESCRIPTION = 'Remove vectors from the ends of nucleotide sequence(s)'
    SEARCH_ALIASES = ["emboss", 'vectorstrip']
    RETURN_TYPES = ('FILE', 'FILE')
    RETURN_NAMES = ('outfile', 'outseq')
    OUTPUT_FILENAMES = ('outfile.out', 'outseq.out')
    REQUIRED_EXECUTABLES = ['vectorstrip']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/vectorstrip.html"
    PATH_INPUTS = ('sequence', 'vectorsfile')
    REQUIRED_PATH_INPUTS = ('sequence',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/vectorstrip',
        "topics": [{'uri': 'http://edamontology.org/topic_0091', 'label': 'Data handling'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0369', 'label': 'Sequence cutting'}, {'uri': 'http://edamontology.org/operation_0266', 'label': 'Vector sequence detection'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "readfile": ('STRING', {'options': ['Y', 'N'], 'default': 'Y', 'description': 'Are your vector sequences in a file?'}),
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "mismatch": ('INT', {'default': 10, 'description': 'Max allowed % mismatch'}),
                "besthits": ('BOOLEAN', {'default': True, 'description': 'Show only the best hits (minimise mismatches)?'}),
                "alinker": ('STRING', {'description': "The 5' sequence. Used only when the vector sequences are not in a file"}),
                "blinker": ('STRING', {'description': "The 3' sequence. Used only when the vector sequences are not in a file"}),
                "allsequences": ('BOOLEAN', {'default': False, 'description': 'Show all sequences in output'}),
                'vectorsfile': ("FILE", {"description": 'Cloning vector definition file (optional). Needed when the vector sequences are in a file'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if str(inputs.get("readfile") or "Y").strip().upper() == "N":
            if not (inputs.get("alinker") or inputs.get("blinker")):
                return ("Without a vector file, at least one linker sequence is needed: give the 5' "
                        "linker, the 3' linker, or both.")
        elif not inputs.get("vectorsfile"):
            return ("With the vector sequences in a file, a cloning vector definition file is "
                    "needed; answer the question with N to type the two linkers instead.")
        return super().VALIDATE_INPUTS(inputs)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['vectorstrip']
        for name in cls.PATH_INPUTS:
            value = inputs.get(name)
            if value in (None, ""):
                continue
            text = str(value)
            command.extend([f"-{name}", text])
        output_dir = cls.output_dir(inputs)
        graph_flag = None
        # A stdout-only program has no output qualifier at all; its planned file
        # is filled by the executor's stdout capture instead.
        declared: list[str] = [] if False else list(['outfile', 'outseq'])
        for index, flag in enumerate(declared):
            if flag == graph_flag:
                command.extend([f"-{flag}", "png", "-goutfile", str(output_dir / flag)])
            else:
                command.extend([f"-{flag}", str(output_dir / cls.OUTPUT_FILENAMES[index])])
        # Request the plot even when it is not a required output, so EMBOSS does
        # not fall back to an interactive device and hang.
        if graph_flag and graph_flag not in declared:
            command.extend([f"-{graph_flag}", "png", "-goutfile", str(output_dir / graph_flag)])
        # Required scalar parameters must be rendered too. Emitting only the
        # optional ones silently dropped inputs like fuzznuc's ``-pattern`` and
        # made the tool fail with "Bad value for '-pattern'".
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in cls.PATH_INPUTS:
                    continue
                value = inputs.get(name)
                if value in (None, ""):
                    continue
                declared = spec[0] if isinstance(spec, (list, tuple)) else spec
                if declared == "FILE":
                    continue
                default = spec[1].get("default") if isinstance(spec, tuple) and len(spec) > 1 else None
                if declared == "BOOLEAN":
                    command.extend([f"-{name}", "Y" if value else "N"])
                    continue
                if value == default:
                    continue
                command.extend([f"-{name}", str(value)])
        # EMBOSS prompts for confirmation on some programs; -auto makes it
        # non-interactive, which is required in a batch runner.
        command.append("-auto")
        return command
