"""What stands under ``type`` in the workflow a run writes into its results is kept only while it names a type.

An input the editor or an importer writes as ``{"type": "FILE"}`` carries no
value, so hiding it would make the workflow ask for one that never existed. A
credential written in that place is no description of a type, and a shape test
alone does not tell them apart: an AWS access key id is upper case from end to
end, as ``FASTA_INDEX`` is.
"""

from __future__ import annotations

from typing import Any

import pytest

from bionodulo.core.credentials import REDACTED
from bionodulo.workflow.workflow_file import workflow_for_result

# A node type the catalogue does not know, so no declared default can keep a value.
UNKNOWN_TYPE = "a_node_somebody_added"


def _inside(entry: Any, name: str = "api_key") -> Any:
    """What ``workflow_for_result`` keeps of an input written as *entry* under a secret-like name."""
    workflow = {"nodes": [{"id": "step", "type": UNKNOWN_TYPE, "params": {name: entry}}], "edges": []}
    return workflow_for_result(workflow)["nodes"][0]["params"][name]


@pytest.mark.parametrize(
    "entry",
    [
        {"type": "FILE"},
        {"type": "FILE", "value": ""},
        {"type": "FASTA_INDEX"},
        {"type": "STRING|INT"},
        {"type": "FASTA,FASTQ"},
        {"type": "*"},
        # The engine reads a type in any case, with blanks around the names of a union.
        {"type": "file"},
        {"type": "String"},
        {"type": "fasta_index"},
        {"type": "FILE | STRING"},
        {"type": " fasta , FASTQ |"},
        {"type": "file", "value": ""},
    ],
    ids=lambda entry: str(entry),
)
def test_a_type_description_is_kept(entry: dict[str, Any]) -> None:
    assert _inside(entry) == entry


@pytest.mark.parametrize(
    "written",
    [
        "Kq7fake",
        "hunter2",
        "FILE | Kq7fake",
        "|",
        "AKIAIOSFODNN7EXAMPLE",
        "ghp_aaaabbbbccccddddeeeeffff0000111122",
        "A" * 33,
        "postgres://ada:Kq8Wj5x@db/x",
    ],
)
def test_a_credential_written_under_type_is_hidden(written: str) -> None:
    assert _inside({"type": written}) == REDACTED
    # With an empty value beside it the entry is still no type description.
    assert _inside({"type": written, "value": ""}) == REDACTED


def test_a_real_value_beside_a_type_name_is_still_hidden() -> None:
    assert _inside({"type": "FILE", "value": "Kq8Wj5xAbCdEf"}) == REDACTED


def test_an_input_that_is_no_such_entry_is_unchanged() -> None:
    assert _inside("") == ""
    assert _inside("Kq8Wj5xAbCdEf") == REDACTED
