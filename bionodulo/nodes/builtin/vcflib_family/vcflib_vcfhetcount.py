"""``vcfhetcount ``: Calculate the heterozygosity rate: count the number of alternate alleles in hete.

Generated from the tool's own --help output in the pinned vcfhetcount 1.0.15 image.
Help page SHA-256: d7f834c5551d1837036cf31b30a39384257f02fba9647853e77871bce758f8ca

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import VcflibBase


class VcflibVcfhetcountNode(VcflibBase):
    """Calculate the heterozygosity rate: count the number of alternate alleles in heterozygous genotypes in all records in the vcf file outputs a count for """

    NODE_ID = 'vcflib_vcfhetcount'
    DISPLAY_NAME = 'vcfhetcount'
    DESCRIPTION = 'Calculate the heterozygosity rate: count the number of alternate alleles in heterozygous genotypes in all records in the vcf file outputs a count for each individual in the file'
    SEARCH_ALIASES = ['vcfhetcount']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcfhetcount.out',)
    STDOUT_OUTPUT_INDEX = 0
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfhetcount']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file (or the positional file the tool expects)'}),

            },
            "optional": {

            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['vcfhetcount']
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
        command.append(str(inputs.get('input', "")))
        return command
