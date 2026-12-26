"""``seqkit watch``: monitoring and online histograms of sequence features.

Generated from the tool's own --help output in the pinned seqkit v2.13.0 image.
Help page SHA-256: ef3d5a6d0af57ccc3edbe0eb63632322d2a9da74e6b70b1786e3d2622fd2a8f0

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bionodulo.core.paths import step_path_refusal
from bionodulo.nodes.builtin._generated_inputs import ExtraFiles

from .adapter import SeqkitBase


class SeqkitWatchNode(ExtraFiles, SeqkitBase):
    """monitoring and online histograms of sequence features"""

    NODE_ID = 'seqkit_watch'
    DISPLAY_NAME = 'seqkit watch'
    SUBCOMMAND = 'watch'
    DESCRIPTION = 'monitoring and online histograms of sequence features'
    SEARCH_ALIASES = ['seqkit', 'watch']
    RETURN_TYPES = ("FILE", "FILE", "FILE")
    RETURN_NAMES = ("output", "img", "records")
    OUTPUT_FILENAMES = ('seqkit_watch.out', 'seqkit_watch.img', 'seqkit_watch.records.out')
    STDOUT_OUTPUT_INDEX = 2
    STDERR_OUTPUT_INDEX = 0
    CACHE_VERSION = '2.13.0-histogram'
    EXTRA_FILES = ('img',)
    DOCUMENTATION_URL = 'https://bioinf.shenwei.me/seqkit/'
    REQUIRED_EXECUTABLES = ['seqkit']
    REQUIRED_CONDA_PACKAGES = ['seqkit']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ("FILE", {"description": 'Input FASTA/FASTQ file'}),

            },
            "optional": {
                "bins": ('INT', {'description': 'number of histogram bins', 'default': -1}),
                "delay": ('INT', {'description': 'sleep this many seconds after online plotting', 'default': 1}),
                "dump": ('BOOLEAN', {'description': 'return the numbers of the histogram instead of a drawing', 'default': False}),
                "fields": ('STRING', {'description': 'field to plot: ReadLen, MeanQual, GC or GCSkew. Of a list only the first is used', 'default': 'ReadLen'}),
                "img": ('STRING', {'description': "save the histogram to this PDF or image file, returned as the output 'img'", 'default': ''}),
                "list_fields": ('BOOLEAN', {'description': "only list the available fields, as the output 'records'", 'default': False}),
                "log": ('BOOLEAN', {'description': 'log10(x+1) transform numeric values', 'default': False}),
                "pass": ('BOOLEAN', {'description': "also return the input records, as the output 'records'", 'default': False}),
                "print_freq": ('INT', {'description': 'print/report after this many records (-1 for print after EOF)', 'default': -1}),
                "qual_ascii_base": ('INT', {'description': 'What the quality letters count from: 33 for Sanger and Illumina 1.8 and later, 64 for Illumina 1.3 to 1.7. FastQC names the encoding of a file; a wrong one shifts every quality value', 'default': 33}),
                "quiet_mode": ('BOOLEAN', {'description': 'supress all plotting to stderr', 'default': False}),
                "reset": ('BOOLEAN', {'description': 'reset histogram after every report', 'default': False}),
                "validate_seq": ('BOOLEAN', {'description': 'validate bases according to the alphabet', 'default': False}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        # The help says seqkit writes a file or folder here: a name inside the step's
        # own folder, never the folder itself.
        for name in ('img',):
            value = inputs.get(name)
            if value in (None, ""):
                continue
            refusal = step_path_refusal(name, str(value))
            if refusal is not None:
                return refusal
        if inputs.get("print_freq") == 0:
            return "Input 'print_freq' is 0; use -1 for one report at the end, or 1 or more"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        output_dir = Path(str(inputs.get("output", inputs.get("output_dir", "."))))
        command = ['seqkit', cls.SUBCOMMAND]
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('sequence', 'img'):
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
        command.extend(['--quiet'])
        if inputs.get('img'):
            command.extend(['--img', str(output_dir / str(inputs['img']))])
        command.append(str(inputs.get('sequence', "")))
        return command
