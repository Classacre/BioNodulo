"""``taxonkit create-taxdump``: Create NCBI-style taxdump files for custom taxonomy, e.g., GTDB and ICTV.

Generated from the tool's own --help output in the pinned taxonkit v0.20.0 image.
Help page SHA-256: 2ac733d9b09a8fa068afc6a3790f419cfe3090d79ef6f963bf30b6e7c4cc3ccb

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bionodulo.core.paths import step_path_refusal

from .adapter import TaxonkitBase


class TaxonkitCreateTaxdumpNode(TaxonkitBase):
    """Create NCBI-style taxdump files for custom taxonomy, e.g., GTDB and ICTV"""

    NODE_ID = 'taxonkit_create_taxdump'
    DISPLAY_NAME = 'taxonkit create-taxdump'
    SUBCOMMAND = 'create-taxdump'
    DESCRIPTION = 'Create NCBI-style taxdump files for custom taxonomy, e.g., GTDB and ICTV'
    SEARCH_ALIASES = ['taxonkit', 'create-taxdump']
    RETURN_TYPES = ("FILE", "DIRECTORY")
    RETURN_NAMES = ("output", "taxdump")
    OUTPUT_FILENAMES = ('taxdump/nodes.dmp', 'taxdump')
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
                "field_accession": ('INT', {'description': 'field index of assembly accession (genome ID), for outputting taxid.map'}),
                "field_accession_as_subspecies": ('BOOLEAN', {'description': 'treate the accession as subspecies rank', 'default': False}),
                "field_accession_re": ('STRING', {'description': 'regular expression to extract assembly accession', 'default': '^(.+)$'}),
                "force": ('BOOLEAN', {'description': 'overwrite existing output directory', 'default': False}),
                "gtdb": ('BOOLEAN', {'description': 'input files are GTDB taxonomy file', 'default': False}),
                "gtdb_re_subs": ('STRING', {'description': 'regular expression to extract assembly accession as the subspecies', 'default': '^\\w\\w_GC[AF]_(.+)\\.\\d+$'}),
                "line_chunk_size": ('INT', {'description': 'number of lines to process for each thread, and 4 threads is fast enough.', 'default': 5000}),
                "null": ('STRING', {'description': 'null value of taxa', 'default': ',NULL,NA'}),
                "old_taxdump_dir": ('STRING', {'description': 'taxdump directory of the previous version, for generating merged.dmp and delnodes.dmp', 'default': ''}),
                "out_dir": ('STRING', {'description': "name of the folder the taxonomy is written to, inside the step's own folder. Empty means taxdump", 'default': ''}),
                "rank_names": ('STRING', {'description': 'names of all ranks, leave it empty to use the (lowercase) first row of input as rank names', 'default': ''}),
                "data_dir": ('STRING', {'description': 'directory containing nodes.dmp and names.dmp. No effect: create-taxdump does not read a data directory; name the previous taxonomy in old_taxdump_dir.'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        # The help says taxonkit writes a file or folder here: a name inside the step's
        # own folder, never the folder itself.
        for name in ('out_dir',):
            value = inputs.get(name)
            if value in (None, ""):
                continue
            refusal = step_path_refusal(name, str(value))
            if refusal is not None:
                return refusal
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        output_dir = Path(str(inputs.get("output", inputs.get("output_dir", "."))))
        inputs = dict(inputs)
        # '^\\\\w\\\\w_GC[AF]_(.+)\\\\.\\\\d+$' is how the page spells the default.
        if inputs.get('gtdb_re_subs') == '^\\\\w\\\\w_GC[AF]_(.+)\\\\.\\\\d+$':
            inputs['gtdb_re_subs'] = ""
        # The page prints a list in brackets, which are not part of the value.
        listed = str(inputs.get('null') or "")
        if listed.startswith("[") and listed.endswith("]"):
            inputs['null'] = listed[1:-1]
        command = ['taxonkit', cls.SUBCOMMAND]
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'out_dir', 'data_dir'):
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
        command.extend(['--out-dir', str(output_dir / cls.OUTPUT_FILENAMES[0])])
        command[-1] = str(output_dir / str(inputs.get("out_dir") or "taxdump"))
        command.append(str(inputs.get('input', "")))
        return command

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        folder = Path(output_dir) / cls.NODE_ID / str(inputs.get("out_dir") or "taxdump")
        folder.parent.mkdir(parents=True, exist_ok=True)
        return [folder / "nodes.dmp", folder]
