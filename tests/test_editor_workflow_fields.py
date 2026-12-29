"""The fields of a workflow as the editor holds it, read from the editor's own declarations.

The editor derives its workflow model from the contract's document
(web/src/types.ts on top of bionodulo/contract/workflow.py), so the helper
follows that derivation: what it drops, what it adds. A declaration it cannot
read is an error, never an empty answer.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from bionodulo.contract import workflow as contract
from tests.support.editor_workflow_fields import EditorModelError, editor_workflow_fields

TYPES = Path(__file__).resolve().parents[1] / "web" / "src" / "types.ts"
SOURCE = TYPES.read_text(encoding="utf-8")


def test_the_editor_s_workflow_has_the_fields_every_workflow_has() -> None:
    fields = editor_workflow_fields()

    assert {"nodes", "edges", "version", "app", "name", "description", "outputs", "parameters"} <= fields
    assert {"cloudPending", "cloudRequestId"} <= fields


def test_each_part_of_the_workflow_is_read_with_the_names_a_saved_document_uses() -> None:
    assert {"id", "type", "position", "params", "ui", "node_info", "parentId"} <= editor_workflow_fields("WorkflowNode")
    assert editor_workflow_fields("WorkflowEdge") == {"id", "from", "to", "order"}
    assert editor_workflow_fields("WorkflowParameter") == set(contract.WorkflowParameter.model_fields)


def test_a_field_the_editor_omits_from_the_contract_s_document_is_not_returned() -> None:
    # A saved document may still hold the groups older editors wrote; the editor
    # reads them as frame nodes and its own model has no such field.
    assert "groups" in set(contract.Workflow.model_fields)
    assert "groups" not in editor_workflow_fields()
    assert {"nodes", "edges"} <= editor_workflow_fields()

    source = (
        "import type { Workflow as WorkflowDocument } from '@bionodulo/contract';\n"
        "export type Workflow = Omit<WorkflowDocument, 'groups' | 'outputs'>;\n"
    )
    fields = editor_workflow_fields(source=source)
    assert not {"groups", "outputs"} & fields
    assert {"nodes", "edges"} <= fields


def test_a_field_only_picked_is_returned_and_one_the_editor_adds_is_returned() -> None:
    source = (
        "import type { Workflow as WorkflowDocument } from '@bionodulo/contract';\n"
        "export type Workflow = Pick<WorkflowDocument, 'nodes' | 'edges'> & { tabOnly?: boolean };\n"
    )

    assert editor_workflow_fields(source=source) == {"nodes", "edges", "tabOnly"}


def test_a_model_spelled_out_as_an_interface_is_read_too() -> None:
    source = "export interface Workflow {\n  nodes: unknown[];\n  edges?: unknown[];\n  meta: { inner: string };\n}\n"

    assert editor_workflow_fields(source=source) == {"nodes", "edges", "meta"}


def test_a_source_without_the_model_is_an_error_that_names_the_file_and_the_declaration() -> None:
    start = SOURCE.index("export type Workflow =")
    removed = SOURCE[:start] + SOURCE[SOURCE.index("\n  };\n", start) + len("\n  };\n"):]

    with pytest.raises(EditorModelError, match=r"web/src/types\.ts.*Workflow"):
        editor_workflow_fields(source=removed)


@pytest.mark.parametrize(
    "declaration",
    [
        "export type Workflow = Mystery<WorkflowDocument>;",
        "export type Workflow = WorkflowDocument | null;",
        "export type Workflow = Omit<NotImported, 'nodes'>;",
        "export interface Workflow extends Base {\n  nodes: unknown[];\n}",
        "export type Workflow = {};",
    ],
)
def test_a_declaration_the_helper_cannot_follow_is_an_error_not_an_empty_answer(declaration: str) -> None:
    source = f"import type {{ Workflow as WorkflowDocument }} from '@bionodulo/contract';\n{declaration}\n"

    with pytest.raises(EditorModelError, match="Workflow"):
        editor_workflow_fields(source=source)


def test_a_contract_document_that_the_contract_does_not_declare_is_an_error() -> None:
    source = "import type { Nowhere } from '@bionodulo/contract';\nexport type Workflow = Nowhere;\n"

    with pytest.raises(EditorModelError, match="Nowhere"):
        editor_workflow_fields(source=source)


def test_windows_line_endings_read_the_same() -> None:
    assert editor_workflow_fields(source=SOURCE.replace("\n", "\r\n")) == editor_workflow_fields()
