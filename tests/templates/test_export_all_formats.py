"""Every shipped template is exported to every format.

A template stores only each node's type and parameters, as a saved or imported
workflow does. What the files of a pipeline hold is checked format by format in
``tests/converter``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bionodulo.workflow.export import PIPELINE_FORMATS, export_pipeline, export_workflow
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.templates import load_template, template_paths

TEMPLATES = template_paths()


def test_every_shipped_template_is_checked() -> None:
    assert len(TEMPLATES) >= 20
    assert any(path.name == "fastq_qc_pipeline.json" for path in TEMPLATES)


@pytest.mark.parametrize("fmt", PIPELINE_FORMATS)
@pytest.mark.parametrize("path", TEMPLATES, ids=lambda path: path.stem)
def test_a_template_becomes_a_pipeline(path: Path, fmt: str) -> None:
    files = export_pipeline(load_template(path.stem), fmt, shared_builtin_registry())
    assert files["README.md"] and all(isinstance(text, str) for text in files.values())


@pytest.mark.parametrize("fmt", ["json", "ris", "bibtex", "csv"])
@pytest.mark.parametrize("path", TEMPLATES, ids=lambda path: path.stem)
def test_a_template_is_exported_as_one_text(path: Path, fmt: str) -> None:
    content = export_workflow(load_template(path.stem), fmt, shared_builtin_registry())
    # A workflow whose tools cite nothing has no references: the dialog says so.
    assert isinstance(content, str) and (content or fmt != "json")
