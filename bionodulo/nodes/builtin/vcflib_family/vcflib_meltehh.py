"""``meltEHH ``: meltEHH provides the data to plot extended haplotype homozygosity (EHH) curves a.

Generated from the tool's own --help output in the pinned meltEHH 1.0.15 image.
Help page SHA-256: 40811ad974841b83a5d5f8d0690d0f7f0f36146860f71ea4e86aa285c2ab762e

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import VcflibBase


class VcflibMeltehhNode(VcflibBase):
    """meltEHH provides the data to plot extended haplotype homozygosity (EHH) curves around one variant. The columns of its table are position, EHH, allele """

    NODE_ID = 'vcflib_meltehh'
    DISPLAY_NAME = 'meltEHH'
    DESCRIPTION = 'meltEHH provides the data to plot extended haplotype homozygosity (EHH) curves around one variant. The columns of its table are position, EHH, allele (0 is the reference) and direction.'
    SEARCH_ALIASES = ['meltEHH']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_meltehh.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.0.15-position'
    FLAG_TOKENS = {'position': '--pos'}
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['meltEHH']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file, phased and bgzipped, with its .tbi index beside it'}),
                "target": ('STRING', {'description': 'A zero base comma separated list of target individuals corresponding to VCF columns', 'default': ''}),
                "region": ('STRING', {'description': 'A tabix compliant genomic range format: "seqid:start-end" or "seqid"', 'default': ''}),
                "type": ('STRING', {'description': 'Genotype likelihood format: GT,PL,GL,GP', 'default': ''}),
                "position": ('INT', {'description': 'Variant position to melt.'}),
            },
            "optional": {
                "af": ('FLOAT', {'description': 'Alternative alleles with frequencies less than [0.05] are skipped.'}),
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
        command = ['meltEHH']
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
