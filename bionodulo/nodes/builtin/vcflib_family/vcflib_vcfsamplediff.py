"""``vcfsamplediff ``: Establish putative somatic variants using reported differences between germline .

Generated from the tool's own --help output in the pinned vcfsamplediff 1.0.15 image.
Help page SHA-256: 38037e7c2b657525fce35bdeb873ee3b9c189ddbd3a843140e4c0c9070211a32

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import VcflibBase


class VcflibVcfsamplediffNode(VcflibBase):
    """Establish putative somatic variants using reported differences between germline and somatic samples."""

    NODE_ID = 'vcflib_vcfsamplediff'
    DISPLAY_NAME = 'vcfsamplediff'
    DESCRIPTION = 'Establish putative somatic variants using reported differences between germline and somatic samples.'
    SEARCH_ALIASES = ['vcfsamplediff']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcfsamplediff.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.0.15-samples'
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfsamplediff']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "tag": ('STRING', {'description': 'INFO field that gets germline, somatic or loh', 'default': ''}),
                "germline": ('STRING', {'description': 'name of the germline sample', 'default': ''}),
                "somatic": ('STRING', {'description': 'name of the somatic sample', 'default': ''}),
                'input': ("FILE", {"description": 'Input VCF file (or the positional file the tool expects)'}),

            },
            "optional": {
                "strict": ('BOOLEAN', {'description': 'Require that no observations in the germline support the somatic alternate.', 'default': False}),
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
        command = ['vcfsamplediff']
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('tag', 'germline', 'somatic', 'input'):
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
        command.append(str(inputs.get('tag', "")))
        command.append(str(inputs.get('germline', "")))
        command.append(str(inputs.get('somatic', "")))
        command.append(str(inputs.get('input', "")))
        return command
