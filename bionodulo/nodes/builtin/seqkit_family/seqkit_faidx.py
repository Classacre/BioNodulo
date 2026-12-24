"""``seqkit faidx``: create the FASTA index file and extract subsequences.

Generated from the tool's own --help output in the pinned seqkit v2.13.0 image.
Help page SHA-256: 9de3c33adf79929f65afae592e097e3dcdb1efd74a99fb353db00a719cbd4b5b

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import SeqkitBase


class SeqkitFaidxNode(SeqkitBase):
    """create the FASTA index file and extract subsequences"""

    NODE_ID = 'seqkit_faidx'
    DISPLAY_NAME = 'seqkit faidx'
    SUBCOMMAND = 'faidx'
    DESCRIPTION = 'create the FASTA index file and extract subsequences'
    SEARCH_ALIASES = ['seqkit', 'faidx']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('seqkit_faidx.out',)
    CACHE_VERSION = '2.13.0-index'
    DOCUMENTATION_URL = 'https://bioinf.shenwei.me/seqkit/'
    REQUIRED_EXECUTABLES = ['seqkit']
    REQUIRED_CONDA_PACKAGES = ['seqkit']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ("FILE", {"description": 'Input FASTA file, not compressed'}),

            },
            "optional": {
                "full_head": ('BOOLEAN', {'description': 'print full header line instead of just ID. New fasta index file ending with .seqkit.fai will be created', 'default': False}),
                "ignore_case": ('BOOLEAN', {'description': 'ignore case. Only used with region_file.', 'default': False}),
                "immediate_output": ('BOOLEAN', {'description': 'print output immediately, do not use write buffer', 'default': False}),
                "region_file": ('STRING', {'description': 'file containing a list of regions. Without it the result is the FASTA index. Give the full path of the file.', 'default': ''}),
                "update_faidx": ('BOOLEAN', {'description': 'update the fasta index file if it exists. Use this if you are not sure whether the fasta file changed', 'default': False}),
                "use_regexp": ('BOOLEAN', {'description': 'IDs are regular expression. But subseq region is not supported here. Only used with region_file.', 'default': False}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        output_dir = Path(str(inputs.get("output", inputs.get("output_dir", "."))))
        command = ['seqkit', cls.SUBCOMMAND]
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('sequence',):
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
        command.extend(['-o', str(output_dir / cls.OUTPUT_FILENAMES[0])])
        if not inputs.get("region_file"):
            # It reads a link in the step's own folder, so the index lands there and is the result.
            source = str(inputs.get("sequence", ""))
            link = str(output_dir / Path(source).name)
            command = command[:-2]
            if not inputs.get("update_faidx"):
                # An index left by an earlier run of this step must not be read again.
                command.append("--update-faidx")
            command = ["ln", "-sfn", source, link, "&&", *command]
            inputs = {**inputs, "sequence": link}
        command.append(str(inputs.get('sequence', "")))
        return command

    SHELL = True

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        planned = super().PLAN_OUTPUTS(inputs, output_dir)
        if inputs.get("region_file"):
            return planned
        # The result is then the index, named as faidx names it.
        suffix = ".seqkit.fai" if inputs.get("full_head") else ".fai"
        return [planned[0].with_name(f"{Path(str(inputs.get('sequence') or '')).name}{suffix}")]
