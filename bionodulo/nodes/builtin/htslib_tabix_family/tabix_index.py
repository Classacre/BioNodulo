"""HTSlib ``tabix`` index-building node."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import HtslibTabixBase, _looks_compressed, stage_input

_PRESETS = ["vcf", "bed", "gff"]
_PRESET_OF_SUFFIX = {".vcf": "vcf", ".bed": "bed", ".gff": "gff", ".gff3": "gff", ".gtf": "gff"}


class TabixIndexNode(HtslibTabixBase):
    """Build a colocated ``.tbi`` index for a bgzipped, coordinate-sorted file."""

    NODE_ID = "tabix_index"
    DISPLAY_NAME = "Tabix Index"
    DESCRIPTION = (
        "Create a tabix (.tbi) index for a bgzipped, coordinate-sorted VCF, BED, or GFF file"
    )
    SEARCH_ALIASES = [
        "tabix",
        "index",
        "tbi",
        "vcf index",
        "bgzf index",
        "htslib",
    ]
    RETURN_TYPES = ("FILE", "FILE")
    RETURN_NAMES = ("indexed_file", "tbi_index")
    OUTPUT_FILENAMES = ("indexed.vcf.gz", "indexed.vcf.gz.tbi")
    UPSTREAM_MANPAGE = "tabix.1"
    UPSTREAM_SOURCE = "main.c"
    CACHE_VERSION = "0.2.5-named-by-preset"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bgzf": (
                    "FILE",
                    {"description": "Bgzipped, coordinate-sorted VCF, BED, or GFF file"},
                ),
            },
            "optional": {
                "preset": (
                    "STRING",
                    {
                        "default": "vcf",
                        "options": _PRESETS,
                        "description": "Tabix coordinate preset (column layout); gff also fits GTF",
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        base_validation = super().VALIDATE_INPUTS(inputs)
        if base_validation is not True:
            return base_validation
        preset = inputs.get("preset", "vcf")
        if preset not in _PRESETS:
            return f"preset must be one of: {', '.join(_PRESETS)}"
        value = inputs.get("bgzf")
        if value is None:
            return "Input 'bgzf' must be a non-empty path"
        if not _looks_compressed(str(value)):
            return (
                "Input 'bgzf' must be a bgzipped file ending in .gz, .bgz, or .bgzf; "
                "tabix cannot index an uncompressed file"
            )
        name = Path(str(value)).name
        fitting = _PRESET_OF_SUFFIX.get(Path(name.lower()).with_suffix("").suffix)
        if fitting and fitting != preset:
            return f"preset {preset} would index {name} at wrong positions: use preset {fitting}"
        return True

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        # Tools that go by the name must not take a BED or GFF file for VCF.
        preset = inputs.get("preset", "vcf")
        return [
            path.with_name(path.name.replace(".vcf.", f".{preset}."))
            for path in super().PLAN_OUTPUTS(inputs, output_dir)
        ]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        return [
            "tabix",
            "-p",
            str(inputs.get("preset", "vcf")),
            "-f",
            str(inputs.get("bgzf", "")),
        ]

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        staged = stage_input(inputs["bgzf"], outputs[0])
        inputs["bgzf"] = str(staged)
