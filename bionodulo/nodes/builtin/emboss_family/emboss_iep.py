"""EMBOSS iep: Calculate the isoelectric point of proteins.

Generated from the suite's own ACD definition for iep in the pinned
emboss==6.6.0 image. ACD SHA-256: 993ea3aaaf3926f7022e87f91aed54dbf38e3d2b0852e52d58d1e2abd59787d8

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossIepNode(EmbossBase):
    """Calculate the isoelectric point of proteins"""

    NODE_ID = 'emboss_iep'
    DISPLAY_NAME = 'EMBOSS iep'
    CATEGORY = "emboss"
    DESCRIPTION = 'Calculate the isoelectric point of proteins'
    SEARCH_ALIASES = ["emboss", 'iep']
    RETURN_TYPES = ('FILE', 'FILE')
    RETURN_NAMES = ('outfile', 'graph')
    OUTPUT_FILENAMES = ('outfile.out', 'graph.1.png')
    REQUIRED_EXECUTABLES = ['iep']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    CACHE_VERSION = '6.6.0-limits-graph'
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/iep.html"
    PATH_INPUTS = ('sequence', 'pkdata')
    REQUIRED_PATH_INPUTS = ('sequence',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/iep',
        "topics": [{'uri': 'http://edamontology.org/topic_0137', 'label': 'Protein hydropathy'}, {'uri': 'http://edamontology.org/topic_0092', 'label': 'Data visualisation'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0403', 'label': 'Protein isoelectric point calculation'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'sequence': ((("FASTA", "FILE")), {"description": 'Primary input file'}),
            },
            "optional": {
                "amino": ('INT', {'min': 0, 'default': 1, 'description': 'Number of N-termini'}),
                "carboxyl": ('INT', {'min': 0, 'default': 1, 'description': 'Number of C-termini'}),
                "termini": ('BOOLEAN', {'default': True, 'description': 'Include charge at N and C terminus'}),
                "lysinemodified": ('INT', {'min': 0, 'default': 0, 'description': 'Number of modified lysines'}),
                "disulphides": ('INT', {'min': 0, 'default': 0, 'description': 'Number of disulphide bridges'}),
                "step": ('FLOAT', {'min': 0.01, 'max': 1.0, 'default': 0.5, 'description': 'Step value for pH'}),
                "plot": ('STRING', {'options': ['Y', 'N'], 'default': 'N', 'description': 'Plot charge vs pH. With Y the graph is returned too; only the page of the first sequence is returned'}),
                "report": ('STRING', {'options': ['Y', 'N'], 'default': 'Y', 'description': 'Write results to a file. With N no table is written and outfile is empty'}),
                'pkdata': ("FILE", {"description": 'Amino acid pKa data file'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def REQUIRED_OUTPUT_PATHS(cls, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
        """The files that must be there. One the settings may leave out, such as a plot, is not."""
        return [path for path in outputs if path.name not in ('graph.1.png',)]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if inputs.get("report") == "N" and inputs.get("plot") != "Y":
            return "report is N and plot is N, so iep would write nothing: set report to Y for the table or plot to Y for the graph"
        return super().VALIDATE_INPUTS(inputs)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['iep']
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
