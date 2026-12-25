"""``permuteSmooth ``: permuteSmooth is a method for adding empirical p-values  smoothed wcFst scores..

Generated from the tool's own --help output in the pinned permuteSmooth 1.0.15 image.
Help page SHA-256: a80a159e1d638b6d8c288c82d1bc9942bfa6d24b1cb620894ab47ae5572802bf

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import VcflibBase


class VcflibPermutesmoothNode(VcflibBase):
    """permuteSmooth is a method for adding empirical p-values  smoothed wcFst scores."""

    NODE_ID = 'vcflib_permutesmooth'
    DISPLAY_NAME = 'permuteSmooth'
    DESCRIPTION = 'permuteSmooth is a method for adding empirical p-values  smoothed wcFst scores.'
    SEARCH_ALIASES = ['permuteSmooth']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_permutesmooth.out',)
    STDOUT_OUTPUT_INDEX = 0
    FLAG_TOKENS = {'number': '-n', 'success': '-u'}
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['permuteSmooth']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Output of wcFst'}),
                'smoothed': ("FILE", {"description": 'Output of smoother or segmentFst for the same data'}),
                "format": ('STRING', {'description': 'swcFst for output of smoother, segwcFst for output of segmentFst', 'default': 'swcFst', 'options': ['swcFst', 'segwcFst']}),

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
        command = ['permuteSmooth']
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'smoothed', 'format'):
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
        command.extend(['-s', str(inputs.get('smoothed', ""))])
        command.extend(['-y', str(inputs.get('format', ""))])
        return command
