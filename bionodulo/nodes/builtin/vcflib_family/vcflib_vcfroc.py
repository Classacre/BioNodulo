"""``vcfroc ``: Generates a pseudo-ROC curve using sensitivity and specificity estimated against.

Generated from the tool's own --help output in the pinned vcfroc 1.0.15 image.
Help page SHA-256: fcfceca95cfa98ab3f75783d7767a493572ebe0faf81f4a687e92c527bdee8e6

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal, switched_on

from .adapter import VcflibBase


class VcflibVcfrocNode(VcflibBase):
    """Generates a pseudo-ROC curve using sensitivity and specificity estimated against a putative truth set.  Thresholding is provided by successive QUAL cu"""

    NODE_ID = 'vcflib_vcfroc'
    DISPLAY_NAME = 'vcfroc'
    DESCRIPTION = 'Generates a pseudo-ROC curve using sensitivity and specificity estimated against a putative truth set.  Thresholding is provided by successive QUAL cutoffs.'
    SEARCH_ALIASES = ['vcfroc']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcfroc.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.0.15-switch'
    FLAG_TOKENS = {'complex': '-c'}
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfroc']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file (or the positional file the tool expects)'}),
                "truth_vcf": ('STRING', {'description': 'use this VCF as ground truth for ROC generation. Give the full path of the file.', 'default': ''}),
                "reference": ('STRING', {'description': 'FASTA reference file. Give the full path of the file.', 'default': ''}),
            },
            "optional": {
                "window_size": ('STRING', {'description': 'compare records up to this many bp away. No effect: vcfroc 1.0.15 always compares records up to 50 bp away.', 'default': '30'}),
                "complex": ('STRING', {'description': "directly compare complex alleles, don't parse into primitives. Write yes to turn it on; empty or no leaves it off.", 'default': ''}),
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
        inputs = dict(inputs)
        # 'default 30' is how the page spells the default.
        if inputs.get('window_size') == 'default 30':
            inputs['window_size'] = ""
        command = ['vcfroc']
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'window_size', 'complex'):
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
        if switched_on(inputs.get('complex')):
            command.append('-c')
        command.append(str(inputs.get('input', "")))
        return command

    # A path, declared as STRING, so its type does not say that it is a table.
    PACKED_TABLES = ("truth_vcf",)
