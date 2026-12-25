"""``vcfld ``: Computes the linkage disequilibrium (LD) between the variants. Does not work in .

Generated from the tool's own --help output in the pinned vcfld 1.0.15 image.
Help page SHA-256: 8c743f0402cc2afa07fcb81ff13ba8d2f6d5e3c2d462c6e929092cc04722ab98

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import switched_on

from .adapter import VcflibBase


class VcflibVcfldNode(VcflibBase):
    """Computes the linkage disequilibrium (LD) between the variants. Does not work in vcflib 1.0.15."""

    NODE_ID = 'vcflib_vcfld'
    DISPLAY_NAME = 'vcfld'
    DESCRIPTION = 'Computes the linkage disequilibrium (LD) between the variants. Does not work in vcflib 1.0.15.'
    SEARCH_ALIASES = ['vcfld']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcfld.out',)
    STDOUT_OUTPUT_INDEX = 0
    DEPRECATED = True
    DEPRECATION_MESSAGE = 'vcfld cannot give a right result: vcflib 1.0.13 to 1.0.15 lose the second haplotype of every sample, so it crashes.'
    CACHE_VERSION = '1.0.15-switch'
    FLAG_TOKENS = {'external': '-e'}
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfld']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file; every sequence in it needs at least 100 variants'}),
                "target": ('STRING', {'description': 'argument: a zero base comma separated list of target individuals corresponding to VCF columns', 'default': ''}),
                "background": ('STRING', {'description': 'argument: a zero base comma separated list of background individuals corresponding to VCF columns', 'default': ''}),
                "type": ('STRING', {'description': 'argument: type of genotype likelihood: PL, GL or GP', 'default': ''}),
            },
            "optional": {
                "window": ('STRING', {'description': 'argument: window size to average LD; default is 1000. No effect: vcfld 1.0.15 always averages over 100 variants.', 'default': ''}),
                "external": ('STRING', {'description': 'expect the LD from the allele frequencies of the background group instead of the target group. Write yes to turn it on; empty or no leaves it off.', 'default': ''}),
                "derived": ('STRING', {'description': 'count the haplotype "11" instead of "00". No effect: vcfld 1.0.15 always counts "00".', 'default': ''}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        return cls.DEPRECATION_MESSAGE

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['vcfld']
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'window', 'external', 'derived'):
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
        if switched_on(inputs.get('external'), ('target',)):
            command.append('-e')
        command.extend(['--file', str(inputs.get('input', ""))])
        return command
