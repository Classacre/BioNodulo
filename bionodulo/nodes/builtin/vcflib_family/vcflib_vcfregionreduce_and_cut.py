"""``vcfregionreduce_and_cut ``: Joins the files [directory]/[region1].vcf.gz, [directory]/[region2].vcf.gz, etc..

Generated from the tool's own --help output in the pinned vcfregionreduce_and_cut 1.0.15 image.
Help page SHA-256: 3d15398b5d6e844b5fb0956b8b5e22ce34240a0b53034b251fc48b31a4ecc29a

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import VcflibBase


class VcflibVcfregionreduceAndCutNode(VcflibBase):
    """Joins the files [directory]/[region1].vcf.gz, [directory]/[region2].vcf.gz, etc. in the order of the region file into one bgzipped VCF file, and into """

    NODE_ID = 'vcflib_vcfregionreduce_and_cut'
    DISPLAY_NAME = 'vcfregionreduce_and_cut'
    DESCRIPTION = 'Joins the files [directory]/[region1].vcf.gz, [directory]/[region2].vcf.gz, etc. in the order of the region file into one bgzipped VCF file, and into a second one without the samples, each with a tabix index.'
    SEARCH_ALIASES = ['vcfregionreduce_and_cut']
    RETURN_TYPES = ("FILE", "FILE", "FILE", "FILE")
    RETURN_NAMES = ("output", "index", "sites", "sites_index")
    OUTPUT_FILENAMES = ('regions.vcf.gz', 'regions.vcf.gz.tbi', 'regions.sites.vcf.gz', 'regions.sites.vcf.gz.tbi')
    STDOUT_OUTPUT_INDEX = 0
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfregionreduce_and_cut']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Region file: one region name per line'}),
                'directory': ("DIRECTORY", {"description": 'Folder with one file [region].vcf.gz per region; the results get its name'}),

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
        command = ['vcfregionreduce_and_cut']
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

    # The script starts pee, which is in moreutils.
    REQUIRED_CONDA_PACKAGES = ["vcflib", "moreutils"]
    RUN_IN_NODE_OUTPUT_DIR = True
    # The script writes its files itself and prints nothing.
    STDOUT_OUTPUT_INDEX = None

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        name = Path(str(inputs.get("directory") or "regions")).name
        planned = super().PLAN_OUTPUTS(inputs, output_dir)
        return [path.with_name(path.name.replace("regions", name, 1)) for path in planned]
