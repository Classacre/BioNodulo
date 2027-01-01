"""The formats a workflow is exported in: as a pipeline of another program, as its JSON file, or as its citations."""

from __future__ import annotations

import json
from importlib import import_module
from typing import Any

from bionodulo.workflow.workflow_file import workflow_for_file

PIPELINE_FORMATS = ("snakemake", "nextflow", "cwl", "galaxy")


def export_pipeline(workflow: dict[str, Any], fmt: str, registry: Any) -> dict[str, str]:
    """The files of *workflow* as a pipeline of *fmt*: relative path -> text, the file to start first.

    Any workflow BioNodulo can run is exported. Raises ``ValueError`` with a
    sentence for the person for one it cannot run either.
    """
    if fmt not in PIPELINE_FORMATS:
        raise ValueError(f"'{fmt}' is no pipeline format. Supported: {', '.join(PIPELINE_FORMATS)}")
    converter = import_module(f"bionodulo.converter.{fmt}_converter")
    return getattr(converter, f"export_to_{fmt}")(workflow_for_file(workflow), registry)


def export_workflow(workflow: dict[str, Any], fmt: str, registry: Any = None) -> str:
    """*workflow* as one text: its JSON file, or the citations of its steps.

    *registry* resolves the citations for the reference formats (ris, bibtex, csv).
    """
    workflow = workflow_for_file(workflow)
    if fmt == "json":
        return json.dumps(workflow, indent=2, ensure_ascii=False, default=str)
    if fmt in {"ris", "bibtex", "csv"}:
        from bionodulo.converter.references import export_references
        return export_references(workflow, registry, fmt)
    raise ValueError(f"Unsupported export format: '{fmt}'. Supported: json, ris, bibtex, csv, {', '.join(PIPELINE_FORMATS)}")
