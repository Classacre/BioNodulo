"""EMBOSS aaindexextract: Split an AAINDEX database into one file per index, returned in the folder 'indices'.

Generated from the suite's own ACD definition for aaindexextract in the pinned
emboss==6.6.0 image. ACD SHA-256: ee6ae787dd421079a39d04b2cdcb654ff6048ca6f062d1ff58cbabdf790ff4f3

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossAaindexextractNode(EmbossBase):
    """Split an AAINDEX database into one file per index, returned in the folder 'indices'"""

    NODE_ID = 'emboss_aaindexextract'
    DISPLAY_NAME = 'EMBOSS aaindexextract'
    CATEGORY = "emboss"
    DESCRIPTION = "Split an AAINDEX database into one file per index, returned in the folder 'indices'"
    SEARCH_ALIASES = ["emboss", 'aaindexextract']
    RETURN_TYPES = ('FILE', 'DIRECTORY')
    RETURN_NAMES = ('stdout', 'indices')
    OUTPUT_FILENAMES = ('stdout.txt', 'AAINDEX')
    STDOUT_OUTPUT_INDEX = 0
    REQUIRED_EXECUTABLES = ['aaindexextract']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-folder'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/aaindexextract.html"
    PATH_INPUTS = ('infile',)
    REQUIRED_PATH_INPUTS = ('infile',)
    OUTPUT_FOLDERS = ('AAINDEX',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/aaindexextract',
        "topics": [{'uri': 'http://edamontology.org/topic_0154', 'label': 'Small molecules'}, {'uri': 'http://edamontology.org/topic_0091', 'label': 'Data handling'}],
        "operations": [{'uri': 'http://edamontology.org/operation_1812', 'label': 'Data loading'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'infile': ("FILE", {"description": 'AAINDEX database file'}),
            },
            "optional": {

            },
            "hidden": {"output": ("STRING", {})},
        }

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
        command = ['aaindexextract']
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
        declared: list[str] = [] if True else list(['stdout'])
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
        command = ["sh", "-c", cls.INTO_DATA_FOLDER, "sh", str(output_dir), "AAINDEX", *command]
        return command
