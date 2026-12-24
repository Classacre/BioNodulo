"""``seqfu tail``: Print the last sequences from FASTA/FASTQ files. The entire file must be read to.

Generated from the tool's own --help output in the pinned seqfu seqfu 1.28.0 image.
Help page SHA-256: 0ffe598d2f2362c2070e88fc0006cc9d7cfdd36fb8b9f83bcf1444426ad9bec2

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import SeqfuBase


class SeqfuTailNode(SeqfuBase):
    """Print the last sequences from FASTA/FASTQ files. The entire file must be read to determine which sequences are last."""

    NODE_ID = 'seqfu_tail'
    DISPLAY_NAME = 'seqfu tail'
    SUBCOMMAND = 'tail'
    DESCRIPTION = 'Print the last sequences from FASTA/FASTQ files. The entire file must be read to determine which sequences are last.'
    SEARCH_ALIASES = ['seqfu', 'tail']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('seqfu_tail.out',)
    STDOUT_OUTPUT_INDEX = 0
    WHOLE_NUMBERS = ('num',)
    DOCUMENTATION_URL = 'https://telatin.github.io/seqfu2/'
    REQUIRED_EXECUTABLES = ['seqfu']
    REQUIRED_CONDA_PACKAGES = ['seqfu']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input sequence file'}),

            },
            "optional": {
                "num": ('FLOAT', {'description': 'Print the last NUM sequences', 'default': 10.0, 'min': 0}),
                "skip": ('STRING', {'description': 'Print one sequence every SKIP (0 to disable)', 'default': '0'}),
                "prefix": ('STRING', {'description': 'Rename sequences to this prefix, the separator and their position in the input file; not used with basename', 'default': ''}),
                "strip_comments": ('BOOLEAN', {'description': 'Remove comments', 'default': False}),
                "basename": ('BOOLEAN', {'description': 'Name each sequence by file name, separator and original name; prefix is then not used', 'default': False}),
                "fasta": ('BOOLEAN', {'description': 'Force FASTA output', 'default': False}),
                "fastq": ('BOOLEAN', {'description': 'Force FASTQ output', 'default': False}),
                "sep": ('STRING', {'description': 'Sequence name fields separator', 'default': '_'}),
                "fastq_qual": ('INT', {'description': 'FASTQ default quality', 'default': 33}),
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
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        inputs = dict(inputs)
        for name in ('num',):
            value = inputs.get(name)
            if isinstance(value, float) and value.is_integer():
                inputs[name] = int(value)
        command = ['seqfu', cls.SUBCOMMAND]
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input',):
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
        command.append(str(inputs.get('input', "")))
        return command
