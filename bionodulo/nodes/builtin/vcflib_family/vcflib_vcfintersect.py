"""``vcfintersect ``: Keeps the records inside the regions of a BED file or a list, or makes the inter.

Generated from the tool's own --help output in the pinned vcfintersect 1.0.15 image.
Help page SHA-256: a902d5ec3767fe903fca0c19b32d7e828ee1c9b79ad3548f68539bbc7cffb58e

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal, parts

from .adapter import VcflibBase


class VcflibVcfintersectNode(VcflibBase):
    """Keeps the records inside the regions of a BED file or a list, or makes the intersection or the union with a second VCF file. Set one of bed, region, i"""

    NODE_ID = 'vcflib_vcfintersect'
    DISPLAY_NAME = 'vcfintersect'
    DESCRIPTION = 'Keeps the records inside the regions of a BED file or a list, or makes the intersection or the union with a second VCF file. Set one of bed, region, intersect_vcf and union_vcf.'
    SEARCH_ALIASES = ['vcfintersect']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcfintersect.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.0.15-regions'
    INPUT_RULES = (('only_one', 'bed', 'region', 'intersect_vcf', 'union_vcf'), ('any_of', 'bed', 'region', 'intersect_vcf', 'union_vcf'), ('needs', 'intersect_vcf', 'reference'), ('needs', 'union_vcf', 'reference'))
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcfintersect']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file (or the positional file the tool expects)'}),

            },
            "optional": {
                "bed": ('STRING', {'description': 'use intervals provided by this BED file. Give the full path of the file.', 'default': ''}),
                "region": ('STRING', {'description': 'use 1-based tabix-style regions (e.g. chrZ:10-20), separated by commas or spaces', 'default': ''}),
                "start_only": ('BOOLEAN', {'description': "don't use the reference length information in the record to determine overlap status, just use the start posiion", 'default': False}),
                "invert": ('BOOLEAN', {'description': 'invert the selection, printing only records which would not have been printed out', 'default': False}),
                "intersect_vcf": ('STRING', {'description': 'use this VCF for set intersection generation. Give the full path of the file.', 'default': ''}),
                "union_vcf": ('STRING', {'description': 'use this VCF for set union generation. Give the full path of the file.', 'default': ''}),
                "window_size": ('STRING', {'description': 'compare records up to this many bp away', 'default': '30'}),
                "reference": ('STRING', {'description': 'FASTA reference file, required with -i and -u. Give the full path of the file.', 'default': ''}),
                "loci": ('BOOLEAN', {'description': 'output whole loci when one alternate allele matches', 'default': False}),
                "ref_match": ('BOOLEAN', {'description': 'intersect on the basis of record REF string', 'default': False}),
                "tag": ('STRING', {'description': "attach TAG to each record's info field if it would intersect", 'default': ''}),
                "tag_value": ('STRING', {'description': "use this value to indicate that the allele is passing '.' will be used otherwise.  default: 'PASS'", 'default': ''}),
                "merge_from": ('STRING', {'description': 'FROM-TAG', 'default': ''}),
                "merge_to": ('STRING', {'description': 'TO-TAG   merge from FROM-TAG used in the -i file, setting TO-TAG in the current file.', 'default': ''}),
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
        try:
            cls._regions(inputs.get("region"))
        except ValueError as error:
            return str(error)
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        inputs = dict(inputs)
        # 'default 30' is how the page spells the default.
        if inputs.get('window_size') == 'default 30':
            inputs['window_size'] = ""
        inputs["region"] = cls._regions(inputs.get("region"))
        command = ['vcfintersect']
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'region'):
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
        for value in parts(inputs.get('region')):
            command.extend(['--region', value])
        command.append(str(inputs.get('input', "")))
        return command

    # Paths, declared as STRING, so their type does not say that they are tables.
    PACKED_TABLES = ("intersect_vcf", "union_vcf")

    @staticmethod
    def _regions(value: Any) -> list[str]:
        import re

        region = str(value or "")
        # The tool skips blanks beside ':' and the range sign, so they do not end a region.
        text = re.sub(r"[^\S\r\n]*:[^\S\r\n]*", ":", region)
        text = re.sub(r"(:[0-9]+)[^\S\r\n]*(-|\.\.)[^\S\r\n]*", r"\1\2", text)
        pieces = text.replace(",", " ").split()
        if region and not pieces:
            raise ValueError(f"Input 'region' is {region!r}, which holds no region; write regions such as chr1:10-20")
        rests = [re.split(r"-|\.\.", piece)[0] for before, piece in zip(pieces, pieces[1:]) if ":" in before]
        if any(re.fullmatch("[0-9]{3}", rest) for rest in rests):
            raise ValueError(
                f"Input 'region' is {region!r}; write positions without commas or blanks, which separate the regions"
            )
        for piece in pieces:
            known = re.fullmatch(r"[^:;]+(:[0-9]+((-|\.\.)[0-9]*)?)?", piece)
            # A range alone has lost its sequence name.
            if not known or re.fullmatch(r"[0-9]*(-|\.\.)[0-9]*", piece):
                raise ValueError(
                    f"Input 'region' holds {piece!r}, which is no region; "
                    "write chr1, chr1:10, chr1:10- or chr1:10-20, separated by commas"
                )
        return pieces
