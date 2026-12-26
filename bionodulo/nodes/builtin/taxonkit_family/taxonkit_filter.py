"""``taxonkit filter``: Filter TaxIds by taxonomic rank range.

Generated from the tool's own --help output in the pinned taxonkit v0.20.0 image.
Help page SHA-256: 057d6a19590024e7ab994e5cf0d95aab214efbc2d48b722f3dd04d917e0aa3cd

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import TaxonkitBase


class TaxonkitFilterNode(TaxonkitBase):
    """Filter TaxIds by taxonomic rank range"""

    NODE_ID = 'taxonkit_filter'
    DISPLAY_NAME = 'taxonkit filter'
    SUBCOMMAND = 'filter'
    DESCRIPTION = 'Filter TaxIds by taxonomic rank range'
    SEARCH_ALIASES = ['taxonkit', 'filter']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('taxonkit_filter.out',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '0.20.0-columns'
    DOCUMENTATION_URL = 'https://bioinf.shenwei.me/taxonkit/'
    REQUIRED_EXECUTABLES = ['taxonkit']
    REQUIRED_CONDA_PACKAGES = ['taxonkit']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input file: TaxId list, taxdump files, or profile, depending on the subcommand'}),

            },
            "optional": {
                "black_list": ('STRING', {'description': 'comma list of ranks to discard, e.g. no rank,clade', 'default': ''}),
                "discard_noranks": ('BOOLEAN', {'description': 'discard all ranks without order, type "taxonkit filter --help" for details', 'default': False}),
                "discard_root": ('BOOLEAN', {'description': 'discard root taxid, defined by --root-taxid', 'default': False}),
                "equal_to": ('STRING', {'description': 'output TaxIds with rank equal to some ranks, multiple values can be separated with comma "," (e.g., -E "genus,species"), or give multiple times (e.g., -E genus -E species)', 'default': ''}),
                "higher_than": ('STRING', {'description': 'output TaxIds with rank higher than a rank, exclusive with --lower-than', 'default': ''}),
                "list_order": ('BOOLEAN', {'description': 'return a list of the user-defined rank order instead of TaxIds', 'default': False}),
                "list_ranks": ('BOOLEAN', {'description': 'return a list of the ranks in the taxonomy database instead of TaxIds', 'default': False}),
                "lower_than": ('STRING', {'description': 'output TaxIds with rank lower than a rank, exclusive with --higher-than', 'default': ''}),
                "rank_file": ('STRING', {'description': 'user-defined ordered taxonomic ranks, type "taxonkit filter --help" for details', 'default': ''}),
                "root_taxid": ('STRING', {'description': 'root taxid', 'default': '1'}),
                "save_predictable_norank": ('BOOLEAN', {'description': 'do not discard some special ranks without order when using -L, where rank of the closest higher node is still lower than rank cutoff', 'default': False}),
                "taxid_field": ('INT', {'description': 'column of the taxid, counted from 1. Columns stand between tabs', 'default': 1}),
                "data_dir": ('STRING', {'description': 'folder with nodes.dmp, names.dmp, merged.dmp and delnodes.dmp of the NCBI taxonomy. Needed unless the machine has them in ~/.taxonkit or TAXONKIT_DB names their folder. Give the full path of the folder.'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        if str(inputs.get("black_list") or "").lstrip().startswith("-"):
            return "Input 'black_list' is a comma list of rank names, not options; write no rank,clade"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['taxonkit', cls.SUBCOMMAND]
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

    COLUMN_INPUTS = ("taxid_field",)
    READS_NO_ROWS = ("list_order", "list_ranks")
