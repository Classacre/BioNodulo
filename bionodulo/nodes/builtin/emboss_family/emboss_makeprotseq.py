"""EMBOSS makeprotseq: Create random protein sequences.

Generated from the suite's own ACD definition for makeprotseq in the pinned
emboss==6.6.0 image. ACD SHA-256: 0935bdbc68757612d67dffd682715b788d5531bc37d780fd00860b8fb58253b2

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class EmbossMakeprotseqNode(EmbossBase):
    """Create random protein sequences"""

    NODE_ID = 'emboss_makeprotseq'
    DISPLAY_NAME = 'EMBOSS makeprotseq'
    CATEGORY = "emboss"
    DESCRIPTION = 'Create random protein sequences'
    SEARCH_ALIASES = ["emboss", 'makeprotseq']
    RETURN_TYPES = ('FILE',)
    RETURN_NAMES = ('outseq',)
    OUTPUT_FILENAMES = ('outseq.out',)
    REQUIRED_EXECUTABLES = ['makeprotseq']
    REQUIRED_CONDA_PACKAGES = ["emboss"]
    VERSION = EMBOSS_VERSION
    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/makeprotseq.html"
    PATH_INPUTS = ('pepstatsfile',)
    REQUIRED_PATH_INPUTS = ()
    KNOWLEDGE = {
        **EmbossBase.KNOWLEDGE,
        "tool_id": 'https://bio.tools/makeprotseq',
        "topics": [{'uri': 'http://edamontology.org/topic_0091', 'label': 'Data handling'}],
        "operations": [{'uri': 'http://edamontology.org/operation_0364', 'label': 'Random sequence generation'}],
        "reviewed_at": "2026-09-26",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {

            },
            "optional": {
                "amount": ('INT', {'min': 1, 'default': 100, 'description': 'Number of sequences created'}),
                "length": ('INT', {'min': 1, 'default': 100, 'description': 'Length of each sequence'}),
                "useinsert": ('STRING', {'options': ['Y', 'N'], 'default': 'N', 'description': 'Do you want to make an insert'}),
                "insert": ('STRING', {'description': 'Inserted string'}),
                "start": ('INT', {'min': 1, 'default': 1, 'description': 'Start point of inserted sequence'}),
                'pepstatsfile': ("FILE", {"description": 'Pepstats report whose composition the sequences follow; left empty, all amino acids are equally likely'}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ['makeprotseq']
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
        declared: list[str] = [] if False else list(['outseq'])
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
