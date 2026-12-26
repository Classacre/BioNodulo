"""``taxonkit lca``: Compute lowest common ancestor (LCA) for TaxIds.

Generated from the tool's own --help output in the pinned taxonkit v0.20.0 image.
Help page SHA-256: c46ae66d492a136ddc7a8fa50d18fc2bf8d19525b27ab49ab602481a6bb03bd2

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import TaxonkitBase


class TaxonkitLcaNode(TaxonkitBase):
    """Compute lowest common ancestor (LCA) for TaxIds"""

    NODE_ID = 'taxonkit_lca'
    DISPLAY_NAME = 'taxonkit lca'
    SUBCOMMAND = 'lca'
    DESCRIPTION = 'Compute lowest common ancestor (LCA) for TaxIds'
    SEARCH_ALIASES = ['taxonkit', 'lca']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('taxonkit_lca.out',)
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
                "buffer_size": ('STRING', {'description': 'size of line buffer, supported unit: K, M, G. You need to increase the value when "bufio.Scanner: token too long" error occured', 'default': '1M'}),
                "keep_invalid": ('BOOLEAN', {'description': 'print the query even if no single valid taxid left', 'default': False}),
                "separater": ('STRING', {'description': 'separater for TaxIds. This flag is same to --separator.', 'default': ' '}),
                "separator": ('STRING', {'description': 'separator for TaxIds', 'default': ' '}),
                "skip_deleted": ('BOOLEAN', {'description': 'skip deleted TaxIds and compute with left ones', 'default': False}),
                "skip_unfound": ('BOOLEAN', {'description': 'skip unfound TaxIds and compute with left ones', 'default': False}),
                "taxids_field": ('INT', {'description': 'column of the taxids, counted from 1. Columns stand between tabs', 'default': 1}),
                "data_dir": ('STRING', {'description': 'folder with nodes.dmp, names.dmp, merged.dmp and delnodes.dmp of the NCBI taxonomy. Needed unless the machine has them in ~/.taxonkit or TAXONKIT_DB names their folder. Give the full path of the folder.'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        output_dir = Path(str(inputs.get("output", inputs.get("output_dir", "."))))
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
        command.extend(['--out-file', str(output_dir / cls.OUTPUT_FILENAMES[0])])
        command.append(str(inputs.get('input', "")))
        return command

    COLUMN_INPUTS = ("taxids_field",)
