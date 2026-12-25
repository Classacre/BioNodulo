"""``permuteGPAT++ ``: permuteGPAT++ is a method for adding empirical p-values to a GPAT++ score..

Generated from the tool's own --help output in the pinned permuteGPAT++ 1.0.15 image.
Help page SHA-256: 816cdf2d2dc69c65d2a11c85f115c922e38e7d00b9c53c559f764363f22daf08

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import VcflibBase


class VcflibPermutegpatNode(VcflibBase):
    """permuteGPAT++ is a method for adding empirical p-values to a GPAT++ score."""

    NODE_ID = 'vcflib_permutegpat'
    DISPLAY_NAME = 'permuteGPAT++'
    DESCRIPTION = 'permuteGPAT++ is a method for adding empirical p-values to a GPAT++ score.'
    SEARCH_ALIASES = ['permuteGPAT++']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_permutegpat.out',)
    STDOUT_OUTPUT_INDEX = 0
    FLAG_TOKENS = {'number': '-n', 'success': '-s'}
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['permuteGPAT++']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Output of wcFst'}),

            },
            "optional": {
                "number": ('INT', {'description': 'number of permutations to run for each value', 'default': 1000, 'min': 1}),
                "success": ('INT', {'description': 'stop permutations after this many successes', 'default': 1, 'min': 1}),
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
        command = ['permuteGPAT++']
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
        command.extend(['-f', str(inputs.get('input', ""))])
        return command
