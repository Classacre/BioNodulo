"""``segmentFst ``: segmentFst creates genomic segments (bed file) for regions with high wcFst.

Generated from the tool's own --help output in the pinned segmentFst 1.0.15 image.
Help page SHA-256: 7caee17fdf03787413444d98e1e025e6c7c61fbd5b99ab893a162d27c6ec7d74

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import VcflibBase


class VcflibSegmentfstNode(VcflibBase):
    """segmentFst creates genomic segments (bed file) for regions with high wcFst"""

    NODE_ID = 'vcflib_segmentfst'
    DISPLAY_NAME = 'segmentFst'
    DESCRIPTION = 'segmentFst creates genomic segments (bed file) for regions with high wcFst'
    SEARCH_ALIASES = ['segmentFst']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_segmentfst.out',)
    STDOUT_OUTPUT_INDEX = 0
    FLAG_TOKENS = {'f': '-f', 's': '-s'}
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['segmentFst']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Output of wcFst'}),

            },
            "optional": {
                "f": ('STRING', {'description': 'Not needed: the connected input is used. A path written here is read instead of it', 'default': ''}),
                "s": ('STRING', {'description': 'High Fst cutoff', 'default': '0.8'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        inputs = dict(inputs)
        if str(inputs.get("f") or "").strip():
            inputs["input"] = inputs["f"]
        command = ['segmentFst']
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'f'):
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
        return command
