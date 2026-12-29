"""``unikmer common``: Find k-mers shared by most of the binary files.

Generated from the tool's own --help output in the pinned unikmer 0.20.0 image.
Help page SHA-256: af72d94d31fbf829b686e0eb7a9163eb12617cef5b71be4555c40cf0d57bca7e

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from bionodulo.nodes.builtin._generated_inputs import input_refusal, paths

from .adapter import UnikmerBase


class UnikmerCommonNode(UnikmerBase):
    """Find k-mers shared by most of the binary files"""

    NODE_ID = 'unikmer_common'
    DISPLAY_NAME = 'unikmer common'
    SUBCOMMAND = 'common'
    DESCRIPTION = 'Find k-mers shared by most of the binary files'
    SEARCH_ALIASES = ['unikmer', 'common']
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("output",)
    OUTPUT_FILENAMES = ('unikmer_common.unik',)
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '0.20.0-unik'
    AT_LEAST = {'input': 2}
    DOCUMENTATION_URL = 'https://bioinf.shenwei.me/unikmer/'
    REQUIRED_EXECUTABLES = ['unikmer']
    REQUIRED_CONDA_PACKAGES = ['unikmer']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "input": ('FILE', {'description': 'Input k-mer files (.unik), two or more, all sorted', 'multiple': True}),

            },
            "optional": {
                "mix_taxid": ('BOOLEAN', {'description': 'allow part of files being whithout taxids', 'default': False}),
                "number": ('INT', {'description': 'minimum number of files that share a k-mer (overides -p/--proportion)'}),
                "proportion": ('FLOAT', {'description': 'minimum proportion of files that share a k-mer', 'default': 1.0, 'max': 1}),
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
        command.extend(paths(inputs.get('input')))
        return command
