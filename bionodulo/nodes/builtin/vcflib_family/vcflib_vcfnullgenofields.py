"""``vcfnullgenofields ``: Makes the FORMAT for each variant line the same (uses all the FORMAT fields desc.

Generated from the tool's own --help output in the pinned vcfnullgenofields 1.0.15 image.
Help page SHA-256: 90ab4672338db0f3c0f4e0776873c464d78953e9ecec292dbbc638d429e23715

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import VcflibBase


class VcflibVcfnullgenofieldsNode(VcflibBase):
    """Makes the FORMAT for each variant line the same (uses all the FORMAT fields described in the header). Fills out per-sample fields to match FORMAT. Exp"""

    NODE_ID = 'vcflib_vcfnullgenofields'
    DISPLAY_NAME = 'vcfnullgenofields'
    DESCRIPTION = "Makes the FORMAT for each variant line the same (uses all the FORMAT fields described in the header). Fills out per-sample fields to match FORMAT. Expands GT values of '.' with number of alleles based on ploidy (eg: './.' for dipolid)."
    SEARCH_ALIASES = ['vcfnullgenofields']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcfnullgenofields.out',)
    STDOUT_OUTPUT_INDEX = 0
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfnullgenofields']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file, not compressed'}),

            },
            "optional": {
                "ploidy": ('STRING', {'description': 'the polidy of missing/null GT fields', 'default': '2'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        path = str(inputs.get("input") or "")
        if path.lower().endswith((".gz", ".bgz")):
            return f"Input 'input' is {path!r}, and vcfnullgenofields reads no compressed file; use an uncompressed VCF file"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        inputs = dict(inputs)
        # 'default=2' is how the page spells the default.
        if inputs.get('ploidy') == 'default=2':
            inputs['ploidy'] = ""
        command = ['vcfnullgenofields']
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
        command.extend(['<', str(inputs.get('input', ""))])
        return command

    SHELL = True
