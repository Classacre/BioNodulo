"""EMBOSS cpgplot: Identify and plot CpG islands in nucleotide sequence(s).

Generated from the suite's own ACD definition for cpgplot in the pinned
emboss==6.6.0 image. ACD SHA-256: 2ca7bafefae528cacb8164d8a920c52ed576d809febe5ef87e5c85c69cd92111

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossCpgplotNode(EmbossBase):
    """Identify and plot CpG islands in nucleotide sequence(s)"""

    NODE_ID = 'emboss_cpgplot'
    DISPLAY_NAME = 'EMBOSS cpgplot'
    CATEGORY = "emboss"
    DESCRIPTION = 'Identify and plot CpG islands in nucleotide sequence(s)'
    SEARCH_ALIASES = ["emboss", 'cpgplot']
    RETURN_TYPES = ('FILE', 'FILE', 'FILE', 'DIRECTORY')
    RETURN_NAMES = ('outfile', 'outfeat', 'graph', 'graph_pages')
    OUTPUT_FILENAMES = ('outfile.out', 'outfeat.out', 'graph.1.png', 'graph_pages')
    REQUIRED_EXECUTABLES = ['cpgplot']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-graph'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/cpgplot.html"
    PATH_INPUTS = ('sequence',)
    REQUIRED_PATH_INPUTS = ('sequence',)
    OUTPUT_FOLDERS = ('graph_pages',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/cpgplot',
        "topics": [{'uri': 'http://edamontology.org/topic_0157', 'label': 'Sequence composition analysis'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0430', 'label': 'CpG island and isochore detection'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "window": ('INT', {'min': 1, 'default': 100, 'description': 'Window size'}),
                "minlen": ('INT', {'min': 1, 'default': 200, 'description': 'Minimum length of an island'}),
                "minoe": ('FLOAT', {'default': 0.6, 'description': 'Minimum observed/expected'}),
                "minpc": ('FLOAT', {'default': 50.0, 'description': 'Minimum percentage'}),
                "plot": ('STRING', {'options': ['Y', 'N'], 'default': 'Y', 'description': 'Plot CpG island score'}),
                "obsexp": ('BOOLEAN', {'default': True, 'description': 'Show observed/expected threshold line. Changes the plot only'}),
                "cg": ('BOOLEAN', {'default': True, 'description': 'Show CpG rich regions. Changes the plot only'}),
                "pc": ('BOOLEAN', {'default': True, 'description': 'Show percentage line. Changes the plot only'}),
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
        command = ['cpgplot']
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
        declared: list[str] = [] if False else list(['outfile', 'outfeat', 'graph'])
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
