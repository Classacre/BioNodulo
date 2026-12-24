"""EMBOSS taxgetspecies: Get all species under taxon(s).

Generated from the suite's own ACD definition for taxgetspecies in the pinned
emboss==6.6.0 image. ACD SHA-256: df043e001c60a523e69d1dfe8a8879c4efe087a78704361f81d46953d3fbe1da

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossTaxgetspeciesNode(EmbossBase):
    """Get all species under taxon(s)"""

    NODE_ID = 'emboss_taxgetspecies'
    DISPLAY_NAME = 'EMBOSS taxgetspecies'
    CATEGORY = "emboss"
    DESCRIPTION = 'Get all species under taxon(s)'
    SEARCH_ALIASES = ["emboss", 'taxgetspecies']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('outfile',)
    OUTPUT_FILENAMES = ('outfile.out',)
    REQUIRED_EXECUTABLES = ['taxgetspecies']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/taxgetspecies.html"
    PATH_INPUTS = ('taxons',)
    REQUIRED_PATH_INPUTS = ('taxons',)
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/taxgetspecies',
        "topics": [{'uri': 'http://edamontology.org/topic_0637', 'label': 'Taxonomy'}],
        "operations": [{'uri': 'http://edamontology.org/operation_2422', 'label': 'Data retrieval'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                'taxons': ("FILE", {"description": 'Taxon to read: a query on the taxon database that comes with EMBOSS, such as taxon:9606, or a file of taxon records in NCBI format. A list of queries needs an @ in front of the file name. A record read from a plain file carries no database name, so the taxons around it cannot be looked up.'}),
            },
            "optional": {

            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['taxgetspecies']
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
        return command
