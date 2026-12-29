"""``vcfgtcompare.sh ``: annotates records in the first file with genotypes and sites from the second.

Generated from the tool's own --help output in the pinned vcfgtcompare.sh 1.0.15 image.
Help page SHA-256: a4cad84f638ee6a6516cb107a6552ea379e23f85d2f0e996e701c8c4c7a8db0b

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import VcflibBase


class VcflibVcfgtcompareShNode(VcflibBase):
    """annotates records in the first file with genotypes and sites from the second"""

    NODE_ID = 'vcflib_vcfgtcompare_sh'
    DISPLAY_NAME = 'vcfgtcompare.sh'
    DESCRIPTION = 'annotates records in the first file with genotypes and sites from the second'
    SEARCH_ALIASES = ['vcfgtcompare.sh']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcfgtcompare_sh.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.0.15-files'
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfgtcompare.sh']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "tag": ('STRING', {'description': 'name of the sample field that gets the genotypes of the second file', 'default': ''}),
                'input': ("FILE", {"description": 'VCF file to annotate'}),
                'input2': ("FILE", {"description": 'VCF file the genotypes and sites are taken from'}),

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
        command = ['vcfgtcompare.sh']
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('tag', 'input', 'input2'):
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
        command.append(str(inputs.get('input', "")))
        command.append(str(inputs.get('input2', "")))
        return command
