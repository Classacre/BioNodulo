"""EMBOSS dan: Calculate nucleic acid melting temperature.

Generated from the suite's own ACD definition for dan in the pinned
emboss==6.6.0 image. ACD SHA-256: 89aa650647092c15b0b28cf1e959a718bd7e4a0467d87a2f483f7a82502d26d5

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossDanNode(EmbossBase):
    """Calculate nucleic acid melting temperature"""

    NODE_ID = 'emboss_dan'
    DISPLAY_NAME = 'EMBOSS dan'
    CATEGORY = "emboss"
    DESCRIPTION = 'Calculate nucleic acid melting temperature'
    SEARCH_ALIASES = ["emboss", 'dan']
    RETURN_TYPES = ('FILE', 'FILE', 'DIRECTORY')
    RETURN_NAMES = ('outfile', 'graph', 'graph_pages')
    OUTPUT_FILENAMES = ('outfile.txt', 'graph.1.png', 'graph_pages')
    REQUIRED_EXECUTABLES = ['dan']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-graph'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/dan.html"
    PATH_INPUTS = ('sequence',)
    REQUIRED_PATH_INPUTS = ('sequence',)
    OUTPUT_FOLDERS = ('graph_pages',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/dan',
        "topics": [{'uri': 'http://edamontology.org/topic_0094', 'label': 'Nucleic acid thermodynamics'}, {'uri': 'http://edamontology.org/topic_0157', 'label': 'Sequence composition analysis'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0455', 'label': 'Nucleic acid thermodynamic property calculation'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "windowsize": ('INT', {'min': 1, 'max': 100, 'default': 20, 'description': 'Enter window size'}),
                "shiftincrement": ('INT', {'min': 1, 'default': 1, 'description': 'Enter shift increment'}),
                "dnaconc": ('FLOAT', {'default': 50.0, 'description': 'Enter DNA concentration (nM)'}),
                "saltconc": ('FLOAT', {'default': 50.0, 'description': 'Enter salt concentration (mM)'}),
                "product": ('STRING', {'options': ['Y', 'N'], 'description': 'Y uses formamide, mismatch and prodlen in the calculation'}),
                "formamide": ('FLOAT', {'default': 0.0, 'description': 'Enter percentage of formamide. Used only when product is Y'}),
                "mismatch": ('FLOAT', {'default': 0.0, 'description': 'Enter percent mismatch. Used only when product is Y'}),
                "prodlen": ('INT', {'description': 'Enter the product length. Used only when product is Y'}),
                "thermo": ('STRING', {'options': ['Y', 'N'], 'description': 'Y adds DeltaG, DeltaH and DeltaS, taken at the temperature below, to the table'}),
                "temperature": ('FLOAT', {'default': 25.0, 'description': 'Enter temperature. Used only when thermo is Y'}),
                "rna": ('BOOLEAN', {'description': 'Use RNA data values'}),
                "plot": ('STRING', {'options': ['Y', 'N'], 'description': 'Produce a plot'}),
                "mintemp": ('FLOAT', {'default': 55.0, 'description': 'Enter minimum temperature. Changes the plot only'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def REQUIRED_OUTPUT_PATHS(cls, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
        """The files that must be there. One the settings may leave out, such as a plot, is not."""
        return [path for path in outputs if path.name not in ('graph.1.png', 'graph_pages')]

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Put a prepared data file where the program looks, and make the folder it writes into."""
        folder = cls.output_dir(inputs)
        for name in cls.OUTPUT_FOLDERS:
            (folder / name).mkdir(parents=True, exist_ok=True)

    @classmethod
    def VERIFY_OUTPUTS(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Put every page the program drew into ``graph_pages``."""
        folder = next(path for path in outputs if path.name == "graph_pages")
        for page in folder.parent.glob("graph.*.png"):
            folder.mkdir(exist_ok=True)
            (folder / page.name).write_bytes(page.read_bytes())

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['dan']
        for name in cls.PATH_INPUTS:
            value = inputs.get(name)
            if value in (None, ""):
                continue
            text = str(value)
            command.extend([f"-{name}", text])
        output_dir = cls.output_dir(inputs)
        graph_flag = 'graph'
        # A stdout-only program has no output qualifier at all; its planned file
        # is filled by the executor's stdout capture instead.
        declared: list[str] = [] if False else list(['outfile', 'graph'])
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
        return command
