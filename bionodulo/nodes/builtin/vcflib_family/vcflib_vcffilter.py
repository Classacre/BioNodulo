"""``vcffilter ``: vcflib filter the specified vcf file using the set of filters.

Generated from the tool's own --help output in the pinned vcffilter 1.0.15 image.
Help page SHA-256: 8296f64422f64e634cb20b8721a1b5b09d6fd55652842bf333efaa435fbe64fb

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import VcflibBase


class VcflibVcffilterNode(VcflibBase):
    """vcflib filter the specified vcf file using the set of filters"""

    NODE_ID = 'vcflib_vcffilter'
    DISPLAY_NAME = 'vcffilter'
    DESCRIPTION = 'vcflib filter the specified vcf file using the set of filters'
    SEARCH_ALIASES = ['vcffilter']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('vcflib_vcffilter.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.0.15-samples'
    FLAG_TOKENS = {'info_filter_2': '--info-filter'}
    INPUT_RULES = (('any_of', 'info_filter', 'genotype_filter'), ('needs', 'keep_info', 'genotype_filter'), ('only_one', 'filter_sites', 'genotype_filter'), ('only_one', 'filter_sites', 'tag_pass'), ('only_one', 'filter_sites', 'tag_fail'), ('only_one', 'filter_sites', 'allele_tag'), ('needs', 'info_filter_2', 'info_filter'), ('needs', 'invert', 'info_filter'), ('needs', 'tag_pass', 'info_filter'), ('needs', 'tag_fail', 'info_filter'), ('needs', 'allele_tag', 'info_filter'))
    DOCUMENTATION_URL = 'https://github.com/vcflib/vcflib'
    REQUIRED_EXECUTABLES = ['vcffilter']
    REQUIRED_CONDA_PACKAGES = ['vcflib']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input VCF file (or the positional file the tool expects)'}),

            },
            "optional": {
                "info_filter": ('STRING', {'description': 'a filter on the INFO fields of records, such as DP > 10; removes alleles that do not pass. This or genotype_filter is needed', 'default': ''}),
                "genotype_filter": ('STRING', {'description': 'a filter on the genotype fields of records, such as GT = 1|1', 'default': ''}),
                "keep_info": ('BOOLEAN', {'description': 'with genotype_filter: keeps variant info, but removes the genotype', 'default': False}),
                "filter_sites": ('BOOLEAN', {'description': 'filter entire records, not just alleles. Not with a tag or genotype_filter: the tool then writes the records without their samples.', 'default': False}),
                "tag_pass": ('STRING', {'description': 'tag vcf records as positively filtered with this tag, print all records. Works with info_filter.', 'default': ''}),
                "tag_fail": ('STRING', {'description': 'tag vcf records as negatively filtered with this tag, print all records. Works with info_filter and needs tag_pass or allele_tag.', 'default': ''}),
                "append_filter": ('BOOLEAN', {'description': "append the existing filter tag, don't just replace it", 'default': False}),
                "allele_tag": ('STRING', {'description': 'write the result of each allele into this INFO field instead of the FILTER column: the text of tag_pass (PASS when that is empty) or of tag_fail. Works with info_filter', 'default': ''}),
                "invert": ('BOOLEAN', {'description': 'inverts the filter, e.g. grep -v. Applies to the INFO filters only.', 'default': False}),
                "or": ('BOOLEAN', {'description': 'a record needs to pass only one of info_filter and info_filter_2, not both. Does not apply to genotype_filter', 'default': False}),
                "region": ('STRING', {'description': 'specify a region on which to target the filtering, requires a BGZF compressed file which has been indexed with tabix.  any number of regions may be specified.', 'default': ''}),
                "info_filter_2": ('STRING', {'description': 'a second filter on the INFO fields; both must pass, or one of them with or', 'default': ''}),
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
        if inputs.get("tag_fail") and not (inputs.get("tag_pass") or inputs.get("allele_tag")):
            return "Input 'tag_fail' works only together with 'tag_pass' or 'allele_tag'; set one of them too or leave 'tag_fail' out"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['vcffilter']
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

    FILES_BESIDE = {"input": (".tbi",)}
