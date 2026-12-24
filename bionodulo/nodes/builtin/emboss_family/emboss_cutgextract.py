"""EMBOSS cutgextract: Extract codon usage tables from CUTG, returned in 'tables'; 'outfile' is the log.

Generated from the suite's own ACD definition for cutgextract in the pinned
emboss==6.6.0 image. ACD SHA-256: 4df2ec03cd4d3c88980edbaa77c1ce69c2905f5f9dc9962ca90040d8e0a6ffb4

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossCutgextractNode(EmbossBase):
    """Extract codon usage tables from CUTG, returned in 'tables'; 'outfile' is the log"""

    NODE_ID = 'emboss_cutgextract'
    DISPLAY_NAME = 'EMBOSS cutgextract'
    CATEGORY = "emboss"
    DESCRIPTION = "Extract codon usage tables from CUTG, returned in 'tables'; 'outfile' is the log"
    SEARCH_ALIASES = ["emboss", 'cutgextract']
    RETURN_TYPES = ('FILE', 'DIRECTORY')
    RETURN_NAMES = ('outfile', 'tables')
    OUTPUT_FILENAMES = ('outfile.out', 'CODONS')
    REQUIRED_EXECUTABLES = ['cutgextract']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-tables'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/cutgextract.html"
    PATH_INPUTS = ('directory',)
    REQUIRED_PATH_INPUTS = ('directory',)
    OUTPUT_FOLDERS = ('CODONS',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/cutgextract',
        "topics": [{'uri': 'http://edamontology.org/topic_0107', 'label': 'Codon usage analysis'}, {'uri': 'http://edamontology.org/topic_0091', 'label': 'Data handling'}],
        "operations": [{'uri': 'http://edamontology.org/operation_1812', 'label': 'Data loading'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'directory': ("FILE", {"description": 'Full path of the folder that holds the CUTG *.codon files (a folder, not a file)'}),
            },
            "optional": {
                "release": ('STRING', {'description': 'CUTG release'}),
                "wildspec": ('STRING', {'default': '*.codon', 'description': 'Type of codon file'}),
                "species": ('STRING', {'default': '*', 'description': 'Species wildcard'}),
                "allrecords": ('BOOLEAN', {'default': False, 'description': 'Include all records, including those with warnings'}),
                "filename": ('STRING', {'description': 'Single output filename'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        import os
        directory = str(inputs.get("directory") or "")
        if os.path.isfile(directory):
            return f"directory: {directory} is a file; give the folder that holds the *.codon files"
        return super().VALIDATE_INPUTS(inputs)

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Put a prepared data file where the program looks, and make the folder it writes into."""
        folder = cls.output_dir(inputs)
        for name in cls.OUTPUT_FOLDERS:
            (folder / name).mkdir(parents=True, exist_ok=True)

    # The conda package starts this program through a script that sets EMBOSS_DATA to its
    # own folder, so the program behind the script (_name) is started when it is there.
    INTO_DATA_FOLDER = (
        'data=$1; folder=$2; program=$3; shift 3; mkdir -p "$data/$folder" || exit 1; '
        'real=$(command -v "_$program"); '
        'if [ -n "$real" ]; then export EMBOSS_ACDROOT="$(dirname "$real")/../share/EMBOSS/acd/"; '
        'program=$real; fi; '
        'EMBOSS_DATA="$data/" exec "$program" "$@"'
    )

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['cutgextract']
        for name in cls.PATH_INPUTS:
            value = inputs.get(name)
            if value in (None, ""):
                continue
            text = str(value)
            command.extend([f"-{name}", text])
        output_dir = cls.output_dir(inputs)
        graph_flag = None
        # A stdout-only program has no output qualifier at all; its planned file
        # is filled by the executor's stdout capture instead.
        declared: list[str] = [] if False else list(['outfile'])
        for index, flag in enumerate(declared):
            if flag == graph_flag:
                command.extend([f"-{flag}", "png", "-goutfile", str(output_dir / flag)])
            else:
                command.extend([f"-{flag}", str(output_dir / cls.OUTPUT_FILENAMES[index])])
        # Request the plot even when it is not a required output, so EMBOSS does
        # not fall back to an interactive device and hang.
        if graph_flag and graph_flag not in declared:
            command.extend([f"-{graph_flag}", "png", "-goutfile", str(output_dir / graph_flag)])
        # Required scalar parameters must be rendered too. Emitting only the
        # optional ones silently dropped inputs like fuzznuc's ``-pattern`` and
        # made the tool fail with "Bad value for '-pattern'".
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in cls.PATH_INPUTS:
                    continue
                value = inputs.get(name)
                if value in (None, ""):
                    continue
                declared = spec[0] if isinstance(spec, (list, tuple)) else spec
                if declared == "FILE":
                    continue
                default = spec[1].get("default") if isinstance(spec, tuple) and len(spec) > 1 else None
                if declared == "BOOLEAN":
                    command.extend([f"-{name}", "Y" if value else "N"])
                    continue
                if value == default:
                    continue
                command.extend([f"-{name}", str(value)])
        # EMBOSS prompts for confirmation on some programs; -auto makes it
        # non-interactive, which is required in a batch runner.
        command.append("-auto")
        command = ["sh", "-c", cls.INTO_DATA_FOLDER, "sh", str(output_dir), "CODONS", *command]
        return command
