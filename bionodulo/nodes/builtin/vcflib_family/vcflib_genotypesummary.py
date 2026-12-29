"""``genotypeSummary ``: Counts the genotypes of each target individual over the bi-allelic SNVs and inde.

Generated from the tool's own --help output in the pinned genotypeSummary 1.0.15 image.
Help page SHA-256: 34bdc3e6681bbc368f1c5c27653db7a305965a536f8d17c2ebe405d38215c634

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal, switched_on

from .adapter import VcflibBase


class VcflibGenotypesummaryNode(VcflibBase):
    """Counts the genotypes of each target individual over the bi-allelic SNVs and indels: not called, homozygous reference, heterozygous and homozygous alte"""

    NODE_ID = 'vcflib_genotypesummary'
    DISPLAY_NAME = 'genotypeSummary'
    DESCRIPTION = 'Counts the genotypes of each target individual over the bi-allelic SNVs and indels: not called, homozygous reference, heterozygous and homozygous alternate.'
    SEARCH_ALIASES = ['genotypeSummary']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_genotypesummary.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.0.15-samples'
    FLAG_TOKENS = {'ancestral': '-a'}
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['genotypeSummary']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file (or the positional file the tool expects)'}),
                "target": ('STRING', {'description': 'numbers of the target samples, separated by commas. They count the samples of the VCF from 0, so the first one is 0', 'default': ''}),
                "type": ('STRING', {'description': 'genotype likelihood format; genotype : GL,PL,GP', 'default': ''}),
            },
            "optional": {
                "region": ('STRING', {'description': 'a tabix compliant region : chr1:1-1000 or chr1', 'default': ''}),
                "snp": ('BOOLEAN', {'description': 'Only count SNPs', 'default': False}),
                "ancestral": ('STRING', {'description': 'describe counts relative to the ancestral allele defined as AA in INFO. Write yes to turn it on; empty or no leaves it off.', 'default': ''}),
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
        command = ['genotypeSummary']
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'ancestral'):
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
        if switched_on(inputs.get('ancestral')):
            command.append('-a')
        command.extend(['--file', str(inputs.get('input', ""))])
        return command

    SAMPLE_LISTS = ("target",)
