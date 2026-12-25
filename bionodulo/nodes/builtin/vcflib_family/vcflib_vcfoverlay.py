"""``vcfoverlay ``: Overlay records in the input vcf files with order as precedence..

Generated from the tool's own --help output in the pinned vcfoverlay 1.0.15 image.
Help page SHA-256: ee4923095871eb640cb26fa249f9d666b75e993cce86e3ccb82e898774508c10

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal, paths

from .adapter import VcflibBase


class VcflibVcfoverlayNode(VcflibBase):
    """Overlay records in the input vcf files with order as precedence."""

    NODE_ID = 'vcflib_vcfoverlay'
    DISPLAY_NAME = 'vcfoverlay'
    DESCRIPTION = 'Overlay records in the input vcf files with order as precedence.'
    SEARCH_ALIASES = ['vcfoverlay']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcfoverlay.out',)
    STDOUT_OUTPUT_INDEX = 0
    AT_LEAST = {'input': 2}
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfoverlay']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input": ('FILE', {'description': 'Input VCF files, two or more; where they overlap the earlier one counts', 'multiple': True}),

            },
            "optional": {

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
        command = ['vcfoverlay']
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
