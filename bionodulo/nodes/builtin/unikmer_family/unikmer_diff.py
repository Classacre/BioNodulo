"""``unikmer diff``: Set difference of k-mers in multiple binary files.

Generated from the tool's own --help output in the pinned unikmer 0.20.0 image.
Help page SHA-256: c51f8b8e075becf61e7e7d6abe99c18629fa95d03fe155587506dde14cb3bccd

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal, paths

from .adapter import UnikmerBase


class UnikmerDiffNode(UnikmerBase):
    """Set difference of k-mers in multiple binary files"""

    NODE_ID = 'unikmer_diff'
    DISPLAY_NAME = 'unikmer diff'
    SUBCOMMAND = 'diff'
    DESCRIPTION = 'Set difference of k-mers in multiple binary files'
    SEARCH_ALIASES = ['unikmer', 'diff']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('unikmer_diff.unik',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '0.20.0-unik'
    AT_LEAST = {'subtract': 1}
    DOCUMENTATION_URL = 'https://bioinf.shenwei.me/unikmer/'
    REQUIRED_EXECUTABLES = ['unikmer']
    REQUIRED_CONDA_PACKAGES = ['unikmer']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'input': ("FILE", {"description": 'K-mer file (.unik) to subtract from, sorted'}),
                "subtract": ('FILE', {'description': 'K-mer files (.unik) whose k-mers are taken out of the input', 'multiple': True}),

            },
            "optional": {
                "compare_taxid": ('BOOLEAN', {'description': 'take taxid into consideration. type unikmer "diff -h" for detail', 'default': False}),
                "sort": ('BOOLEAN', {'description': 'sort k-mers, this significantly reduce file size for k<=25. This flag overides global flag -c/--compact', 'default': False}),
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
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['unikmer', cls.SUBCOMMAND]
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'subtract'):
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
        command.extend(paths(inputs.get('subtract')))
        return command
