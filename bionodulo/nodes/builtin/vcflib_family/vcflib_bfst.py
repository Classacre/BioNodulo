"""``bFst ``: bFst is a Bayesian approach to Fst that accounts for genotype uncertainty by usi.

Generated from the tool's own --help output in the pinned bFst 1.0.15 image.
Help page SHA-256: a828ade1a7d76352223d5ba1ba5e1deebf5a84644962184dcc6efc4094de9674

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import VcflibBase


class VcflibBfstNode(VcflibBase):
    """bFst is a Bayesian approach to Fst that accounts for genotype uncertainty by using genotype likelihoods. In 1.0.15 columns 3 and 4 of its table hold t"""

    NODE_ID = 'vcflib_bfst'
    DISPLAY_NAME = 'bFst'
    DESCRIPTION = 'bFst is a Bayesian approach to Fst that accounts for genotype uncertainty by using genotype likelihoods. In 1.0.15 columns 3 and 4 of its table hold the background group and columns 5 and 6 the target group.'
    SEARCH_ALIASES = ['bFst']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_bfst.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.0.15-samples'
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['bFst']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file (or the positional file the tool expects)'}),
                "target": ('STRING', {'description': 'numbers of the target samples, separated by commas. They count the samples of the VCF from 0, so the first one is 0', 'default': ''}),
                "background": ('STRING', {'description': 'numbers of the background samples, separated by commas. They count the samples of the VCF from 0, so the first one is 0', 'default': ''}),
                "deltaaf": ('STRING', {'description': 'skip sites were the difference in allele frequency is less than deltaaf', 'default': ''}),
            },
            "optional": {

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
        command = ['bFst']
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
        command.extend(['--file', str(inputs.get('input', ""))])
        return command

    SAMPLE_LISTS = ("target", "background")
