"""EMBOSS abiview: Display the trace in an ABI sequencer file.

Generated from the suite's own ACD definition for abiview in the pinned
emboss==6.6.0 image. ACD SHA-256: 0f27251ecd78121e7a5c3a2cfa3a4acce4c2e6b9b692a1ff1419cea44097c32e

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossAbiviewNode(EmbossBase):
    """Display the trace in an ABI sequencer file"""

    NODE_ID = 'emboss_abiview'
    DISPLAY_NAME = 'EMBOSS abiview'
    CATEGORY = "emboss"
    DESCRIPTION = 'Display the trace in an ABI sequencer file'
    SEARCH_ALIASES = ["emboss", 'abiview']
    RETURN_TYPES = ('FILE', 'FILE', 'DIRECTORY')
    RETURN_NAMES = ('outseq', 'graph', 'graph_pages')
    OUTPUT_FILENAMES = ('outseq.out', 'graph.1.png', 'graph_pages')
    REQUIRED_EXECUTABLES = ['abiview']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-graph'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/abiview.html"
    PATH_INPUTS = ('infile',)
    REQUIRED_PATH_INPUTS = ('infile',)
    OUTPUT_FOLDERS = ('graph_pages',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/abiview',
        "topics": [{'uri': 'http://edamontology.org/topic_0092', 'label': 'Data visualisation'}, {'uri': 'http://edamontology.org/topic_0090', 'label': 'Data search and retrieval'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0337', 'label': 'Plotting and rendering'}, {'uri': 'http://edamontology.org/operation_0564', 'label': 'Sequence rendering'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'infile': ("FILE", {"description": 'ABI sequencing trace file'}),
            },
            "optional": {
                "startbase": ('INT', {'min': 0, 'default': 0, 'description': 'First base to report or display. Changes the plot only; the sequence output always starts at the first base'}),
                "endbase": ('INT', {'default': 0, 'description': 'Last base to report or display'}),
                "separate": ('BOOLEAN', {'default': False, 'description': 'Separate the trace graphs for the 4 bases. Changes the plot only'}),
                "yticks": ('BOOLEAN', {'default': False, 'description': 'Display y-axis ticks. Changes the plot only'}),
                "sequence": ('BOOLEAN', {'default': True, 'description': 'Display the sequence on the graph. Changes the plot only'}),
                "window": ('INT', {'default': 40, 'description': 'Number of bases drawn on each page of the plot'}),
                "bases": ('STRING', {'default': 'GATC', 'description': 'Base graphs to be displayed. Changes the plot only'}),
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
        command = ['abiview']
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
        declared: list[str] = [] if False else list(['outseq', 'graph'])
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
