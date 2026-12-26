"""``wcFst ``: wcFst is Weir & Cockerham's Fst for two populations. Negative values are VALID, .

Generated from the tool's own --help output in the pinned wcFst 1.0.15 image.
Help page SHA-256: 5e8dad96a634e92ea45a350bb2b19868f5efc7fca4dd9a3d2142d0f575884643

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import VcflibBase


class VcflibWcfstNode(VcflibBase):
    """wcFst is Weir & Cockerham's Fst for two populations. Negative values are VALID, they are sites which can be treated as zero Fst. For more information """

    NODE_ID = 'vcflib_wcfst'
    DISPLAY_NAME = 'wcFst'
    DESCRIPTION = "wcFst is Weir & Cockerham's Fst for two populations. Negative values are VALID, they are sites which can be treated as zero Fst. For more information see Evolution, Vol. 38 N. 6 Nov 1984. A site where a group has fewer than five samples with a genotype is left out."
    SEARCH_ALIASES = ['wcFst']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_wcfst.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.0.15-samples'
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['wcFst']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file (or the positional file the tool expects)'}),
                "target": ('STRING', {'description': 'numbers of the target samples, separated by commas. They count the samples of the VCF from 0, so the first one is 0. At least five samples.', 'default': ''}),
                "background": ('STRING', {'description': 'numbers of the background samples, separated by commas. They count the samples of the VCF from 0, so the first one is 0. At least five samples.', 'default': ''}),
                "type": ('STRING', {'description': 'argument: genotype likelihood format; genotype : GT,GL,PL,GP', 'default': ''}),
            },
            "optional": {
                "region": ('STRING', {'description': 'argument: a tabix compliant genomic range: seqid or seqid:start-end', 'default': ''}),
                "deltaaf": ('STRING', {'description': 'argument: skip sites where the difference in allele frequencies is less than deltaaf, default is zero', 'default': ''}),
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
        for name in ("target", "background"):
            samples = {int(item) for item in str(inputs[name]).split(",") if item.strip().isdecimal()}
            if len(samples) < 5:
                return (
                    f"Input '{name}' names {len(samples)} {'sample' if len(samples) == 1 else 'samples'}, and wcFst leaves "
                    "out every site where a group has fewer than five; give five or more sample numbers, such as 0,1,2,3,4"
                )
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['wcFst']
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
