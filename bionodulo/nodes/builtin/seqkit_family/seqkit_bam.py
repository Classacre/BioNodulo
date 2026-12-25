"""``seqkit bam``: monitoring and online histograms of BAM record features; the result is what seqk.

Generated from the tool's own --help output in the pinned seqkit v2.13.0 image.
Help page SHA-256: cb7ad6e862216244635e3e88057c4e00bcd12c63fd0527bbf6b90b99cd59e5b8

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bionodulo.core.paths import step_path_refusal
from bionodulo.nodes.builtin._generated_inputs import ExtraFiles

from .adapter import SeqkitBase


class SeqkitBamNode(ExtraFiles, SeqkitBase):
    """monitoring and online histograms of BAM record features; the result is what seqkit prints, BAM with pass or tool, or a folder of BAM files with bundle"""

    NODE_ID = 'seqkit_bam'
    DISPLAY_NAME = 'seqkit bam'
    SUBCOMMAND = 'bam'
    DESCRIPTION = 'monitoring and online histograms of BAM record features; the result is what seqkit prints, BAM with pass or tool, or a folder of BAM files with bundle'
    SEARCH_ALIASES = ['seqkit', 'bam']
    RETURN_TYPES = ("FILE", "FILE", "FILE")
    RETURN_NAMES = ("output", "count", "img")
    OUTPUT_FILENAMES = ('seqkit_bam.out', 'seqkit_bam.count', 'seqkit_bam.img')
    CACHE_VERSION = '2.13.0-results'
    EXTRA_FILES = ('count', 'img')
    DOCUMENTATION_URL = 'https://bioinf.shenwei.me/seqkit/'
    REQUIRED_EXECUTABLES = ['seqkit']
    REQUIRED_CONDA_PACKAGES = ['seqkit']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ("FILE", {"description": 'Input BAM file'}),

            },
            "optional": {
                "bins": ('INT', {'description': 'number of histogram bins', 'default': -1}),
                "bundle": ('INT', {'description': 'partition BAM file into loci (-1) or bundles with this minimum size'}),
                "count": ('STRING', {'description': 'count reads per reference and save to this file', 'default': ''}),
                "delay": ('INT', {'description': 'sleep this many seconds after plotting', 'default': 1}),
                "dump": ('BOOLEAN', {'description': 'print histogram data to stderr instead of plotting', 'default': False}),
                "exclude_ids": ('STRING', {'description': 'exclude records with IDs contained in this file. Give the full path of the file.', 'default': ''}),
                "exec_after": ('STRING', {'description': 'execute command after reporting', 'default': ''}),
                "exec_before": ('STRING', {'description': 'execute command before reporting', 'default': ''}),
                "field": ('STRING', {'description': 'target fields', 'default': ''}),
                "grep_ids": ('STRING', {'description': 'only keep records with IDs contained in this file. Give the full path of the file.', 'default': ''}),
                "idx_count": ('BOOLEAN', {'description': 'fast read per reference counting based on the BAM index', 'default': False}),
                "idx_stat": ('BOOLEAN', {'description': 'fast statistics based on the BAM index', 'default': False}),
                "img": ('STRING', {'description': 'save histogram to this PDF/image file', 'default': ''}),
                "list_fields": ('BOOLEAN', {'description': 'list all available BAM record features', 'default': False}),
                "log": ('BOOLEAN', {'description': 'log10(x+1) transform numeric values', 'default': False}),
                "map_qual": ('INT', {'description': 'minimum mapping quality'}),
                "pass": ('BOOLEAN', {'description': 'passthrough mode (forward filtered BAM to output)', 'default': False}),
                "pretty": ('BOOLEAN', {'description': 'pretty print certain TSV outputs', 'default': False}),
                "prim_only": ('BOOLEAN', {'description': 'filter out non-primary alignment records', 'default': False}),
                "print_freq": ('INT', {'description': 'print/report after this many records (-1 for print after EOF)', 'default': -1}),
                "quiet_mode": ('BOOLEAN', {'description': 'supress all plotting to stderr', 'default': False}),
                "range_max": ('FLOAT', {'description': 'discard record with field (-f) value greater than this flag. 0, the shown default, sets no limit.', 'default': 0.0}),
                "range_min": ('FLOAT', {'description': 'discard record with field (-f) value less than this flag. 0, the shown default, sets no limit.', 'default': 0.0}),
                "reset": ('BOOLEAN', {'description': 'reset histogram after every report', 'default': False}),
                "silent_mode": ('BOOLEAN', {'description': 'supress TSV output to stderr', 'default': False}),
                "stat": ('BOOLEAN', {'description': 'print BAM satistics of the input files', 'default': False}),
                "tool": ('STRING', {'description': 'invoke toolbox in YAML format (see documentation). AlnContext reads its Ref file through the index <Ref>.seqkit.fai, which it leaves beside that file and uses again: delete the index after the file has changed.', 'default': ''}),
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
        for name in ('count', 'img'):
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
        command = ['seqkit', cls.SUBCOMMAND]
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('sequence', 'count', 'img'):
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
        if inputs.get('count'):
            command.extend(['--count', str(output_dir / str(inputs['count']))])
        if inputs.get('img'):
            command.extend(['--img', str(output_dir / str(inputs['img']))])
        command.extend(['-o', str(output_dir / cls.OUTPUT_FILENAMES[0])])
        path = command[-1]
        tool = "".join(character for character in str(inputs.get("tool") or "") if character not in " \t\n\"'")
        if any(inputs.get(name) for name in ("idx_stat", "stat", "idx_count")):
            stream = "stderr"
        elif tool:
            # With Sink the toolbox writes no BAM, and help only lists the tools: both report on stderr.
            stream = "stderr" if tool == "help" or "sink:true" in tool.lower() else "stdout"
        elif inputs.get("bundle"):
            stream = "-o"
        elif inputs.get("list_fields"):
            stream = "stdout"
        else:
            stream = "-o" if inputs.get("pass") else "stderr"
        if stream == "stdout":
            command[-2:] = [">", path]
        elif stream == "stderr":
            # tee keeps the text in the step's log, so that a failure still says why.
            from shlex import quote

            command[-2:] = ["2>", f">(tee {quote(path)} >&2)"]
        command.append(str(inputs.get('sequence', "")))
        return command

    SHELL = True
    FILES_IN_TEXT = {"tool": "words"}
