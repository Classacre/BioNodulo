"""A link that names its two ends twice is read the same way by the engine and by the editor.

Only a file made by a script holds both the editor's own ``from``/``to`` form
and flat names such as ``source`` and ``target``. When both are there and they
disagree, the editor drew one connection and the engine ran the other. The
table below is the same in web/src/test/linkShapeConflict.test.ts; write a case
in both files or neither, so that the two readings cannot drift apart.
"""

from __future__ import annotations

from typing import Any

import pytest

from bionodulo.workflow.graph import (
    EdgeRef,
    edge_ref,
    edge_source,
    edge_source_port,
    edge_target,
    edge_target_port,
)
from tests.test_workflow_graph import EVERY_SHAPE

# Each case: the link as a file holds it, and the two ends both sides must name.
BOTH_FORMS: dict[str, tuple[dict[str, Any], EdgeRef]] = {
    "complete and flat names of other steps": (
        {"from": {"node": "a", "output": "out"}, "to": {"node": "b", "input": "in"},
         "source": "x", "target": "y"},
        EdgeRef("a", "out", "b", "in"),
    ),
    "complete and a flat source only": (
        {"from": {"node": "a", "output": "out"}, "to": {"node": "b", "input": "in"}, "source": "x"},
        EdgeRef("a", "out", "b", "in"),
    ),
    "complete and flat ports only": (
        {"from": {"node": "a", "output": "out"}, "to": {"node": "b", "input": "in"},
         "source_output": "other_out", "target_input": "other_in"},
        EdgeRef("a", "out", "b", "in"),
    ),
    "complete at one end only": (
        {"from": {"node": "a", "output": "out"}, "to": {"node": "b"}, "source": "x", "target_input": "in"},
        EdgeRef("x", "out", "b", "in"),
    ),
    "complete at one end only, the other end flat": (
        {"from": {"node": "a"}, "to": {"node": "b", "input": "in"}, "source": "x", "source_output": "xo"},
        EdgeRef("x", "xo", "b", "in"),
    ),
}


@pytest.mark.parametrize("case", list(BOTH_FORMS))
def test_a_link_that_names_its_ends_twice_runs_as_the_editor_draws_it(case: str) -> None:
    edge, expected = BOTH_FORMS[case]

    assert edge_ref(edge) == expected
    assert (edge_source(edge), edge_source_port(edge), edge_target(edge), edge_target_port(edge)) == (
        expected.source, expected.source_port, expected.target, expected.target_port,
    )


@pytest.mark.parametrize("shape", sorted(EVERY_SHAPE))
def test_a_link_in_one_form_only_reads_exactly_as_before(shape: str) -> None:
    edge = EVERY_SHAPE[shape]

    assert edge_ref(edge) == EdgeRef("a", "out", "b", "in")
    assert (edge_source(edge), edge_source_port(edge), edge_target(edge), edge_target_port(edge)) == (
        "a", "out", "b", "in",
    )
