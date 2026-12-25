"""``vcfregionreduce_pipe ``: Writes one VCF from the files [directory]/[region1].vcf.gz, [directory]/[region2.

Generated from the tool's own --help output in the pinned vcfregionreduce_pipe 1.0.15 image.
Help page SHA-256: 223cf7adb131d3301d4c8d6e4e4722c9546ddc3bc7eb1f8b8c9e200504609a0c

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import VcflibBase


class VcflibVcfregionreducePipeNode(VcflibBase):
    """Writes one VCF from the files [directory]/[region1].vcf.gz, [directory]/[region2].vcf.gz, etc. in the order in which the regions occur in the region f"""

    NODE_ID = 'vcflib_vcfregionreduce_pipe'
    DISPLAY_NAME = 'vcfregionreduce_pipe'
    DESCRIPTION = 'Writes one VCF from the files [directory]/[region1].vcf.gz, [directory]/[region2].vcf.gz, etc. in the order in which the regions occur in the region file.'
    SEARCH_ALIASES = ['vcfregionreduce_pipe']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcfregionreduce_pipe.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.0.15-every-region'
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfregionreduce_pipe']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Region file: one region name per line'}),
                'directory': ("DIRECTORY", {"description": 'Folder with one file [region].vcf.gz per region'}),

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
        for name in ("input", "directory"):
            value = str(inputs.get(name) or "")
            if any(character.isspace() for character in value):
                return f"Input '{name}' is {value!r}, which holds a space, and the script cannot read such a path; use one without"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['vcfregionreduce_pipe']
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'directory'):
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
        command.append(str(inputs.get('directory', "")))
        return command

    REGION_FILE_ENDING = '.vcf.gz'
