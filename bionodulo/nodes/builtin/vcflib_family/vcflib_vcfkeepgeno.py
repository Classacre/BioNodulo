"""``vcfkeepgeno ``: Reduce file size by removing FORMAT fields not listed on the command line from s.

Generated from the tool's own --help output in the pinned vcfkeepgeno 1.0.15 image.
Help page SHA-256: c7d94dd9e0f782dd475d1beb0ad87f6878822c9138e1881d5a40d99344680db8

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal, parts

from .adapter import VcflibBase


class VcflibVcfkeepgenoNode(VcflibBase):
    """Reduce file size by removing FORMAT fields not listed on the command line from sample specifications in the output"""

    NODE_ID = 'vcflib_vcfkeepgeno'
    DISPLAY_NAME = 'vcfkeepgeno'
    DESCRIPTION = 'Reduce file size by removing FORMAT fields not listed on the command line from sample specifications in the output'
    SEARCH_ALIASES = ['vcfkeepgeno']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcfkeepgeno.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.0.15-fields'
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfkeepgeno']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file'}),
                "fields": ('STRING', {'description': 'FORMAT fields to keep, such as GT,DP, separated by commas', 'default': ''}),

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
        if not parts(inputs['fields']):
            return f"Input 'fields' is {inputs['fields']!r}, which holds no name; give one or more, separated by commas"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['vcfkeepgeno']
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'fields'):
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
        command.append(str(inputs.get('input', "")))
        command.extend(parts(inputs.get('fields')))
        return command
