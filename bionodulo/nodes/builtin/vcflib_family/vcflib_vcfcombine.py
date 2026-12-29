"""``vcfcombine ``: Combine VCF files positionally, combining samples when sites and alleles are ide.

Generated from the tool's own --help output in the pinned vcfcombine 1.0.15 image.
Help page SHA-256: c161d52158341d5a397b235920f22da4809acf384028b57b0ca32555ccea9515

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal, paths

from .adapter import VcflibBase


class VcflibVcfcombineNode(VcflibBase):
    """Combine VCF files positionally, combining samples when sites and alleles are identical."""

    NODE_ID = 'vcflib_vcfcombine'
    DISPLAY_NAME = 'vcfcombine'
    DESCRIPTION = 'Combine VCF files positionally, combining samples when sites and alleles are identical.'
    SEARCH_ALIASES = ['vcfcombine']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcfcombine.out',)
    STDOUT_OUTPUT_INDEX = 0
    AT_LEAST = {'input': 1}
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfcombine']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input": ('FILE', {'description': 'Input VCF files whose samples are combined', 'multiple': True}),

            },
            "optional": {
                "region": ('STRING', {'description': 'A region specifier of the form chrN:x-y to bound the merge', 'default': ''}),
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
        command = ['vcfcombine']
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
        command.extend(paths(inputs.get('input')))
        return command
