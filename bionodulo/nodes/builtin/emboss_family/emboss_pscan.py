"""EMBOSS pscan: Scan protein sequence(s) with fingerprints from the PRINTS database.

Generated from the suite's own ACD definition for pscan in the pinned
emboss==6.6.0 image. ACD SHA-256: 530360e592dd7d5b6bcfe0f1b05a53afc55aba9ef8bf168437a55885b25b5124

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossPscanNode(EmbossBase):
    """Scan protein sequence(s) with fingerprints from the PRINTS database"""

    NODE_ID = 'emboss_pscan'
    DISPLAY_NAME = 'EMBOSS pscan'
    CATEGORY = "emboss"
    DESCRIPTION = 'Scan protein sequence(s) with fingerprints from the PRINTS database'
    SEARCH_ALIASES = ["emboss", 'pscan']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('outfile',)
    OUTPUT_FILENAMES = ('outfile.out',)
    REQUIRED_EXECUTABLES = ['pscan']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/pscan.html"
    PATH_INPUTS = ('sequence',)
    REQUIRED_PATH_INPUTS = ('sequence', 'prints')
    DATA_FILES = {'prints': 'PRINTS/prints.mat'}
    RUN_IN_NODE_OUTPUT_DIR = True
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/pscan',
        "topics": [{'uri': 'http://edamontology.org/topic_0158', 'label': 'Sequence motifs'}],
        "operations": [{'uri': 'http://edamontology.org/operation_3087', 'label': 'Protein site detection'}, {'uri': 'http://edamontology.org/operation_0347', 'label': 'Sequence database search (by motif or pattern)'}, {'uri': 'http://edamontology.org/operation_0340', 'label': 'Protein secondary database search'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
                'prints': ('FILE', {"description": 'Fingerprint file prints.mat, made by EMBOSS printsextract'}),
            },
            "optional": {
                "emin": ('INT', {'min': 1, 'max': 20, 'default': 2, 'description': 'Minimum number of elements per fingerprint'}),
                "emax": ('INT', {'max': 20, 'default': 20, 'description': 'Maximum number of elements per fingerprint'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Put a prepared data file where the program looks, and make the folder it writes into."""
        folder = cls.output_dir(inputs)
        for name, place in cls.DATA_FILES.items():
            given = inputs.get(name)
            if given in (None, ""):
                continue
            source = Path(str(given))
            target = folder / place
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, target, dirs_exist_ok=True)
            else:
                shutil.copy2(source, target)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['pscan']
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
                if name in ('prints',):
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
        return command
