"""EMBOSS jaspscan: Scan DNA sequences for transcription factors.

Generated from the suite's own ACD definition for jaspscan in the pinned
emboss==6.6.0 image. ACD SHA-256: 69a4356af5a90b9934290af9c61f90dcb805aae22af22709e719edac75f221f7

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossJaspscanNode(EmbossBase):
    """Scan DNA sequences for transcription factors"""

    NODE_ID = 'emboss_jaspscan'
    DISPLAY_NAME = 'EMBOSS jaspscan'
    CATEGORY = "emboss"
    DESCRIPTION = 'Scan DNA sequences for transcription factors'
    SEARCH_ALIASES = ["emboss", 'jaspscan']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('outfile',)
    OUTPUT_FILENAMES = ('outfile.txt',)
    REQUIRED_EXECUTABLES = ['jaspscan']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/jaspscan.html"
    PATH_INPUTS = ('sequence',)
    REQUIRED_PATH_INPUTS = ('sequence',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/jaspscan',
        "topics": [{'uri': 'http://edamontology.org/topic_0110', 'label': 'Transcription'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0445', 'label': 'Transcription factor binding site prediction'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "menu": ('STRING', {'options': ['C', 'F', 'P', 'N', 'O', 'S'], 'option_labels': {'C': 'Core', 'F': 'Fam', 'P': 'Phylofacts', 'N': 'CNE', 'O': 'POLII', 'S': 'SPLICE'}, 'default': 'C', 'description': 'Matrix set. Values: C = Core, F = Fam, P = Phylofacts, N = CNE, O = POLII, S = SPLICE. Take Core to look for binding sites of known transcription factors'}),
                "matrices": ('STRING', {'default': 'all', 'description': 'Comma separated matrix list'}),
                "threshold": ('FLOAT', {'default': 80.0, 'description': 'Threshold percentage'}),
                "exclude": ('STRING', {'description': 'Comma separated matrix list for exclusion'}),
                "both": ('BOOLEAN', {'default': False, 'description': 'Scan both strands'}),
                'jaspar_data': ('DIRECTORY', {"description": 'Folder of JASPAR matrices as jaspextract writes it, holding JASPAR_CORE and the other sets. The EMBOSS package brings none: left empty, the run stops unless jaspextract was run on the installation'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    # EMBOSSRC names the folder EMBOSS reads an .embossrc from: the step's own.
    ENV_VARS = {"EMBOSSRC": "."}
    RUN_IN_NODE_OUTPUT_DIR = True
    JASPAR_FOLDERS = {
        "C": "JASPAR_CORE", "F": "JASPAR_FAM", "P": "JASPAR_PHYLOFACTS",
        "N": "JASPAR_CNE", "O": "JASPAR_POLII", "S": "JASPAR_SPLICE",
    }

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Name the folder of jaspar_data as the data folder of this run."""
        settings = outputs[0].parent / ".embossrc"
        settings.unlink(missing_ok=True)
        given = str(inputs.get("jaspar_data") or "").strip()
        if not given:
            return
        folder = Path(given).expanduser().resolve()
        matrix_list = f"{cls.JASPAR_FOLDERS[str(inputs.get('menu') or 'C')]}/matrix_list.txt"
        if not (folder / matrix_list).is_file() or '"' in str(folder):
            raise ValueError(
                f"jaspar_data: {folder} holds no {matrix_list}. Give the folder jaspextract wrote the "
                "matrices into, or choose another matrix set in menu."
            )
        settings.write_text(f'set emboss_data "{folder.as_posix()}/"\n', encoding="utf-8")

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['jaspscan']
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
                if name in ('jaspar_data',):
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
