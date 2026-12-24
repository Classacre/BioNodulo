"""``seqfu orf``: orf - extract ORF from nucleotide sequences.

Generated from the tool's own --help output in the pinned seqfu seqfu 1.28.0 image.
Help page SHA-256: ec4ddfed10efd698e6f87c782cc2582fed4b574f9b787c300a8ed7acfb47a1f0

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import SeqfuBase


class SeqfuOrfNode(SeqfuBase):
    """orf - extract ORF from nucleotide sequences"""

    NODE_ID = 'seqfu_orf'
    DISPLAY_NAME = 'seqfu orf'
    SUBCOMMAND = 'orf'
    DESCRIPTION = 'orf - extract ORF from nucleotide sequences'
    SEARCH_ALIASES = ['seqfu', 'orf']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('seqfu_orf.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.28.0-orf'
    INPUT_RULES = (('any_of', 'input', 'R1'), ('only_one', 'input', 'R1'), ('needs', 'R2', 'R1'))
    DOCUMENTATION_URL = 'https://telatin.github.io/seqfu2/'
    REQUIRED_EXECUTABLES = ['seqfu']
    REQUIRED_CONDA_PACKAGES = ['seqfu']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {


            },
            "optional": {
                "input": ('FILE', {'description': 'One file of sequences; leave it empty when R1 is given'}),
                "R1": ('STRING', {'description': 'Forward reads file, given instead of input. Give the full path of the file.', 'default': ''}),
                "R2": ('STRING', {'description': 'Reverse reads file of the pair; needs R1. Give the full path of the file.', 'default': ''}),
                "min_size": ('INT', {'description': 'Minimum ORF size (aa)', 'default': 25}),
                "prefix": ('STRING', {'description': 'Rename reads using this prefix', 'default': ''}),
                "scan_reverse": ('BOOLEAN', {'description': 'Also scan reverse complemented sequences', 'default': False}),
                "code": ('INT', {'description': 'NCBI genetic code: 1 to 6, 9 to 16 or 21 to 31', 'default': 1}),
                "min_read_len": ('INT', {'description': 'Minimum read length to process', 'default': 25}),
                "translate": ('BOOLEAN', {'description': 'Consider input CDS', 'default': False}),
                "join": ('BOOLEAN', {'description': 'Attempt Paired-End joining. Works only with R1 and R2.', 'default': False}),
                "min_overlap": ('INT', {'description': 'Minimum PE overlap. Works only with R1 and R2.', 'default': 12}),
                "max_overlap": ('INT', {'description': 'Maximum PE overlap. Works only with R1 and R2.', 'default': 200}),
                "min_identity": ('FLOAT', {'description': 'Minimum sequence identity in overlap. Works only with R1 and R2.', 'default': 0.8}),
                "codes": ('BOOLEAN', {'description': 'Print NCBI genetic codes and exit. No effect: the tool prints the codes only when it is given no file.', 'default': False}),
                "pool_size": ('INT', {'description': 'Size of the sequences array to be processed by each working thread', 'default': 250, 'min': 1}),
                "in_flight_batches": ('INT', {'description': 'Maximum number of read batches retained before forced processing/flush; 0 = auto', 'default': 0}),
                "debug": ('BOOLEAN', {'description': 'Print debug log', 'default': False}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        refusal = input_refusal(cls, inputs)
        if refusal is not None:
            return refusal
        code = inputs.get("code")
        if code not in (None, "") and code not in (*range(1, 7), *range(9, 17), *range(21, 32)):
            return f"Input 'code' is {code}; use 1 to 6, 9 to 16 or 21 to 31, for which seqfu 1.28.0 has a table"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['seqfu', cls.SUBCOMMAND]
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'codes'):
                    continue
                value = inputs.get(name)
                if value in (None, ""):
                    continue
                declared = spec[0] if isinstance(spec, (list, tuple)) else spec
                default = spec[1].get("default") if isinstance(spec, tuple) and len(spec) > 1 else None
                token = getattr(cls, "FLAG_TOKENS", {}).get(name) or f"--{name.replace('_', '-')}"
                if declared == "BOOLEAN":
                    if bool(value):
                        command.append(token)
                    continue
                if value == default:
                    continue
                command.extend([token, str(value)])
        if inputs.get('input'):
            command.append(str(inputs.get('input', "")))
        return command
