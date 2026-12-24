"""``vcfglbound ``: Shifts the genotype likelihoods (GL) of each sample so that the largest is 0, an.

Generated from the tool's own --help output in the pinned vcfglbound 1.0.15 image.
Help page SHA-256: c7ffd12bafee539ad6cbaec44eb0ab7913bfa0591d5307b088c17c4ecd502345

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import VcflibBase


class VcflibVcfglboundNode(VcflibBase):
    """Shifts the genotype likelihoods (GL) of each sample so that the largest is 0, and raises those below the bound to the bound."""

    NODE_ID = 'vcflib_vcfglbound'
    DISPLAY_NAME = 'vcfglbound'
    DESCRIPTION = 'Shifts the genotype likelihoods (GL) of each sample so that the largest is 0, and raises those below the bound to the bound.'
    SEARCH_ALIASES = ['vcfglbound']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcfglbound.out',)
    STDOUT_OUTPUT_INDEX = 0
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfglbound']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file (or the positional file the tool expects)'}),
                "bound": ('FLOAT', {'description': 'lowest GL to keep, a number below 0', 'default': -10.0}),
            },
            "optional": {
                "exclude_broken": ('BOOLEAN', {'description': 'remove records with a GL above 0', 'default': False}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        bound = inputs["bound"]
        if bound >= 0:
            return f"Input 'bound' is {bound}; use a number below 0, such as -10"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['vcfglbound']
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'bound'):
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
        if inputs.get('bound') not in (None, ""):
            command.extend(['--bound', str(inputs['bound'])])
        command.append(str(inputs.get('input', "")))
        return command
