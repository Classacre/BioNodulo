"""``pVst ``: pVst calculates vst, a measure of CNV stratification. In 1.0.15 the table lists .

Generated from the tool's own --help output in the pinned pVst 1.0.15 image.
Help page SHA-256: d2a5075ebf6ad9a61afa643ca6ecbecaed511762494e3c5469c02223d667267c

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import VcflibBase


class VcflibPvstNode(VcflibBase):
    """pVst calculates vst, a measure of CNV stratification. In 1.0.15 the table lists the copy numbers of the background group before those of the target gr"""

    NODE_ID = 'vcflib_pvst'
    DISPLAY_NAME = 'pVst'
    DESCRIPTION = 'pVst calculates vst, a measure of CNV stratification. In 1.0.15 the table lists the copy numbers of the background group before those of the target group.'
    SEARCH_ALIASES = ['pVst']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_pvst.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.0.15-samples'
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['pVst']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file (or the positional file the tool expects)'}),
                "target": ('STRING', {'description': 'numbers of the target samples, separated by commas. They count the samples of the VCF from 0, so the first one is 0', 'default': ''}),
                "background": ('STRING', {'description': 'numbers of the background samples, separated by commas. They count the samples of the VCF from 0, so the first one is 0', 'default': ''}),
                "type": ('STRING', {'description': 'argument: the genotype field with the copy number: e.g. CN|CNF', 'default': ''}),
            },
            "optional": {
                "region": ('STRING', {'description': 'argument: a tabix compliant genomic range : seqid or seqid:start-end', 'default': ''}),
                "cpu": ('STRING', {'description': 'argument: number of CPUs. No effect: with more than one CPU the tool leaves out the last records, so it always runs with one.', 'default': '1'}),
                "per": ('STRING', {'description': 'argument: number of permutations', 'default': '1000'}),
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
        command = ['pVst']
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'cpu'):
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
