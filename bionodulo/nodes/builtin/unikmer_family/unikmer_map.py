"""``unikmer map``: Mapping k-mers back to the genome and extract successive regions/subsequences.

Generated from the tool's own --help output in the pinned unikmer 0.20.0 image.
Help page SHA-256: 65aebfa6527c8f02f7b7c5dadc2fd7185dd6ce5607f4a9c2c10d42f565b5e0cc

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import UnikmerBase


class UnikmerMapNode(UnikmerBase):
    """Mapping k-mers back to the genome and extract successive regions/subsequences"""

    NODE_ID = 'unikmer_map'
    DISPLAY_NAME = 'unikmer map'
    SUBCOMMAND = 'map'
    DESCRIPTION = 'Mapping k-mers back to the genome and extract successive regions/subsequences'
    SEARCH_ALIASES = ['unikmer', 'map']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('unikmer_map.out',)
    STDOUT_OUTPUT_INDEX = 0
    INPUT_RULES = (('only_one', 'allow_multiple_mapped_kmers', 'seqs_in_a_file_as_one_genome'), ('needs', 'max_gap_size', 'max_gap_num'))
    DOCUMENTATION_URL = 'https://bioinf.shenwei.me/unikmer/'
    REQUIRED_EXECUTABLES = ['unikmer']
    REQUIRED_CONDA_PACKAGES = ['unikmer']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": "Input k-mer file (.unik) made with 'canonical' on"}),
                "genome": ('STRING', {'description': 'genomes in (gzipped) fasta file(s). Give the full path of the file.', 'default': ''}),
            },
            "optional": {
                "allow_multiple_mapped_kmers": ('BOOLEAN', {'description': 'allow multiple mapped k-mers', 'default': False}),
                "circular": ('BOOLEAN', {'description': 'circular genome. type "unikmer uniqs -h" for details', 'default': False}),
                "max_gap_num": ('INT', {'description': 'max number of gaps (consecutive unmapped k-mers). Only used with max_gap_size.'}),
                "max_gap_size": ('INT', {'description': 'max gap size (the number of consecutive unmapped k-mers). Needs max_gap_num.'}),
                "min_len": ('INT', {'description': 'minimum length of subsequence', 'default': 200}),
                "output_fasta": ('BOOLEAN', {'description': 'output fasta format instead of BED3', 'default': False}),
                "seq_name_filter": ('STRING', {'description': 'list of regular expressions for filtering out sequences by header/name, case ignored', 'default': ''}),
                "seqs_in_a_file_as_one_genome": ('BOOLEAN', {'description': 'treat seqs in a genome file as one genome', 'default': False}),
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
        command = ['unikmer', cls.SUBCOMMAND]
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
        command.extend(['--out-prefix', "-"])
        command.append(str(inputs.get('input', "")))
        return command

    FILES_IN_TEXT = {"genome": "list"}
