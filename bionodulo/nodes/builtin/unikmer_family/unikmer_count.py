"""``unikmer count``: Generate k-mers (sketch) from FASTA/Q sequences.

Generated from the tool's own --help output in the pinned unikmer 0.20.0 image.
Help page SHA-256: cdd6ec75fd64b367c61e9182e9f1ff1b82cd6c97a13aa37cb724222c664a6b3c

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal

from .adapter import UnikmerBase


class UnikmerCountNode(UnikmerBase):
    """Generate k-mers (sketch) from FASTA/Q sequences"""

    NODE_ID = 'unikmer_count'
    DISPLAY_NAME = 'unikmer count'
    SUBCOMMAND = 'count'
    DESCRIPTION = 'Generate k-mers (sketch) from FASTA/Q sequences'
    SEARCH_ALIASES = ['unikmer', 'count']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('unikmer_count.unik',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '0.20.0-unik'
    INPUT_RULES = (('only_one', 'unique', 'repeated'), ('only_one', 'linear', 'sort'), ('only_one', 'taxid', 'parse_taxid'), ('only_one', 'minimizer_w', 'syncmer_s'), ('needs', 'parse_taxid', 'parse_taxid_regexp'))
    DOCUMENTATION_URL = 'https://bioinf.shenwei.me/unikmer/'
    REQUIRED_EXECUTABLES = ['unikmer']
    REQUIRED_CONDA_PACKAGES = ['unikmer']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'Input FASTA/FASTQ file'}),
                "kmer_len": ('INT', {'description': 'k-mer length', 'min': 1, 'max': 64}),
            },
            "optional": {
                "canonical": ('BOOLEAN', {'description': 'only keep the canonical k-mers', 'default': False}),
                "circular": ('BOOLEAN', {'description': 'circular genome', 'default': False}),
                "hash": ('BOOLEAN', {'description': 'save hash of k-mer, automatically on for k>32. This flag overides global flag -c/--compact', 'default': False}),
                "linear": ('BOOLEAN', {'description': 'output k-mers in linear order, duplicate k-mers are not removed', 'default': False}),
                "minimizer_w": ('INT', {'description': 'minimizer window size'}),
                "more_verbose": ('BOOLEAN', {'description': 'print extra verbose information', 'default': False}),
                "parse_taxid": ('BOOLEAN', {'description': 'parse taxid from FASTA/Q header. Needs parse_taxid_regexp and, unless linear is on, the taxonomy of data_dir.', 'default': False}),
                "parse_taxid_regexp": ('STRING', {'description': 'regular expression for passing taxid. The TaxId stands in round brackets, such as taxid=(\\d+).', 'default': ''}),
                "repeated": ('BOOLEAN', {'description': 'only count duplicate k-mers, for removing singleton in FASTQ. Ignored with linear.', 'default': False}),
                "scale": ('INT', {'description': 'scale/down-sample factor', 'default': 1}),
                "seq_name_filter": ('STRING', {'description': 'list of regular expressions for filtering out sequences by header/name, case ignored.', 'default': ''}),
                "sort": ('BOOLEAN', {'description': 'sort k-mers, this significantly reduce file size for k<=25. This flag overides global flag -c/--compact', 'default': False}),
                "syncmer_s": ('INT', {'description': 'closed syncmer length'}),
                "taxid": ('STRING', {'description': 'global taxid', 'default': ''}),
                "unique": ('BOOLEAN', {'description': 'only count unique k-mers, which are not duplicate. Ignored with linear.', 'default': False}),
                "data_dir": ('DIRECTORY', {'description': 'Folder with nodes.dmp and merged.dmp of the NCBI taxonomy, for k-mers with TaxIds. Without it the tool looks in ~/.unikmer or the folder UNIKMER_DB names'}),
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
        if inputs.get("parse_taxid") and ")" not in str(inputs["parse_taxid_regexp"]).partition("(")[2][1:]:
            return (
                f"Input 'parse_taxid_regexp' is {inputs['parse_taxid_regexp']}; put the part that matches the TaxId "
                "in round brackets"
            )
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['unikmer', cls.SUBCOMMAND]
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
        command.extend(['--out-prefix', "-"])
        command.append(str(inputs.get('input', "")))
        return command
